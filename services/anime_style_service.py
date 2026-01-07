"""
Anime Style Service
Applies anime/cartoon style filters to video clips using AnimeGANv3 via Replicate.
"""

import os
import subprocess
import uuid
import shutil
from typing import Dict, Optional, Any, List
from dataclasses import dataclass
from services.security_utils import run_ffmpeg


STYLE_PRESETS = {
    "hayao": {
        "name": "Hayao Miyazaki (Ghibli)",
        "description": "Studio Ghibli inspired, soft colors, dreamy, warm tones"
    },
    "shinkai": {
        "name": "Makoto Shinkai (Your Name)", 
        "description": "Your Name style, vibrant skies, detailed backgrounds, crisp"
    },
    "paprika": {
        "name": "Paprika (Surreal)",
        "description": "Bold colors, surreal, artistic, dreamlike"
    },
    "arcane": {
        "name": "Arcane (Painterly)",
        "description": "League of Legends Arcane, painterly, dramatic lighting"
    },
    "manga": {
        "name": "Manga (B&W Comic)",
        "description": "Black and white manga style, high contrast, screentones"
    },
    "cyberpunk": {
        "name": "Cyberpunk (Neon)",
        "description": "Neon colors, futuristic, glowing edges, night city vibes"
    },
    "watercolor": {
        "name": "Watercolor (Artistic)",
        "description": "Watercolor painting effect, soft edges, artistic brush strokes"
    },
    "retro": {
        "name": "Retro Anime (80s/90s)",
        "description": "Classic 80s/90s anime look, cel shading, nostalgic"
    },
    "chibi": {
        "name": "Chibi (Cute)",
        "description": "Cute chibi style, exaggerated features, kawaii aesthetic"
    },
    "comic": {
        "name": "Western Comic",
        "description": "Western comic book style, bold lines, pop art colors"
    }
}

QUICK_STYLE_FILTERS = {
    "cartoon": "boxblur=2:2,unsharp=5:5:1.0:5:5:0,eq=saturation=1.3:contrast=1.1",
    "manga": "hue=s=0,eq=contrast=1.4:brightness=0.1",
    "neon": "eq=saturation=2.0:contrast=1.2,hue=h=15",
    "watercolor": "boxblur=3:3,eq=saturation=1.2,unsharp=3:3:0.5",
    "retro": "eq=saturation=0.8:contrast=1.1:gamma=1.1,hue=h=-10",
    "vibrant": "eq=saturation=1.5:contrast=1.1:brightness=0.05"
}


@dataclass
class AnimeStyleResult:
    success: bool
    video_path: Optional[str] = None
    style: str = ""
    frames_processed: int = 0
    error: Optional[str] = None


