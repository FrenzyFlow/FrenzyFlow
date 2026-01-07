"""
Data Contracts for Clip Pipeline

These schemas define the JSON structure for pipeline artifacts:
- timeline.json: Raw events from perception layer
- concepts.json: LCM-style semantic chunks
- candidates_scored.json: LBC-classified and scored candidates

All workers read/write these formats to ensure deterministic processing.
"""

from dataclasses import dataclass, field, asdict
from typing import List, Optional, Dict, Any
from enum import Enum
import json


class EventType(str, Enum):
    WORD = "word"
    SPEAKER_CHANGE = "speaker_change"
    SCENE_BOUNDARY = "scene_boundary"
    OCR_TEXT = "ocr_text"
    AUDIO_SPIKE = "audio_spike"
    MOTION_SPIKE = "motion_spike"
    SILENCE = "silence"


class ConceptLabel(str, Enum):
    PROBLEM_SETUP = "problem_setup"
    TWIST = "twist"
    PAYOFF = "payoff"
    DEMO = "demo"
    HOT_TAKE = "hot_take"
    RANT = "rant"
    TUTORIAL = "tutorial"
    INTRO = "intro"
    OUTRO = "outro"
    REACTION = "reaction"
    STORY = "story"
    EXPLANATION = "explanation"


class ClarityGrade(str, Enum):
    A = "A"
    B = "B"
    C = "C"


class Platform(str, Enum):
    TIKTOK = "tiktok"
    REELS = "reels"
    SHORTS = "shorts"
    YOUTUBE = "youtube"


class ShotType(str, Enum):
    """Camera shot types for multi-cam detection"""
    WIDE = "wide"
    CLOSEUP = "closeup"
    MEDIUM = "medium"
    SCREEN_SHARE = "screen_share"
    SLIDE = "slide"
    BROLL = "broll"
    UNKNOWN = "unknown"


class LayoutType(str, Enum):
    """Video layout types for split-screen detection"""
    SINGLE = "single"
    SPLIT_HORIZONTAL = "split_horizontal"
    SPLIT_VERTICAL = "split_vertical"
    PIP = "pip"
    GRID = "grid"
    UNKNOWN = "unknown"


class FootageType(str, Enum):
    """Auto-detected video footage types"""
    SINGLE_CAM = "single_cam"
    MULTI_CAM_EDITED = "multi_cam_edited"
    SPLIT_SCREEN = "split_screen"
    SCREEN_SHARE_DOMINANT = "screen_share_dominant"
    GAMING = "gaming"
    SLIDES = "slides"
    VERTICAL_SOCIAL = "vertical_social"
    MIXED = "mixed"
    UNKNOWN = "unknown"


@dataclass
class FootageDetection:
    """Result of automatic footage type classification"""
    detected_type: str
    confidence: float
    signals: Dict[str, Any] = field(default_factory=dict)
    
    def to_dict(self) -> Dict:
        return {
            "detectedType": self.detected_type,
            "confidence": round(self.confidence, 2),
            "signals": self.signals
        }
    
    def save(self, path: str):
        with open(path, 'w') as f:
            json.dump(self.to_dict(), f, indent=2)
    
    @classmethod
    def load(cls, path: str) -> 'FootageDetection':
        with open(path, 'r') as f:
            data = json.load(f)
        return cls(
            detected_type=data.get('detectedType', 'unknown'),
            confidence=data.get('confidence', 0.0),
            signals=data.get('signals', {})
        )


@dataclass
class WordEvent:
    start: float
    end: float
    word: str
    confidence: float = 1.0
    speaker_id: Optional[str] = None


@dataclass
class SpeakerSegment:
    start: float
    end: float
    speaker_id: str
    confidence: float = 1.0


@dataclass 
class SceneBoundary:
    time: float
    confidence: float = 1.0
    scene_type: str = "cut"


@dataclass
class OCREvent:
    start: float
    end: float
    text: str
    confidence: float = 1.0
    bounding_box: Optional[Dict[str, float]] = None


@dataclass
class AudioEnergy:
    time: float
    energy: float
    is_spike: bool = False


@dataclass
class MotionStats:
    time: float
    magnitude: float
    is_spike: bool = False


@dataclass
class Shot:
    """Individual shot/segment in multi-camera video"""
    shot_id: str
    start: float
    end: float
    angle_id: str
    shot_type: str = "unknown"
    layout_type: str = "single"
    speaker_on_screen_confidence: float = 0.0
    keyframe_path: Optional[str] = None
    visual_hash: Optional[str] = None


@dataclass
class AngleCluster:
    """Cluster of shots from the same camera angle"""
    angle_id: str
    shot_type: str
    representative_frame: Optional[str] = None
    shot_count: int = 0
    total_duration: float = 0.0
    labels: List[str] = field(default_factory=list)


