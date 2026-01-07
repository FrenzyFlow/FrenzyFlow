"""
AI Music Service
Generates background music using Meta's MusicGen via Replicate API.
Matches music to clip mood detected by beat analysis.
"""

import os
import subprocess
import uuid
import time
import requests
from typing import Dict, Optional, Any
from dataclasses import dataclass
from services.security_utils import run_ffmpeg


MOOD_PROMPTS = {
    "energetic": "upbeat electronic dance music, high energy, driving beat, synth bass, 128 bpm",
    "calm": "ambient relaxing music, soft piano, gentle strings, peaceful, meditative, 70 bpm",
    "dramatic": "cinematic orchestral music, epic drums, tension building, intense strings, 90 bpm",
    "upbeat": "happy pop music, cheerful melody, acoustic guitar, positive vibes, 120 bpm",
    "hype": "aggressive trap music, hard hitting 808s, intense energy, hyped up, 140 bpm",
    "chill": "mellow vibes, smooth and relaxed, easy listening, warm tones, 85 bpm",
    "dark": "dark moody music, minor key, ominous, suspenseful, atmospheric, 80 bpm",
    "party": "club music, party vibes, heavy bass, dance floor energy, 126 bpm",
    "default": "modern background music, neutral mood, subtle beat, professional, 100 bpm"
}

GENRE_PROMPTS = {
    "electronic": "electronic synth music, modern beats, bass drops, EDM",
    "acoustic": "acoustic guitar, warm tones, organic feel, natural",
    "orchestral": "orchestral arrangement, strings, cinematic, epic",
    "lofi": "lo-fi hip hop, chill beats, vinyl crackle, relaxing, jazzy samples",
    "rock": "rock music, electric guitar, drums, energetic, powerful",
    "hiphop": "hip hop beat, 808 bass, trap hi-hats, boom bap drums, 90 bpm",
    "rap": "rap instrumental, hard hitting drums, deep bass, trap snares, aggressive",
    "trap": "trap music, heavy 808s, hi-hat rolls, dark synths, 140 bpm",
    "dubstep": "dubstep music, heavy wobble bass, aggressive drops, electronic, 140 bpm",
    "grime": "grime instrumental, UK bass music, dark synths, skippy drums, 140 bpm",
    "rnb": "R&B music, smooth grooves, soulful, romantic vibes, 75 bpm",
    "jazz": "jazz music, saxophone, piano, upright bass, drums, swing feel, 120 bpm",
    "house": "house music, four on the floor beat, groovy bassline, disco influenced, 124 bpm",
    "techno": "techno music, driving beat, industrial, hypnotic, minimal, 130 bpm",
    "drill": "UK drill beat, sliding 808s, dark piano, aggressive, 140 bpm",
    "phonk": "phonk music, Memphis style, cowbell, distorted 808s, dark, 130 bpm",
    "pop": "pop music, catchy melody, uplifting, radio friendly, polished production",
    "afrobeats": "afrobeats music, African rhythms, percussive, danceable, 105 bpm"
}


@dataclass
class MusicGenerationResult:
    success: bool
    audio_path: Optional[str] = None
    duration: float = 0
    mood: str = ""
    error: Optional[str] = None


