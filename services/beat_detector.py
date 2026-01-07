"""
Beat Detection Service using Librosa
Analyzes audio to detect beats, tempo, and energy peaks for Frenzy Mode effects.
"""

import os
import subprocess
import uuid
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, asdict
import numpy as np
from services.security_utils import run_ffmpeg


@dataclass
class BeatEvent:
    """Represents a detected beat or audio event."""
    time: float
    strength: float
    type: str  # 'beat', 'downbeat', 'peak', 'drop'
    
    def to_dict(self):
        return asdict(self)


@dataclass
class AudioAnalysis:
    """Complete audio analysis result."""
    tempo: float
    beats: List[BeatEvent]
    energy_peaks: List[BeatEvent]
    downbeats: List[BeatEvent]
    drops: List[BeatEvent]
    duration: float
    avg_energy: float
    mood: str  # 'energetic', 'calm', 'dramatic', 'upbeat'
    
    def to_dict(self):
        return {
            'tempo': self.tempo,
            'beats': [b.to_dict() for b in self.beats],
            'energy_peaks': [e.to_dict() for e in self.energy_peaks],
            'downbeats': [d.to_dict() for d in self.downbeats],
            'drops': [d.to_dict() for d in self.drops],
            'duration': self.duration,
            'avg_energy': self.avg_energy,
            'mood': self.mood
        }