@dataclass
class ShotsJSON:
    """
    shots.json schema - Output of angle_worker (Perception Layer)
    
    Contains shot boundaries with angle assignments:
    - Shot start/end times aligned to visual cuts
    - Angle cluster assignments
    - Shot type labels (wide, closeup, screen_share)
    - Layout detection for split-screen
    """
    video_id: int
    total_shots: int
    is_multicam: bool = False
    shots: List[Shot] = field(default_factory=list)
    
    def to_dict(self) -> Dict:
        return {
            "video_id": self.video_id,
            "total_shots": self.total_shots,
            "is_multicam": self.is_multicam,
            "shots": [asdict(s) for s in self.shots]
        }
    
    def save(self, path: str):
        with open(path, 'w') as f:
            json.dump(self.to_dict(), f, indent=2)
    
    @classmethod
    def load(cls, path: str) -> 'ShotsJSON':
        with open(path, 'r') as f:
            data = json.load(f)
        
        shots = [Shot(**s) for s in data.get('shots', [])]
        return cls(
            video_id=data['video_id'],
            total_shots=data['total_shots'],
            is_multicam=data.get('is_multicam', False),
            shots=shots
        )


@dataclass
class AnglesJSON:
    """
    angles.json schema - Output of angle_worker (Perception Layer)
    
    Contains angle cluster information:
    - Clustered camera angles (A, B, C...)
    - Representative keyframes per angle
    - Shot type labels per angle
    """
    video_id: int
    total_angles: int
    angles: List[AngleCluster] = field(default_factory=list)
    
    def to_dict(self) -> Dict:
        return {
            "video_id": self.video_id,
            "total_angles": self.total_angles,
            "angles": [asdict(a) for a in self.angles]
        }
    
    def save(self, path: str):
        with open(path, 'w') as f:
            json.dump(self.to_dict(), f, indent=2)
    
    @classmethod
    def load(cls, path: str) -> 'AnglesJSON':
        with open(path, 'r') as f:
            data = json.load(f)
        
        angles = [AngleCluster(**a) for a in data.get('angles', [])]
        return cls(
            video_id=data['video_id'],
            total_angles=data['total_angles'],
            angles=angles
        )


@dataclass
class TimelineJSON:
    """
    timeline.json schema - Output of timeline_worker (Perception Layer)
    
    Contains all raw events extracted from the video:
    - Word-level transcript with timestamps
    - Speaker diarization segments
    - Scene boundaries
    - OCR text events
    - Audio energy envelope
    - Motion statistics
    """
    video_id: int
    duration: float
    words: List[WordEvent] = field(default_factory=list)
    speakers: List[SpeakerSegment] = field(default_factory=list)
    scenes: List[SceneBoundary] = field(default_factory=list)
    ocr_events: List[OCREvent] = field(default_factory=list)
    audio_energy: List[AudioEnergy] = field(default_factory=list)
    motion_stats: List[MotionStats] = field(default_factory=list)
    
    def to_dict(self) -> Dict:
        return {
            "video_id": self.video_id,
            "duration": self.duration,
            "words": [asdict(w) for w in self.words],
            "speakers": [asdict(s) for s in self.speakers],
            "scenes": [asdict(s) for s in self.scenes],
            "ocr_events": [asdict(o) for o in self.ocr_events],
            "audio_energy": [asdict(a) for a in self.audio_energy],
            "motion_stats": [asdict(m) for m in self.motion_stats]
        }
    
    def save(self, path: str):
        with open(path, 'w') as f:
            json.dump(self.to_dict(), f, indent=2)
    
    @classmethod
    def load(cls, path: str) -> 'TimelineJSON':
        with open(path, 'r') as f:
            data = json.load(f)
        
        return cls(
            video_id=data['video_id'],
            duration=data['duration'],
            words=[WordEvent(**w) for w in data.get('words', [])],
            speakers=[SpeakerSegment(**s) for s in data.get('speakers', [])],
            scenes=[SceneBoundary(**s) for s in data.get('scenes', [])],
            ocr_events=[OCREvent(**o) for o in data.get('ocr_events', [])],
            audio_energy=[AudioEnergy(**a) for a in data.get('audio_energy', [])],
            motion_stats=[MotionStats(**m) for m in data.get('motion_stats', [])]
        )


@dataclass
class BrollSlot:
    time: float
    duration: float
    query: str
    reason: str = ""


