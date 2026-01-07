"""
Smart VFX Service
Universal AI-driven visual effects system that works across all content types.
Combines multiple signal sources into an Event Graph for intelligent effect application.
"""

import os
import subprocess
import uuid
import json
from typing import Dict, List, Optional, Any, Tuple
from dataclasses import dataclass, asdict, field
from enum import Enum
import numpy as np
from services.security_utils import run_ffmpeg


class EventType(Enum):
    BEAT = "beat"
    DROP = "drop"
    PEAK = "peak"
    SPEECH_EMPHASIS = "speech_emphasis"
    MOTION_SPIKE = "motion_spike"
    FACE_REACTION = "face_reaction"
    SCENE_CUT = "scene_cut"
    HIGHLIGHT_MOMENT = "highlight_moment"


class EffectCategory(Enum):
    FOCUS = "focus"
    ENERGY = "energy"
    MOTION = "motion"
    ATMOSPHERE = "atmosphere"
    OVERLAY = "overlay"


def _to_json_safe(val):
    """Convert numpy types to JSON-safe Python types."""
    if hasattr(val, 'item'):
        return val.item()
    if isinstance(val, dict):
        return {k: _to_json_safe(v) for k, v in val.items()}
    if isinstance(val, list):
        return [_to_json_safe(v) for v in val]
    return val


@dataclass
class VFXEvent:
    """A detected moment that can trigger visual effects."""
    time: float
    duration: float
    event_type: EventType
    intensity: float
    confidence: float
    metadata: Dict[str, Any] = field(default_factory=dict)
    
    def to_dict(self):
        return {
            'time': _to_json_safe(self.time),
            'duration': _to_json_safe(self.duration),
            'event_type': self.event_type.value,
            'intensity': _to_json_safe(self.intensity),
            'confidence': _to_json_safe(self.confidence),
            'metadata': _to_json_safe(self.metadata)
        }


@dataclass
class EffectDirective:
    """An effect to apply at a specific time."""
    effect_name: str
    category: EffectCategory
    start_time: float
    end_time: float
    intensity: float
    params: Dict[str, Any] = field(default_factory=dict)
    anchor: Optional[str] = None
    
    def to_dict(self):
        return {
            'effect_name': self.effect_name,
            'category': self.category.value,
            'start_time': _to_json_safe(self.start_time),
            'end_time': _to_json_safe(self.end_time),
            'intensity': _to_json_safe(self.intensity),
            'params': _to_json_safe(self.params),
            'anchor': self.anchor
        }


@dataclass
class EventGraph:
    """Complete analysis of a video's effect-worthy moments."""
    video_id: int
    duration: float
    events: List[VFXEvent]
    tempo: Optional[float] = None
    mood: Optional[str] = None
    content_type: Optional[str] = None
    
    def to_dict(self):
        return {
            'video_id': self.video_id,
            'duration': _to_json_safe(self.duration),
            'events': [e.to_dict() for e in self.events],
            'tempo': _to_json_safe(self.tempo),
            'mood': self.mood,
            'content_type': self.content_type
        }
    
    def get_events_in_range(self, start: float, end: float) -> List[VFXEvent]:
        return [e for e in self.events if start <= e.time <= end]
    
    def get_events_by_type(self, event_type: EventType) -> List[VFXEvent]:
        return [e for e in self.events if e.event_type == event_type]


