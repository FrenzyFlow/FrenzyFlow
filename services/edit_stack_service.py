"""
Edit Stack Service - Non-destructive editing system for clips.
Manages edit operations that can be added, removed, reordered, and rendered.
"""

import os
import json
import hashlib
import subprocess
import shutil
import uuid
from typing import List, Dict, Any, Optional, Tuple
from dataclasses import dataclass
from services.security_utils import validate_file_path, safe_subprocess_run, run_ffmpeg


EDIT_TYPES = {
    'vfx': 'VFX Effect',
    'audio': 'Background Audio',
    'logo': 'Custom Logo',
    'speed': 'Speed Change',
    'frenzy': 'Frenzy Mode',
    'captions': 'Captions'
}


@dataclass
class EditResult:
    success: bool
    output_path: Optional[str] = None
    error: Optional[str] = None


class EditStackService:
    """
    Manages non-destructive edit operations for clips.
    Edits are stored as records and rendered on demand.
    """
    
    def __init__(self):
        self.render_cache_dir = "/tmp/frenzy_renders"
        os.makedirs(self.render_cache_dir, exist_ok=True)
    
    UNIQUE_EDIT_TYPES = {'smart_vfx', 'frenzy', 'speed', 'audio', 'captions', 'logo'}
    
    def add_edit(self, clip_id: int, edit_type: str, params: Dict[str, Any]) -> Tuple[bool, str, Optional[int]]:
        """
        Add a new edit to the clip's edit stack.
        For unique edit types (smart_vfx, frenzy, speed, audio, captions, logo),
        replaces existing edit instead of creating duplicates.
        
        Args:
            clip_id: The clip ID
            edit_type: Type of edit (vfx, audio, logo, speed, frenzy, smart_vfx)
            params: Edit parameters
            
        Returns:
            Tuple of (success, message, edit_id)
        """
        from app import db
        from models import Clip, ClipEdit
        
        clip = Clip.query.get(clip_id)
        if not clip:
            return False, "Clip not found", None
        
        if not clip.original_file_path:
            clip.original_file_path = clip.file_path
            db.session.commit()
        
        if edit_type in self.UNIQUE_EDIT_TYPES:
            existing_edit = ClipEdit.query.filter_by(
                clip_id=clip_id,
                edit_type=edit_type
            ).first()
            
            if existing_edit:
                existing_edit.params = params
                existing_edit.enabled = True
                db.session.commit()
                return True, f"Updated {EDIT_TYPES.get(edit_type, edit_type)} settings", existing_edit.id
        
        max_order = db.session.query(db.func.max(ClipEdit.order_index)).filter(
            ClipEdit.clip_id == clip_id
        ).scalar() or 0
        
        edit = ClipEdit(
            clip_id=clip_id,
            edit_type=edit_type,
            params=params,
            order_index=max_order + 1,
            enabled=True
        )
        db.session.add(edit)
        db.session.commit()
        
        return True, f"Added {EDIT_TYPES.get(edit_type, edit_type)} edit", edit.id
    
    def remove_edit(self, edit_id: int) -> Tuple[bool, str]:
        """Remove an edit from the stack."""
        from app import db
        from models import ClipEdit
        
        edit = ClipEdit.query.get(edit_id)
        if not edit:
            return False, "Edit not found"
        
        clip_id = edit.clip_id
        db.session.delete(edit)
        db.session.commit()
        
        self._reindex_edits(clip_id)
        
        return True, "Edit removed"
    
    def toggle_edit(self, edit_id: int) -> Tuple[bool, str, bool]:
        """Toggle an edit on/off."""
        from app import db
        from models import ClipEdit
        
        edit = ClipEdit.query.get(edit_id)
        if not edit:
            return False, "Edit not found", False
        
        edit.enabled = not edit.enabled
        db.session.commit()
        
        return True, "Edit toggled", edit.enabled
    
    def reorder_edit(self, edit_id: int, new_order: int) -> Tuple[bool, str]:
        """Move an edit to a new position in the stack."""
        from app import db
        from models import ClipEdit
        
        edit = ClipEdit.query.get(edit_id)
        if not edit:
            return False, "Edit not found"
        
        edits = ClipEdit.query.filter(
            ClipEdit.clip_id == edit.clip_id,
            ClipEdit.id != edit_id
        ).order_by(ClipEdit.order_index).all()
        
        new_order = max(1, min(new_order, len(edits) + 1))
        
        edits.insert(new_order - 1, edit)
        
        for i, e in enumerate(edits):
            e.order_index = i + 1
        
        db.session.commit()
        
        return True, "Edit reordered"
    
    def get_edit_stack(self, clip_id: int) -> List[Dict[str, Any]]:
        """Get all edits for a clip in order."""
        from models import ClipEdit
        
        edits = ClipEdit.query.filter_by(clip_id=clip_id).order_by(ClipEdit.order_index).all()
        return [edit.to_dict() for edit in edits]
    
    def _reindex_edits(self, clip_id: int):
        """Reindex edit order after deletion."""
        from app import db
        from models import ClipEdit
        
        edits = ClipEdit.query.filter_by(clip_id=clip_id).order_by(ClipEdit.order_index).all()
        for i, edit in enumerate(edits):
            edit.order_index = i + 1
        db.session.commit()
    
    def compute_edit_hash(self, clip_id: int) -> str:
        """Compute a hash of all enabled edits for cache key."""
        from models import ClipEdit
        
        edits = ClipEdit.query.filter_by(clip_id=clip_id, enabled=True).order_by(ClipEdit.order_index).all()
        
        edit_data = []
        for edit in edits:
            edit_data.append({
                'type': edit.edit_type,
                'params': edit.params,
                'order': edit.order_index
            })
        
        hash_input = json.dumps(edit_data, sort_keys=True)
        return hashlib.md5(hash_input.encode()).hexdigest()[:12]
    
    def render_clip(self, clip_id: int, force: bool = False) -> EditResult:
        """
        Render the clip with all enabled edits applied.
        Uses caching based on edit hash.
        
        Args:
            clip_id: The clip ID
            force: Force re-render even if cached
            
        Returns:
            EditResult with output path
        """
        from app import db
        from models import Clip, ClipEdit
        
        clip = Clip.query.get(clip_id)
        if not clip:
            return EditResult(success=False, error="Clip not found")
        
        source_path = clip.original_file_path or clip.file_path
        if not source_path or not os.path.exists(source_path):
            return EditResult(success=False, error="Source file not found")
        
        edits = ClipEdit.query.filter_by(clip_id=clip_id, enabled=True).order_by(ClipEdit.order_index).all()
        
        if not edits:
            clip.file_path = source_path
            clip.edit_hash = None
            db.session.commit()
            return EditResult(success=True, output_path=source_path)
        
        edit_hash = self.compute_edit_hash(clip_id)
        
        if clip.edit_hash == edit_hash and clip.rendered_file_path and os.path.exists(clip.rendered_file_path) and not force:
            return EditResult(success=True, output_path=clip.rendered_file_path)
        
        clip_dir = os.path.dirname(clip.original_file_path or clip.file_path)
        output_path = os.path.join(clip_dir, f"clip_{clip_id}_rendered_{edit_hash}.mp4")
        
        current_input = source_path
        temp_files = []
        
        try:
            for i, edit in enumerate(edits):
                is_last = (i == len(edits) - 1)
                temp_output = output_path if is_last else os.path.join(self.render_cache_dir, f"temp_{clip_id}_{i}_{edit_hash}.mp4")
                
                print(f"[EditStack] Applying edit {i+1}/{len(edits)}: {edit.edit_type}")
                result = self._apply_single_edit(current_input, temp_output, edit)
                
                if not result.success:
                    print(f"[EditStack] Edit {edit.edit_type} failed: {result.error}")
                    for tf in temp_files:
                        if os.path.exists(tf):
                            os.remove(tf)
                    return result
                print(f"[EditStack] Edit {edit.edit_type} completed successfully")
                
                if not is_last:
                    temp_files.append(temp_output)
                
                current_input = temp_output
            
            for tf in temp_files:
                if os.path.exists(tf):
                    os.remove(tf)
            
            clip.rendered_file_path = output_path
            clip.file_path = output_path
            clip.edit_hash = edit_hash
            db.session.commit()
            
            return EditResult(success=True, output_path=output_path)
            
        except Exception as e:
            for tf in temp_files:
                if os.path.exists(tf):
                    os.remove(tf)
            return EditResult(success=False, error=str(e))
    
    def _apply_single_edit(self, input_path: str, output_path: str, edit) -> EditResult:
        """Apply a single edit operation."""
        edit_type = edit.edit_type
        params = edit.params or {}
        
        if edit_type == 'vfx':
            return self._apply_vfx(input_path, output_path, params)
        elif edit_type == 'audio':
            return self._apply_audio(input_path, output_path, params)
        elif edit_type == 'logo':
            return self._apply_logo(input_path, output_path, params)
        elif edit_type == 'speed':
            return self._apply_speed(input_path, output_path, params)
        elif edit_type == 'frenzy':
            return self._apply_frenzy(input_path, output_path, params)
        elif edit_type == 'smart_vfx':
            return self._apply_smart_vfx(input_path, output_path, params)
        else:
            return EditResult(success=False, error=f"Unknown edit type: {edit_type}")
    
    def _apply_vfx(self, input_path: str, output_path: str, params: Dict) -> EditResult:
        """Apply VFX effect or effects chain."""
        from services.vfx_effects_service import VFXEffectsService, VFXConfig
        
        effects_chain = params.get('effects_chain')
        effect = params.get('effect', 'cyberpunk')
        intensity = params.get('intensity', 0.7)
        beat_sync = params.get('beat_sync', False)
        
        service = VFXEffectsService()
        
        if effects_chain and isinstance(effects_chain, list):
            result = service.apply_effects_chain(
                input_path=input_path,
                output_path=output_path,
                effects=effects_chain
            )
        else:
            config = VFXConfig(
                intensity=intensity
            )
            result = service.apply_effect(input_path, output_path, effect, config)
        
        if result.get('success') if isinstance(result, dict) else result.success:
            return EditResult(success=True, output_path=output_path)
        else:
            error = result.get('error') if isinstance(result, dict) else result.error
            return EditResult(success=False, error=error)
    
    def _apply_audio(self, input_path: str, output_path: str, params: Dict) -> EditResult:
        """Apply background audio."""
        from services.audio_downloader import AudioMixer
        
        audio_path = params.get('audio_path')
        volume = params.get('volume', 0.3)
        original_volume = params.get('original_volume', 1.0)
        
        if not audio_path or not os.path.exists(audio_path):
            return EditResult(success=False, error="Audio file not found")
        
        result = AudioMixer.add_background_audio(
            video_path=input_path,
            audio_path=audio_path,
            output_path=output_path,
            audio_volume=volume,
            original_volume=original_volume
        )
        
        if result.get('success'):
            return EditResult(success=True, output_path=output_path)
        else:
            return EditResult(success=False, error=result.get('error', 'Audio mix failed'))
    
    def _apply_logo(self, input_path: str, output_path: str, params: Dict) -> EditResult:
        """Apply logo overlay."""
        logo_path = params.get('logo_path')
        position = params.get('position', 'bottom-right')
        size = params.get('size', 'medium')
        
        if not logo_path or not os.path.exists(logo_path):
            return EditResult(success=False, error="Logo file not found")
        
        size_multipliers = {'small': 0.08, 'medium': 0.15, 'large': 0.25}
        size_mult = size_multipliers.get(size, 0.15)
        
        position_coords = {
            'top-left': "20:20",
            'top-right': "W-w-20:20",
            'bottom-left': "20:H-h-20",
            'bottom-right': "W-w-20:H-h-20"
        }
        overlay_coords = position_coords.get(position, "W-w-20:H-h-20")
        
        try:
            probe_cmd = ["ffprobe", "-v", "error", "-select_streams", "v:0",
                        "-show_entries", "stream=width,height", "-of", "csv=p=0", input_path]
            probe_result = run_ffmpeg(probe_cmd, timeout=30, context="get video dimensions for logo")
            
            frame_width, frame_height = 1920, 1080
            if probe_result.returncode == 0 and probe_result.stdout.strip():
                try:
                    dims = probe_result.stdout.strip().split(',')
                    frame_width = int(dims[0])
                    frame_height = int(dims[1])
                except:
                    pass
            
            logo_scale = max(60, int(min(frame_width, frame_height) * size_mult))
            
            filter_complex = f"[1:v]scale={logo_scale}:-1,format=rgba,colorchannelmixer=aa=0.8[logo];[0:v][logo]overlay={overlay_coords}[out]"
            
            cmd = [
                "ffmpeg", "-y",
                "-i", input_path,
                "-i", logo_path,
                "-filter_complex", filter_complex,
                "-map", "[out]", "-map", "0:a?",
                "-c:v", "libx264", "-preset", "fast", "-crf", "22",
                "-c:a", "copy",
                "-movflags", "+faststart",
                output_path
            ]
            
            result = run_ffmpeg(cmd, timeout=120, context="apply logo overlay")
            
            if result.returncode == 0 and os.path.exists(output_path):
                return EditResult(success=True, output_path=output_path)
            else:
                return EditResult(success=False, error="Logo application failed")
                
        except Exception as e:
            return EditResult(success=False, error=str(e))
    
    def _apply_speed(self, input_path: str, output_path: str, params: Dict) -> EditResult:
        """Apply speed change."""
        speed = params.get('speed', 1.0)
        
        if speed == 1.0:
            shutil.copy2(input_path, output_path)
            return EditResult(success=True, output_path=output_path)
        
        video_filter = f"setpts={1/speed}*PTS"
        audio_filter = f"atempo={speed}" if 0.5 <= speed <= 2.0 else None
        
        if speed < 0.5:
            audio_filter = f"atempo=0.5,atempo={speed/0.5}"
        elif speed > 2.0:
            audio_filter = f"atempo=2.0,atempo={speed/2.0}"
        
        try:
            cmd = [
                "ffmpeg", "-y",
                "-i", input_path,
                "-filter_complex", f"[0:v]{video_filter}[v];[0:a]{audio_filter}[a]",
                "-map", "[v]", "-map", "[a]",
                "-c:v", "libx264", "-preset", "fast", "-crf", "22",
                "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart",
                output_path
            ]
            
            result = run_ffmpeg(cmd, timeout=180, context="apply speed change")
            
            if result.returncode == 0 and os.path.exists(output_path):
                return EditResult(success=True, output_path=output_path)
            else:
                return EditResult(success=False, error="Speed change failed")
                
        except Exception as e:
            return EditResult(success=False, error=str(e))
    
    def _apply_frenzy(self, input_path: str, output_path: str, params: Dict) -> EditResult:
        """Apply Frenzy mode effects."""
        from services.frenzy_effects import FrenzyEffects
        
        intensity = params.get('intensity', 0.7)
        
        try:
            frenzy = FrenzyEffects()
            result = frenzy.apply_frenzy_mode(
                video_path=input_path,
                output_path=output_path,
                intensity=intensity
            )
            
            if result.get('success'):
                return EditResult(success=True, output_path=output_path)
            else:
                return EditResult(success=False, error=result.get('error', 'Frenzy mode failed'))
                
        except Exception as e:
            return EditResult(success=False, error=str(e))
    
    def _apply_smart_vfx(self, input_path: str, output_path: str, params: Dict) -> EditResult:
        """Apply Smart VFX effects based on analyzed event graph with overlay compositing."""
        from services.render_orchestrator import RenderOrchestrator, OverlayLibrary
        
        suggested_effects = params.get('suggested_effects', [])
        intensity = params.get('intensity', 0.7)
        overlay_category = params.get('overlay_category', None)
        
        if not suggested_effects and not overlay_category:
            shutil.copy2(input_path, output_path)
            return EditResult(success=True, output_path=output_path)
        
        try:
            orchestrator = RenderOrchestrator()
            overlay_lib = OverlayLibrary()
            current_input = input_path
            temp_files = []
            effects_applied = 0
            last_error = None
            
            beat_times = []
            flash_times = []
            shake_times = []
            overlay_effects = []
            
            for effect in suggested_effects:
                effect_name = effect.get('effect_name', '')
                start_time = effect.get('start_time', 0)
                
                if effect_name in ['zoom_pulse', 'epic_zoom']:
                    beat_times.append(start_time)
                elif effect_name in ['flash', 'impact_flash', 'transition_flash']:
                    flash_times.append(start_time)
                elif effect_name in ['shake', 'impact_shake']:
                    shake_times.append(start_time)
                elif effect_name in ['fire', 'energy', 'lightning', 'particles', 'smoke', 'glow']:
                    overlay_effects.append({
                        'category': effect_name.replace('glow', 'glows'),
                        'start_time': start_time
                    })
            
            if overlay_category:
                overlay_effects.append({'category': overlay_category, 'start_time': 0})
            
            if overlay_effects:
                for ov_effect in overlay_effects[:3]:
                    category = ov_effect['category']
                    start_time = ov_effect.get('start_time', 0)
                    
                    assets = overlay_lib.list_assets(category)
                    if assets:
                        asset = assets[0]
                        overlay_path = os.path.join(overlay_lib.ASSET_BASE_PATH, asset['file'])
                        
                        if os.path.exists(overlay_path):
                            temp_output = f"/tmp/smart_vfx_{uuid.uuid4().hex}_overlay.mp4"
                            result = self._composite_overlay(
                                current_input, overlay_path, temp_output,
                                start_time=start_time,
                                blend_mode=asset.get('blend_mode', 'screen'),
                                opacity=asset.get('opacity', 0.7) * intensity
                            )
                            if result.success:
                                if current_input != input_path:
                                    temp_files.append(current_input)
                                current_input = temp_output
                                effects_applied += 1
                                print(f"[SmartVFX] Applied {category} overlay")
                            else:
                                last_error = result.error
                                print(f"[SmartVFX] Overlay {category} failed: {result.error}")
            
            if beat_times:
                temp_output = f"/tmp/smart_vfx_{uuid.uuid4().hex}_zoom.mp4"
                result = orchestrator.apply_beat_zoom(
                    current_input, temp_output, 
                    beat_times[:20], 
                    zoom_amount=1.0 + (0.05 * intensity)
                )
                if result.get('success'):
                    if current_input != input_path:
                        temp_files.append(current_input)
                    current_input = temp_output
                    effects_applied += 1
                else:
                    last_error = result.get('error', 'Zoom effect failed')
            
            if flash_times:
                temp_output = f"/tmp/smart_vfx_{uuid.uuid4().hex}_flash.mp4"
                result = orchestrator.apply_flash_effect(
                    current_input, temp_output,
                    flash_times[:15],
                    intensity=intensity * 0.8
                )
                if result.get('success'):
                    if current_input != input_path:
                        temp_files.append(current_input)
                    current_input = temp_output
                    effects_applied += 1
                else:
                    last_error = result.get('error', 'Flash effect failed')
            
            if shake_times:
                temp_output = f"/tmp/smart_vfx_{uuid.uuid4().hex}_shake.mp4"
                result = orchestrator.apply_impact_shake(
                    current_input, temp_output,
                    shake_times[:10],
                    intensity=intensity * 8
                )
                if result.get('success'):
                    if current_input != input_path:
                        temp_files.append(current_input)
                    current_input = temp_output
                    effects_applied += 1
                else:
                    last_error = result.get('error', 'Shake effect failed')
            
            for tf in temp_files:
                if os.path.exists(tf):
                    os.remove(tf)
            
            if effects_applied == 0 and last_error:
                return EditResult(success=False, error=last_error)
            
            if current_input != input_path:
                shutil.copy2(current_input, output_path)
                if os.path.exists(current_input):
                    os.remove(current_input)
            else:
                shutil.copy2(input_path, output_path)
            
            return EditResult(success=True, output_path=output_path)
            
        except Exception as e:
            return EditResult(success=False, error=str(e))
    
    def _composite_overlay(
        self,
        video_path: str,
        overlay_path: str,
        output_path: str,
        start_time: float = 0,
        blend_mode: str = "screen",
        opacity: float = 0.7
    ) -> EditResult:
        """Composite a VFX overlay video onto the base video using FFmpeg.
        
        Uses overlay filter with enable expression to show effect only during
        the overlay's duration starting at start_time. Preserves full video length.
        """
        
        if not os.path.exists(overlay_path):
            return EditResult(success=False, error=f"Overlay not found: {overlay_path}")
        
        try:
            probe_cmd = ["ffprobe", "-v", "error", "-select_streams", "v:0",
                        "-show_entries", "stream=width,height,duration",
                        "-of", "json", video_path]
            probe_result = run_ffmpeg(probe_cmd, timeout=30, context="get video dimensions for overlay composite")
            
            video_width, video_height, video_duration = 1920, 1080, 60.0
            if probe_result.returncode == 0:
                try:
                    import json as json_mod
                    data = json_mod.loads(probe_result.stdout)
                    stream = data.get('streams', [{}])[0]
                    video_width = int(stream.get('width', 1920))
                    video_height = int(stream.get('height', 1080))
                    stream_dur = stream.get('duration')
                    if stream_dur:
                        video_duration = float(stream_dur)
                except:
                    pass
            
            if video_duration <= 0:
                format_cmd = ["ffprobe", "-v", "error", "-show_entries", "format=duration",
                             "-of", "csv=p=0", video_path]
                format_result = run_ffmpeg(format_cmd, timeout=30, context="get video duration for composite")
                if format_result.returncode == 0 and format_result.stdout.strip():
                    try:
                        video_duration = float(format_result.stdout.strip())
                    except:
                        video_duration = 60.0
            
            overlay_dur_cmd = ["ffprobe", "-v", "error", "-show_entries", "format=duration",
                              "-of", "csv=p=0", overlay_path]
            dur_result = run_ffmpeg(overlay_dur_cmd, timeout=30, context="get overlay duration")
            overlay_duration = 3.0
            if dur_result.returncode == 0 and dur_result.stdout.strip():
                try:
                    overlay_duration = float(dur_result.stdout.strip())
                except:
                    pass
            
            end_time = min(start_time + overlay_duration, video_duration)
            start_r = round(start_time, 2)
            end_r = round(end_time, 2)
            
            blend_modes = {
                'screen': 'screen',
                'add': 'addition',
                'lighten': 'lighten',
                'overlay': 'overlay',
                'softlight': 'softlight'
            }
            blend_mode_ffmpeg = blend_modes.get(blend_mode, 'screen')
            opacity_clamped = max(0.1, min(1.0, opacity))
            
            filter_complex = (
                f"[1:v]scale={video_width}:{video_height}:force_original_aspect_ratio=increase,"
                f"crop={video_width}:{video_height},"
                f"setpts=PTS-STARTPTS+{start_r}/TB,"
                f"format=rgba,colorchannelmixer=aa={opacity_clamped}[ov];"
                f"[0:v][ov]blend=all_mode={blend_mode_ffmpeg}:all_opacity={opacity_clamped}:"
                f"enable='between(t,{start_r},{end_r})'[blended];"
                f"[blended]format=yuv420p[out]"
            )
            
            cmd = [
                "ffmpeg", "-y",
                "-i", video_path,
                "-stream_loop", "-1", "-i", overlay_path,
                "-filter_complex", filter_complex,
                "-map", "[out]", "-map", "0:a?",
                "-c:v", "libx264", "-preset", "fast", "-crf", "22",
                "-c:a", "copy",
                "-movflags", "+faststart",
                "-t", str(video_duration),
                output_path
            ]
            
            result = run_ffmpeg(cmd, timeout=300, context="composite overlay effect")
            
            if result.returncode == 0 and os.path.exists(output_path):
                return EditResult(success=True, output_path=output_path)
            else:
                print(f"[Composite] FFmpeg error: {result.stderr[-500:]}")
                return EditResult(success=False, error=result.stderr[-200:] if result.stderr else "Composite failed")
                
        except Exception as e:
            return EditResult(success=False, error=str(e))
    
    def revert_to_original(self, clip_id: int) -> Tuple[bool, str]:
        """Revert clip to original by removing all edits."""
        from app import db
        from models import Clip, ClipEdit
        
        clip = Clip.query.get(clip_id)
        if not clip:
            return False, "Clip not found"
        
        ClipEdit.query.filter_by(clip_id=clip_id).delete()
        
        if clip.original_file_path and os.path.exists(clip.original_file_path):
            clip.file_path = clip.original_file_path
        
        if clip.rendered_file_path and clip.rendered_file_path != clip.original_file_path:
            if os.path.exists(clip.rendered_file_path):
                try:
                    os.remove(clip.rendered_file_path)
                except:
                    pass
        
        clip.rendered_file_path = None
        clip.edit_hash = None
        db.session.commit()
        
        return True, "Reverted to original"


edit_stack_service = EditStackService()