class BeatDetector:
    """
    Detects beats, tempo, and energy peaks in audio using Librosa.
    Used for Frenzy Mode beat-synced effects.
    """
    
    def __init__(self, hop_length: int = 512, sr: int = 22050):
        self.hop_length = hop_length
        self.sr = sr
        self._librosa = None
    
    def _load_librosa(self):
        """Lazy load librosa to reduce startup time."""
        if self._librosa is None:
            try:
                import librosa
                self._librosa = librosa
            except ImportError:
                self._librosa = False
        return self._librosa if self._librosa else None
    
    def extract_audio_from_video(self, video_path: str) -> Optional[str]:
        """Extract audio track from video file."""
        if not os.path.exists(video_path):
            print(f"[BeatDetector] Video not found: {video_path}")
            return None
        
        os.makedirs("/tmp/frenzy_audio", exist_ok=True)
        audio_path = f"/tmp/frenzy_audio/audio_{uuid.uuid4().hex}.wav"
        
        cmd = [
            "ffmpeg", "-y",
            "-i", video_path,
            "-vn",
            "-acodec", "pcm_s16le",
            "-ar", str(self.sr),
            "-ac", "1",
            audio_path
        ]
        
        try:
            result = run_ffmpeg(cmd, timeout=120, context="extract_audio")
            if result.returncode == 0 and os.path.exists(audio_path):
                return audio_path
            else:
                print(f"[BeatDetector] FFmpeg error: {result.stderr[:500]}")
                return None
        except Exception as e:
            print(f"[BeatDetector] Audio extraction failed: {e}")
            return None
    
    def analyze_audio(self, audio_path: str) -> Optional[AudioAnalysis]:
        """
        Analyze audio file to detect beats, tempo, and energy peaks.
        
        Returns:
            AudioAnalysis with all detected events
        """
        librosa = self._load_librosa()
        
        if librosa is None:
            return None
        
        try:
            y, sr = librosa.load(audio_path, sr=self.sr)
            duration = librosa.get_duration(y=y, sr=sr)
            
            tempo, beat_frames = librosa.beat.beat_track(y=y, sr=sr, hop_length=self.hop_length)
            beat_times = librosa.frames_to_time(beat_frames, sr=sr, hop_length=self.hop_length)
            
            if hasattr(tempo, '__iter__'):
                tempo = float(tempo[0]) if len(tempo) > 0 else 120.0
            else:
                tempo = float(tempo)
            
            onset_env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=self.hop_length)
            
            beat_strengths = []
            for bt in beat_times:
                frame_idx = int(bt * sr / self.hop_length)
                if frame_idx < len(onset_env):
                    beat_strengths.append(float(onset_env[frame_idx]))
                else:
                    beat_strengths.append(0.5)
            
            max_strength = max(beat_strengths) if beat_strengths else 1.0
            beats = [
                BeatEvent(
                    time=float(t),
                    strength=s / max_strength if max_strength > 0 else 0.5,
                    type='beat'
                )
                for t, s in zip(beat_times, beat_strengths)
            ]
            
            downbeats = []
            beats_per_bar = 4 if tempo > 90 else 3
            for i, beat in enumerate(beats):
                if i % beats_per_bar == 0:
                    downbeats.append(BeatEvent(
                        time=beat.time,
                        strength=beat.strength,
                        type='downbeat'
                    ))
            
            rms = librosa.feature.rms(y=y, hop_length=self.hop_length)[0]
            avg_energy = float(np.mean(rms))
            
            threshold = np.mean(rms) + 1.5 * np.std(rms)
            peak_frames = np.where(rms > threshold)[0]
            
            peak_times = librosa.frames_to_time(peak_frames, sr=sr, hop_length=self.hop_length)
            energy_peaks = []
            last_peak = -1.0
            for pt in peak_times:
                if pt - last_peak > 0.5:
                    frame_idx = int(pt * sr / self.hop_length)
                    if frame_idx < len(rms):
                        energy_peaks.append(BeatEvent(
                            time=float(pt),
                            strength=float(rms[frame_idx]) / (max(rms) if max(rms) > 0 else 1),
                            type='peak'
                        ))
                        last_peak = pt
            
            drops = self._detect_drops(y, sr, onset_env)
            
            mood = self._detect_mood(tempo, avg_energy, len(drops))
            
            return AudioAnalysis(
                tempo=tempo,
                beats=beats,
                energy_peaks=energy_peaks[:50],
                downbeats=downbeats,
                drops=drops,
                duration=duration,
                avg_energy=avg_energy,
                mood=mood
            )
            
        except Exception as e:
            print(f"[BeatDetector] Analysis failed: {e}")
            import traceback
            traceback.print_exc()
            return None
    
    def _detect_drops(self, y: np.ndarray, sr: int, onset_env: np.ndarray) -> List[BeatEvent]:
        """Detect bass drops and build-ups."""
        librosa = self._load_librosa()
        drops = []
        
        try:
            spec = np.abs(librosa.stft(y, hop_length=self.hop_length))
            
            low_freq_bins = spec[:20, :]
            low_energy = np.sum(low_freq_bins, axis=0)
            
            window = int(2.0 * sr / self.hop_length)
            
            for i in range(window, len(low_energy) - 1):
                prev_avg = np.mean(low_energy[i-window:i])
                curr = low_energy[i]
                
                if curr > prev_avg * 2.5:
                    time = float(i * self.hop_length / sr)
                    strength = min(1.0, curr / (prev_avg * 3) if prev_avg > 0 else 0.5)
                    
                    if not drops or time - drops[-1].time > 3.0:
                        drops.append(BeatEvent(
                            time=time,
                            strength=strength,
                            type='drop'
                        ))
            
        except Exception as e:
            print(f"[BeatDetector] Drop detection failed: {e}")
        
        return drops[:20]
    
    def _detect_mood(self, tempo: float, avg_energy: float, drop_count: int) -> str:
        """Classify the overall mood of the audio."""
        if tempo > 140 and drop_count > 2:
            return 'energetic'
        elif tempo > 120:
            return 'upbeat'
        elif avg_energy > 0.1 and drop_count > 0:
            return 'dramatic'
        else:
            return 'calm'
    
    def analyze_video(self, video_path: str) -> Optional[AudioAnalysis]:
        """
        Analyze video file by extracting and analyzing its audio.
        
        Args:
            video_path: Path to video file
            
        Returns:
            AudioAnalysis or None if analysis fails
        """
        print(f"[BeatDetector] Analyzing video: {video_path}")
        
        audio_path = self.extract_audio_from_video(video_path)
        if not audio_path:
            return None
        
        try:
            analysis = self.analyze_audio(audio_path)
            
            if analysis:
                print(f"[BeatDetector] Analysis complete:")
                print(f"  Tempo: {analysis.tempo:.1f} BPM")
                print(f"  Beats: {len(analysis.beats)}")
                print(f"  Drops: {len(analysis.drops)}")
                print(f"  Mood: {analysis.mood}")
            
            return analysis
            
        finally:
            if os.path.exists(audio_path):
                os.remove(audio_path)
    
    def get_effect_suggestions(self, analysis: AudioAnalysis) -> Dict[str, Any]:
        """
        Generate effect suggestions based on audio analysis.
        
        Returns:
            Dictionary of suggested effects for Frenzy Mode
        """
        suggestions = {
            'beat_sync': {
                'enabled': True,
                'cut_on_beats': len(analysis.beats) > 10,
                'zoom_on_downbeats': len(analysis.downbeats) > 4,
                'flash_on_drops': len(analysis.drops) > 0
            },
            'transitions': {
                'style': 'dynamic' if analysis.mood == 'energetic' else 'smooth',
                'duration_ms': int(60000 / analysis.tempo / 2)
            },
            'effects': {
                'shake_intensity': 0.8 if analysis.mood == 'energetic' else 0.3,
                'zoom_pulses': analysis.mood in ['energetic', 'dramatic'],
                'flash_effects': len(analysis.drops) > 0,
                'color_grading': 'vibrant' if analysis.mood in ['energetic', 'upbeat'] else 'cinematic'
            },
            'timing': {
                'beat_times': [b.time for b in analysis.beats[:100]],
                'drop_times': [d.time for d in analysis.drops],
                'downbeat_times': [d.time for d in analysis.downbeats[:50]]
            }
        }
        
        return suggestions


def analyze_clip_audio(video_path: str) -> Optional[Dict[str, Any]]:
    """
    Convenience function to analyze a video clip's audio.
    
    Args:
        video_path: Path to video file
        
    Returns:
        Dictionary with analysis results and effect suggestions
    """
    detector = BeatDetector()
    analysis = detector.analyze_video(video_path)
    
    if analysis:
        return {
            'analysis': analysis.to_dict(),
            'suggestions': detector.get_effect_suggestions(analysis)
        }
    
    return None
