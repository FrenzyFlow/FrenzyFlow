"""
Clip Pipeline Workers

This package contains the workers for the multi-stage clip generation pipeline:

1. timeline_worker - Perception Layer: ASR, diarization, scene detection, OCR, audio/motion
2. concept_worker - Understanding Layer (LCM-style): Semantic chunking and concept labeling
3. candidate_worker - Candidate generation from timeline events
4. classify_worker - Decision Layer (LBC-style): Classification labels for each candidate
5. ranker - Deterministic scoring and ranking
6. render_worker - FFmpeg rendering with subtitles
7. packager - LLM-generated titles, descriptions, b-roll prompts
"""

from .timeline_worker import TimelineWorker, run_timeline_worker
from .concept_worker import ConceptWorker, run_concept_worker
from .candidate_worker import CandidateWorker, run_candidate_worker
from .classify_worker import ClassifyWorker, run_classify_worker
from .ranker import Ranker, run_ranker
from .render_worker import RenderWorker, run_render_worker
from .packager import Packager, run_packager
from .orchestrator import ClipPipelineOrchestrator, run_clip_pipeline, PipelineStage, PipelineProgress
from .data_contracts import (
    TimelineJSON,
    ConceptsJSON,
    CandidatesScoredJSON,
    WordEvent,
    SpeakerSegment,
    SceneBoundary,
    OCREvent,
    AudioEnergy,
    MotionStats,
    ConceptChunkJSON,
    BrollSlot,
    ClipCandidateJSON,
    CandidateFeatures,
    CandidateLabels,
    CandidateScores,
    EventType,
    ConceptLabel,
    ClarityGrade,
    Platform,
    HOOK_PHRASES,
    calculate_final_score
)

__all__ = [
    'TimelineJSON',
    'ConceptsJSON', 
    'CandidatesScoredJSON',
    'WordEvent',
    'SpeakerSegment',
    'SceneBoundary',
    'OCREvent',
    'AudioEnergy',
    'MotionStats',
    'ConceptChunkJSON',
    'BrollSlot',
    'ClipCandidateJSON',
    'CandidateFeatures',
    'CandidateLabels',
    'CandidateScores',
    'EventType',
    'ConceptLabel',
    'ClarityGrade',
    'Platform',
    'HOOK_PHRASES',
    'calculate_final_score'
]
