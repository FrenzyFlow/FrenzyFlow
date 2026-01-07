"""
Audio Analysis Module for Multi-Signal Perception Layer
Extracts audio energy, peaks, music detection, and silence segments
"""

import os
import tempfile
import subprocess
import numpy as np
from typing import Dict, List, Tuple, Optional
from dataclasses import dataclass, asdict
import json
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from services.security_utils import run_ffmpeg


@dataclass
class AudioSegment:
    start_time: float
    end_time: float
    energy_level: float
    is_silence: bool
    is_music: bool
    peak_moments: List[float]


@dataclass 
class AudioAnalysis:
    duration: float
    sample_rate: int
    energy_profile: List[Dict]
    peak_moments: List[float]
    silence_segments: List[Dict]
    music_segments: List[Dict]
    speech_segments: List[Dict]
    avg_energy: float
    max_energy: float
    energy_variance: float


class AudioAnalyzer:
    def __init__(self, hop_length: int = 512, frame_length: int = 2048):
        self.hop_length = hop_length
        self.frame_length = frame_length
    
    def extract_audio_wav(self, video_path: str) -> str:
        audio_path = tempfile.mktemp(suffix=".wav")
        cmd = [
            "ffmpeg", "-i", video_path,
            "-vn", "-acodec", "pcm_s16le",
            "-ar", "22050",
            "-ac", "1",
            "-y", audio_path
        ]
        run_ffmpeg(cmd, timeout=120, context="extract_audio", check=True)
        return audio_path
    
    def analyze(self, video_path: str, window_size: float = 0.5) -> AudioAnalysis:
        try:
            import librosa
        except ImportError:
            raise ImportError("librosa is required for audio analysis. Install with: pip install librosa")
        
        audio_path = None
        try:
            audio_path = self.extract_audio_wav(video_path)
            y, sr = librosa.load(audio_path, sr=22050, mono=True)
            duration = len(y) / sr
            
            rms = librosa.feature.rms(y=y, frame_length=self.frame_length, hop_length=self.hop_length)[0]
            times = librosa.times_like(rms, sr=sr, hop_length=self.hop_length)
            
            rms_normalized = rms / (np.max(rms) + 1e-10)
            
            energy_profile = []
            window_frames = int(window_size * sr / self.hop_length)
            
            for i in range(0, len(rms), window_frames):
                end_idx = min(i + window_frames, len(rms))
                window_rms = rms_normalized[i:end_idx]
                if len(window_rms) > 0:
                    energy_profile.append({
                        'start': float(times[i]),
                        'end': float(times[min(end_idx - 1, len(times) - 1)]),
                        'energy': float(np.mean(window_rms)),
                        'peak': float(np.max(window_rms))
                    })
            
            threshold = np.mean(rms_normalized) + 2 * np.std(rms_normalized)
            peak_indices = np.where(rms_normalized > threshold)[0]
            peak_moments = [float(times[i]) for i in peak_indices[::10]]
            
            silence_threshold = 0.02
            silence_segments = []
            in_silence = False
            silence_start = 0
            
            for i, energy in enumerate(rms_normalized):
                if energy < silence_threshold and not in_silence:
                    in_silence = True
                    silence_start = times[i]
                elif energy >= silence_threshold and in_silence:
                    in_silence = False
                    if times[i] - silence_start > 0.3:
                        silence_segments.append({
                            'start': float(silence_start),
                            'end': float(times[i]),
                            'duration': float(times[i] - silence_start)
                        })
            
            spectral_centroid = librosa.feature.spectral_centroid(y=y, sr=sr, hop_length=self.hop_length)[0]
            spectral_rolloff = librosa.feature.spectral_rolloff(y=y, sr=sr, hop_length=self.hop_length)[0]
            zcr = librosa.feature.zero_crossing_rate(y, frame_length=self.frame_length, hop_length=self.hop_length)[0]
            
            music_segments = []
            speech_segments = []
            
            segment_length = int(2.0 * sr / self.hop_length)
            for i in range(0, len(spectral_centroid), segment_length):
                end_idx = min(i + segment_length, len(spectral_centroid))
                if end_idx - i < segment_length // 2:
                    continue
                    
                seg_centroid = np.mean(spectral_centroid[i:end_idx])
                seg_rolloff = np.mean(spectral_rolloff[i:end_idx])
                seg_zcr = np.mean(zcr[i:end_idx])
                seg_energy = np.mean(rms_normalized[i:end_idx])
                
                is_music = seg_centroid > 2000 and seg_rolloff > 4000 and seg_zcr < 0.1
                is_speech = seg_zcr > 0.05 and seg_energy > 0.1 and seg_centroid < 3000
                
                segment_info = {
                    'start': float(times[i]),
                    'end': float(times[min(end_idx - 1, len(times) - 1)]),
                    'confidence': 0.7
                }
                
                if is_music:
                    music_segments.append(segment_info)
                elif is_speech:
                    speech_segments.append(segment_info)
            
            return AudioAnalysis(
                duration=float(duration),
                sample_rate=sr,
                energy_profile=energy_profile,
                peak_moments=peak_moments[:50],
                silence_segments=silence_segments,
                music_segments=music_segments,
                speech_segments=speech_segments,
                avg_energy=float(np.mean(rms_normalized)),
                max_energy=float(np.max(rms_normalized)),
                energy_variance=float(np.var(rms_normalized))
            )
            
        finally:
            if audio_path and os.path.exists(audio_path):
                os.remove(audio_path)
    
    def get_energy_at_time(self, analysis: AudioAnalysis, time: float) -> float:
        for segment in analysis.energy_profile:
            if segment['start'] <= time <= segment['end']:
                return segment['energy']
        return 0.0
    
    def find_high_energy_moments(self, analysis: AudioAnalysis, threshold: float = 0.7) -> List[Dict]:
        high_energy = []
        for segment in analysis.energy_profile:
            if segment['energy'] >= threshold:
                high_energy.append({
                    'start': segment['start'],
                    'end': segment['end'],
                    'energy': segment['energy'],
                    'type': 'high_energy'
                })
        return high_energy
    
    def to_dict(self, analysis: AudioAnalysis) -> Dict:
        return asdict(analysis)
    
    def to_json(self, analysis: AudioAnalysis) -> str:
        return json.dumps(self.to_dict(analysis), indent=2)