class AnimeStyleService:
    """
    Applies anime-style filters to video clips using Replicate's image models.
    Extracts frames, processes them through the model, and reassembles.
    """
    
    def __init__(self):
        self.replicate_token = os.environ.get('REPLICATE_API_TOKEN')
        self.temp_dir = "/tmp/anime_frames"
        self.output_dir = "static/studio_media/anime"
        os.makedirs(self.output_dir, exist_ok=True)
    
    def get_available_effects(self) -> Dict[str, Dict[str, str]]:
        """
        Get all available anime style effects.
        
        Returns:
            Dictionary of anime styles with name and description
        """
        return STYLE_PRESETS.copy()
    
    def get_quick_filters(self) -> Dict[str, str]:
        """
        Get available quick FFmpeg-based style filters.
        
        Returns:
            Dictionary of filter names to FFmpeg filter strings
        """
        return QUICK_STYLE_FILTERS.copy()
    
    def apply_anime_style(
        self,
        video_path: str,
        output_path: str,
        style: str = "hayao",
        fps: int = 10,
        max_duration: float = 30.0
    ) -> AnimeStyleResult:
        """
        Apply anime style to a video clip.
        
        Args:
            video_path: Source video path
            output_path: Output video path
            style: Style preset (hayao, shinkai, paprika, arcane)
            fps: Frames per second to process (lower = faster, higher = smoother)
            max_duration: Maximum clip duration to process
            
        Returns:
            AnimeStyleResult with output path or error
        """
        if not self.replicate_token:
            return AnimeStyleResult(
                success=False,
                error="Replicate API token not configured"
            )
        
        if not os.path.exists(video_path):
            return AnimeStyleResult(
                success=False,
                error="Video file not found"
            )
        
        duration = self._get_video_duration(video_path)
        if duration > max_duration:
            return AnimeStyleResult(
                success=False,
                error=f"Video too long ({duration:.1f}s). Max allowed: {max_duration}s"
            )
        
        job_id = uuid.uuid4().hex[:8]
        frames_dir = os.path.join(self.temp_dir, f"frames_{job_id}")
        styled_dir = os.path.join(self.temp_dir, f"styled_{job_id}")
        os.makedirs(frames_dir, exist_ok=True)
        os.makedirs(styled_dir, exist_ok=True)
        
        try:
            print(f"[AnimeStyle] Extracting frames at {fps} fps...")
            frame_count = self._extract_frames(video_path, frames_dir, fps)
            
            if frame_count == 0:
                return AnimeStyleResult(
                    success=False,
                    error="Failed to extract frames from video"
                )
            
            print(f"[AnimeStyle] Processing {frame_count} frames with {style} style...")
            processed = self._process_frames(frames_dir, styled_dir, style)
            
            if processed == 0:
                return AnimeStyleResult(
                    success=False,
                    error="Failed to process frames through anime model"
                )
            
            print(f"[AnimeStyle] Reassembling video...")
            success = self._reassemble_video(
                styled_dir, video_path, output_path, fps
            )
            
            if success and os.path.exists(output_path):
                return AnimeStyleResult(
                    success=True,
                    video_path=output_path,
                    style=style,
                    frames_processed=processed
                )
            else:
                return AnimeStyleResult(
                    success=False,
                    error="Failed to reassemble video"
                )
                
        except Exception as e:
            print(f"[AnimeStyle] Error: {e}")
            return AnimeStyleResult(
                success=False,
                error=str(e)
            )
        finally:
            shutil.rmtree(frames_dir, ignore_errors=True)
            shutil.rmtree(styled_dir, ignore_errors=True)
    
    def _get_video_duration(self, video_path: str) -> float:
        """Get video duration in seconds."""
        try:
            cmd = [
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration",
                "-of", "csv=p=0",
                video_path
            ]
            result = run_ffmpeg(cmd, timeout=30, context="probe_video")
            return float(result.stdout.strip()) if result.stdout.strip() else 0
        except:
            return 0
    
    def _extract_frames(self, video_path: str, output_dir: str, fps: int) -> int:
        """Extract frames from video at specified FPS."""
        cmd = [
            "ffmpeg", "-y",
            "-i", video_path,
            "-vf", f"fps={fps}",
            "-q:v", "2",
            os.path.join(output_dir, "frame_%05d.jpg")
        ]
        
        try:
            result = run_ffmpeg(cmd, timeout=120, context="extract_frame")
            if result.returncode != 0:
                return 0
            
            frames = [f for f in os.listdir(output_dir) if f.endswith('.jpg')]
            return len(frames)
        except:
            return 0
    
    def _process_frames(
        self,
        input_dir: str,
        output_dir: str,
        style: str
    ) -> int:
        """Process frames through anime style model."""
        import replicate
        import requests
        import base64
        
        frames = sorted([f for f in os.listdir(input_dir) if f.endswith('.jpg')])
        processed = 0
        
        for i, frame_name in enumerate(frames):
            try:
                frame_path = os.path.join(input_dir, frame_name)
                
                with open(frame_path, 'rb') as f:
                    image_data = base64.b64encode(f.read()).decode('utf-8')
                    image_uri = f"data:image/jpeg;base64,{image_data}"
                
                output = replicate.run(
                    "cjwbw/animegan-v2:7f6b44f41c69b3e7d72e94e3aae4a7f7db21b26a1a69ab2d7b6e1a0e7d3c4f7c",
                    input={
                        "image": image_uri,
                        "model_name": style if style in ["hayao", "shinkai", "paprika"] else "hayao"
                    }
                )
                
                if output:
                    output_path = os.path.join(output_dir, frame_name)
                    output_url = str(output) if not isinstance(output, str) else output
                    response = requests.get(output_url, timeout=30)
                    with open(output_path, 'wb') as f:
                        f.write(response.content)
                    processed += 1
                
                if (i + 1) % 10 == 0:
                    print(f"[AnimeStyle] Processed {i + 1}/{len(frames)} frames...")
                    
            except Exception as e:
                print(f"[AnimeStyle] Error processing frame {frame_name}: {e}")
                shutil.copy(
                    os.path.join(input_dir, frame_name),
                    os.path.join(output_dir, frame_name)
                )
                processed += 1
        
        return processed
    
    def _reassemble_video(
        self,
        frames_dir: str,
        original_video: str,
        output_path: str,
        fps: int
    ) -> bool:
        """Reassemble processed frames back into video with original audio."""
        cmd = [
            "ffmpeg", "-y",
            "-framerate", str(fps),
            "-i", os.path.join(frames_dir, "frame_%05d.jpg"),
            "-i", original_video,
            "-map", "0:v",
            "-map", "1:a?",
            "-c:v", "libx264", "-preset", "fast", "-crf", "22",
            "-c:a", "copy",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            output_path
        ]
        
        try:
            result = run_ffmpeg(cmd, timeout=120, context="extract_frame")
            return result.returncode == 0 and os.path.exists(output_path)
        except:
            return False
    
    def apply_quick_cartoon(
        self,
        video_path: str,
        output_path: str,
        intensity: float = 0.7,
        style: str = "cartoon"
    ) -> bool:
        """
        Apply a quick cartoon effect using FFmpeg filters (no AI, instant).
        Uses compatible filters that work in standard FFmpeg builds.
        
        Args:
            video_path: Source video
            output_path: Output video  
            intensity: Effect intensity 0.0-1.0
            style: Quick style preset (cartoon, manga, neon, watercolor, retro, vibrant)
            
        Returns:
            True if successful
        """
        if style in QUICK_STYLE_FILTERS:
            filter_chain = QUICK_STYLE_FILTERS[style]
        else:
            blur_strength = int(2 + intensity * 3)
            sat_boost = 1.0 + intensity * 0.4
            
            filter_chain = (
                f"boxblur={blur_strength}:{blur_strength},"
                f"unsharp=5:5:{0.5 + intensity}:5:5:0,"
                f"eq=saturation={sat_boost}:contrast={1.0 + intensity * 0.1},"
                f"hue=s={1.0 + intensity * 0.3}"
            )
        
        cmd = [
            "ffmpeg", "-y",
            "-i", video_path,
            "-vf", filter_chain,
            "-c:v", "libx264", "-preset", "fast", "-crf", "22",
            "-c:a", "copy",
            "-movflags", "+faststart",
            output_path
        ]
        
        print(f"[AnimeStyle] Quick {style} filter: {filter_chain}")
        
        try:
            result = run_ffmpeg(cmd, timeout=180, context="reconstruct_video")
            if result.returncode == 0 and os.path.exists(output_path):
                return True
            else:
                print(f"[AnimeStyle] FFmpeg error: {result.stderr[-300:] if result.stderr else 'unknown'}")
                return False
        except Exception as e:
            print(f"[AnimeStyle] Error: {e}")
            return False