class SignalFusionLayer:
    """
    Combines multiple detection signals into a unified Event Graph.
    Sources: audio beats, motion, faces, scene cuts, speech.
    """
    
    def __init__(self):
        self._cv2 = None
        self._librosa = None
        self._mediapipe = None
    
    def _load_cv2(self):
        if self._cv2 is None:
            try:
                import cv2
                self._cv2 = cv2
            except ImportError:
                self._cv2 = False
        return self._cv2 if self._cv2 else None
    
    def _load_librosa(self):
        if self._librosa is None:
            try:
                import librosa
                self._librosa = librosa
            except ImportError:
                self._librosa = False
        return self._librosa if self._librosa else None
    
    def analyze_video(self, video_path: str, video_id: int = 0) -> EventGraph:
        """
        Perform full signal fusion analysis on a video.
        Returns an EventGraph with all detected events.
        """
        events = []
        duration = self._get_video_duration(video_path)
        tempo = None
        mood = None
        
        audio_events, tempo, mood = self._analyze_audio_signals(video_path)
        events.extend(audio_events)
        
        motion_events = self._analyze_motion(video_path)
        events.extend(motion_events)
        
        face_events = self._analyze_faces(video_path)
        events.extend(face_events)
        
        scene_events = self._detect_scene_cuts(video_path)
        events.extend(scene_events)
        
        events.sort(key=lambda e: e.time)
        
        return EventGraph(
            video_id=video_id,
            duration=duration,
            events=events,
            tempo=tempo,
            mood=mood,
            content_type=self._detect_content_type(events, tempo)
        )
    
    def _get_video_duration(self, video_path: str) -> float:
        """Get video duration using ffprobe."""
        cmd = [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            video_path
        ]
        try:
            result = run_ffmpeg(cmd, timeout=30, context="probe_video")
            return float(result.stdout.strip())
        except:
            return 60.0
    
    def _analyze_audio_signals(self, video_path: str) -> Tuple[List[VFXEvent], Optional[float], Optional[str]]:
        """Extract beat, peak, and drop events from audio."""
        events = []
        tempo = None
        mood = None
        
        from services.beat_detector import BeatDetector
        
        detector = BeatDetector()
        audio_path = detector.extract_audio_from_video(video_path)
        
        if not audio_path:
            return events, tempo, mood
        
        try:
            analysis = detector.analyze_audio(audio_path)
            
            if analysis:
                tempo = analysis.tempo
                mood = analysis.mood
                
                for beat in analysis.beats:
                    events.append(VFXEvent(
                        time=beat.time,
                        duration=0.1,
                        event_type=EventType.BEAT,
                        intensity=beat.strength,
                        confidence=0.9,
                        metadata={'tempo': tempo}
                    ))
                
                for peak in analysis.energy_peaks:
                    events.append(VFXEvent(
                        time=peak.time,
                        duration=0.2,
                        event_type=EventType.PEAK,
                        intensity=peak.strength,
                        confidence=0.85,
                        metadata={'type': 'energy'}
                    ))
                
                for drop in analysis.drops:
                    events.append(VFXEvent(
                        time=drop.time,
                        duration=0.5,
                        event_type=EventType.DROP,
                        intensity=drop.strength,
                        confidence=0.8,
                        metadata={'type': 'drop'}
                    ))
        except Exception as e:
            print(f"[SmartVFX] Audio analysis failed: {e}")
        finally:
            if audio_path and os.path.exists(audio_path):
                os.remove(audio_path)
        
        return events, tempo, mood
    
    def _analyze_motion(self, video_path: str, sample_rate: int = 5) -> List[VFXEvent]:
        """Detect high-motion moments using frame differencing."""
        events = []
        cv2 = self._load_cv2()
        
        if cv2 is None:
            return events
        
        try:
            cap = cv2.VideoCapture(video_path)
            fps = cap.get(cv2.CAP_PROP_FPS) or 30
            frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            
            prev_gray = None
            motion_scores = []
            timestamps = []
            
            frame_idx = 0
            while cap.isOpened():
                ret, frame = cap.read()
                if not ret:
                    break
                
                if frame_idx % sample_rate == 0:
                    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                    gray = cv2.resize(gray, (320, 180))
                    
                    if prev_gray is not None:
                        diff = cv2.absdiff(gray, prev_gray)
                        motion = np.mean(diff) / 255.0
                        motion_scores.append(motion)
                        timestamps.append(frame_idx / fps)
                    
                    prev_gray = gray
                
                frame_idx += 1
            
            cap.release()
            
            if motion_scores:
                motion_array = np.array(motion_scores)
                threshold = np.percentile(motion_array, 85)
                
                for i, (score, time) in enumerate(zip(motion_scores, timestamps)):
                    if score > threshold:
                        events.append(VFXEvent(
                            time=time,
                            duration=sample_rate / fps,
                            event_type=EventType.MOTION_SPIKE,
                            intensity=min(score / threshold, 1.0),
                            confidence=0.75,
                            metadata={'motion_score': float(score)}
                        ))
        
        except Exception as e:
            print(f"[SmartVFX] Motion analysis failed: {e}")
        
        return events
    
    def _analyze_faces(self, video_path: str, sample_rate: int = 10) -> List[VFXEvent]:
        """Detect face presence and reactions using MediaPipe."""
        events = []
        cv2 = self._load_cv2()
        
        if cv2 is None:
            return events
        
        try:
            try:
                from mediapipe.python.solutions import face_detection as mp_face
            except ImportError:
                try:
                    import mediapipe as mp
                    mp_face = mp.solutions.face_detection
                except AttributeError:
                    return events
            
            cap = cv2.VideoCapture(video_path)
            fps = cap.get(cv2.CAP_PROP_FPS) or 30
            
            with mp_face.FaceDetection(min_detection_confidence=0.5) as face_detection:
                frame_idx = 0
                prev_face_count = 0
                face_appeared_time = None
                
                while cap.isOpened():
                    ret, frame = cap.read()
                    if not ret:
                        break
                    
                    if frame_idx % sample_rate == 0:
                        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                        results = face_detection.process(rgb)
                        
                        current_faces = len(results.detections) if results.detections else 0
                        current_time = frame_idx / fps
                        
                        if current_faces > prev_face_count and current_faces > 0:
                            face_appeared_time = current_time
                            
                            if results.detections:
                                det = results.detections[0]
                                bbox = det.location_data.relative_bounding_box
                                events.append(VFXEvent(
                                    time=current_time,
                                    duration=0.5,
                                    event_type=EventType.FACE_REACTION,
                                    intensity=det.score[0] if det.score else 0.8,
                                    confidence=det.score[0] if det.score else 0.7,
                                    metadata={
                                        'face_count': current_faces,
                                        'bbox': {
                                            'x': bbox.xmin,
                                            'y': bbox.ymin,
                                            'w': bbox.width,
                                            'h': bbox.height
                                        }
                                    }
                                ))
                        
                        prev_face_count = current_faces
                    
                    frame_idx += 1
            
            cap.release()
        
        except Exception as e:
            print(f"[SmartVFX] Face analysis failed: {e}")
        
        return events
    
    def _detect_scene_cuts(self, video_path: str) -> List[VFXEvent]:
        """Detect scene cuts/transitions using histogram comparison."""
        events = []
        cv2 = self._load_cv2()
        
        if cv2 is None:
            return events
        
        try:
            cap = cv2.VideoCapture(video_path)
            fps = cap.get(cv2.CAP_PROP_FPS) or 30
            
            prev_hist = None
            frame_idx = 0
            
            while cap.isOpened():
                ret, frame = cap.read()
                if not ret:
                    break
                
                if frame_idx % 3 == 0:
                    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
                    hist = cv2.calcHist([hsv], [0, 1], None, [50, 60], [0, 180, 0, 256])
                    cv2.normalize(hist, hist)
                    
                    if prev_hist is not None:
                        similarity = cv2.compareHist(prev_hist, hist, cv2.HISTCMP_CORREL)
                        
                        if similarity < 0.3:
                            events.append(VFXEvent(
                                time=frame_idx / fps,
                                duration=0.1,
                                event_type=EventType.SCENE_CUT,
                                intensity=1.0 - similarity,
                                confidence=0.85,
                                metadata={'similarity': float(similarity)}
                            ))
                    
                    prev_hist = hist.copy()
                
                frame_idx += 1
            
            cap.release()
        
        except Exception as e:
            print(f"[SmartVFX] Scene cut detection failed: {e}")
        
        return events
    
    def _detect_content_type(self, events: List[VFXEvent], tempo: Optional[float]) -> str:
        """Classify content type based on detected signals."""
        face_events = [e for e in events if e.event_type == EventType.FACE_REACTION]
        motion_events = [e for e in events if e.event_type == EventType.MOTION_SPIKE]
        beat_events = [e for e in events if e.event_type == EventType.BEAT]
        
        face_ratio = len(face_events) / max(len(events), 1)
        motion_ratio = len(motion_events) / max(len(events), 1)
        
        if face_ratio > 0.3 and motion_ratio < 0.2:
            return "talking_head"
        elif tempo and tempo > 100 and len(beat_events) > 10:
            return "music"
        elif motion_ratio > 0.4:
            return "action"
        elif len(beat_events) < 5 and face_ratio < 0.1:
            return "ambient"
        else:
            return "mixed"