@dataclass
class ConceptChunkJSON:
    """Individual concept chunk in concepts.json"""
    concept_id: str
    start: float
    end: float
    concept_label: str
    concept_summary: str
    intent_tags: List[str] = field(default_factory=list)
    importance: float = 0.5
    entities: List[str] = field(default_factory=list)
    broll_slots: List[BrollSlot] = field(default_factory=list)
    primary_speaker: Optional[str] = None


@dataclass
class ConceptsJSON:
    """
    concepts.json schema - Output of concept_worker (Understanding Layer / LCM-style)
    
    Contains semantic chunks that describe the video's structure:
    - Concept labels (problem_setup, twist, payoff, demo, etc.)
    - Intent tags (educational, emotional, controversial)
    - Importance scores
    - B-roll slot markers
    """
    video_id: int
    total_concepts: int
    concepts: List[ConceptChunkJSON] = field(default_factory=list)
    
    def to_dict(self) -> Dict:
        return {
            "video_id": self.video_id,
            "total_concepts": self.total_concepts,
            "concepts": [
                {
                    "concept_id": c.concept_id,
                    "start": c.start,
                    "end": c.end,
                    "concept_label": c.concept_label,
                    "concept_summary": c.concept_summary,
                    "intent_tags": c.intent_tags,
                    "importance": c.importance,
                    "entities": c.entities,
                    "broll_slots": [asdict(b) for b in c.broll_slots],
                    "primary_speaker": c.primary_speaker
                }
                for c in self.concepts
            ]
        }
    
    def save(self, path: str):
        with open(path, 'w') as f:
            json.dump(self.to_dict(), f, indent=2)
    
    @classmethod
    def load(cls, path: str) -> 'ConceptsJSON':
        with open(path, 'r') as f:
            data = json.load(f)
        
        concepts = []
        for c in data.get('concepts', []):
            broll_slots = [BrollSlot(**b) for b in c.get('broll_slots', [])]
            concepts.append(ConceptChunkJSON(
                concept_id=c['concept_id'],
                start=c['start'],
                end=c['end'],
                concept_label=c['concept_label'],
                concept_summary=c.get('concept_summary', ''),
                intent_tags=c.get('intent_tags', []),
                importance=c.get('importance', 0.5),
                entities=c.get('entities', []),
                broll_slots=broll_slots,
                primary_speaker=c.get('primary_speaker')
            ))
        
        return cls(
            video_id=data['video_id'],
            total_concepts=data['total_concepts'],
            concepts=concepts
        )


@dataclass
class CandidateFeatures:
    """Raw features computed from timeline events"""
    hook_phrases: float = 0.0
    speaker_changes: float = 0.0
    scene_changes: float = 0.0
    audio_energy: float = 0.0
    motion: float = 0.0
    word_count: float = 0.0
    asr_confidence: float = 0.0
    ocr_events: float = 0.0
    angle_switch_count: int = 0
    screen_share_present: bool = False
    visual_continuity_score: float = 1.0
    dominant_angle_id: Optional[str] = None
    dominant_shot_type: Optional[str] = None


@dataclass
class CandidateLabels:
    """LBC-style classification labels"""
    is_hook: Optional[bool] = None
    has_payoff: Optional[bool] = None
    clarity_grade: Optional[str] = None
    needs_broll: Optional[bool] = None
    platform_fit: Optional[str] = None
    emotion: Optional[str] = None
    content_type: Optional[str] = None


@dataclass
class CandidateScores:
    """Normalized scores (0-1 scale)"""
    hook: float = 0.0
    payoff: float = 0.0
    clarity: float = 0.0
    visual_change: float = 0.0
    emotion: float = 0.0
    subtitle_readability: float = 0.0
    visual_continuity: float = 1.0


@dataclass
class ClipDetailedMetrics:
    """Detailed metrics shown to user for transparency"""
    hook_strength: float = 0.0
    energy_score: float = 0.0
    caption_coverage_pct: float = 100.0
    speech_density_pct: float = 0.0
    caption_sync_passed: bool = True
    quality_grade: str = "B"


@dataclass
class ClipCandidateJSON:
    """Individual candidate in candidates_scored.json"""
    candidate_id: str
    start: float
    end: float
    duration: float
    source_type: str
    source_concept_id: Optional[str] = None
    transcript: str = ""
    features: CandidateFeatures = field(default_factory=CandidateFeatures)
    labels: CandidateLabels = field(default_factory=CandidateLabels)
    scores: CandidateScores = field(default_factory=CandidateScores)
    final_score: float = 0.0
    rank: Optional[int] = None
    is_selected: bool = False
    is_pinned: bool = False
    is_banned: bool = False
    reason_tags: List[str] = field(default_factory=list)
    detailed_metrics: ClipDetailedMetrics = field(default_factory=ClipDetailedMetrics)
    rank_explanation: str = ""


