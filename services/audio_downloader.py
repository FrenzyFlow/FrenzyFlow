"""
Audio Downloader Service
Downloads audio from URLs (YouTube, SoundCloud, etc.) using yt-dlp.
No API credits required - completely free.
"""

import os
import subprocess
import uuid
import re
from typing import Dict, Optional, Any
from dataclasses import dataclass
from services.security_utils import safe_subprocess_run, run_ffmpeg


@dataclass
class AudioDownloadResult:
    success: bool
    audio_path: Optional[str] = None
    title: Optional[str] = None
    duration: float = 0
    error: Optional[str] = None


class AudioDownloader:
    """
    Downloads audio from URLs using yt-dlp.
    Supports YouTube, SoundCloud, and 1000+ sites.
    """
    
    def __init__(self):
        self.output_dir = "static/studio_media/audio"
        os.makedirs(self.output_dir, exist_ok=True)
    
    def download_audio(
        self,
        url: str,
        max_duration: float = 180.0,
        output_format: str = "mp3"
    ) -> AudioDownloadResult:
        """
        Download audio from a URL.
        
        Args:
            url: URL to download from (YouTube, SoundCloud, etc.)
            max_duration: Maximum duration in seconds (default 3 min)
            output_format: Output format (mp3, wav, m4a)
            
        Returns:
            AudioDownloadResult with audio path or error
        """
        if not url:
            return AudioDownloadResult(success=False, error="No URL provided")
        
        if not self._is_valid_url(url):
            return AudioDownloadResult(success=False, error="Invalid URL format")
        
        unique_id = uuid.uuid4().hex[:8]
        output_template = os.path.join(self.output_dir, f"audio_{unique_id}.%(ext)s")
        final_path = os.path.join(self.output_dir, f"audio_{unique_id}.{output_format}")
        
        # Try multiple player clients for YouTube compatibility
        player_clients = ["android_vr", "ios", "android", "web", "tv_embedded"]
        result = None
        is_youtube = "youtube.com" in url or "youtu.be" in url
        
        for i, client in enumerate(player_clients):
            cmd = [
                "yt-dlp",
                "--extract-audio",
                "--audio-format", output_format,
                "--audio-quality", "192K",
                "--output", output_template,
                "--no-playlist",
                "--max-downloads", "1",
                "--format", "bestaudio[ext=m4a]/bestaudio[ext=webm]/bestaudio/best",
                "--no-warnings",
                "--ignore-errors",
                "--no-check-certificates",
                "--geo-bypass",
            ]
            
            # Add player client for YouTube
            if is_youtube:
                cmd.extend(["--extractor-args", f"youtube:player_client={client}"])
            
            cmd.append(url)
            
            if max_duration > 0:
                cmd.extend(["--match-filter", f"duration<={max_duration}"])
            
            print(f"[AudioDownloader] Downloading audio from: {url[:60]}... (client: {client})")
            
            try:
                result = safe_subprocess_run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=120
                )
                
                # Check if download succeeded
                downloaded_files = [f for f in os.listdir(self.output_dir) 
                                  if f.startswith(f"audio_{unique_id}")]
                
                if result.returncode == 0 and downloaded_files:
                    break  # Success, exit retry loop
                    
                if i < len(player_clients) - 1:
                    print(f"[AudioDownloader] Retrying with next client...")
                    continue
                    
            except subprocess.TimeoutExpired:
                if i < len(player_clients) - 1:
                    continue
                return AudioDownloadResult(success=False, error="Download timed out (max 2 min)")
            except Exception as e:
                if i < len(player_clients) - 1:
                    continue
                print(f"[AudioDownloader] Exception: {e}")
                return AudioDownloadResult(success=False, error=str(e))
        
        # Final check after all retries
        downloaded_files = [f for f in os.listdir(self.output_dir) 
                          if f.startswith(f"audio_{unique_id}")]
        
        if not downloaded_files:
            error_msg = "Download failed"
            stderr = result.stderr if result and result.stderr else ""
            
            # Provide user-friendly error messages
            if "Sign in to confirm" in stderr or "cookies" in stderr.lower() or "authentication" in stderr.lower():
                error_msg = "This video requires YouTube login. Try a different video or use SoundCloud instead."
            elif "age-restricted" in stderr.lower() or "age restricted" in stderr.lower():
                error_msg = "This video is age-restricted. Try a different video."
            elif "private" in stderr.lower():
                error_msg = "This video is private. Try a public video instead."
            elif "unavailable" in stderr.lower() or "not available" in stderr.lower():
                error_msg = "This video is unavailable in your region. Try a different video."
            elif "copyright" in stderr.lower():
                error_msg = "This video has copyright restrictions. Try a different video."
            elif stderr:
                error_msg = stderr[-200:]
            
            print(f"[AudioDownloader] Error: {error_msg}")
            return AudioDownloadResult(success=False, error=error_msg[:150])
        
        actual_path = os.path.join(self.output_dir, downloaded_files[0])
        
        if actual_path != final_path and os.path.exists(actual_path):
            if os.path.exists(final_path):
                os.remove(final_path)
            os.rename(actual_path, final_path)
        
        if not os.path.exists(final_path):
            return AudioDownloadResult(success=False, error="Audio file not found after download")
        
        duration = self._get_audio_duration(final_path)
        title = self._get_title_from_url(url)
        
        print(f"[AudioDownloader] Downloaded: {title} ({duration:.1f}s)")
        
        return AudioDownloadResult(
            success=True,
            audio_path=final_path,
            title=title or f"audio_{unique_id}",
            duration=duration
        )
    
    def get_audio_info(self, url: str) -> Dict[str, Any]:
        """
        Get info about audio without downloading.
        
        Args:
            url: URL to check
            
        Returns:
            Dict with title, duration, thumbnail, etc.
        """
        cmd = [
            "yt-dlp",
            "--dump-json",
            "--no-download",
            "--no-playlist",
            url
        ]
        
        try:
            result = safe_subprocess_run(
                cmd,
                capture_output=True,
                text=True,
                timeout=30
            )
            
            if result.returncode == 0 and result.stdout:
                import json
                data = json.loads(result.stdout)
                return {
                    "success": True,
                    "title": data.get("title", "Unknown"),
                    "duration": data.get("duration", 0),
                    "thumbnail": data.get("thumbnail"),
                    "uploader": data.get("uploader"),
                    "url": url
                }
            else:
                return {"success": False, "error": "Could not get info"}
                
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    def _is_valid_url(self, url: str) -> bool:
        """Check if URL is valid."""
        url_pattern = re.compile(
            r'^https?://'
            r'(?:(?:[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?\.)+[A-Z]{2,6}\.?|'
            r'localhost|'
            r'\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})'
            r'(?::\d+)?'
            r'(?:/?|[/?]\S+)$', re.IGNORECASE
        )
        return bool(url_pattern.match(url))
    
    def _get_audio_duration(self, audio_path: str) -> float:
        """Get audio duration using ffprobe."""
        try:
            cmd = [
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration",
                "-of", "csv=p=0",
                audio_path
            ]
            result = run_ffmpeg(cmd, timeout=10, context="get_audio_duration")
            if result.returncode == 0 and result.stdout.strip():
                return float(result.stdout.strip())
        except:
            pass
        return 0
    
    def _extract_title(self, stdout: str) -> Optional[str]:
        """Try to extract title from yt-dlp output."""
        for line in stdout.split('\n'):
            if 'Destination:' in line:
                parts = line.split('Destination:')
                if len(parts) > 1:
                    filename = parts[1].strip()
                    return os.path.splitext(os.path.basename(filename))[0]
        return None
    
    def _get_title_from_url(self, url: str) -> Optional[str]:
        """Get the actual title from URL using yt-dlp."""
        try:
            cmd = [
                "yt-dlp",
                "--print", "title",
                "--no-download",
                "--no-playlist",
                "--no-warnings",
                url
            ]
            result = safe_subprocess_run(
                cmd,
                capture_output=True,
                text=True,
                timeout=15
            )
            if result.returncode == 0 and result.stdout.strip():
                title = result.stdout.strip().split('\n')[0]
                title = title[:100] if len(title) > 100 else title
                return title
        except Exception as e:
            print(f"[AudioDownloader] Could not get title: {e}")
        return None


