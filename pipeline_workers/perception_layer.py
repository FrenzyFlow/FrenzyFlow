"""
Unified Perception Layer - Combines all multi-signal analysis
Orchestrates audio analysis, scene detection, and motion tracking
Provides a single interface for the clip ranking system
"""

import os
import json
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, asdict, field
from datetime import datetime

from pipeline_workers.audio_analyzer import AudioAnalyzer, AudioAnalysis
from pipeline_workers.scene_detector import SceneDetector, SceneAnalysis


@dataclass
class PerceptionSignals:
    audio_energy: float
    scene_dynamism: float
    speech_density: float
    silence_ratio: float
    music_presence: float
    peak_intensity: float


@dataclass
class SegmentPerception:
    start_time: float
    end_time: float
    signals: PerceptionSignals
    scene_changes: int
    high_energy_moments: List[float]
    is_silence_heavy: bool
    is_music_heavy: bool
    perception_score: float


@dataclass
class VideoPerception:
    video_path: str
    duration: float
    analyzed_at: str
    audio_analysis: Dict
    scene_analysis: Dict
    segment_perceptions: List[Dict]
    global_stats: Dict


class PerceptionLayer:
    def __init__(self):
        self.audio_analyzer = AudioAnalyzer()
        self.scene_detector = SceneDetector()
    
    def analyze_video(self, video_path: str, segment_duration: float = 30.0) -> VideoPerception:
        audio_analysis = self.audio_analyzer.analyze(video_path)
        scene_analysis = self.scene_detector.analyze(video_path)
        
        duration = audio_analysis.duration
        segment_perceptions = []
        
        current_time = 0.0
        while current_time < duration:
            end_time = min(current_time + segment_duration, duration)
            perception = self._analyze_segment(
                audio_analysis, scene_analysis, current_time, end_time
            )
            segment_perceptions.append(asdict(perception))
            current_time = end_time
        
        global_stats = self._compute_global_stats(audio_analysis, scene_analysis, segment_perceptions)
        
        return VideoPerception(
            video_path=video_path,
            duration=duration,
            analyzed_at=datetime.now().isoformat(),
            audio_analysis=self.audio_analyzer.to_dict(audio_analysis),
            scene_analysis=self.scene_detector.to_dict(scene_analysis),
            segment_perceptions=segment_perceptions,
            global_stats=global_stats
        )
    
    def _analyze_segment(self, audio: AudioAnalysis, scene: SceneAnalysis,
                         start: float, end: float) -> SegmentPerception:
        segment_duration = end - start
        
        segment_energy = []
        for ep in audio.energy_profile:
            if ep['start'] >= start and ep['end'] <= end:
                segment_energy.append(ep['energy'])
        avg_energy = sum(segment_energy) / len(segment_energy) if segment_energy else 0.5
        
        scene_changes = self.scene_detector.get_scene_changes_in_range(scene, start, end)
        scene_dynamism = self.scene_detector.calculate_visual_dynamism(scene, start, end)
        
        speech_time = sum(
            min(s['end'], end) - max(s['start'], start)
            for s in audio.speech_segments
            if s['end'] > start and s['start'] < end
        )
        speech_density = speech_time / segment_duration if segment_duration > 0 else 0
        
        silence_time = sum(
            min(s['end'], end) - max(s['start'], start)
            for s in audio.silence_segments
            if s['end'] > start and s['start'] < end
        )
        silence_ratio = silence_time / segment_duration if segment_duration > 0 else 0
        
        music_time = sum(
            min(s['end'], end) - max(s['start'], start)
            for s in audio.music_segments
            if s['end'] > start and s['start'] < end
        )
        music_presence = music_time / segment_duration if segment_duration > 0 else 0
        
        high_energy_moments = [p for p in audio.peak_moments if start <= p <= end]
        peak_intensity = len(high_energy_moments) / segment_duration if segment_duration > 0 else 0
        peak_intensity = min(1.0, peak_intensity / 0.5)
        
        signals = PerceptionSignals(
            audio_energy=avg_energy,
            scene_dynamism=scene_dynamism,
            speech_density=min(1.0, speech_density),
            silence_ratio=silence_ratio,
            music_presence=music_presence,
            peak_intensity=peak_intensity
        )
        
        perception_score = self._calculate_perception_score(signals)
        
        return SegmentPerception(
            start_time=start,
            end_time=end,
            signals=signals,
            scene_changes=len(scene_changes),
            high_energy_moments=high_energy_moments,
            is_silence_heavy=silence_ratio > 0.3,
            is_music_heavy=music_presence > 0.5,
            perception_score=perception_score
        )
    
    def _calculate_perception_score(self, signals: PerceptionSignals) -> float:
        weights = {
            'audio_energy': 0.25,
            'scene_dynamism': 0.20,
            'speech_density': 0.20,
            'peak_intensity': 0.15,
            'music_presence': 0.10,
            'silence_penalty': -0.10
        }
        
        score = (
            signals.audio_energy * weights['audio_energy'] +
            signals.scene_dynamism * weights['scene_dynamism'] +
            signals.speech_density * weights['speech_density'] +
            signals.peak_intensity * weights['peak_intensity'] +
            signals.music_presence * weights['music_presence'] +
            signals.silence_ratio * weights['silence_penalty']
        )
        
        return max(0.0, min(1.0, score))
    
    def _compute_global_stats(self, audio: AudioAnalysis, scene: SceneAnalysis,
                              segments: List[Dict]) -> Dict:
        perception_scores = [s['perception_score'] for s in segments]
        
        return {
            'avg_perception_score': sum(perception_scores) / len(perception_scores) if perception_scores else 0,
            'max_perception_score': max(perception_scores) if perception_scores else 0,
            'min_perception_score': min(perception_scores) if perception_scores else 0,
            'total_scene_changes': scene.scene_count,
            'scene_change_frequency': scene.scene_change_frequency,
            'avg_scene_duration': scene.avg_scene_duration,
            'total_silence_segments': len(audio.silence_segments),
            'total_music_segments': len(audio.music_segments),
            'total_speech_segments': len(audio.speech_segments),
            'audio_energy_variance': audio.energy_variance,
            'peak_moment_count': len(audio.peak_moments)
        }
    
    def get_perception_for_clip(self, perception: VideoPerception, 
                                 start: float, end: float) -> Dict:
        relevant_segments = [
            s for s in perception.segment_perceptions
            if s['end_time'] > start and s['start_time'] < end
        ]
        
        if not relevant_segments:
            return {
                'perception_score': 0.5,
                'signals': asdict(PerceptionSignals(0.5, 0.5, 0.5, 0.0, 0.0, 0.0))
            }
        
        weights = []
        for seg in relevant_segments:
            overlap_start = max(start, seg['start_time'])
            overlap_end = min(end, seg['end_time'])
            overlap = overlap_end - overlap_start
            weights.append(overlap)
        
        total_weight = sum(weights)
        if total_weight == 0:
            total_weight = 1.0
        
        weighted_score = sum(
            s['perception_score'] * w for s, w in zip(relevant_segments, weights)
        ) / total_weight
        
        combined_signals = {
            'audio_energy': sum(s['signals']['audio_energy'] * w for s, w in zip(relevant_segments, weights)) / total_weight,
            'scene_dynamism': sum(s['signals']['scene_dynamism'] * w for s, w in zip(relevant_segments, weights)) / total_weight,
            'speech_density': sum(s['signals']['speech_density'] * w for s, w in zip(relevant_segments, weights)) / total_weight,
            'silence_ratio': sum(s['signals']['silence_ratio'] * w for s, w in zip(relevant_segments, weights)) / total_weight,
            'music_presence': sum(s['signals']['music_presence'] * w for s, w in zip(relevant_segments, weights)) / total_weight,
            'peak_intensity': sum(s['signals']['peak_intensity'] * w for s, w in zip(relevant_segments, weights)) / total_weight,
        }
        
        total_scene_changes = sum(s['scene_changes'] for s in relevant_segments)
        all_high_energy = []
        for s in relevant_segments:
            all_high_energy.extend([m for m in s['high_energy_moments'] if start <= m <= end])
        
        return {
            'perception_score': weighted_score,
            'signals': combined_signals,
            'scene_changes': total_scene_changes,
            'high_energy_moments': all_high_energy,
            'is_silence_heavy': combined_signals['silence_ratio'] > 0.3,
            'is_music_heavy': combined_signals['music_presence'] > 0.5
        }
    
    def to_dict(self, perception: VideoPerception) -> Dict:
        return asdict(perception)
    
    def to_json(self, perception: VideoPerception) -> str:
        return json.dumps(self.to_dict(perception), indent=2)
    
    def save_perception(self, perception: VideoPerception, output_path: str):
        with open(output_path, 'w') as f:
            f.write(self.to_json(perception))
    
    def load_perception(self, input_path: str) -> Dict:
        with open(input_path, 'r') as f:
            return json.load(f)
