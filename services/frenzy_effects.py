"""
Frenzy Effects Service
Applies beat-synced effects like zoom pulses, flashes, and shakes to video clips.
"""

import os
import subprocess
import uuid
from typing import Dict, List, Optional, Any
from dataclasses import dataclass

from services.security_utils import safe_subprocess_run, run_ffmpeg


@dataclass
class FrenzyEffectConfig:
    """Configuration for Frenzy Mode effects."""
    zoom_on_beats: bool = True
    zoom_intensity: float = 1.05
    flash_on_drops: bool = True
    flash_intensity: float = 0.2
    shake_on_peaks: bool = True
    shake_intensity: float = 5
    color_boost: bool = True
    saturation_boost: float = 1.15


class FrenzyEffectsRenderer:
    """
    Applies Frenzy Mode effects to video clips based on beat analysis.
    Effects are rendered via FFmpeg filter chains.
    """
    
    def __init__(self, config: Optional[FrenzyEffectConfig] = None):
        self.config = config or FrenzyEffectConfig()
    
    def _get_video_dimensions(self, video_path: str) -> tuple:
        """Get video width and height using ffprobe."""
        cmd = [
            "ffprobe", "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=width,height",
            "-of", "csv=p=0",
            video_path
        ]
        try:
            result = run_ffmpeg(cmd, timeout=30, context="get_dimensions")
            if result.returncode == 0 and result.stdout.strip():
                dims = result.stdout.strip().split(',')
                return int(dims[0]), int(dims[1])
        except Exception as e:
            print(f"[FrenzyEffects] Could not get dimensions: {e}")
        return 1920, 1080
    
    def apply_frenzy_effects(
        self,
        input_path: str,
        output_path: str,
        beat_times: List[float],
        drop_times: List[float],
        peak_times: List[float],
        duration: float,
        tempo: float = 120
    ) -> bool:
        """
        Apply Frenzy effects to video based on beat analysis.
        
        Args:
            input_path: Source video path
            output_path: Output video path
            beat_times: List of beat timestamps
            drop_times: List of drop timestamps
            peak_times: List of energy peak timestamps
            duration: Video duration in seconds
            tempo: Tempo in BPM
            
        Returns:
            True if successful
        """
        if not os.path.exists(input_path):
            print(f"[FrenzyEffects] Input not found: {input_path}")
            return False
        
        width, height = self._get_video_dimensions(input_path)
        
        filters = []
        
        if self.config.flash_on_drops and drop_times:
            flash_expr = self._build_flash_expression(drop_times, duration)
            filters.append(flash_expr)
        
        if self.config.color_boost:
            filters.append(f"eq=saturation={self.config.saturation_boost}")
        
        if self.config.zoom_on_beats and beat_times:
            zoom_expr = self._build_scale_pulse_expression(beat_times, duration, tempo, width, height)
            filters.append(zoom_expr)
        
        if not filters:
            print("[FrenzyEffects] No effects to apply, copying video")
            cmd = ["ffmpeg", "-y", "-i", input_path, "-c", "copy", output_path]
            result = run_ffmpeg(cmd, timeout=120, context="copy_video")
            return result.returncode == 0
        
        filter_chain = ",".join(filters)
        
        cmd = [
            "ffmpeg", "-y",
            "-i", input_path,
            "-vf", filter_chain,
            "-c:v", "libx264", "-preset", "fast", "-crf", "22",
            "-c:a", "copy",
            "-movflags", "+faststart",
            output_path
        ]
        
        print(f"[FrenzyEffects] Applying effects: {filter_chain[:100]}...")
        
        try:
            result = run_ffmpeg(cmd, timeout=300, context="apply_frenzy_effects")
            
            if result.returncode == 0 and os.path.exists(output_path):
                print(f"[FrenzyEffects] Effects applied successfully")
                return True
            else:
                print(f"[FrenzyEffects] FFmpeg error: {result.stderr[-500:]}")
                return False
                
        except Exception as e:
            print(f"[FrenzyEffects] Error: {e}")
            return False
    
    def _build_scale_pulse_expression(
        self,
        beat_times: List[float],
        duration: float,
        tempo: float,
        width: int,
        height: int
    ) -> str:
        """Build FFmpeg expression for scale-based zoom pulses that preserve aspect ratio.
        Uses eval=frame to enable per-frame time-based expressions.
        """
        beat_duration = 60.0 / tempo * 0.2
        zoom = self.config.zoom_intensity
        
        scale_parts = []
        for bt in beat_times[:30]:
            scale_parts.append(
                f"if(between(t,{bt:.3f},{bt + beat_duration:.3f}),{zoom},"
            )
        
        if not scale_parts:
            return f"scale={width}:{height}"
        
        scale_expr = "".join(scale_parts) + "1" + ")" * len(scale_parts)
        
        scaled_w = f"trunc(iw*({scale_expr})/2)*2"
        scaled_h = f"trunc(ih*({scale_expr})/2)*2"
        
        return f"scale=w='{scaled_w}':h='{scaled_h}':eval=frame,crop={width}:{height}:(iw-{width})/2:(ih-{height})/2"
    
    def _build_flash_expression(
        self,
        drop_times: List[float],
        duration: float
    ) -> str:
        """Build FFmpeg expression for flash effects on drops."""
        flash_duration = 0.08
        intensity = self.config.flash_intensity
        
        flash_parts = []
        for dt in drop_times[:10]:
            flash_parts.append(
                f"if(between(t,{dt:.3f},{dt + flash_duration:.3f}),"
                f"{intensity},"
            )
        
        if not flash_parts:
            return "eq=brightness=0"
        
        flash_expr = "".join(flash_parts) + "0" + ")" * len(flash_parts)
        
        return f"eq=brightness='{flash_expr}'"
    
    def apply_quick_frenzy(
        self,
        input_path: str,
        output_path: str,
        analysis: Dict[str, Any]
    ) -> bool:
        """
        Quick Frenzy effect application using pre-analyzed audio data.
        
        Args:
            input_path: Source video
            output_path: Output path
            analysis: Audio analysis dictionary from BeatDetector
            
        Returns:
            True if successful
        """
        beat_times = [b['time'] for b in analysis.get('beats', [])]
        drop_times = [d['time'] for d in analysis.get('drops', [])]
        peak_times = [p['time'] for p in analysis.get('energy_peaks', [])]
        duration = analysis.get('duration', 60)
        tempo = analysis.get('tempo', 120)
        
        return self.apply_frenzy_effects(
            input_path=input_path,
            output_path=output_path,
            beat_times=beat_times,
            drop_times=drop_times,
            peak_times=peak_times,
            duration=duration,
            tempo=tempo
        )