@dataclass
class CandidatesScoredJSON:
    """
    candidates_scored.json schema - Output of classify_worker + ranker (Decision Layer / LBC-style)
    
    Contains all clip candidates with:
    - Raw features from timeline
    - LBC classification labels (is_hook, has_payoff, clarity_grade, etc.)
    - Normalized scores for each dimension
    - Final composite score and ranking
    """
    video_id: int
    total_candidates: int
    scoring_formula: Dict[str, float] = field(default_factory=lambda: {
        "hook": 0.30,
        "payoff": 0.20,
        "clarity": 0.15,
        "visual_change": 0.15,
        "emotion": 0.10,
        "subtitle_readability": 0.10
    })
    candidates: List[ClipCandidateJSON] = field(default_factory=list)
    
    def to_dict(self) -> Dict:
        return {
            "video_id": self.video_id,
            "total_candidates": self.total_candidates,
            "scoring_formula": self.scoring_formula,
            "candidates": [
                {
                    "candidate_id": c.candidate_id,
                    "start": c.start,
                    "end": c.end,
                    "duration": c.duration,
                    "source_type": c.source_type,
                    "source_concept_id": c.source_concept_id,
                    "transcript": c.transcript,
                    "features": asdict(c.features),
                    "labels": asdict(c.labels),
                    "scores": asdict(c.scores),
                    "final_score": c.final_score,
                    "rank": c.rank,
                    "is_selected": c.is_selected,
                    "is_pinned": c.is_pinned,
                    "is_banned": c.is_banned,
                    "reason_tags": c.reason_tags,
                    "detailed_metrics": asdict(c.detailed_metrics),
                    "rank_explanation": c.rank_explanation
                }
                for c in self.candidates
            ]
        }
    
    def save(self, path: str):
        with open(path, 'w') as f:
            json.dump(self.to_dict(), f, indent=2)
    
    @classmethod
    def load(cls, path: str) -> 'CandidatesScoredJSON':
        with open(path, 'r') as f:
            data = json.load(f)
        
        candidates = []
        for c in data.get('candidates', []):
            candidates.append(ClipCandidateJSON(
                candidate_id=c['candidate_id'],
                start=c['start'],
                end=c['end'],
                duration=c['duration'],
                source_type=c['source_type'],
                source_concept_id=c.get('source_concept_id'),
                transcript=c.get('transcript', ''),
                features=CandidateFeatures(**c.get('features', {})),
                labels=CandidateLabels(**c.get('labels', {})),
                scores=CandidateScores(**c.get('scores', {})),
                final_score=c.get('final_score', 0.0),
                rank=c.get('rank'),
                is_selected=c.get('is_selected', False),
                is_pinned=c.get('is_pinned', False),
                is_banned=c.get('is_banned', False)
            ))
        
        return cls(
            video_id=data['video_id'],
            total_candidates=data['total_candidates'],
            scoring_formula=data.get('scoring_formula', {}),
            candidates=candidates
        )


HOOK_PHRASES = [
    "watch this",
    "here's the secret",
    "most people get this wrong",
    "I tested",
    "nobody talks about",
    "the truth is",
    "here's what happened",
    "let me show you",
    "this is how",
    "you won't believe",
    "stop doing this",
    "the biggest mistake",
    "here's the trick",
    "what if I told you",
    "unpopular opinion",
    "hot take",
    "game changer",
    "mind blown",
    "plot twist",
    "wait for it",
    "so here's the thing",
    "this changed everything",
    "the real reason",
    "secret tip",
    "pro tip"
]


def calculate_final_score(scores: CandidateScores, formula: Optional[Dict[str, float]] = None) -> float:
    """
    Calculate final composite score using the deterministic formula.
    
    Default weights (v2 with visual continuity):
    - Hook: 28%
    - Payoff: 18%
    - Clarity: 14%
    - Visual Change: 14%
    - Emotion: 10%
    - Subtitle Readability: 8%
    - Visual Continuity: 8%
    """
    if formula is None:
        formula = {
            "hook": 0.28,
            "payoff": 0.18,
            "clarity": 0.14,
            "visual_change": 0.14,
            "emotion": 0.10,
            "subtitle_readability": 0.08,
            "visual_continuity": 0.08
        }
    
    final = (
        scores.hook * formula.get("hook", 0.28) +
        scores.payoff * formula.get("payoff", 0.18) +
        scores.clarity * formula.get("clarity", 0.14) +
        scores.visual_change * formula.get("visual_change", 0.14) +
        scores.emotion * formula.get("emotion", 0.10) +
        scores.subtitle_readability * formula.get("subtitle_readability", 0.08) +
        scores.visual_continuity * formula.get("visual_continuity", 0.08)
    )
    
    return round(final, 4)
