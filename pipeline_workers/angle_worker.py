"""
Angle Worker - Multi-Camera Detection

Analyzes video for camera angle changes and clusters:
- Detects shot boundaries using visual similarity
- Clusters shots into recurring angles (A, B, C...)
- Labels shot types (wide, closeup, screen_share)
- Detects layout types (single, split, PIP)

Output: shots.json, angles.json
"""

import os
import json
import cv2
import numpy as np
from pathlib import Path
from typing import List, Optional, Dict, Any, Callable, Tuple
from dataclasses import asdict
from collections import defaultdict
import hashlib

from .data_contracts import (
    Shot, AngleCluster, ShotsJSON, AnglesJSON,
    TimelineJSON, SceneBoundary, ShotType, LayoutType,
    FootageType, FootageDetection
)


class AngleWorker:
    """Detects camera angles and clusters shots for multi-cam videos."""
    
    ANGLE_SWITCH_THRESHOLD = 0.3
    MIN_SHOT_DURATION = 0.5
    KEYFRAME_SIZE = (128, 128)
    
    def __init__(self, video_path: str, artifacts_dir: str):
        self.video_path = video_path
        self.artifacts_dir = artifacts_dir
        self.video_id = Path(video_path).stem
        
        os.makedirs(artifacts_dir, exist_ok=True)
        
        self.timeline: Optional[TimelineJSON] = None
        self.cap: Optional[cv2.VideoCapture] = None
        self.fps: float = 30.0
        self.frame_count: int = 0
        self.duration: float = 0.0
    
    def run(self,
            timeline: Optional[TimelineJSON] = None,
            progress_callback: Optional[Callable[[str, int], None]] = None) -> Tuple[ShotsJSON, AnglesJSON, FootageDetection]:
        """
        Detect camera angles and cluster shots.
        
        Args:
            timeline: Pre-loaded timeline data (uses scene boundaries)
            progress_callback: Progress callback(stage, percent)
        
        Returns:
            Tuple of (ShotsJSON, AnglesJSON)
        """
        
        def update_progress(stage: str, percent: int):
            if progress_callback:
                progress_callback(stage, percent)
            print(f"  [{stage}] {percent}%")
        
        print(f"\n{'='*60}")
        print("Angle Worker: Multi-Camera Detection")
        print(f"{'='*60}\n")
        
        if timeline:
            self.timeline = timeline
        else:
            timeline_path = os.path.join(self.artifacts_dir, "timeline.json")
            if os.path.exists(timeline_path):
                self.timeline = TimelineJSON.load(timeline_path)
        
        self.cap = cv2.VideoCapture(self.video_path)
        if not self.cap.isOpened():
            raise ValueError(f"Cannot open video: {self.video_path}")
        
        self.fps = self.cap.get(cv2.CAP_PROP_FPS) or 30.0
        self.frame_count = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT))
        self.duration = self.frame_count / self.fps
        
        update_progress("Shot detection", 0)
        shots = self._detect_shots(update_progress)
        update_progress("Shot detection", 100)
        
        update_progress("Angle clustering", 0)
        angles, shots = self._cluster_angles(shots, update_progress)
        update_progress("Angle clustering", 100)
        
        update_progress("Shot labeling", 0)
        shots = self._label_shots(shots, update_progress)
        update_progress("Shot labeling", 100)
        
        update_progress("Footage classification", 0)
        footage_detection = self._classify_footage(shots, angles)
        update_progress("Footage classification", 100)
        
        is_multicam = len(angles) > 1
        
        video_id = 0
        if self.timeline and hasattr(self.timeline, 'video_id'):
            video_id = self.timeline.video_id
        
        shots_json = ShotsJSON(
            video_id=video_id,
            total_shots=len(shots),
            is_multicam=is_multicam,
            shots=shots
        )
        
        angles_json = AnglesJSON(
            video_id=video_id,
            total_angles=len(angles),
            angles=angles
        )
        
        shots_path = os.path.join(self.artifacts_dir, "shots.json")
        angles_path = os.path.join(self.artifacts_dir, "angles.json")
        detection_path = os.path.join(self.artifacts_dir, "footage_detection.json")
        
        shots_json.save(shots_path)
        angles_json.save(angles_path)
        footage_detection.save(detection_path)
        
        self.cap.release()
        
        print(f"\nSaved shots to: {shots_path}")
        print(f"Saved angles to: {angles_path}")
        print(f"Saved detection to: {detection_path}")
        print(f"\n{'='*60}")
        print("Angle Detection Summary")
        print(f"{'='*60}")
        print(f"Total Shots: {len(shots)}")
        print(f"Total Angles: {len(angles)}")
        print(f"Is Multi-Cam: {is_multicam}")
        print(f"Footage Type: {footage_detection.detected_type} (confidence: {footage_detection.confidence:.2f})")
        if angles:
            print("Angle Distribution:")
            for angle in angles:
                print(f"  {angle.angle_id}: {angle.shot_count} shots, {angle.total_duration:.1f}s, type={angle.shot_type}")
        print(f"{'='*60}\n")
        
        return shots_json, angles_json, footage_detection
    
    def _detect_shots(self, update_progress: Callable) -> List[Shot]:
        """Detect shot boundaries using scene boundaries and visual analysis."""
        shots = []
        
        if self.timeline and self.timeline.scenes:
            boundaries = [s.time for s in self.timeline.scenes]
            boundaries = sorted(set([0.0] + boundaries + [self.duration]))
        else:
            boundaries = self._detect_visual_cuts()
            boundaries = sorted(set([0.0] + boundaries + [self.duration]))
        
        for i in range(len(boundaries) - 1):
            start = boundaries[i]
            end = boundaries[i + 1]
            duration = end - start
            
            if duration < self.MIN_SHOT_DURATION:
                continue
            
            shot = Shot(
                shot_id=f"shot_{i:04d}",
                start=round(start, 3),
                end=round(end, 3),
                angle_id="",
                shot_type="unknown",
                layout_type="single"
            )
            shots.append(shot)
            
            progress = int((i / max(1, len(boundaries) - 1)) * 100)
            if i % 10 == 0:
                update_progress("Shot detection", progress)
        
        print(f"  Detected {len(shots)} shots from {len(boundaries)-1} boundaries")
        return shots
    
    def _detect_visual_cuts(self) -> List[float]:
        """Detect visual cuts using histogram comparison."""
        boundaries = []
        prev_hist = None
        
        sample_interval = max(1, int(self.fps / 2))
        
        for frame_num in range(0, self.frame_count, sample_interval):
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, frame_num)
            ret, frame = self.cap.read()
            if not ret:
                break
            
            hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
            hist = cv2.calcHist([hsv], [0, 1], None, [50, 60], [0, 180, 0, 256])
            hist = cv2.normalize(hist, hist).flatten()
            
            if prev_hist is not None:
                diff = cv2.compareHist(prev_hist, hist, cv2.HISTCMP_BHATTACHARYYA)
                if diff > self.ANGLE_SWITCH_THRESHOLD:
                    time = frame_num / self.fps
                    boundaries.append(time)
            
            prev_hist = hist
        
        return boundaries
    
    def _cluster_angles(self, shots: List[Shot], update_progress: Callable) -> Tuple[List[AngleCluster], List[Shot]]:
        """Cluster shots into angle groups using visual similarity."""
        if not shots:
            return [], shots
        
        keyframes = []
        for i, shot in enumerate(shots):
            mid_time = (shot.start + shot.end) / 2
            frame_num = int(mid_time * self.fps)
            
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, frame_num)
            ret, frame = self.cap.read()
            
            if ret:
                small = cv2.resize(frame, self.KEYFRAME_SIZE)
                keyframes.append(small)
            else:
                keyframes.append(np.zeros((*self.KEYFRAME_SIZE, 3), dtype=np.uint8))
            
            if i % 20 == 0:
                update_progress("Angle clustering", int(i / len(shots) * 50))
        
        clusters = self._simple_visual_clustering(keyframes)
        
        angle_labels = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        angle_stats: Dict[str, Dict[str, Any]] = defaultdict(lambda: {"count": 0, "duration": 0.0, "keyframe": None})
        
        for i, shot in enumerate(shots):
            cluster_id = clusters[i]
            angle_id = angle_labels[cluster_id % len(angle_labels)]
            shot.angle_id = angle_id
            
            angle_stats[angle_id]["count"] += 1
            angle_stats[angle_id]["duration"] += (shot.end - shot.start)
            if angle_stats[angle_id]["keyframe"] is None:
                angle_stats[angle_id]["keyframe"] = keyframes[i]
            
            update_progress("Angle clustering", 50 + int(i / len(shots) * 50))
        
        angles = []
        for angle_id in sorted(angle_stats.keys()):
            stats = angle_stats[angle_id]
            angles.append(AngleCluster(
                angle_id=angle_id,
                shot_type="unknown",
                shot_count=stats["count"],
                total_duration=round(stats["duration"], 2),
                labels=[]
            ))
        
        print(f"  Clustered into {len(angles)} angle groups")
        return angles, shots
    
    def _simple_visual_clustering(self, keyframes: List[np.ndarray], max_clusters: int = 8) -> List[int]:
        """Simple visual clustering using color histogram similarity."""
        if not keyframes:
            return []
        
        if len(keyframes) == 1:
            return [0]
        
        histograms = []
        for kf in keyframes:
            hsv = cv2.cvtColor(kf, cv2.COLOR_BGR2HSV)
            hist = cv2.calcHist([hsv], [0, 1], None, [16, 16], [0, 180, 0, 256])
            hist = cv2.normalize(hist, hist).flatten()
            histograms.append(hist)
        
        clusters = [0]
        cluster_reps = [histograms[0]]
        
        for i in range(1, len(histograms)):
            hist = histograms[i]
            
            best_cluster = -1
            best_similarity = 0
            
            for c, rep in enumerate(cluster_reps):
                similarity = 1 - cv2.compareHist(hist, rep, cv2.HISTCMP_BHATTACHARYYA)
                if similarity > best_similarity and similarity > 0.7:
                    best_similarity = similarity
                    best_cluster = c
            
            if best_cluster >= 0:
                clusters.append(best_cluster)
            elif len(cluster_reps) < max_clusters:
                clusters.append(len(cluster_reps))
                cluster_reps.append(hist)
            else:
                best_cluster = 0
                best_similarity = 0
                for c, rep in enumerate(cluster_reps):
                    similarity = 1 - cv2.compareHist(hist, rep, cv2.HISTCMP_BHATTACHARYYA)
                    if similarity > best_similarity:
                        best_similarity = similarity
                        best_cluster = c
                clusters.append(best_cluster)
        
        return clusters
    
    def _label_shots(self, shots: List[Shot], update_progress: Callable) -> List[Shot]:
        """Label shot types (wide, closeup, screen_share) and layouts."""
        
        for i, shot in enumerate(shots):
            mid_time = (shot.start + shot.end) / 2
            frame_num = int(mid_time * self.fps)
            
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, frame_num)
            ret, frame = self.cap.read()
            
            if ret:
                shot.shot_type = self._classify_shot_type(frame)
                shot.layout_type = self._detect_layout(frame)
            
            if i % 20 == 0:
                update_progress("Shot labeling", int(i / len(shots) * 100))
        
        shot_type_counts = defaultdict(int)
        for shot in shots:
            shot_type_counts[shot.shot_type] += 1
        
        print(f"  Shot type distribution: {dict(shot_type_counts)}")
        return shots
    
    def _classify_shot_type(self, frame: np.ndarray) -> str:
        """Classify shot type based on visual features."""
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        h, w = gray.shape
        
        edges = cv2.Canny(gray, 50, 150)
        edge_density = np.sum(edges > 0) / (h * w)
        
        center_region = gray[h//4:3*h//4, w//4:3*w//4]
        center_var = np.var(center_region)
        
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        saturation = hsv[:, :, 1].mean()
        
        blue_ratio = np.mean(frame[:, :, 0]) / (np.mean(frame) + 1)
        
        if edge_density > 0.15 and saturation < 50:
            return ShotType.SCREEN_SHARE.value
        
        if center_var > 2000 and saturation > 30:
            return ShotType.CLOSEUP.value
        
        if edge_density < 0.05 and saturation < 40:
            return ShotType.SLIDE.value
        
        if center_var < 500:
            return ShotType.WIDE.value
        
        return ShotType.MEDIUM.value
    
    def _detect_layout(self, frame: np.ndarray) -> str:
        """Detect if frame has split-screen or PIP layout."""
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        h, w = gray.shape
        
        mid_v = gray[:, w//2-5:w//2+5]
        mid_h = gray[h//2-5:h//2+5, :]
        
        v_var = np.var(mid_v)
        h_var = np.var(mid_h)
        
        if v_var < 100:
            return LayoutType.SPLIT_VERTICAL.value
        
        if h_var < 100:
            return LayoutType.SPLIT_HORIZONTAL.value
        
        corners = [
            gray[:h//4, :w//4],
            gray[:h//4, 3*w//4:],
            gray[3*h//4:, :w//4],
            gray[3*h//4:, 3*w//4:]
        ]
        
        corner_vars = [float(np.var(c)) for c in corners]
        if min(corner_vars) < 50 and max(corner_vars) > 500:
            return LayoutType.PIP.value
        
        return LayoutType.SINGLE.value
    
    def _classify_footage(self, shots: List[Shot], angles: List[AngleCluster]) -> FootageDetection:
        """Classify video footage type based on detected shots and angles."""
        
        if not shots:
            return FootageDetection(
                detected_type=FootageType.UNKNOWN.value,
                confidence=0.0,
                signals={}
            )
        
        total_duration = sum(s.end - s.start for s in shots)
        avg_shot_length = total_duration / len(shots) if shots else 0
        
        shot_types = [s.shot_type for s in shots]
        layout_types = [s.layout_type for s in shots]
        
        screen_share_count = sum(1 for t in shot_types if t == ShotType.SCREEN_SHARE.value)
        slide_count = sum(1 for t in shot_types if t == ShotType.SLIDE.value)
        split_count = sum(1 for l in layout_types if l in [LayoutType.SPLIT_HORIZONTAL.value, LayoutType.SPLIT_VERTICAL.value])
        pip_count = sum(1 for l in layout_types if l == LayoutType.PIP.value)
        
        screen_share_ratio = screen_share_count / len(shots) if shots else 0
        slide_ratio = slide_count / len(shots) if shots else 0
        split_ratio = split_count / len(shots) if shots else 0
        pip_ratio = pip_count / len(shots) if shots else 0
        
        angle_count = len(angles)
        
        signals = {
            "avgShotLengthSec": round(avg_shot_length, 2),
            "angleClusters": angle_count,
            "totalShots": len(shots),
            "screenShareRatio": round(screen_share_ratio, 2),
            "slideRatio": round(slide_ratio, 2),
            "splitRatio": round(split_ratio, 2),
            "pipRatio": round(pip_ratio, 2),
            "screenShareDetected": screen_share_ratio > 0.1
        }
        
        candidates = []
        
        if split_ratio > 0.4:
            candidates.append((FootageType.SPLIT_SCREEN.value, 0.7 + split_ratio * 0.3))
        
        if screen_share_ratio > 0.5:
            candidates.append((FootageType.SCREEN_SHARE_DOMINANT.value, 0.7 + screen_share_ratio * 0.3))
        
        if slide_ratio > 0.6:
            candidates.append((FootageType.SLIDES.value, 0.7 + slide_ratio * 0.3))
        
        if angle_count >= 2 and avg_shot_length < 8:
            confidence = min(0.95, 0.6 + (angle_count * 0.1) + (1 / max(avg_shot_length, 1)) * 0.2)
            candidates.append((FootageType.MULTI_CAM_EDITED.value, confidence))
        
        if angle_count == 1 and avg_shot_length > 15:
            candidates.append((FootageType.SINGLE_CAM.value, 0.85))
        
        if screen_share_ratio > 0.3 and avg_shot_length < 5:
            candidates.append((FootageType.GAMING.value, 0.6))
        
        if not candidates:
            if angle_count == 1:
                candidates.append((FootageType.SINGLE_CAM.value, 0.7))
            else:
                candidates.append((FootageType.MIXED.value, 0.5))
        
        candidates.sort(key=lambda x: -x[1])
        best_type, best_confidence = candidates[0]
        
        if len(candidates) > 1 and candidates[1][1] > best_confidence * 0.9:
            best_confidence = min(best_confidence, 0.75)
        
        return FootageDetection(
            detected_type=best_type,
            confidence=round(best_confidence, 2),
            signals=signals
        )