class SpeedController:
    """
    Video speed control for slow-motion and fast-forward effects.
    Uses FFmpeg's setpts for video and atempo for audio.
    """
    
    @staticmethod
    def change_speed(
        input_path: str,
        output_path: str,
        speed: float = 1.0,
        preserve_pitch: bool = True
    ) -> bool:
        """
        Change video playback speed.
        
        Args:
            input_path: Source video path
            output_path: Output video path
            speed: Speed multiplier (0.25 = 4x slower, 2.0 = 2x faster)
                   Valid range: 0.25 to 4.0
            preserve_pitch: Keep audio pitch natural (recommended)
            
        Returns:
            True if successful
        """
        if not os.path.exists(input_path):
            print(f"[SpeedController] Input not found: {input_path}")
            return False
        
        speed = max(0.25, min(4.0, speed))
        
        video_pts = 1.0 / speed
        
        if speed > 1.0:
            audio_filters = []
            remaining_speed = speed
            while remaining_speed > 2.0:
                audio_filters.append("atempo=2.0")
                remaining_speed /= 2.0
            audio_filters.append(f"atempo={remaining_speed:.4f}")
            audio_filter = ",".join(audio_filters)
        elif speed < 1.0:
            audio_filters = []
            remaining_speed = speed
            while remaining_speed < 0.5:
                audio_filters.append("atempo=0.5")
                remaining_speed *= 2.0
            audio_filters.append(f"atempo={remaining_speed:.4f}")
            audio_filter = ",".join(audio_filters)
        else:
            audio_filter = "anull"
        
        cmd = [
            "ffmpeg", "-y",
            "-i", input_path,
            "-vf", f"setpts={video_pts:.4f}*PTS",
            "-af", audio_filter,
            "-c:v", "libx264", "-preset", "fast", "-crf", "22",
            "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart",
            output_path
        ]
        
        print(f"[SpeedController] Applying {speed}x speed...")
        
        try:
            result = run_ffmpeg(cmd, timeout=300, context="speed_change")
            
            if result.returncode == 0 and os.path.exists(output_path):
                print(f"[SpeedController] Speed change applied successfully")
                return True
            else:
                print(f"[SpeedController] FFmpeg error: {result.stderr[-500:]}")
                return False
                
        except Exception as e:
            print(f"[SpeedController] Error: {e}")
            return False
    
    @staticmethod
    def apply_slow_motion(
        input_path: str,
        output_path: str,
        factor: float = 0.5
    ) -> bool:
        """Apply slow motion effect (0.5 = half speed, 0.25 = quarter speed)."""
        return SpeedController.change_speed(input_path, output_path, speed=factor)
    
    @staticmethod
    def apply_fast_forward(
        input_path: str,
        output_path: str,
        factor: float = 2.0
    ) -> bool:
        """Apply fast forward effect (2.0 = 2x speed, 4.0 = 4x speed)."""
        return SpeedController.change_speed(input_path, output_path, speed=factor)


def apply_frenzy_mode(
    video_path: str,
    output_path: str,
    analysis: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """
    Apply Frenzy Mode effects to a video clip.
    
    If no analysis is provided, the video will be analyzed first.
    
    Args:
        video_path: Input video path
        output_path: Output video path
        analysis: Optional pre-computed audio analysis
        
    Returns:
        Result dictionary with success status and details
    """
    from services.beat_detector import BeatDetector
    
    if analysis is None:
        print("[FrenzyMode] Analyzing audio...")
        detector = BeatDetector()
        analysis_result = detector.analyze_video(video_path)
        
        if analysis_result is None:
            return {
                'success': False,
                'error': 'Audio analysis failed'
            }
        
        analysis = analysis_result.to_dict()
    
    renderer = FrenzyEffectsRenderer()
    success = renderer.apply_quick_frenzy(video_path, output_path, analysis)
    
    if success:
        return {
            'success': True,
            'output_path': output_path,
            'effects_applied': ['zoom_pulses', 'flash_drops', 'color_boost'],
            'tempo': analysis.get('tempo'),
            'mood': analysis.get('mood'),
            'beats_synced': len(analysis.get('beats', []))
        }
    else:
        return {
            'success': False,
            'error': 'Effect rendering failed'
        }
