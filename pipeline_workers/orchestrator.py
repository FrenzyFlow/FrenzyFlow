"""
Pipeline Orchestrator

Coordinates the full clip generation pipeline:
1. Timeline Worker (Perception Layer)
2. Concept Worker (Understanding Layer - LCM)
3. Candidate Worker (Generation)
4. Classify Worker (Decision Layer - LBC)
5. Ranker (Deterministic Scoring)
6. Render Worker (Video Production)
7. Packager (LLM Metadata)

Provides:
- Stage telemetry and progress tracking
- Crash recovery (resume from last completed stage)
- Database integration for ClipPipelineRun model
- Callbacks for UI updates
"""

import os
import json
from pathlib import Path
from typing import Optional, Dict, Any, Callable, List
from datetime import datetime
from dataclasses import dataclass
from enum import Enum

from .timeline_worker import TimelineWorker
from .angle_worker import AngleWorker
from .concept_worker import ConceptWorker
from .candidate_worker import CandidateWorker
from .classify_worker import ClassifyWorker
from .ranker import Ranker
from .render_worker import RenderWorker
from .packager import Packager
from .quality_gates import QualityGates, QualityGateConfig, QualityReport
from .data_contracts import TimelineJSON, ConceptsJSON, CandidatesScoredJSON, ShotsJSON, AnglesJSON, FootageDetection
from .vision_worker import VisionWorker, VisionAnalysisJSON


class PipelineStage(str, Enum):
    PENDING = "pending"
    TIMELINE = "timeline"
    VISION = "vision"
    ANGLES = "angles"
    CONCEPTS = "concepts"
    CANDIDATES = "candidates"
    CLASSIFICATION = "classification"
    RANKING = "ranking"
    RENDERING = "rendering"
    PACKAGING = "packaging"
    COMPLETED = "completed"
    FAILED = "failed"


class PipelinePhase(str, Enum):
    """Two-phase model for user-facing progress"""
    ANALYSIS = "analysis"
    PRODUCTION = "production"
    COMPLETED = "completed"


@dataclass
class PhaseStep:
    """Individual step within a phase"""
    name: str
    description: str
    progress: int = 0
    is_active: bool = False
    is_complete: bool = False


@dataclass
class PhaseProgress:
    """User-facing two-phase progress model"""
    current_phase: PipelinePhase = PipelinePhase.ANALYSIS
    analysis_steps: List[PhaseStep] = None
    production_steps: List[PhaseStep] = None
    total_candidates_found: int = 0
    candidates_selected: int = 0
    
    def __post_init__(self):
        if self.analysis_steps is None:
            self.analysis_steps = [
                PhaseStep("detect_moments", "Detecting high-energy moments"),
                PhaseStep("rank_potential", "Ranking viral potential"),
                PhaseStep("select_clips", "Selecting best clips")
            ]
        if self.production_steps is None:
            self.production_steps = [
                PhaseStep("align_captions", "Aligning captions"),
                PhaseStep("format_output", "Formatting for short-form"),
                PhaseStep("render_final", "Rendering final output")
            ]
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "current_phase": self.current_phase.value,
            "analysis_steps": [
                {"name": s.name, "description": s.description, "progress": s.progress,
                 "is_active": s.is_active, "is_complete": s.is_complete}
                for s in self.analysis_steps
            ],
            "production_steps": [
                {"name": s.name, "description": s.description, "progress": s.progress,
                 "is_active": s.is_active, "is_complete": s.is_complete}
                for s in self.production_steps
            ],
            "total_candidates_found": self.total_candidates_found,
            "candidates_selected": self.candidates_selected
        }


@dataclass
class PipelineProgress:
    """Tracks progress across all pipeline stages."""
    current_stage: PipelineStage = PipelineStage.PENDING
    timeline_progress: int = 0
    vision_progress: int = 0
    angles_progress: int = 0
    concepts_progress: int = 0
    candidates_progress: int = 0
    classification_progress: int = 0
    ranking_progress: int = 0
    rendering_progress: int = 0
    packaging_progress: int = 0
    error_message: Optional[str] = None
    phase_progress: PhaseProgress = None
    
    def __post_init__(self):
        if self.phase_progress is None:
            self.phase_progress = PhaseProgress()
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "current_stage": self.current_stage.value,
            "timeline_progress": self.timeline_progress,
            "vision_progress": self.vision_progress,
            "angles_progress": self.angles_progress,
            "concepts_progress": self.concepts_progress,
            "candidates_progress": self.candidates_progress,
            "classification_progress": self.classification_progress,
            "ranking_progress": self.ranking_progress,
            "rendering_progress": self.rendering_progress,
            "packaging_progress": self.packaging_progress,
            "error_message": self.error_message,
            "phase": self.phase_progress.to_dict() if self.phase_progress else None
        }