class EffectMapper:
    """
    Maps Event Graph events to visual effect directives.
    Uses rules-based logic with intensity modulation.
    """
    
    EFFECT_TEMPLATES = {
        EventType.BEAT: [
            {'name': 'zoom_pulse', 'category': EffectCategory.FOCUS, 'base_intensity': 0.5},
            {'name': 'flash', 'category': EffectCategory.ENERGY, 'base_intensity': 0.3},
        ],
        EventType.DROP: [
            {'name': 'impact_flash', 'category': EffectCategory.ENERGY, 'base_intensity': 0.8},
            {'name': 'shake', 'category': EffectCategory.MOTION, 'base_intensity': 0.6},
            {'name': 'color_surge', 'category': EffectCategory.ATMOSPHERE, 'base_intensity': 0.7},
        ],
        EventType.PEAK: [
            {'name': 'glow', 'category': EffectCategory.ENERGY, 'base_intensity': 0.5},
            {'name': 'saturation_boost', 'category': EffectCategory.ATMOSPHERE, 'base_intensity': 0.4},
        ],
        EventType.MOTION_SPIKE: [
            {'name': 'speed_lines', 'category': EffectCategory.MOTION, 'base_intensity': 0.6},
            {'name': 'motion_blur', 'category': EffectCategory.MOTION, 'base_intensity': 0.4},
        ],
        EventType.FACE_REACTION: [
            {'name': 'spotlight', 'category': EffectCategory.FOCUS, 'base_intensity': 0.5},
            {'name': 'face_glow', 'category': EffectCategory.OVERLAY, 'base_intensity': 0.4},
        ],
        EventType.SCENE_CUT: [
            {'name': 'transition_flash', 'category': EffectCategory.ENERGY, 'base_intensity': 0.3},
        ],
        EventType.HIGHLIGHT_MOMENT: [
            {'name': 'epic_zoom', 'category': EffectCategory.FOCUS, 'base_intensity': 0.7},
            {'name': 'energy_aura', 'category': EffectCategory.OVERLAY, 'base_intensity': 0.6},
            {'name': 'impact_shake', 'category': EffectCategory.MOTION, 'base_intensity': 0.5},
        ],
    }
    
    CONTENT_TYPE_MODIFIERS = {
        'talking_head': {
            EffectCategory.FOCUS: 1.2,
            EffectCategory.ENERGY: 0.5,
            EffectCategory.MOTION: 0.3,
            EffectCategory.ATMOSPHERE: 1.0,
            EffectCategory.OVERLAY: 0.8,
        },
        'music': {
            EffectCategory.FOCUS: 0.8,
            EffectCategory.ENERGY: 1.3,
            EffectCategory.MOTION: 1.0,
            EffectCategory.ATMOSPHERE: 1.2,
            EffectCategory.OVERLAY: 1.0,
        },
        'action': {
            EffectCategory.FOCUS: 0.7,
            EffectCategory.ENERGY: 1.2,
            EffectCategory.MOTION: 1.4,
            EffectCategory.ATMOSPHERE: 0.8,
            EffectCategory.OVERLAY: 1.1,
        },
        'ambient': {
            EffectCategory.FOCUS: 0.5,
            EffectCategory.ENERGY: 0.3,
            EffectCategory.MOTION: 0.2,
            EffectCategory.ATMOSPHERE: 1.5,
            EffectCategory.OVERLAY: 0.4,
        },
        'mixed': {
            EffectCategory.FOCUS: 1.0,
            EffectCategory.ENERGY: 1.0,
            EffectCategory.MOTION: 1.0,
            EffectCategory.ATMOSPHERE: 1.0,
            EffectCategory.OVERLAY: 1.0,
        },
    }
    
    def __init__(self, effect_budget: int = 30):
        self.effect_budget = effect_budget
    
    def generate_directives(
        self,
        event_graph: EventGraph,
        enabled_categories: Optional[List[EffectCategory]] = None
    ) -> List[EffectDirective]:
        """
        Generate effect directives from an Event Graph.
        Respects effect budget and content-type modifiers.
        """
        directives = []
        enabled = enabled_categories or list(EffectCategory)
        content_type = event_graph.content_type or 'mixed'
        modifiers = self.CONTENT_TYPE_MODIFIERS.get(content_type, self.CONTENT_TYPE_MODIFIERS['mixed'])
        
        high_confidence_events = [e for e in event_graph.events if e.confidence >= 0.7]
        high_confidence_events.sort(key=lambda e: e.intensity * e.confidence, reverse=True)
        
        events_to_process = high_confidence_events[:self.effect_budget * 2]
        
        for event in events_to_process:
            templates = self.EFFECT_TEMPLATES.get(event.event_type, [])
            
            for template in templates:
                if template['category'] not in enabled:
                    continue
                
                modifier = modifiers.get(template['category'], 1.0)
                final_intensity = template['base_intensity'] * event.intensity * modifier
                
                if final_intensity < 0.2:
                    continue
                
                directive = EffectDirective(
                    effect_name=template['name'],
                    category=template['category'],
                    start_time=event.time,
                    end_time=event.time + event.duration,
                    intensity=min(final_intensity, 1.0),
                    params=event.metadata.copy(),
                    anchor='face' if event.event_type == EventType.FACE_REACTION else None
                )
                directives.append(directive)
        
        directives.sort(key=lambda d: d.start_time)
        
        return directives[:self.effect_budget]