class AudioMixer:
    """
    Mixes background audio into video clips using FFmpeg.
    Includes smart segment detection to find the most energetic part of songs.
    """
    
    @staticmethod
    def find_best_segment(audio_path: str, target_duration: float) -> float:
        """
        Find the most energetic segment of an audio file using Librosa.
        
        Args:
            audio_path: Path to audio file
            target_duration: Desired segment length in seconds
            
        Returns:
            Start time (in seconds) of the best segment
        """
        try:
            import librosa
            import numpy as np
            
            # Load audio (only need mono for energy analysis)
            y, sr = librosa.load(audio_path, sr=22050, mono=True)
            audio_duration = len(y) / sr
            
            # If audio is shorter than target, start from beginning
            if audio_duration <= target_duration:
                return 0.0
            
            # Calculate RMS energy in windows
            hop_length = 512
            frame_length = 2048
            rms = librosa.feature.rms(y=y, frame_length=frame_length, hop_length=hop_length)[0]
            
            # Calculate spectral contrast for "excitement" detection
            contrast = librosa.feature.spectral_contrast(y=y, sr=sr, hop_length=hop_length)
            contrast_mean = np.mean(contrast, axis=0)
            
            # Combine RMS energy and spectral contrast
            # Normalize both to 0-1 range
            if rms.max() > 0:
                rms_norm = rms / rms.max()
            else:
                rms_norm = rms
            if contrast_mean.max() > 0:
                contrast_norm = contrast_mean / contrast_mean.max()
            else:
                contrast_norm = contrast_mean
            
            # Ensure same length
            min_len = min(len(rms_norm), len(contrast_norm))
            rms_norm = rms_norm[:min_len]
            contrast_norm = contrast_norm[:min_len]
            
            # Combined energy score (70% RMS, 30% spectral contrast)
            energy = 0.7 * rms_norm + 0.3 * contrast_norm
            
            # Convert target duration to frames
            frames_per_second = sr / hop_length
            target_frames = int(target_duration * frames_per_second)
            
            if target_frames >= len(energy):
                return 0.0
            
            # Find the segment with highest average energy using sliding window
            best_start = 0
            best_energy = 0
            
            # Use convolution for efficient sliding window sum
            window = np.ones(target_frames) / target_frames
            smoothed = np.convolve(energy, window, mode='valid')
            
            if len(smoothed) > 0:
                best_start_frame = np.argmax(smoothed)
                best_start = best_start_frame / frames_per_second
                
                # Snap to nearest beat for cleaner start
                tempo, beats = librosa.beat.beat_track(y=y, sr=sr, hop_length=hop_length)
                if len(beats) > 0:
                    beat_times = librosa.frames_to_time(beats, sr=sr, hop_length=hop_length)
                    # Find nearest beat to best_start
                    closest_beat_idx = np.argmin(np.abs(beat_times - best_start))
                    beat_start = beat_times[closest_beat_idx]
                    
                    # Only use beat start if it's within 1 second of optimal
                    if abs(beat_start - best_start) < 1.0:
                        best_start = beat_start
            
            # Ensure we don't go past the end
            max_start = audio_duration - target_duration
            best_start = float(min(best_start, max(0.0, max_start)))
            
            print(f"[AudioMixer] Smart segment: starting at {best_start:.2f}s (audio: {audio_duration:.1f}s, target: {target_duration:.1f}s)")
            return best_start
            
        except Exception as e:
            print(f"[AudioMixer] Energy analysis failed, using start: {e}")
            return 0.0
    
    @staticmethod
    def add_background_audio(
        video_path: str,
        audio_path: str,
        output_path: str,
        audio_volume: float = 0.3,
        original_volume: float = 1.0,
        fade_in: float = 0.5,
        fade_out: float = 0.5,
        smart_segment: bool = True
    ) -> Dict[str, Any]:
        """
        Add background audio to a video clip.
        
        Args:
            video_path: Source video
            audio_path: Background audio file
            output_path: Output video path
            audio_volume: Background audio volume (0.0-1.0)
            original_volume: Original audio volume (0.0-1.0)
            fade_in: Fade in duration in seconds
            fade_out: Fade out duration in seconds
            smart_segment: If True, automatically find most energetic segment
            
        Returns:
            Dict with success status
        """
        if not os.path.exists(video_path):
            return {"success": False, "error": "Video file not found"}
        
        if not os.path.exists(audio_path):
            return {"success": False, "error": "Audio file not found"}
        
        video_duration = AudioMixer._get_duration(video_path)
        audio_duration = AudioMixer._get_duration(audio_path)
        
        # Check if video has audio stream
        has_audio = AudioMixer._has_audio_stream(video_path)
        
        # Find best segment if audio is longer than video
        audio_start = 0.0
        if smart_segment and audio_duration > video_duration + 1:
            audio_start = AudioMixer.find_best_segment(audio_path, video_duration)
        
        # Build audio filter based on whether video has audio
        if has_audio:
            # Video has audio - mix background with original
            if audio_start > 0:
                audio_filter = (
                    f"[1:a]atrim=start={audio_start}:duration={video_duration + 1},"
                    f"asetpts=PTS-STARTPTS,"
                    f"volume={audio_volume},"
                    f"afade=t=in:st=0:d={fade_in},"
                    f"afade=t=out:st={max(0, video_duration - fade_out)}:d={fade_out}[bg];"
                    f"[0:a]volume={original_volume}[orig];"
                    f"[orig][bg]amix=inputs=2:duration=first:dropout_transition=2[aout]"
                )
            else:
                audio_filter = (
                    f"[1:a]volume={audio_volume},"
                    f"afade=t=in:st=0:d={fade_in},"
                    f"afade=t=out:st={max(0, video_duration - fade_out)}:d={fade_out}[bg];"
                    f"[0:a]volume={original_volume}[orig];"
                    f"[orig][bg]amix=inputs=2:duration=first:dropout_transition=2[aout]"
                )
        else:
            # Video has no audio - use background audio only
            print(f"[AudioMixer] Video has no audio stream, using background audio only")
            if audio_start > 0:
                audio_filter = (
                    f"[1:a]atrim=start={audio_start}:duration={video_duration + 1},"
                    f"asetpts=PTS-STARTPTS,"
                    f"volume={audio_volume},"
                    f"afade=t=in:st=0:d={fade_in},"
                    f"afade=t=out:st={max(0, video_duration - fade_out)}:d={fade_out}[aout]"
                )
            else:
                audio_filter = (
                    f"[1:a]volume={audio_volume},"
                    f"afade=t=in:st=0:d={fade_in},"
                    f"afade=t=out:st={max(0, video_duration - fade_out)}:d={fade_out}[aout]"
                )
        
        cmd = [
            "ffmpeg", "-y",
            "-i", video_path,
            "-i", audio_path,
            "-filter_complex", audio_filter,
            "-map", "0:v",
            "-map", "[aout]",
            "-c:v", "copy",
            "-c:a", "aac", "-b:a", "192k",
            "-shortest",
            "-movflags", "+faststart",
            output_path
        ]
        
        print(f"[AudioMixer] Adding background audio (vol={audio_volume})")
        
        try:
            result = run_ffmpeg(cmd, timeout=180, context="mix_audio")
            
            if result.returncode == 0 and os.path.exists(output_path):
                return {"success": True, "output_path": output_path}
            else:
                error = result.stderr[-300:] if result.stderr else "Unknown error"
                return {"success": False, "error": error[:100]}
                
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    @staticmethod
    def _get_duration(file_path: str) -> float:
        """Get media duration."""
        try:
            cmd = [
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration",
                "-of", "csv=p=0",
                file_path
            ]
            result = run_ffmpeg(cmd, timeout=10, context="get_duration")
            if result.returncode == 0 and result.stdout.strip():
                return float(result.stdout.strip())
        except:
            pass
        return 30.0
    
    @staticmethod
    def _has_audio_stream(file_path: str) -> bool:
        """Check if video file has an audio stream."""
        try:
            cmd = [
                "ffprobe", "-v", "error",
                "-select_streams", "a",
                "-show_entries", "stream=codec_type",
                "-of", "csv=p=0",
                file_path
            ]
            result = run_ffmpeg(cmd, timeout=10, context="check_audio_stream")
            return result.returncode == 0 and "audio" in result.stdout.lower()
        except:
            return True  # Assume has audio if check fails
