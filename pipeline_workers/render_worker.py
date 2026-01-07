"""
Render Worker - Video Rendering

Renders the top N ranked clips:
- Trims video with FFmpeg
- Generates SRT/ASS subtitles from timeline words
- Burns subtitles onto video
- Creates thumbnails
- Outputs mp4 + edit plan JSON

This is the final production step before packaging.
"""

import os
import json
import subprocess
import re
from pathlib import Path
from typing import List, Optional, Dict, Any, Callable
from datetime import datetime
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from services.security_utils import validate_file_path, safe_subprocess_run, run_ffmpeg

from .data_contracts import (
    TimelineJSON, CandidatesScoredJSON, ClipCandidateJSON, WordEvent
)
from .face_tracker_mediapipe import MediaPipeFaceTracker


class RenderWorker:
    """Renders final video clips from scored candidates."""
    
    DEFAULT_WATERMARK = "static/images/frenzy-logo-transparent.png"
    
    def __init__(self, video_path: str, artifacts_dir: str, output_dir: str = "renders", video_id: Optional[str] = None,
                 apply_watermark: bool = False, custom_logo_path: Optional[str] = None, logo_position: str = 'bottom-right'):
        self.video_path = video_path
        self.artifacts_dir = artifacts_dir
        self.output_dir = output_dir
        self.video_id = video_id if video_id else Path(video_path).stem
        self.apply_watermark = apply_watermark
        self.custom_logo_path = custom_logo_path
        self.logo_position = logo_position
        
        print(f"  RenderWorker init: apply_watermark={apply_watermark}, custom_logo={custom_logo_path}")
        if apply_watermark:
            print(f"  Watermark path: {self.DEFAULT_WATERMARK}, exists: {os.path.exists(self.DEFAULT_WATERMARK)}")
        
        self.render_dir = os.path.join(output_dir, self.video_id)
        os.makedirs(self.render_dir, exist_ok=True)
        
        self.timeline: Optional[TimelineJSON] = None
        self.packages: Dict[str, Dict] = {}
        self.source_info: Optional[Dict] = None
        self._face_tracker: Optional[MediaPipeFaceTracker] = None
        self._face_cache: Dict[str, int] = {}
    
    def _get_face_crop_offset(self, start: float, end: float, scaled_w: int, scaled_h: int, 
                               target_w: int, target_h: int) -> int:
        """
        Calculate face-aware horizontal crop offset for vertical/square formats.
        Returns the x-offset for cropping in the SCALED coordinate space.
        
        Args:
            scaled_w: Width after scaling (before crop)
            scaled_h: Height after scaling (before crop)  
            target_w: Final target width
            target_h: Final target height
        """
        cache_key = f"{start:.1f}_{end:.1f}_{scaled_w}"
        if cache_key in self._face_cache:
            return self._face_cache[cache_key]
        
        center_offset = (scaled_w - target_w) // 2
        
        if scaled_w <= target_w:
            self._face_cache[cache_key] = 0
            return 0
        
        try:
            if self._face_tracker is None:
                self._face_tracker = MediaPipeFaceTracker()
            
            import cv2
            cap = cv2.VideoCapture(self.video_path)
            if not cap.isOpened():
                self._face_cache[cache_key] = center_offset
                return center_offset
            
            fps = cap.get(cv2.CAP_PROP_FPS) or 30
            original_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            
            sample_times = [start + (end - start) * f for f in [0.1, 0.3, 0.5, 0.7, 0.9]]
            face_centers_x = []
            
            for sample_time in sample_times:
                frame_num = int(sample_time * fps)
                cap.set(cv2.CAP_PROP_POS_FRAMES, frame_num)
                ret, frame = cap.read()
                if not ret:
                    continue
                
                faces = self._face_tracker.detect_faces(frame)
                if faces:
                    primary = self._face_tracker.get_primary_face(faces)
                    if primary:
                        face_centers_x.append(primary.center_x)
            
            cap.release()
            
            if not face_centers_x:
                self._face_cache[cache_key] = center_offset
                return center_offset
            
            avg_face_x_original = sum(face_centers_x) / len(face_centers_x)
            
            scale_factor = scaled_w / original_w if original_w > 0 else 1.0
            avg_face_x_scaled = avg_face_x_original * scale_factor
            
            ideal_offset = int(avg_face_x_scaled - target_w // 2)
            
            max_offset = scaled_w - target_w
            crop_offset = max(0, min(ideal_offset, max_offset))
            
            self._face_cache[cache_key] = crop_offset
            print(f"    Smart reframe: face at x={avg_face_x_original:.0f} (scaled: {avg_face_x_scaled:.0f}), crop offset={crop_offset}")
            return crop_offset
            
        except Exception as e:
            print(f"    Warning: Face tracking failed, using center crop: {e}")
            self._face_cache[cache_key] = center_offset
            return center_offset
        
    def _probe_video(self) -> Dict[str, Any]:
        """Probe source video for dimensions and aspect ratio."""
        if self.source_info is not None:
            return self.source_info
        
        default_info: Dict[str, Any] = {"width": 1920, "height": 1080, "dar": "16:9", "sar": "1:1"}
            
        cmd = [
            "ffprobe", "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=width,height,display_aspect_ratio,sample_aspect_ratio",
            "-of", "json",
            self.video_path
        ]
        
        try:
            result = run_ffmpeg(cmd, timeout=30, context="probe_video")
            if result.returncode == 0:
                data = json.loads(result.stdout)
                stream = data.get("streams", [{}])[0]
                self.source_info = {
                    "width": int(stream.get("width", 1920)),
                    "height": int(stream.get("height", 1080)),
                    "dar": stream.get("display_aspect_ratio", "16:9"),
                    "sar": stream.get("sample_aspect_ratio", "1:1")
                }
                print(f"  Source video: {self.source_info['width']}x{self.source_info['height']}, DAR={self.source_info['dar']}")
                return self.source_info
        except Exception as e:
            print(f"  Warning: Failed to probe video: {e}")
        
        self.source_info = default_info
        return self.source_info
        
    def run(self,
            candidates: Optional[CandidatesScoredJSON] = None,
            max_clips: int = 10,
            aspect_ratio: str = "original",
            burn_subtitles: bool = True,
            subtitle_style: str = "modern",
            caption_size: int = 48,
            progress_callback: Optional[Callable[[str, int], None]] = None,
            subtitle_progress_callback: Optional[Callable[[int, int], None]] = None,
            atomic_save_callback: Optional[Callable[[Dict[str, Any], int], None]] = None) -> List[Dict[str, Any]]:
        """
        Render top clips from scored candidates.
        """
        
        def update_progress(stage: str, percent: int):
            if progress_callback:
                progress_callback(stage, percent)
            print(f"  [{stage}] {percent}%")
        
        print(f"\n{'='*60}")
        print("Render Worker: Video Rendering")
        print(f"{'='*60}\n")
        
        self._probe_video()
        
        timeline_path = os.path.join(self.artifacts_dir, "timeline.json")
        if os.path.exists(timeline_path):
            self.timeline = TimelineJSON.load(timeline_path)
        
        packages_path = os.path.join(self.artifacts_dir, "packages.json")
        if os.path.exists(packages_path):
            with open(packages_path, 'r') as f:
                packages_data = json.load(f)
                for pkg in packages_data.get('packages', []):
                    self.packages[pkg.get('candidate_id', '')] = pkg
        
        if candidates is None:
            scored_path = os.path.join(self.artifacts_dir, "candidates_scored.json")
            candidates = CandidatesScoredJSON.load(scored_path)
        
        top_candidates = candidates.candidates[:max_clips]
        print(f"  Rendering {len(top_candidates)} clips...")
        
        rendered_clips = []
        edit_plan_path = os.path.join(self.render_dir, "edit_plan.json")
        
        for i, candidate in enumerate(top_candidates):
            update_progress("Rendering", int((i / len(top_candidates)) * 100))
            
            clip_info = self._render_clip(
                candidate=candidate,
                clip_number=i + 1,
                aspect_ratio=aspect_ratio,
                burn_subtitles=burn_subtitles,
                subtitle_style=subtitle_style,
                caption_size=caption_size,
                subtitle_progress_callback=subtitle_progress_callback
            )
            
            if clip_info:
                rendered_clips.append(clip_info)
                
                incremental_plan = {
                    "video_id": self.video_id,
                    "source_video": self.video_path,
                    "rendered_at": datetime.now().isoformat(),
                    "settings": {
                        "aspect_ratio": aspect_ratio,
                        "burn_subtitles": burn_subtitles,
                        "subtitle_style": subtitle_style
                    },
                    "clips": rendered_clips,
                    "total_expected": len(top_candidates),
                    "is_complete": False
                }
                with open(edit_plan_path, 'w') as f:
                    json.dump(incremental_plan, f, indent=2)
                
                if atomic_save_callback:
                    try:
                        atomic_save_callback(clip_info, i + 1)
                    except Exception as save_err:
                        print(f"  Warning: Atomic save failed for clip {i+1}: {save_err}")
        
        update_progress("Rendering", 100)
        
        edit_plan = {
            "video_id": self.video_id,
            "source_video": self.video_path,
            "rendered_at": datetime.now().isoformat(),
            "settings": {
                "aspect_ratio": aspect_ratio,
                "burn_subtitles": burn_subtitles,
                "subtitle_style": subtitle_style
            },
            "clips": rendered_clips,
            "total_expected": len(top_candidates),
            "is_complete": True
        }
        
        with open(edit_plan_path, 'w') as f:
            json.dump(edit_plan, f, indent=2)
        
        print(f"\nRendered {len(rendered_clips)} clips to: {self.render_dir}")
        print(f"Edit plan saved to: {edit_plan_path}")
        
        return rendered_clips
    
    def _generate_hook_text(self, candidate: ClipCandidateJSON) -> Optional[str]:
        """Generate hook text from transcript using simple extraction."""
        transcript = candidate.transcript
        if not transcript or len(transcript) < 20:
            return None
        
        sentences = re.split(r'[.!?]+', transcript)
        sentences = [s.strip() for s in sentences if s.strip()]
        
        if not sentences:
            return None
        
        first_sentence = sentences[0]
        
        if len(first_sentence) > 60:
            words = first_sentence.split()
            first_sentence = ' '.join(words[:8]) + '...'
        
        question_starters = ['how', 'why', 'what', 'when', 'who', 'where', 'is', 'are', 'do', 'does', 'can', 'will']
        first_word = first_sentence.split()[0].lower() if first_sentence.split() else ''
        
        if first_word in question_starters:
            return first_sentence + ('?' if not first_sentence.endswith('?') else '')
        
        hook_patterns = [
            (r'\b(secret|truth|never|always|only|best|worst|amazing|shocking)\b', True),
            (r'\b(you won\'t believe|here\'s why|this is how|the reason)\b', True),
            (r'\b(mistake|problem|solution|answer|key|trick)\b', True),
        ]
        
        for pattern, _ in hook_patterns:
            if re.search(pattern, first_sentence.lower()):
                return first_sentence
        
        if len(first_sentence) > 15:
            return first_sentence
        
        return None
    
    def _compute_target_dimensions(self, aspect_ratio: str) -> tuple:
        """Compute target dimensions based on aspect ratio and source video."""
        src = self._probe_video()
        src_w, src_h = src['width'], src['height']
        
        if aspect_ratio == "9:16":
            return 1080, 1920
        elif aspect_ratio == "16:9":
            return 1920, 1080
        elif aspect_ratio == "1:1":
            return 1080, 1080
        elif aspect_ratio == "original":
            # Preserve actual source dimensions
            return src_w, src_h
        else:
            return src_w, src_h

    def _render_clip(self,
                     candidate: ClipCandidateJSON,
                     clip_number: int,
                     aspect_ratio: str,
                     burn_subtitles: bool,
                     subtitle_style: str,
                     caption_size: int = 48,
                     subtitle_progress_callback: Optional[Callable[[int, int], None]] = None) -> Optional[Dict[str, Any]]:
        """Render a single clip with hook text, watermark, and custom logo."""
        
        target_w, target_h = self._compute_target_dimensions(aspect_ratio)
        
        clip_filename = f"clip_{clip_number:02d}.mp4"
        clip_path = os.path.join(self.render_dir, clip_filename)
        
        srt_filename = f"clip_{clip_number:02d}.srt"
        srt_path = os.path.join(self.render_dir, srt_filename)
        
        ass_filename = f"clip_{clip_number:02d}.ass"
        ass_path = os.path.join(self.render_dir, ass_filename)
        
        thumb_filename = f"clip_{clip_number:02d}_thumb.jpg"
        thumb_path = os.path.join(self.render_dir, thumb_filename)
        
        hook_text = None
        pkg = self.packages.get(candidate.candidate_id, {})
        if pkg:
            hook_text = pkg.get('hook_text', None)
        
        if not hook_text:
            hook_text = self._generate_hook_text(candidate)
        
        watermark_path = None
        if self.apply_watermark:
            watermark_path = self.DEFAULT_WATERMARK
        
        try:
            if burn_subtitles:
                self._generate_subtitles(candidate, srt_path, ass_path, subtitle_style, caption_size, 
                                        target_w, target_h, subtitle_progress_callback)
                subtitle_file = ass_path if os.path.exists(ass_path) and os.path.getsize(ass_path) > 100 else None
            else:
                subtitle_file = None
            
            self._render_video(
                start=candidate.start,
                end=candidate.end,
                output_path=clip_path,
                aspect_ratio=aspect_ratio,
                subtitle_path=subtitle_file,
                hook_text=hook_text,
                watermark_path=watermark_path,
                custom_logo_path=self.custom_logo_path
            )
            
            viral_time = candidate.start + (candidate.duration * 0.35)
            self._generate_clean_thumbnail(viral_time, thumb_path, aspect_ratio)
            
            return {
                "clip_number": clip_number,
                "candidate_id": candidate.candidate_id,
                "start": candidate.start,
                "end": candidate.end,
                "duration": candidate.duration,
                "final_score": candidate.final_score,
                "file_path": clip_path,
                "srt_path": srt_path,
                "ass_path": ass_path,
                "thumbnail_path": thumb_path,
                "transcript": candidate.transcript[:200] if candidate.transcript else "",
                "hook_text": hook_text
            }
            
        except Exception as e:
            print(f"    Warning: Failed to render clip {clip_number}: {e}")
            import traceback
            traceback.print_exc()
            return None
    
    def _generate_subtitles(self,
                            candidate: ClipCandidateJSON,
                            srt_path: str,
                            ass_path: str,
                            style: str,
                            font_size: int = 48,
                            play_res_x: int = 1080,
                            play_res_y: int = 1920,
                            progress_callback: Optional[Callable[[int, int], None]] = None):
        """
        Generate SRT and ASS subtitle files from timeline words.
        
        Uses word-level timestamps for precise caption sync:
        - Slices words exactly at clip boundaries using word.start/end
        - No segment-level grouping that causes drift
        - Respects word boundaries to avoid mid-word cuts
        """
        
        words = []
        if self.timeline and self.timeline.words:
            for w in self.timeline.words:
                if w.end < candidate.start:
                    continue
                if w.start > candidate.end:
                    break
                
                if w.start >= candidate.start - 0.1 and w.end <= candidate.end + 0.1:
                    words.append(w)
                elif w.start < candidate.start and w.end > candidate.start:
                    if (w.end - candidate.start) > (candidate.start - w.start):
                        words.append(w)
                elif w.start < candidate.end and w.end > candidate.end:
                    if (candidate.end - w.start) > (w.end - candidate.end):
                        words.append(w)
        
        if not words:
            words = self._words_from_transcript(candidate)
        
        if not words:
            print(f"    Warning: No words found for subtitle generation")
            return
        
        offset = candidate.start
        total_words = max(len(words), 1)
        
        print(f"    Generating subtitles: {len(words)} words (word-level timestamps), resolution: {play_res_x}x{play_res_y}")
        
        self._write_srt(words, srt_path, offset, 
                       lambda i: progress_callback(i, total_words * 2) if progress_callback else None)
        
        self._write_ass(words, ass_path, offset, style, font_size, play_res_x, play_res_y,
                       lambda i: progress_callback(total_words + i, total_words * 2) if progress_callback else None)
    
    def _words_from_transcript(self, candidate: ClipCandidateJSON) -> List[WordEvent]:
        """Create word events from transcript text when timeline not available."""
        if not candidate.transcript:
            return []
        
        words = candidate.transcript.split()
        if not words:
            return []
            
        duration = candidate.duration
        word_duration = duration / len(words)
        
        events = []
        for i, word in enumerate(words):
            start = candidate.start + (i * word_duration)
            end = start + word_duration * 0.9
            events.append(WordEvent(
                start=start,
                end=end,
                word=word,
                confidence=0.8
            ))
        
        return events
    
    def _write_srt(self, words: List[WordEvent], path: str, offset: float,
                   progress_callback: Optional[Callable[[int], None]] = None):
        """Write SRT subtitle file."""
        with open(path, 'w', encoding='utf-8') as f:
            lines_per_subtitle = 6
            subtitle_num = 1
            
            for i in range(0, len(words), lines_per_subtitle):
                chunk = words[i:i+lines_per_subtitle]
                if not chunk:
                    continue
                
                start_time = max(0, chunk[0].start - offset)
                end_time = chunk[-1].end - offset
                text = " ".join(w.word for w in chunk)
                
                f.write(f"{subtitle_num}\n")
                f.write(f"{self._format_srt_time(start_time)} --> {self._format_srt_time(end_time)}\n")
                f.write(f"{text}\n\n")
                subtitle_num += 1
                
                if progress_callback:
                    progress_callback(min(i + lines_per_subtitle, len(words)))
    
    def _format_srt_time(self, seconds: float) -> str:
        """Format time for SRT."""
        seconds = max(0, seconds)
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        secs = int(seconds % 60)
        millis = int((seconds % 1) * 1000)
        return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"
    
    def _write_ass(self, words: List[WordEvent], path: str, offset: float, style: str,
                   font_size: int = 48,
                   play_res_x: int = 1080, play_res_y: int = 1920,
                   progress_callback: Optional[Callable[[int], None]] = None):
        """Write ASS subtitle file with styling."""
        
        styles = {
            "modern": {
                "fontname": "Arial",
                "primary_color": "&H00FFFFFF",
                "outline_color": "&H00000000",
                "outline": 3,
                "shadow": 2
            },
            "bold": {
                "fontname": "Impact",
                "primary_color": "&H0000FFFF",
                "outline_color": "&H00000000",
                "outline": 4,
                "shadow": 3
            },
            "classic": {
                "fontname": "Arial",
                "primary_color": "&H00FFFFFF",
                "outline_color": "&H00000000",
                "outline": 2,
                "shadow": 1
            }
        }
        
        s = styles.get(style, styles["modern"])
        s["fontsize"] = font_size
        
        with open(path, 'w', encoding='utf-8') as f:
            f.write("[Script Info]\n")
            f.write("Title: Frenzy Clip Subtitles\n")
            f.write("ScriptType: v4.00+\n")
            f.write("Collisions: Normal\n")
            f.write(f"PlayResX: {play_res_x}\n")
            f.write(f"PlayResY: {play_res_y}\n")
            f.write("WrapStyle: 0\n")
            f.write("ScaledBorderAndShadow: yes\n\n")
            
            f.write("[V4+ Styles]\n")
            f.write("Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n")
            f.write(f"Style: Default,{s['fontname']},{s['fontsize']},{s['primary_color']},&H000000FF,{s['outline_color']},&H80000000,1,0,0,0,100,100,0,0,1,{s['outline']},{s['shadow']},2,40,40,200,1\n\n")
            
            f.write("[Events]\n")
            f.write("Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
            
            lines_per_subtitle = 5
            for i in range(0, len(words), lines_per_subtitle):
                chunk = words[i:i+lines_per_subtitle]
                if not chunk:
                    continue
                
                start_time = max(0, chunk[0].start - offset)
                end_time = chunk[-1].end - offset
                text = " ".join(w.word for w in chunk)
                
                text = text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")
                
                f.write(f"Dialogue: 0,{self._format_ass_time(start_time)},{self._format_ass_time(end_time)},Default,,0,0,0,,{text}\n")
                
                if progress_callback:
                    progress_callback(min(i + lines_per_subtitle, len(words)))
    
    def _format_ass_time(self, seconds: float) -> str:
        """Format time for ASS."""
        seconds = max(0, seconds)
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        secs = int(seconds % 60)
        centis = int((seconds % 1) * 100)
        return f"{hours}:{minutes:02d}:{secs:02d}.{centis:02d}"
    
    def _render_video(self,
                      start: float,
                      end: float,
                      output_path: str,
                      aspect_ratio: str,
                      subtitle_path: Optional[str] = None,
                      hook_text: Optional[str] = None,
                      watermark_path: Optional[str] = None,
                      custom_logo_path: Optional[str] = None):
        """Render video clip using FFmpeg with proper aspect ratio handling."""
        
        duration = end - start
        
        src = self._probe_video()
        src_w, src_h = src['width'], src['height']
        src_aspect = src_w / src_h
        
        if aspect_ratio == "9:16":
            target_w, target_h = 1080, 1920
        elif aspect_ratio == "16:9":
            target_w, target_h = 1920, 1080
        elif aspect_ratio == "1:1":
            target_w, target_h = 1080, 1080
        elif aspect_ratio == "original":
            # Preserve actual source dimensions
            target_w, target_h = src_w, src_h
        else:
            # Default to original if unknown
            target_w, target_h = src_w, src_h
        
        target_aspect = target_w / target_h
        
        if aspect_ratio == "original":
            needs_pad = (src_w % 2 != 0) or (src_h % 2 != 0)
            if needs_pad:
                scale_filter = "pad=ceil(iw/2)*2:ceil(ih/2)*2,setsar=1"
            else:
                scale_filter = "setsar=1"
        elif abs(src_aspect - target_aspect) < 0.01:
            scale_filter = f"scale={target_w}:{target_h}:flags=lanczos,setsar=1"
        elif src_aspect > target_aspect:
            scaled_w = int(target_h * src_aspect)
            crop_x = self._get_face_crop_offset(start, end, scaled_w, target_h, target_w, target_h)
            scale_filter = f"scale=-2:{target_h}:flags=lanczos,crop={target_w}:{target_h}:{crop_x}:0,setsar=1"
        else:
            scaled_h = int(target_w / src_aspect)
            crop_y = (scaled_h - target_h) // 2
            scale_filter = f"scale={target_w}:-2:flags=lanczos,crop={target_w}:{target_h}:0:{crop_y},setsar=1"
        
        filters = [scale_filter]
        
        if subtitle_path and os.path.exists(subtitle_path):
            escaped_path = subtitle_path.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
            filters.append(f"subtitles='{escaped_path}'")
            print(f"    Adding subtitles from: {subtitle_path}")
        
        
        filter_str = ",".join(filters)
        
        inputs = ["-ss", str(start), "-i", self.video_path, "-t", str(duration)]
        
        overlay_filters = []
        input_index = 1
        
        if watermark_path and os.path.exists(watermark_path):
            inputs.extend(["-i", watermark_path])
            overlay_filters.append(
                f"[{input_index}:v]scale=280:-1,format=rgba,colorchannelmixer=aa=0.85[wm]"
            )
            input_index += 1
        
        if custom_logo_path and os.path.exists(custom_logo_path):
            inputs.extend(["-i", custom_logo_path])
            overlay_filters.append(
                f"[{input_index}:v]scale=120:-1,format=rgba[logo]"
            )
            input_index += 1
        
        if overlay_filters:
            full_filter = f"[0:v]{filter_str}[base]"
            
            current_output = "[base]"
            if watermark_path and os.path.exists(watermark_path):
                wm_idx = overlay_filters.index([f for f in overlay_filters if 'wm]' in f][0]) if any('wm]' in f for f in overlay_filters) else -1
                full_filter += f";{overlay_filters[0]};{current_output}[wm]overlay=W-w-30:H-h-30[v1]"
                current_output = "[v1]"
            
            if custom_logo_path and os.path.exists(custom_logo_path):
                logo_filter = [f for f in overlay_filters if 'logo]' in f]
                if logo_filter:
                    logo_idx = 2 if watermark_path and os.path.exists(watermark_path) else 1
                    logo_pos = self.logo_position or 'bottom-right'
                    if logo_pos == 'top-left':
                        overlay_coords = "30:30"
                    elif logo_pos == 'top-right':
                        overlay_coords = "W-w-30:30"
                    elif logo_pos == 'bottom-left':
                        overlay_coords = "30:H-h-30"
                    else:
                        overlay_coords = "W-w-30:H-h-30"
                    full_filter += f";[{logo_idx}:v]scale=120:-1,format=rgba[logo];{current_output}[logo]overlay={overlay_coords}[vout]"
                    current_output = "[vout]"
            
            if current_output == "[base]":
                full_filter = f"[0:v]{filter_str}[vout]"
                current_output = "[vout]"
            
            cmd = ["ffmpeg", "-y"]
            cmd.extend(inputs)
            cmd.extend(["-filter_complex", full_filter, "-map", current_output, "-map", "0:a?"])
        else:
            cmd = ["ffmpeg", "-y"]
            cmd.extend(inputs)
            cmd.extend(["-vf", filter_str])
        
        cmd.extend([
            "-c:v", "libx264",
            "-preset", "fast",
            "-crf", "22",
            "-c:a", "aac",
            "-b:a", "128k",
            "-movflags", "+faststart",
            output_path
        ])
        
        print(f"    FFmpeg command: {' '.join(cmd[:15])}...")
        
        result = run_ffmpeg(cmd, timeout=300, context="render_video")
        
        if result.returncode != 0:
            print(f"    FFmpeg stderr: {result.stderr[-500:]}")
            raise Exception(f"FFmpeg error: {result.stderr[-300:]}")
        
        if os.path.exists(output_path) and os.path.getsize(output_path) > 1000:
            print(f"    Rendered successfully: {output_path}")
        else:
            raise Exception("Output file is too small or missing")
    
    def _generate_clean_thumbnail(self, source_timestamp: float, thumb_path: str, aspect_ratio: str = "16:9"):
        """Generate clean thumbnail from source video (no captions burned in).
        
        Args:
            source_timestamp: Timestamp in the source video to extract frame from
            thumb_path: Output path for thumbnail
            aspect_ratio: Target aspect ratio for the thumbnail
        """
        target_w, target_h = 640, 360
        if aspect_ratio == "9:16":
            target_w, target_h = 360, 640
        elif aspect_ratio == "1:1":
            target_w, target_h = 480, 480
        
        crop_filter = f"crop=ih*{target_w}/{target_h}:ih,scale={target_w}:{target_h}"
        if aspect_ratio == "9:16":
            crop_filter = f"crop=iw:iw*{target_h}/{target_w},scale={target_w}:{target_h}"
        elif aspect_ratio == "1:1":
            crop_filter = f"crop=min(iw\\,ih):min(iw\\,ih),scale={target_w}:{target_h}"
        else:
            crop_filter = f"scale={target_w}:{target_h}:force_original_aspect_ratio=increase,crop={target_w}:{target_h}"
        
        cmd = [
            "ffmpeg", "-y",
            "-ss", str(source_timestamp),
            "-i", self.video_path,
            "-vframes", "1",
            "-vf", crop_filter,
            "-q:v", "2",
            thumb_path
        ]
        
        result = run_ffmpeg(cmd, timeout=30, context="generate_thumbnail")
        
        if not os.path.exists(thumb_path) or os.path.getsize(thumb_path) < 1000:
            cmd_fallback = [
                "ffmpeg", "-y",
                "-ss", str(source_timestamp),
                "-i", self.video_path,
                "-vframes", "1",
                "-vf", f"scale={target_w}:-1",
                "-q:v", "2",
                thumb_path
            ]
            run_ffmpeg(cmd_fallback, timeout=30, context="generate_thumbnail_fallback")
    
    def _generate_thumbnail(self, video_path: str, thumb_path: str, viral_timestamp: float = None):
        """Generate thumbnail from the most engaging moment of the video.
        
        Args:
            video_path: Path to the video file
            thumb_path: Output path for thumbnail
            viral_timestamp: Optional specific timestamp. If not provided, 
                            uses 35% into the clip for a more engaging frame.
        """
        if viral_timestamp is None:
            try:
                probe_cmd = ["ffprobe", "-v", "error", "-show_entries", 
                           "format=duration", "-of", "csv=p=0", video_path]
                result = run_ffmpeg(probe_cmd, timeout=10, context="probe_duration")
                duration = float(result.stdout.strip())
                viral_timestamp = duration * 0.35
            except:
                viral_timestamp = 2.0
        
        cmd = [
            "ffmpeg", "-y",
            "-ss", str(viral_timestamp),
            "-i", video_path,
            "-vframes", "1",
            "-vf", "scale=480:-1",
            "-q:v", "2",
            thumb_path
        ]
        
        run_ffmpeg(cmd, timeout=30, context="generate_thumbnail")


def run_render_worker(video_path: str,
                      artifacts_dir: str,
                      max_clips: int = 10) -> Dict[str, Any]:
    """Convenience function to run the render worker."""
    worker = RenderWorker(video_path, artifacts_dir)
    clips = worker.run(max_clips=max_clips)
    
    return {
        "render_dir": worker.render_dir,
        "clips_rendered": len(clips),
        "clips": clips
    }
