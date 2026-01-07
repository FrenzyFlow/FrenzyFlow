"""
Scene Boundary Detection Module for Multi-Signal Perception Layer
Detects visual scene changes, shot boundaries, and content transitions
"""

import os
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, asdict
import json


@dataclass
class SceneBoundary:
    time: float
    frame_number: int
    change_score: float
    scene_type: str


@dataclass
class SceneSegment:
    start_time: float
    end_time: float
    start_frame: int
    end_frame: int
    duration: float
    avg_brightness: float
    scene_type: str


@dataclass
class SceneAnalysis:
    video_duration: float
    fps: float
    total_frames: int
    scene_count: int
    boundaries: List[Dict]
    segments: List[Dict]
    avg_scene_duration: float
    scene_change_frequency: float


class SceneDetector:
    def __init__(self, threshold: float = 27.0, min_scene_len: int = 15):
        self.threshold = threshold
        self.min_scene_len = min_scene_len
    
    def analyze(self, video_path: str, show_progress: bool = False) -> SceneAnalysis:
        try:
            from scenedetect import detect, ContentDetector, AdaptiveDetector
            from scenedetect.video_splitter import split_video_ffmpeg
        except ImportError:
            raise ImportError("scenedetect is required. Install with: pip install scenedetect")
        
        import cv2
        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            raise ValueError(f"Cannot open video: {video_path}")
        
        fps = cap.get(cv2.CAP_PROP_FPS)
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        video_duration = total_frames / fps if fps > 0 else 0
        cap.release()
        
        scene_list = detect(video_path, ContentDetector(threshold=self.threshold, min_scene_len=self.min_scene_len))
        
        boundaries = []
        segments = []
        
        for i, scene in enumerate(scene_list):
            start_time = scene[0].get_seconds()
            end_time = scene[1].get_seconds()
            start_frame = scene[0].get_frames()
            end_frame = scene[1].get_frames()
            duration = end_time - start_time
            
            scene_type = self._classify_scene_type(duration, i, len(scene_list))
            
            if i > 0:
                boundaries.append({
                    'time': start_time,
                    'frame_number': start_frame,
                    'change_score': self.threshold,
                    'scene_type': 'cut'
                })
            
            segments.append({
                'start_time': start_time,
                'end_time': end_time,
                'start_frame': start_frame,
                'end_frame': end_frame,
                'duration': duration,
                'scene_index': i,
                'scene_type': scene_type
            })
        
        if not segments:
            segments.append({
                'start_time': 0,
                'end_time': video_duration,
                'start_frame': 0,
                'end_frame': total_frames,
                'duration': video_duration,
                'scene_index': 0,
                'scene_type': 'continuous'
            })
        
        avg_scene_duration = video_duration / len(segments) if segments else video_duration
        scene_change_frequency = len(boundaries) / video_duration if video_duration > 0 else 0
        
        return SceneAnalysis(
            video_duration=video_duration,
            fps=fps,
            total_frames=total_frames,
            scene_count=len(segments),
            boundaries=boundaries,
            segments=segments,
            avg_scene_duration=avg_scene_duration,
            scene_change_frequency=scene_change_frequency
        )
    
    def _classify_scene_type(self, duration: float, index: int, total_scenes: int) -> str:
        if duration < 2.0:
            return 'quick_cut'
        elif duration < 5.0:
            return 'standard'
        elif duration < 15.0:
            return 'medium'
        else:
            return 'long_take'
    
    def find_scene_at_time(self, analysis: SceneAnalysis, time: float) -> Optional[Dict]:
        for segment in analysis.segments:
            if segment['start_time'] <= time <= segment['end_time']:
                return segment
        return None
    
    def get_scene_changes_in_range(self, analysis: SceneAnalysis, start: float, end: float) -> List[Dict]:
        return [b for b in analysis.boundaries if start <= b['time'] <= end]
    
    def calculate_visual_dynamism(self, analysis: SceneAnalysis, start: float, end: float) -> float:
        changes = self.get_scene_changes_in_range(analysis, start, end)
        duration = end - start
        if duration <= 0:
            return 0.0
        
        change_rate = len(changes) / duration
        
        if change_rate < 0.1:
            return 0.2
        elif change_rate < 0.3:
            return 0.5
        elif change_rate < 0.5:
            return 0.8
        else:
            return 1.0
    
    def to_dict(self, analysis: SceneAnalysis) -> Dict:
        return asdict(analysis)
    
    def to_json(self, analysis: SceneAnalysis) -> str:
        return json.dumps(self.to_dict(analysis), indent=2)