class SmartVFXService:
    """
    Main service for universal smart VFX.
    Combines signal fusion, effect mapping, and rendering orchestration.
    """
    
    def __init__(self):
        self.signal_fusion = SignalFusionLayer()
        self.effect_mapper = EffectMapper()
    
    def analyze_clip(self, video_path: str, clip_id: int = 0) -> Dict[str, Any]:
        """
        Analyze a clip and generate smart VFX recommendations.
        
        Returns:
            Dictionary with event_graph and suggested_effects
        """
        print(f"[SmartVFX] Analyzing clip: {video_path}")
        
        event_graph = self.signal_fusion.analyze_video(video_path, clip_id)
        print(f"[SmartVFX] Found {len(event_graph.events)} events, content type: {event_graph.content_type}")
        
        directives = self.effect_mapper.generate_directives(event_graph)
        print(f"[SmartVFX] Generated {len(directives)} effect directives")
        
        return {
            'success': True,
            'event_graph': event_graph.to_dict(),
            'suggested_effects': [d.to_dict() for d in directives],
            'content_type': event_graph.content_type,
            'tempo': event_graph.tempo,
            'mood': event_graph.mood
        }
    
    def get_effect_summary(self, directives: List[EffectDirective]) -> Dict[str, int]:
        """Get a summary of effects by category."""
        summary = {}
        for d in directives:
            cat = d.category.value
            summary[cat] = summary.get(cat, 0) + 1
        return summary