class AIMusicService:
    """
    Generates AI background music using Replicate's MusicGen model.
    """
    
    def __init__(self):
        self.replicate_token = os.environ.get('REPLICATE_API_TOKEN')
        self.output_dir = "static/studio_media/audio"
        os.makedirs(self.output_dir, exist_ok=True)
    
    def generate_music(
        self,
        mood: str = "default",
        duration: float = 30.0,
        genre: Optional[str] = None,
        custom_prompt: Optional[str] = None
    ) -> MusicGenerationResult:
        """
        Generate background music matching the specified mood.
        
        Args:
            mood: Mood classification from beat detector (energetic, calm, dramatic, upbeat)
            duration: Target duration in seconds (max 30s per generation)
            genre: Optional genre override
            custom_prompt: Optional custom prompt override
            
        Returns:
            MusicGenerationResult with audio path or error
        """
        if not self.replicate_token:
            return MusicGenerationResult(
                success=False,
                error="Replicate API token not configured"
            )
        
        if custom_prompt:
            prompt = custom_prompt
        else:
            base_prompt = MOOD_PROMPTS.get(mood.lower(), MOOD_PROMPTS["default"])
            if genre and genre in GENRE_PROMPTS:
                prompt = f"{base_prompt}, {GENRE_PROMPTS[genre]}"
            else:
                prompt = base_prompt
        
        duration = min(duration, 30.0)
        
        try:
            print(f"[AIMusicService] Generating {duration}s music for mood: {mood}")
            print(f"[AIMusicService] Prompt: {prompt[:100]}...")
            
            prediction = self._run_musicgen(prompt, duration)
            
            if not prediction:
                return MusicGenerationResult(
                    success=False,
                    error="Music generation failed"
                )
            
            output_filename = f"music_{mood}_{uuid.uuid4().hex[:8]}.mp3"
            output_path = os.path.join(self.output_dir, output_filename)
            
            self._download_audio(prediction, output_path)
            
            if os.path.exists(output_path):
                return MusicGenerationResult(
                    success=True,
                    audio_path=output_path,
                    duration=duration,
                    mood=mood
                )
            else:
                return MusicGenerationResult(
                    success=False,
                    error="Failed to save generated audio"
                )
                
        except Exception as e:
            print(f"[AIMusicService] Error: {e}")
            return MusicGenerationResult(
                success=False,
                error=str(e)
            )
    
    def _run_musicgen(self, prompt: str, duration: float) -> Optional[str]:
        """Run MusicGen model via Replicate API."""
        import replicate
        
        try:
            output = replicate.run(
                "meta/musicgen:671ac645ce5e552cc63a54a2bbff63fcf798043055d2dac5fc9e36a837eedcfb",
                input={
                    "prompt": prompt,
                    "duration": int(duration),
                    "model_version": "stereo-melody-large",
                    "output_format": "mp3",
                    "normalization_strategy": "loudness"
                }
            )
            
            print(f"[AIMusicService] Raw Replicate output: {output}")
            
            if output is None:
                return None
            
            if isinstance(output, str):
                return output if output.startswith('http') else None
            
            if isinstance(output, dict):
                for key in ['audio', 'output', 'url', 'file']:
                    if key in output and isinstance(output[key], str):
                        return output[key]
                return None
            
            if isinstance(output, list):
                for item in output:
                    if isinstance(item, str) and item.startswith('http'):
                        return item
                    elif isinstance(item, dict):
                        for key in ['audio', 'output', 'url', 'file']:
                            if key in item and isinstance(item[key], str):
                                return item[key]
                return output[0] if output and isinstance(output[0], str) else None
            
            output_list = list(output)
            for item in output_list:
                if isinstance(item, str) and item.startswith('http'):
                    return item
                elif isinstance(item, dict):
                    for key in ['audio', 'output', 'url', 'file']:
                        if key in item and isinstance(item[key], str):
                            return item[key]
            
            if output_list and isinstance(output_list[0], str):
                return output_list[0]
            
            return None
            
        except Exception as e:
            print(f"[AIMusicService] Replicate error: {e}")
            import traceback
            traceback.print_exc()
            return None
    
    def _download_audio(self, url: str, output_path: str) -> bool:
        """Download generated audio from Replicate."""
        try:
            response = requests.get(url, timeout=60)
            response.raise_for_status()
            
            with open(output_path, 'wb') as f:
                f.write(response.content)
            
            return True
        except Exception as e:
            print(f"[AIMusicService] Download error: {e}")
            return False
    
    def mix_with_video(
        self,
        video_path: str,
        music_path: str,
        output_path: str,
        music_volume: float = 0.3,
        duck_on_speech: bool = True
    ) -> bool:
        """
        Mix generated music with video's original audio.
        
        Args:
            video_path: Source video with original audio
            music_path: Generated background music
            output_path: Output video path
            music_volume: Music volume relative to original (0.0-1.0)
            duck_on_speech: Whether to duck music during speech (requires more processing)
            
        Returns:
            True if successful
        """
        if not os.path.exists(video_path) or not os.path.exists(music_path):
            print("[AIMusicService] Input files not found")
            return False
        
        try:
            probe_cmd = [
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration",
                "-of", "csv=p=0",
                video_path
            ]
            result = run_ffmpeg(probe_cmd, timeout=30, context="probe_audio")
            video_duration = float(result.stdout.strip()) if result.stdout.strip() else 30.0
            
            filter_complex = (
                f"[1:a]aloop=loop=-1:size=2e+09,atrim=0:{video_duration},"
                f"volume={music_volume},loudnorm=I=-20:TP=-1.5:LRA=11[music];"
                f"[0:a][music]amix=inputs=2:duration=first:dropout_transition=2[aout]"
            )
            
            cmd = [
                "ffmpeg", "-y",
                "-i", video_path,
                "-i", music_path,
                "-filter_complex", filter_complex,
                "-map", "0:v",
                "-map", "[aout]",
                "-c:v", "copy",
                "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart",
                output_path
            ]
            
            print(f"[AIMusicService] Mixing audio...")
            result = run_ffmpeg(cmd, timeout=300, context="mix_audio")
            
            if result.returncode == 0 and os.path.exists(output_path):
                print(f"[AIMusicService] Mix complete: {output_path}")
                return True
            else:
                print(f"[AIMusicService] FFmpeg error: {result.stderr[-500:]}")
                return False
                
        except Exception as e:
            print(f"[AIMusicService] Mix error: {e}")
            return False
    
    def generate_and_mix(
        self,
        video_path: str,
        output_path: str,
        mood: str = "default",
        genre: Optional[str] = None,
        music_volume: float = 0.3
    ) -> Dict[str, Any]:
        """
        Full pipeline: analyze mood, generate music, and mix with video.
        
        Returns:
            Result dictionary with success status and details
        """
        probe_cmd = [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "csv=p=0",
            video_path
        ]
        try:
            result = run_ffmpeg(probe_cmd, timeout=30, context="probe_audio")
            duration = float(result.stdout.strip()) if result.stdout.strip() else 30.0
        except:
            duration = 30.0
        
        music_result = self.generate_music(
            mood=mood,
            duration=min(duration, 30.0),
            genre=genre
        )
        
        if not music_result.success or not music_result.audio_path:
            return {
                'success': False,
                'error': music_result.error or 'Music generation failed'
            }
        
        mix_success = self.mix_with_video(
            video_path=video_path,
            music_path=music_result.audio_path,
            output_path=output_path,
            music_volume=music_volume
        )
        
        if mix_success:
            return {
                'success': True,
                'output_path': output_path,
                'music_path': music_result.audio_path,
                'mood': mood,
                'duration': duration
            }
        else:
            return {
                'success': False,
                'error': 'Failed to mix audio with video'
            }
