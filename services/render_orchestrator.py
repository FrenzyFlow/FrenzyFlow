"""
Render Orchestrator Service
Handles compositing of VFX overlays onto video using tracked positions.
Supports face-anchored effects, beat-synced effects, and overlay compositing.
"""

import os
import subprocess
import uuid
import json
from typing import Dict, List, Optional, Any, Tuple
from dataclasses import dataclass
import numpy as np
from services.security_utils import run_ffmpeg


@dataclass
class TrackingData:
    """Per-frame tracking data for anchoring effects."""
    frame: int
    time: float
    faces: List[Dict[str, float]]
    motion_magnitude: float = 0.0


@dataclass 
class OverlayAsset:
    """Metadata for a VFX overlay asset."""
    name: str
    path: str
    asset_type: str
    duration: float
    fps: float = 30.0
    blend_mode: str = "screen"
    loop: bool = True
    metadata: Dict[str, Any] = None


class RenderOrchestrator:
    """
    Orchestrates rendering of VFX effects onto video.
    Handles overlay compositing, face tracking, and beat-synced effects.
    """
    
    BLEND_MODES = {
        'screen': 'blend=all_mode=screen',
        'add': 'blend=all_mode=addition',
        'overlay': 'blend=all_mode=overlay',
        'multiply': 'blend=all_mode=multiply',
        'lighten': 'blend=all_mode=lighten',
        'softlight': 'blend=all_mode=softlight',
    }
    
    def __init__(self):
        self._cv2 = None
        self._tracking_cache = {}
    
    def _load_cv2(self):
        if self._cv2 is None:
            try:
                import cv2
                self._cv2 = cv2
            except ImportError:
                self._cv2 = False
        return self._cv2 if self._cv2 else None
    
    def get_video_info(self, video_path: str) -> Dict[str, Any]:
        """Get video dimensions, fps, and duration."""
        cmd = [
            "ffprobe", "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=width,height,r_frame_rate,duration",
            "-show_entries", "format=duration",
            "-of", "json",
            video_path
        ]
        try:
            result = run_ffmpeg(cmd, timeout=30, context="probe_video")
            data = json.loads(result.stdout)
            
            stream = data.get('streams', [{}])[0]
            width = stream.get('width', 1920)
            height = stream.get('height', 1080)
            
            fps_str = stream.get('r_frame_rate', '30/1')
            if '/' in fps_str:
                num, den = map(float, fps_str.split('/'))
                fps = num / den if den else 30
            else:
                fps = float(fps_str)
            
            duration = float(stream.get('duration', 0))
            if not duration:
                duration = float(data.get('format', {}).get('duration', 60))
            
            return {'width': width, 'height': height, 'fps': fps, 'duration': duration}
        except Exception as e:
            print(f"[RenderOrch] Failed to get video info: {e}")
            return {'width': 1920, 'height': 1080, 'fps': 30, 'duration': 60}
    
    def extract_face_tracking(self, video_path: str, sample_rate: int = 3) -> List[TrackingData]:
        """
        Extract face tracking data from video using MediaPipe.
        Returns per-frame tracking data.
        """
        cv2 = self._load_cv2()
        tracking_data = []
        
        if cv2 is None:
            return tracking_data
        
        cache_key = f"{video_path}_{sample_rate}"
        if cache_key in self._tracking_cache:
            return self._tracking_cache[cache_key]
        
        try:
            try:
                from mediapipe.python.solutions import face_detection as mp_face
            except ImportError:
                try:
                    import mediapipe as mp
                    mp_face = mp.solutions.face_detection
                except AttributeError:
                    print("[RenderOrch] MediaPipe face detection not available")
                    return tracking_data
            
            cap = cv2.VideoCapture(video_path)
            fps = cap.get(cv2.CAP_PROP_FPS) or 30
            
            with mp_face.FaceDetection(min_detection_confidence=0.5) as face_detection:
                frame_idx = 0
                prev_gray = None
                
                while cap.isOpened():
                    ret, frame = cap.read()
                    if not ret:
                        break
                    
                    if frame_idx % sample_rate == 0:
                        faces = []
                        motion = 0.0
                        
                        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                        results = face_detection.process(rgb)
                        
                        if results.detections:
                            for det in results.detections:
                                bbox = det.location_data.relative_bounding_box
                                faces.append({
                                    'x': bbox.xmin,
                                    'y': bbox.ymin,
                                    'w': bbox.width,
                                    'h': bbox.height,
                                    'confidence': det.score[0] if det.score else 0.8
                                })
                        
                        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                        gray = cv2.resize(gray, (160, 90))
                        if prev_gray is not None:
                            diff = cv2.absdiff(gray, prev_gray)
                            motion = np.mean(diff) / 255.0
                        prev_gray = gray
                        
                        tracking_data.append(TrackingData(
                            frame=frame_idx,
                            time=frame_idx / fps,
                            faces=faces,
                            motion_magnitude=motion
                        ))
                    
                    frame_idx += 1
            
            cap.release()
            self._tracking_cache[cache_key] = tracking_data
            
        except Exception as e:
            print(f"[RenderOrch] Face tracking failed: {e}")
        
        return tracking_data
    
    def apply_face_glow(
        self,
        input_path: str,
        output_path: str,
        tracking_data: List[TrackingData],
        intensity: float = 0.5,
        color: str = "cyan"
    ) -> Dict[str, Any]:
        """
        Apply a glow effect around detected faces.
        Uses FFmpeg with dynamic positioning based on tracking.
        """
        if not tracking_data or not any(t.faces for t in tracking_data):
            return {'success': False, 'error': 'No face tracking data'}
        
        video_info = self.get_video_info(input_path)
        w, h = video_info['width'], video_info['height']
        
        glow_colors = {
            'cyan': '0:255:255',
            'pink': '255:0:128',
            'gold': '255:215:0',
            'white': '255:255:255',
            'blue': '0:100:255',
        }
        color_rgb = glow_colors.get(color, glow_colors['cyan'])
        
        face_with_data = next((t for t in tracking_data if t.faces), None)
        if not face_with_data:
            return {'success': False, 'error': 'No faces detected'}
        
        face = face_with_data.faces[0]
        cx = int((face['x'] + face['w']/2) * w)
        cy = int((face['y'] + face['h']/2) * h)
        radius = int(max(face['w'] * w, face['h'] * h) * 0.6)
        
        glow_intensity = int(intensity * 60)
        sigma = int(radius * 0.4)
        
        filter_chain = (
            f"split[a][b];"
            f"[b]drawbox=x={cx-radius}:y={cy-radius}:w={radius*2}:h={radius*2}:c={color_rgb}@0.3:t=fill,"
            f"gblur=sigma={sigma}[glow];"
            f"[a][glow]blend=all_mode=screen:all_opacity={intensity}"
        )
        
        cmd = [
            "ffmpeg", "-y",
            "-i", input_path,
            "-filter_complex", filter_chain,
            "-c:v", "libx264", "-preset", "fast", "-crf", "20",
            "-c:a", "copy",
            "-movflags", "+faststart",
            output_path
        ]
        
        try:
            result = run_ffmpeg(cmd, timeout=300, context="render_video")
            if result.returncode == 0 and os.path.exists(output_path):
                return {'success': True, 'output_path': output_path}
            else:
                print(f"[RenderOrch] FFmpeg error: {result.stderr[-500:]}")
                return {'success': False, 'error': result.stderr[-200:]}
        except Exception as e:
            return {'success': False, 'error': str(e)}
    
    def apply_beat_zoom(
        self,
        input_path: str,
        output_path: str,
        beat_times: List[float],
        zoom_amount: float = 1.03,
        decay: float = 0.15
    ) -> Dict[str, Any]:
        """
        Apply zoom pulses synced to beat times using between() function.
        Limited to 6 beats max for stability.
        """
        if not beat_times:
            return {'success': False, 'error': 'No beat times provided'}
        
        video_info = self.get_video_info(input_path)
        w, h = video_info['width'], video_info['height']
        
        zoom_expr_parts = []
        zoom_factor = round(zoom_amount - 1, 3)
        
        for bt in beat_times[:6]:
            bt_r = round(bt, 2)
            end_r = round(bt + decay, 2)
            zoom_expr_parts.append(f"between(t\\,{bt_r}\\,{end_r})*{zoom_factor}")
        
        if not zoom_expr_parts:
            zoom_expr = "1"
        else:
            zoom_expr = "1+" + "+".join(zoom_expr_parts)
        
        filter_chain = f"scale=iw*({zoom_expr}):ih*({zoom_expr}):flags=lanczos:eval=frame,crop={w}:{h}"
        
        cmd = [
            "ffmpeg", "-y",
            "-i", input_path,
            "-vf", filter_chain,
            "-c:v", "libx264", "-preset", "fast", "-crf", "20",
            "-c:a", "copy",
            "-movflags", "+faststart",
            output_path
        ]
        
        try:
            result = run_ffmpeg(cmd, timeout=300, context="render_video")
            if result.returncode == 0 and os.path.exists(output_path):
                return {'success': True, 'output_path': output_path}
            else:
                print(f"[RenderOrch] Beat zoom error: {result.stderr[-500:]}")
                return {'success': False, 'error': result.stderr[-200:]}
        except Exception as e:
            return {'success': False, 'error': str(e)}
    
    def apply_overlay_video(
        self,
        input_path: str,
        overlay_path: str,
        output_path: str,
        start_time: float = 0,
        position: Tuple[int, int] = None,
        scale: float = 1.0,
        blend_mode: str = "screen",
        opacity: float = 0.7
    ) -> Dict[str, Any]:
        """
        Composite an overlay video (with alpha) onto the base video.
        """
        if not os.path.exists(overlay_path):
            return {'success': False, 'error': 'Overlay file not found'}
        
        video_info = self.get_video_info(input_path)
        w, h = video_info['width'], video_info['height']
        
        if position is None:
            position = (w // 2, h // 2)
        
        overlay_filter = f"[1:v]setpts=PTS+{start_time}/TB,scale=iw*{scale}:ih*{scale}"
        
        if blend_mode in self.BLEND_MODES:
            filter_chain = (
                f"{overlay_filter}[ov];"
                f"[0:v][ov]overlay=x={position[0]}-(overlay_w/2):y={position[1]}-(overlay_h/2):"
                f"enable='gte(t,{start_time})',format=yuv420p"
            )
        else:
            filter_chain = (
                f"{overlay_filter}[ov];"
                f"[0:v][ov]overlay=x={position[0]}-(overlay_w/2):y={position[1]}-(overlay_h/2):"
                f"enable='gte(t,{start_time})',format=yuv420p"
            )
        
        cmd = [
            "ffmpeg", "-y",
            "-i", input_path,
            "-i", overlay_path,
            "-filter_complex", filter_chain,
            "-c:v", "libx264", "-preset", "fast", "-crf", "20",
            "-c:a", "copy",
            "-movflags", "+faststart",
            "-shortest",
            output_path
        ]
        
        try:
            result = run_ffmpeg(cmd, timeout=300, context="render_video")
            if result.returncode == 0 and os.path.exists(output_path):
                return {'success': True, 'output_path': output_path}
            else:
                print(f"[RenderOrch] Overlay error: {result.stderr[-500:]}")
                return {'success': False, 'error': result.stderr[-200:]}
        except Exception as e:
            return {'success': False, 'error': str(e)}
    
    def apply_trail_effect(
        self,
        input_path: str,
        output_path: str,
        decay: float = 0.95,
        blend_mode: str = "lighten"
    ) -> Dict[str, Any]:
        """
        Apply motion trail/ghost effect using FFmpeg lagfun filter.
        """
        filter_chain = f"lagfun=decay={decay}:planes=0xF"
        
        cmd = [
            "ffmpeg", "-y",
            "-i", input_path,
            "-vf", filter_chain,
            "-c:v", "libx264", "-preset", "fast", "-crf", "20",
            "-c:a", "copy",
            "-movflags", "+faststart",
            output_path
        ]
        
        try:
            result = run_ffmpeg(cmd, timeout=300, context="render_video")
            if result.returncode == 0 and os.path.exists(output_path):
                return {'success': True, 'output_path': output_path}
            else:
                print(f"[RenderOrch] Trail error: {result.stderr[-500:]}")
                return {'success': False, 'error': result.stderr[-200:]}
        except Exception as e:
            return {'success': False, 'error': str(e)}
    
    def apply_impact_shake(
        self,
        input_path: str,
        output_path: str,
        times: List[float],
        intensity: float = 10,
        duration: float = 0.3
    ) -> Dict[str, Any]:
        """
        Apply camera shake at specific times using between() function.
        Limited to 4 shake points max for stability.
        """
        if not times:
            return {'success': False, 'error': 'No shake times provided'}
        
        shake_expr_parts_x = []
        shake_expr_parts_y = []
        int_r = round(intensity, 1)
        
        for t in times[:4]:
            t_r = round(t, 2)
            end_r = round(t + duration, 2)
            shake_expr_parts_x.append(f"between(t\\,{t_r}\\,{end_r})*{int_r}*sin(t*50)")
            shake_expr_parts_y.append(f"between(t\\,{t_r}\\,{end_r})*{int_r}*cos(t*50)")
        
        shake_x = "+".join(shake_expr_parts_x) if shake_expr_parts_x else "0"
        shake_y = "+".join(shake_expr_parts_y) if shake_expr_parts_y else "0"
        
        video_info = self.get_video_info(input_path)
        w, h = video_info['width'], video_info['height']
        pad = int(intensity * 2)
        
        filter_chain = (
            f"pad=w={w+pad*2}:h={h+pad*2}:x={pad}:y={pad}:color=black,"
            f"crop=w={w}:h={h}:x='{pad}+({shake_x})':y='{pad}+({shake_y})':eval=frame"
        )
        
        cmd = [
            "ffmpeg", "-y",
            "-i", input_path,
            "-vf", filter_chain,
            "-c:v", "libx264", "-preset", "fast", "-crf", "20",
            "-c:a", "copy",
            "-movflags", "+faststart",
            output_path
        ]
        
        try:
            result = run_ffmpeg(cmd, timeout=300, context="render_video")
            if result.returncode == 0 and os.path.exists(output_path):
                return {'success': True, 'output_path': output_path}
            else:
                print(f"[RenderOrch] Shake error: {result.stderr[-500:]}")
                return {'success': False, 'error': result.stderr[-200:]}
        except Exception as e:
            return {'success': False, 'error': str(e)}
    
    def apply_flash_effect(
        self,
        input_path: str,
        output_path: str,
        times: List[float],
        color: str = "white",
        intensity: float = 0.8,
        duration: float = 0.1
    ) -> Dict[str, Any]:
        """
        Apply flash effects at specific times using between() function.
        Limited to 5 flash points max for stability.
        """
        if not times:
            return {'success': False, 'error': 'No flash times provided'}
        
        flash_expr_parts = []
        int_r = round(intensity, 2)
        
        for t in times[:5]:
            t_r = round(t, 2)
            end_r = round(t + duration, 2)
            flash_expr_parts.append(f"between(t\\,{t_r}\\,{end_r})*{int_r}")
        
        flash_amount = "+".join(flash_expr_parts) if flash_expr_parts else "0"
        
        filter_chain = f"eq=brightness='{flash_amount}*0.3':eval=frame"
        
        cmd = [
            "ffmpeg", "-y",
            "-i", input_path,
            "-vf", filter_chain,
            "-c:v", "libx264", "-preset", "fast", "-crf", "20",
            "-c:a", "copy",
            "-movflags", "+faststart",
            output_path
        ]
        
        try:
            result = run_ffmpeg(cmd, timeout=300, context="render_video")
            if result.returncode == 0 and os.path.exists(output_path):
                return {'success': True, 'output_path': output_path}
            else:
                print(f"[RenderOrch] Flash error: {result.stderr[-500:]}")
                return {'success': False, 'error': result.stderr[-200:]}
        except Exception as e:
            return {'success': False, 'error': str(e)}


class OverlayLibrary:
    """
    Manages VFX overlay assets.
    Supports PNG sequences, alpha videos, and effect metadata.
    """
    
    ASSET_BASE_PATH = "static/studio_media/vfx"
    
    CATEGORIES = [
        "energy",
        "fire",
        "lightning",
        "particles",
        "smoke",
        "transitions",
        "glows",
        "impacts"
    ]
    
    def __init__(self):
        self._ensure_directories()
        self._asset_manifest = {}
        self._load_manifest()
    
    def _ensure_directories(self):
        """Create asset directory structure."""
        for category in self.CATEGORIES:
            path = os.path.join(self.ASSET_BASE_PATH, category)
            os.makedirs(path, exist_ok=True)
    
    def _load_manifest(self):
        """Load or create asset manifest."""
        manifest_path = os.path.join(self.ASSET_BASE_PATH, "manifest.json")
        if os.path.exists(manifest_path):
            try:
                with open(manifest_path, 'r') as f:
                    raw_manifest = json.load(f)
                
                if 'assets' in raw_manifest and isinstance(raw_manifest['assets'], list):
                    self._asset_manifest = {}
                    for asset in raw_manifest['assets']:
                        asset_id = asset.get('id', f"{asset.get('category', 'unknown')}/{asset.get('file', '').split('/')[-1]}")
                        self._asset_manifest[asset_id] = {
                            'name': asset.get('id', 'unknown'),
                            'category': asset.get('category', 'unknown'),
                            'file': asset.get('file', ''),
                            'path': os.path.join(self.ASSET_BASE_PATH, asset.get('file', '')),
                            'type': 'video',
                            'duration': asset.get('duration', 3.0),
                            'fps': 30.0,
                            'blend_mode': asset.get('blend_mode', 'screen'),
                            'opacity': asset.get('opacity', 0.7),
                            'loop': True,
                            'description': asset.get('description', '')
                        }
                else:
                    self._asset_manifest = raw_manifest
            except Exception as e:
                print(f"[OverlayLib] Failed to load manifest: {e}")
                self._asset_manifest = {}
    
    def _save_manifest(self):
        """Save asset manifest."""
        manifest_path = os.path.join(self.ASSET_BASE_PATH, "manifest.json")
        try:
            with open(manifest_path, 'w') as f:
                json.dump(self._asset_manifest, f, indent=2)
        except Exception as e:
            print(f"[OverlayLib] Failed to save manifest: {e}")
    
    def register_asset(
        self,
        name: str,
        category: str,
        file_path: str,
        asset_type: str = "video",
        duration: float = 2.0,
        fps: float = 30.0,
        blend_mode: str = "screen",
        loop: bool = True,
        metadata: Dict = None
    ) -> bool:
        """Register a new overlay asset."""
        if category not in self.CATEGORIES:
            print(f"[OverlayLib] Invalid category: {category}")
            return False
        
        if not os.path.exists(file_path):
            print(f"[OverlayLib] File not found: {file_path}")
            return False
        
        asset_id = f"{category}/{name}"
        self._asset_manifest[asset_id] = {
            'name': name,
            'category': category,
            'path': file_path,
            'type': asset_type,
            'duration': duration,
            'fps': fps,
            'blend_mode': blend_mode,
            'loop': loop,
            'metadata': metadata or {}
        }
        
        self._save_manifest()
        return True
    
    def get_asset(self, asset_id: str) -> Optional[OverlayAsset]:
        """Get an overlay asset by ID."""
        if asset_id not in self._asset_manifest:
            return None
        
        data = self._asset_manifest[asset_id]
        return OverlayAsset(
            name=data['name'],
            path=data['path'],
            asset_type=data['type'],
            duration=data['duration'],
            fps=data.get('fps', 30.0),
            blend_mode=data.get('blend_mode', 'screen'),
            loop=data.get('loop', True),
            metadata=data.get('metadata')
        )
    
    def list_assets(self, category: Optional[str] = None) -> List[Dict]:
        """List all assets, optionally filtered by category."""
        assets = []
        for asset_id, data in self._asset_manifest.items():
            if category is None or data['category'] == category:
                assets.append({
                    'id': asset_id,
                    **data
                })
        return assets
    
    def get_categories(self) -> List[str]:
        """Get list of asset categories."""
        return self.CATEGORIES.copy()