class BudgetExceededError(Exception):
    """Raised when the job budget is exhausted"""
    pass


class ClipPipelineOrchestrator:
    """
    Orchestrates the full clip generation pipeline.
    
    Features:
    - Resume from last completed stage
    - Progress callbacks for UI
    - Error handling and retry
    - Database integration (optional)
    - Budget management with kill switch
    """
    
    def __init__(self,
                 video_path: str,
                 artifacts_dir: str = "artifacts",
                 output_dir: str = "renders",
                 db_pipeline_run_id: Optional[int] = None,
                 budget_manager: Optional[Any] = None,
                 apply_watermark: bool = False,
                 custom_logo_path: Optional[str] = None,
                 logo_position: str = 'bottom-right'):
        self.video_path = video_path
        self.video_id = Path(video_path).stem
        self.artifacts_dir = os.path.join(artifacts_dir, self.video_id)
        self.output_dir = output_dir
        self.db_pipeline_run_id = db_pipeline_run_id
        self.budget_manager = budget_manager
        self.apply_watermark = apply_watermark
        self.custom_logo_path = custom_logo_path
        self.logo_position = logo_position
        
        os.makedirs(self.artifacts_dir, exist_ok=True)
        
        self.progress = PipelineProgress()
        self.progress_callback: Optional[Callable[[PipelineProgress], None]] = None
        
        self.timeline: Optional[TimelineJSON] = None
        self.vision: Optional[VisionAnalysisJSON] = None
        self.shots: Optional[ShotsJSON] = None
        self.angles: Optional[AnglesJSON] = None
        self.footage_detection: Optional[FootageDetection] = None
        self.db_video_id: Optional[int] = None
        self.concepts: Optional[ConceptsJSON] = None
        self.raw_candidates: List[Any] = []
        self.classified_candidates: List[Any] = []
        self.candidates: Optional[CandidatesScoredJSON] = None
    
    def _authorize_stage(self, stage: str) -> None:
        """Check budget authorization before running a stage"""
        if self.budget_manager:
            can_continue, message = self.budget_manager.authorize_stage(stage)
            if not can_continue:
                raise BudgetExceededError(f"Budget check failed for {stage}: {message}")
    
    def _complete_stage(self, stage: str, actual_cost: Optional[float] = None) -> None:
        """Mark stage complete and burn credits"""
        if self.budget_manager:
            can_continue, message = self.budget_manager.complete_stage(stage, actual_cost)
            if not can_continue:
                raise BudgetExceededError(f"Budget exceeded after {stage}: {message}")
        
    def run(self,
            progress_callback: Optional[Callable[[PipelineProgress], None]] = None,
            resume_from: Optional[PipelineStage] = None,
            max_clips: int = 10,
            min_duration: float = 15.0,
            max_duration: float = 60.0,
            target_platforms: Optional[List[str]] = None,
            skip_render: bool = False,
            video_id: Optional[int] = None,
            caption_size: int = 48,
            atomic_save_callback: Optional[Callable[[Dict, int], None]] = None) -> Dict[str, Any]:
        """
        Run the full pipeline with checkpoint-based resume.
        
        Args:
            progress_callback: Callback for progress updates
            resume_from: Stage to resume from (auto-detected if None)
            max_clips: Maximum clips to generate
            min_duration: Minimum clip duration
            max_duration: Maximum clip duration
            target_platforms: Target platforms for packaging
            skip_render: Skip rendering (just score and package)
        
        Returns:
            Dict with paths to all artifacts
        """
        self.progress_callback = progress_callback
        self.db_video_id = video_id
        started_at = datetime.now()
        
        print(f"\n{'='*70}")
        print(f"CLIP PIPELINE ORCHESTRATOR")
        print(f"Video: {self.video_path}")
        print(f"Artifacts: {self.artifacts_dir}")
        print(f"{'='*70}\n")
        
        try:
            preflight_ok, preflight_error = self._preflight_check()
            if not preflight_ok:
                raise ValueError(preflight_error)
            
            if resume_from is None:
                resume_from = self._detect_resume_point()
            
            if resume_from != PipelineStage.PENDING:
                self._load_existing_artifacts(resume_from)
            
            if self._should_run_stage(PipelineStage.TIMELINE, resume_from):
                self._authorize_stage("timeline")
                self._run_timeline_stage()
                self._complete_stage("timeline")
            
            if self._should_run_stage(PipelineStage.VISION, resume_from):
                self._authorize_stage("vision")
                self._run_vision_stage()
                self._complete_stage("vision")
            
            if self._should_run_stage(PipelineStage.ANGLES, resume_from):
                self._authorize_stage("angles")
                self._run_angles_stage()
                self._complete_stage("angles")
            
            if self._should_run_stage(PipelineStage.CONCEPTS, resume_from):
                self._authorize_stage("concepts")
                self._run_concepts_stage()
                self._complete_stage("concepts")
            
            if self._should_run_stage(PipelineStage.CANDIDATES, resume_from):
                self._authorize_stage("candidates")
                self._run_candidates_stage(min_duration, max_duration)
                self._complete_stage("candidates")
            
            if self._should_run_stage(PipelineStage.CLASSIFICATION, resume_from):
                self._authorize_stage("classification")
                self._run_classification_stage()
                self._complete_stage("classification")
            
            if self._should_run_stage(PipelineStage.RANKING, resume_from):
                self._authorize_stage("ranking")
                self._run_ranking_stage(max_clips)
                self._complete_stage("ranking")
            
            rendered_clips = []
            if not skip_render:
                if self._should_run_stage(PipelineStage.RENDERING, resume_from):
                    self._authorize_stage("rendering")
                    rendered_clips = self._run_rendering_stage(max_clips, caption_size, atomic_save_callback)
                    self._complete_stage("rendering")
            
            packages = []
            if self._should_run_stage(PipelineStage.PACKAGING, resume_from):
                self._authorize_stage("packaging")
                packages = self._run_packaging_stage(target_platforms)
                self._complete_stage("packaging")
            
            self.progress.current_stage = PipelineStage.COMPLETED
            self._update_progress()
            
            completed_at = datetime.now()
            duration = (completed_at - started_at).total_seconds()
            
            result = {
                "status": "completed",
                "video_id": self.video_id,
                "artifacts_dir": self.artifacts_dir,
                "timeline_path": os.path.join(self.artifacts_dir, "timeline.json"),
                "concepts_path": os.path.join(self.artifacts_dir, "concepts.json"),
                "candidates_path": os.path.join(self.artifacts_dir, "candidates_scored.json"),
                "packages_path": os.path.join(self.artifacts_dir, "packages.json"),
                "render_dir": os.path.join(self.output_dir, self.video_id),
                "clips_rendered": len(rendered_clips),
                "packages_generated": len(packages),
                "duration_seconds": round(duration, 2),
                "started_at": started_at.isoformat(),
                "completed_at": completed_at.isoformat()
            }
            
            manifest_path = os.path.join(self.artifacts_dir, "manifest.json")
            with open(manifest_path, 'w') as f:
                json.dump(result, f, indent=2)
            
            if self.budget_manager:
                self.budget_manager.finalize(success=True)
            
            print(f"\n{'='*70}")
            print("PIPELINE COMPLETED")
            print(f"Duration: {duration:.1f}s")
            print(f"Clips: {len(rendered_clips)}")
            print(f"{'='*70}\n")
            
            return result
        
        except BudgetExceededError as e:
            self.progress.current_stage = PipelineStage.FAILED
            self.progress.error_message = f"Budget exceeded: {e}"
            self._update_progress()
            
            if self.budget_manager:
                self.budget_manager.finalize(success=False)
            
            print(f"\n{'='*70}")
            print(f"PIPELINE STOPPED - BUDGET EXCEEDED: {e}")
            print(f"{'='*70}\n")
            
            return {
                "status": "budget_exceeded",
                "error": str(e),
                "last_stage": self.progress.current_stage.value,
                "needs_top_up": True
            }
            
        except Exception as e:
            self.progress.current_stage = PipelineStage.FAILED
            self.progress.error_message = str(e)
            self._update_progress()
            
            if self.budget_manager:
                self.budget_manager.finalize(success=False)
            
            print(f"\n{'='*70}")
            print(f"PIPELINE FAILED: {e}")
            print(f"{'='*70}\n")
            
            return {
                "status": "failed",
                "error": str(e),
                "last_stage": self.progress.current_stage.value
            }
    
    def _detect_resume_point(self) -> PipelineStage:
        """
        Auto-detect resume point by checking which artifacts exist.
        Returns the NEXT stage to run (not the last completed).
        Validates required artifacts exist for each stage.
        """
        packages_path = os.path.join(self.artifacts_dir, "packages.json")
        scored_path = os.path.join(self.artifacts_dir, "candidates_scored.json")
        classified_path = os.path.join(self.artifacts_dir, "candidates_classified.json")
        candidates_path = os.path.join(self.artifacts_dir, "candidates.json")
        concepts_path = os.path.join(self.artifacts_dir, "concepts.json")
        timeline_path = os.path.join(self.artifacts_dir, "timeline.json")
        
        def valid_json_with_content(path: str, required_key: str = None) -> bool:
            """Check file exists and has expected content."""
            if not os.path.exists(path):
                return False
            try:
                with open(path, 'r') as f:
                    data = json.load(f)
                    if required_key:
                        arr = data.get(required_key, [])
                        return isinstance(arr, list) and len(arr) > 0
                    return len(data) > 0
            except:
                return False
        
        has_packages = valid_json_with_content(packages_path, "packages")
        has_scored = valid_json_with_content(scored_path, "candidates")
        has_classified = valid_json_with_content(classified_path, "candidates")
        has_candidates = valid_json_with_content(candidates_path, "candidates")
        has_concepts = valid_json_with_content(concepts_path, "concepts")
        has_timeline = valid_json_with_content(timeline_path, "words")
        
        shots_path = os.path.join(self.artifacts_dir, "shots.json")
        has_shots = valid_json_with_content(shots_path, "shots")
        
        render_dir = os.path.join(self.output_dir, self.video_id)
        has_rendered_clips = False
        if os.path.exists(render_dir):
            mp4_files = [f for f in os.listdir(render_dir) 
                        if f.endswith('.mp4') and os.path.isfile(os.path.join(render_dir, f))]
            has_rendered_clips = len(mp4_files) > 0
            if has_rendered_clips:
                print(f"  Found {len(mp4_files)} rendered clips in {render_dir}")
        
        if has_packages and has_scored and has_rendered_clips:
            print("  All artifacts and clips complete - pipeline finished")
            return PipelineStage.COMPLETED
        
        if has_scored and not has_rendered_clips:
            print(f"  Resuming: scored candidates exist but no clips rendered in {render_dir}, starting at RENDERING")
            return PipelineStage.RENDERING
        
        if has_scored and has_rendered_clips and not has_packages:
            print("  Resuming: clips rendered but no packages, starting at PACKAGING")
            return PipelineStage.PACKAGING
        
        if has_classified and not has_scored:
            print("  Resuming: classified candidates exist, starting at RANKING")
            return PipelineStage.RANKING
        
        if has_candidates and not has_classified:
            print("  Resuming: raw candidates exist, starting at CLASSIFICATION")
            return PipelineStage.CLASSIFICATION
        
        if has_concepts and not has_candidates:
            print("  Resuming: concepts exist, starting at CANDIDATES")
            return PipelineStage.CANDIDATES
        
        if has_shots and not has_concepts:
            print("  Resuming: shots exist, starting at CONCEPTS")
            return PipelineStage.CONCEPTS
        
        if has_timeline and not has_shots:
            print("  Resuming: timeline exists, starting at ANGLES")
            return PipelineStage.ANGLES
        
        print("  No valid artifacts found, starting fresh")
        return PipelineStage.PENDING
    
    def _save_checkpoint(self, stage: PipelineStage):
        """Save checkpoint after completing a stage."""
        checkpoint_path = os.path.join(self.artifacts_dir, "checkpoint.json")
        checkpoint = {
            "last_completed_stage": stage.value,
            "timestamp": datetime.now().isoformat(),
            "video_path": self.video_path,
            "db_pipeline_run_id": self.db_pipeline_run_id
        }
        with open(checkpoint_path, 'w') as f:
            json.dump(checkpoint, f, indent=2)
        print(f"  Checkpoint saved: {stage.value}")
    
    def _should_run_stage(self, stage: PipelineStage, resume_from: Optional[PipelineStage]) -> bool:
        """Check if a stage should run based on resume point."""
        if resume_from is None or resume_from == PipelineStage.PENDING:
            return True
        
        stage_order = list(PipelineStage)
        resume_index = stage_order.index(resume_from)
        stage_index = stage_order.index(stage)
        
        return stage_index >= resume_index
    
    def _preflight_check(self) -> tuple:
        """
        Verify video file exists and can be opened before starting pipeline.
        
        Returns:
            (success: bool, error_message: str)
        """
        print("Running preflight checks...")
        
        if not self.video_path:
            return False, "No video path specified"
        
        if not os.path.exists(self.video_path):
            return False, f"Video file not found: {self.video_path}"
        
        file_size = os.path.getsize(self.video_path)
        if file_size < 1024:
            return False, f"Video file too small ({file_size} bytes). File may be corrupted."
        
        try:
            import cv2
            cap = cv2.VideoCapture(self.video_path)
            if not cap.isOpened():
                cap.release()
                return False, f"Cannot open video: {self.video_path}"
            
            ret, frame = cap.read()
            cap.release()
            
            if not ret or frame is None:
                return False, f"Cannot read video frames. File may be corrupted: {self.video_path}"
            
            print(f"  Video validated: {self.video_path} ({file_size} bytes)")
            return True, ""
            
        except Exception as e:
            return False, f"Video validation error: {str(e)}"
    
    def _load_existing_artifacts(self, resume_from: PipelineStage):
        """Load ALL artifacts from previous run when resuming."""
        print(f"Resuming from stage: {resume_from.value}")
        print("  Loading existing artifacts...")
        
        timeline_path = os.path.join(self.artifacts_dir, "timeline.json")
        if os.path.exists(timeline_path):
            self.timeline = TimelineJSON.load(timeline_path)
            print(f"    Loaded timeline: {len(self.timeline.words)} words")
        
        shots_path = os.path.join(self.artifacts_dir, "shots.json")
        if os.path.exists(shots_path):
            self.shots = ShotsJSON.load(shots_path)
            print(f"    Loaded shots: {self.shots.total_shots} shots")
        
        angles_path = os.path.join(self.artifacts_dir, "angles.json")
        if os.path.exists(angles_path):
            self.angles = AnglesJSON.load(angles_path)
            print(f"    Loaded angles: {self.angles.total_angles} angles")
        
        detection_path = os.path.join(self.artifacts_dir, "footage_detection.json")
        if os.path.exists(detection_path):
            self.footage_detection = FootageDetection.load(detection_path)
            print(f"    Loaded detection: {self.footage_detection.detected_type} ({self.footage_detection.confidence})")
        
        concepts_path = os.path.join(self.artifacts_dir, "concepts.json")
        if os.path.exists(concepts_path):
            self.concepts = ConceptsJSON.load(concepts_path)
            print(f"    Loaded concepts: {self.concepts.total_concepts}")
        
        candidates_path = os.path.join(self.artifacts_dir, "candidates.json")
        if os.path.exists(candidates_path):
            with open(candidates_path, 'r') as f:
                data = json.load(f)
                self.raw_candidates = data.get("candidates", [])
            print(f"    Loaded raw candidates: {len(self.raw_candidates)}")
        
        classified_path = os.path.join(self.artifacts_dir, "candidates_classified.json")
        if os.path.exists(classified_path):
            with open(classified_path, 'r') as f:
                data = json.load(f)
                self.classified_candidates = data.get("candidates", [])
            print(f"    Loaded classified candidates: {len(self.classified_candidates)}")
        
        scored_path = os.path.join(self.artifacts_dir, "candidates_scored.json")
        if os.path.exists(scored_path):
            self.candidates = CandidatesScoredJSON.load(scored_path)
            print(f"    Loaded scored candidates: {self.candidates.total_candidates}")
    
    def _update_progress(self):
        """Send progress update through callback."""
        if self.progress_callback:
            self.progress_callback(self.progress)
    
    def _run_timeline_stage(self):
        """Run the timeline worker (Perception Layer)."""
        print("\n[STAGE 1/7] Timeline Worker - Perception Layer")
        self.progress.current_stage = PipelineStage.TIMELINE
        self._update_progress()
        
        def progress_cb(stage: str, percent: int):
            self.progress.timeline_progress = percent
            self._update_progress()
        
        worker = TimelineWorker(self.video_path, artifacts_dir=self.artifacts_dir)
        self.timeline = worker.run(
            enable_ocr=False,
            progress_callback=progress_cb
        )
        
        self.progress.timeline_progress = 100
        self._update_progress()
        self._save_checkpoint(PipelineStage.TIMELINE)
    
    def _run_vision_stage(self):
        """Run the vision worker (GPT-4 Vision Frame Analysis)."""
        print("\n[STAGE 1.5/8] Vision Worker - GPT-4 Vision Frame Analysis")
        self.progress.current_stage = PipelineStage.VISION
        self._update_progress()
        
        if self.timeline is None:
            timeline_path = os.path.join(self.artifacts_dir, "timeline.json")
            if os.path.exists(timeline_path):
                self.timeline = TimelineJSON.load(timeline_path)
        
        transcript_text = ""
        if self.timeline and self.timeline.words:
            transcript_text = " ".join(w.word for w in self.timeline.words)
        
        def progress_cb(stage: str, percent: int):
            self.progress.vision_progress = percent
            self._update_progress()
        
        try:
            worker = VisionWorker(self.video_path, self.artifacts_dir)
            self.vision = worker.run(
                progress_callback=progress_cb,
                transcript_text=transcript_text
            )
            print(f"  Vision analysis complete: engagement={self.vision.overall_visual_engagement:.2f}, quality={self.vision.overall_visual_quality:.2f}")
        except Exception as e:
            print(f"  Warning: Vision analysis failed: {e}")
            print(f"  Continuing without visual scores...")
            self.vision = None
        
        self.progress.vision_progress = 100
        self._update_progress()
        self._save_checkpoint(PipelineStage.VISION)
    
    def _run_angles_stage(self):
        """Run the angle worker (Perception Layer - Multi-Camera Detection)."""
        print("\n[STAGE 1.5/8] Angle Worker - Multi-Camera Detection")
        self.progress.current_stage = PipelineStage.ANGLES
        self._update_progress()
        
        if self.timeline is None:
            timeline_path = os.path.join(self.artifacts_dir, "timeline.json")
            if os.path.exists(timeline_path):
                self.timeline = TimelineJSON.load(timeline_path)
                print(f"    Loaded timeline for angles stage: {len(self.timeline.words)} words")
        
        def progress_cb(stage: str, percent: int):
            self.progress.angles_progress = percent
            self._update_progress()
        
        worker = AngleWorker(self.video_path, self.artifacts_dir)
        self.shots, self.angles, self.footage_detection = worker.run(
            timeline=self.timeline,
            progress_callback=progress_cb
        )
        
        self._persist_footage_detection()
        
        self.progress.angles_progress = 100
        self._update_progress()
        self._save_checkpoint(PipelineStage.ANGLES)
    
    def _persist_footage_detection(self):
        """Persist footage detection results to Video record."""
        if not self.footage_detection:
            return
        
        try:
            from app import app, db
            from models import Video
            import json as json_module
            
            video_id = getattr(self, 'db_video_id', None)
            
            with app.app_context():
                if not video_id:
                    video_name = Path(self.video_path).stem
                    video = Video.query.filter(
                        (Video.filename.ilike(f'%{video_name}%')) | 
                        (Video.file_path.ilike(f'%{video_name}%'))
                    ).first()
                    if video:
                        video_id = video.id
                
                if video_id:
                    video = Video.query.get(video_id)
                    if video and not video.footage_override:
                        video.detected_footage_type = self.footage_detection.detected_type
                        video.footage_confidence = self.footage_detection.confidence
                        video.footage_signals = json_module.dumps(self.footage_detection.signals)
                        db.session.commit()
                        print(f"    Persisted detection to Video {video_id}: {self.footage_detection.detected_type} ({self.footage_detection.confidence})")
        except Exception as e:
            print(f"    Warning: Could not persist detection to database: {e}")
    
    def _run_concepts_stage(self):
        """Run the concept worker (Understanding Layer - LCM)."""
        print("\n[STAGE 2/7] Concept Worker - Understanding Layer (LCM)")
        self.progress.current_stage = PipelineStage.CONCEPTS
        self._update_progress()
        
        def progress_cb(stage: str, percent: int):
            self.progress.concepts_progress = percent
            self._update_progress()
        
        worker = ConceptWorker(self.artifacts_dir)
        self.concepts = worker.run(
            timeline=self.timeline,
            progress_callback=progress_cb
        )
        
        self.progress.concepts_progress = 100
        self._update_progress()
        self._save_checkpoint(PipelineStage.CONCEPTS)
    
    def _run_candidates_stage(self, min_duration: float, max_duration: float):
        """Run the candidate worker."""
        print("\n[STAGE 3/7] Candidate Worker - Candidate Generation")
        self.progress.current_stage = PipelineStage.CANDIDATES
        self._update_progress()
        
        def progress_cb(stage: str, percent: int):
            self.progress.candidates_progress = percent
            self._update_progress()
        
        worker = CandidateWorker(self.artifacts_dir)
        raw_candidates = worker.run(
            timeline=self.timeline,
            concepts=self.concepts,
            min_duration=min_duration,
            max_duration=max_duration,
            progress_callback=progress_cb
        )
        
        self.progress.candidates_progress = 100
        self._update_progress()
        self._save_checkpoint(PipelineStage.CANDIDATES)
    
    def _run_classification_stage(self):
        """Run the classify worker (Decision Layer - LBC)."""
        print("\n[STAGE 4/7] Classify Worker - Decision Layer (LBC)")
        self.progress.current_stage = PipelineStage.CLASSIFICATION
        self._update_progress()
        
        def progress_cb(stage: str, percent: int):
            self.progress.classification_progress = percent
            self._update_progress()
        
        worker = ClassifyWorker(self.artifacts_dir)
        worker.run(progress_callback=progress_cb)
        
        self.progress.classification_progress = 100
        self._update_progress()
        self._save_checkpoint(PipelineStage.CLASSIFICATION)
    
    def _run_ranking_stage(self, max_clips: int):
        """Run the ranker (Deterministic Scoring) with quality gate filtering."""
        print("\n[STAGE 5/7] Ranker - Deterministic Scoring + Quality Gates")
        self.progress.current_stage = PipelineStage.RANKING
        self._update_progress()
        
        def progress_cb(stage: str, percent: int):
            self.progress.ranking_progress = percent
            self._update_progress()
        
        ranker = Ranker(self.artifacts_dir)
        self.candidates = ranker.run(
            top_n=max_clips * 3,
            progress_callback=progress_cb
        )
        
        print("\n  Applying quality gates...")
        
        is_english = True
        if self.timeline and self.timeline.words:
            text = ' '.join([w.word for w in self.timeline.words])
            if text:
                english_words = {'the', 'a', 'an', 'is', 'are', 'was', 'were', 'have', 'has', 'had', 'do', 'does', 'did',
                                'will', 'would', 'could', 'should', 'can', 'may', 'might', 'must', 'and', 'or', 'but',
                                'in', 'on', 'at', 'to', 'for', 'of', 'with', 'by', 'from', 'up', 'about', 'into', 'over',
                                'after', 'beneath', 'under', 'above', 'i', 'you', 'he', 'she', 'it', 'we', 'they', 'me',
                                'him', 'her', 'us', 'them', 'my', 'your', 'his', 'its', 'our', 'their', 'this', 'that',
                                'these', 'those', 'what', 'which', 'who', 'whom', 'whose', 'when', 'where', 'why', 'how'}
                words = text.lower().split()
                english_count = sum(1 for w in words if w.strip('.,!?\'";:()[]') in english_words)
                is_english = len(words) > 0 and (english_count / len(words)) > 0.15
                if not is_english:
                    print(f"  Detected non-English content ({english_count}/{len(words)} common words)")
        
        quality_gates = QualityGates(QualityGateConfig(
            min_hook_score=0.35,
            min_caption_coverage=0.95,
            max_caption_drift_ms=200.0,
            min_speech_density=0.25,
            min_overall_score=0.35,
            is_english=is_english
        ))
        
        words = []
        if self.timeline and self.timeline.words:
            words = [{'start': w.start, 'end': w.end, 'word': w.word} 
                     for w in self.timeline.words]
        
        audio_analysis = None
        if self.timeline and hasattr(self.timeline, 'audio_energy') and self.timeline.audio_energy:
            audio_analysis = {
                'energy_profile': [{'start': e.time, 'end': e.time + 0.5, 'energy': e.energy} 
                                   for e in self.timeline.audio_energy]
            }
        
        if self.candidates and self.candidates.candidates:
            candidates_dicts = []
            for c in self.candidates.candidates:
                candidates_dicts.append({
                    'candidate_id': c.candidate_id,
                    'start': c.start,
                    'end': c.end,
                    'duration': c.duration,
                    'transcript': c.transcript,
                    'final_score': c.final_score,
                    'features': {
                        'hook_phrases': c.features.hook_phrases if c.features else 0,
                        'audio_energy': c.features.audio_energy if c.features else 0.5,
                        'word_count': c.features.word_count if c.features else 0
                    }
                })
            
            passing, reports = quality_gates.filter_candidates(
                candidates_dicts, words, audio_analysis, max_to_return=max_clips
            )
            
            passed_ids = {c['candidate_id'] for c in passing}
            filtered_candidates = [c for c in self.candidates.candidates 
                                   if c.candidate_id in passed_ids]
            
            for i, c in enumerate(filtered_candidates):
                c.rank = i + 1
                c.is_selected = True
            
            self.candidates.candidates = filtered_candidates[:max_clips]
            self.candidates.total_candidates = len(filtered_candidates)
            
            passed_count = len(passing)
            total_count = len(candidates_dicts)
            rejected_count = total_count - passed_count
            print(f"  Quality gates: {passed_count} passed, {rejected_count} rejected")
            
            failed_hooks = sum(1 for r in reports if 'hook' in r.result.value.lower())
            failed_captions = sum(1 for r in reports if 'caption' in r.result.value.lower())
            if failed_hooks > 0:
                print(f"    - {failed_hooks} failed hook threshold")
            if failed_captions > 0:
                print(f"    - {failed_captions} failed caption quality")
        else:
            error_msg = "No viral candidates found - video may be too short, lack speech, or have no suitable content for clips"
            print(f"  ERROR: {error_msg}")
            self.progress.error_message = error_msg
            raise RuntimeError(error_msg)
        
        if not self.candidates or not self.candidates.candidates:
            error_msg = "Quality gates rejected all candidates - no clips meet minimum quality standards"
            print(f"  ERROR: {error_msg}")
            self.progress.error_message = error_msg
            raise RuntimeError(error_msg)
        
        self.progress.ranking_progress = 100
        self._update_progress()
        self._save_checkpoint(PipelineStage.RANKING)
    
    def _run_rendering_stage(self, max_clips: int, caption_size: int = 48, 
                               atomic_save_callback: Optional[Callable[[Dict, int], None]] = None) -> List[Dict[str, Any]]:
        """Run the render worker."""
        print("\n[STAGE 6/7] Render Worker - Video Production")
        self.progress.current_stage = PipelineStage.RENDERING
        self._update_progress()
        
        def progress_cb(stage: str, percent: int):
            self.progress.rendering_progress = percent
            self._update_progress()
        
        worker = RenderWorker(
            self.video_path, 
            self.artifacts_dir, 
            self.output_dir, 
            self.video_id,
            apply_watermark=self.apply_watermark,
            custom_logo_path=self.custom_logo_path,
            logo_position=self.logo_position
        )
        clips = worker.run(
            candidates=self.candidates,
            max_clips=max_clips,
            caption_size=caption_size,
            progress_callback=progress_cb,
            atomic_save_callback=atomic_save_callback
        )
        
        self.progress.rendering_progress = 100
        self._update_progress()
        self._save_checkpoint(PipelineStage.RENDERING)
        
        return clips
    
    def _run_packaging_stage(self, target_platforms: Optional[List[str]]) -> List[Dict[str, Any]]:
        """Run the packager (LLM Metadata)."""
        print("\n[STAGE 7/7] Packager - LLM Metadata Generation")
        self.progress.current_stage = PipelineStage.PACKAGING
        self._update_progress()
        
        def progress_cb(stage: str, percent: int):
            self.progress.packaging_progress = percent
            self._update_progress()
        
        packager = Packager(self.artifacts_dir)
        packages = packager.run(
            candidates=self.candidates,
            target_platforms=target_platforms,
            progress_callback=progress_cb
        )
        
        self.progress.packaging_progress = 100
        self._update_progress()
        self._save_checkpoint(PipelineStage.PACKAGING)
        
        return packages


def run_clip_pipeline(video_path: str,
                      max_clips: int = 10,
                      min_duration: float = 15.0,
                      max_duration: float = 60.0) -> Dict[str, Any]:
    """
    Convenience function to run the full clip pipeline.
    
    Args:
        video_path: Path to source video
        max_clips: Maximum clips to generate
        min_duration: Minimum clip duration
        max_duration: Maximum clip duration
    
    Returns:
        Dict with all artifact paths and stats
    """
    orchestrator = ClipPipelineOrchestrator(video_path)
    return orchestrator.run(
        max_clips=max_clips,
        min_duration=min_duration,
        max_duration=max_duration
    )
