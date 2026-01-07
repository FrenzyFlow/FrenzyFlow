"""
Progress Events Module

Implements staged progress tracking with:
- Weighted stage percentages
- Real metrics per stage
- SSE event emission
- Early wins (transcript preview, early picks)
- Credit visibility
"""

import json
import logging
import threading
import queue
from datetime import datetime
from typing import Optional, Dict, Any, List, Callable
from dataclasses import dataclass, field, asdict
from enum import Enum


class StageStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    SKIPPED = "skipped"


STAGE_WEIGHTS = {
    "ingest": 10,
    "transcript": 25,
    "diarization": 10,
    "scene_detect": 10,
    "candidates": 15,
    "scoring": 10,
    "subtitles": 5,
    "rendering": 15
}

STAGE_LABELS = {
    "ingest": "Ingesting video",
    "transcript": "Transcribing audio",
    "diarization": "Detecting speakers",
    "scene_detect": "Finding scenes",
    "candidates": "Building clip candidates",
    "scoring": "Scoring and selecting",
    "subtitles": "Generating subtitles",
    "rendering": "Rendering clips"
}

STAGE_ORDER = list(STAGE_WEIGHTS.keys())


@dataclass
class StageProgress:
    stage: str
    status: StageStatus = StageStatus.QUEUED
    progress_current: int = 0
    progress_total: int = 100
    message: str = ""
    metric_label: Optional[str] = None
    metric_value: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    credits_burned: float = 0.0
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "stage": self.stage,
            "label": STAGE_LABELS.get(self.stage, self.stage),
            "status": self.status.value,
            "progress_current": self.progress_current,
            "progress_total": self.progress_total,
            "progress_percent": round((self.progress_current / max(1, self.progress_total)) * 100, 1),
            "message": self.message,
            "metric_label": self.metric_label,
            "metric_value": self.metric_value,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "credits_burned": round(self.credits_burned, 2)
        }


@dataclass
class EarlyWin:
    win_type: str
    title: str
    data: Any
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "win_type": self.win_type,
            "title": self.title,
            "data": self.data,
            "timestamp": self.timestamp
        }


@dataclass
class ClipReason:
    reason: str
    score: float
    icon: str
    
    def to_dict(self) -> Dict[str, Any]:
        return {"reason": self.reason, "score": round(self.score, 2), "icon": self.icon}


@dataclass
class JobProgress:
    job_id: int
    video_id: int
    stages: Dict[str, StageProgress] = field(default_factory=dict)
    overall_percent: float = 0.0
    status: str = "pending"
    credits_reserved: float = 0.0
    credits_burned: float = 0.0
    credits_remaining: float = 0.0
    early_wins: List[EarlyWin] = field(default_factory=list)
    error_message: Optional[str] = None
    clips_found: int = 0
    clips_rendered: int = 0
    started_at: Optional[str] = None
    
    def __post_init__(self):
        if not self.stages:
            for stage in STAGE_ORDER:
                self.stages[stage] = StageProgress(stage=stage)
        if not self.started_at:
            self.started_at = datetime.now().isoformat()
    
    def compute_overall_percent(self) -> float:
        total = 0.0
        for stage, stage_prog in self.stages.items():
            weight = STAGE_WEIGHTS.get(stage, 0)
            stage_percent = (stage_prog.progress_current / max(1, stage_prog.progress_total))
            total += weight * stage_percent
        self.overall_percent = round(total, 1)
        return self.overall_percent
    
    def to_dict(self) -> Dict[str, Any]:
        self.compute_overall_percent()
        return {
            "job_id": self.job_id,
            "video_id": self.video_id,
            "overall_percent": self.overall_percent,
            "status": self.status,
            "stages": {k: v.to_dict() for k, v in self.stages.items()},
            "credits": {
                "reserved": round(self.credits_reserved, 2),
                "burned": round(self.credits_burned, 2),
                "remaining": round(self.credits_remaining, 2)
            },
            "early_wins": [w.to_dict() for w in self.early_wins],
            "clips_found": self.clips_found,
            "clips_rendered": self.clips_rendered,
            "error_message": self.error_message,
            "started_at": self.started_at
        }


class ProgressEventEmitter:
    """
    Emits structured progress events for SSE streaming.
    Manages job state and provides callbacks for workers.
    """
    
    _instance = None
    _lock = threading.Lock()
    
    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance
    
    def __init__(self):
        if self._initialized:
            return
        self._initialized = True
        self.jobs: Dict[int, JobProgress] = {}
        self.subscribers: Dict[int, List[queue.Queue]] = {}
        self.lock = threading.Lock()
    
    def create_job(self, job_id: int, video_id: int, 
                   credits_reserved: float = 0.0) -> JobProgress:
        """Create a new job progress tracker"""
        with self.lock:
            job = JobProgress(
                job_id=job_id,
                video_id=video_id,
                credits_reserved=credits_reserved,
                credits_remaining=credits_reserved,
                status="running"
            )
            self.jobs[job_id] = job
            self._emit(job_id, "job_started", job.to_dict())
            return job
    
    def get_job(self, job_id: int) -> Optional[JobProgress]:
        return self.jobs.get(job_id)
    
    def start_stage(self, job_id: int, stage: str, 
                    total: int = 100, message: str = "") -> None:
        """Mark a stage as running"""
        job = self.jobs.get(job_id)
        if not job:
            return
        
        with self.lock:
            if stage in job.stages:
                sp = job.stages[stage]
                sp.status = StageStatus.RUNNING
                sp.progress_total = total
                sp.message = message or STAGE_LABELS.get(stage, f"Processing {stage}")
                sp.started_at = datetime.now().isoformat()
                job.status = "running"
                
                self._emit(job_id, "stage_started", {
                    "stage": stage,
                    "stage_data": sp.to_dict(),
                    "overall_percent": job.compute_overall_percent()
                })
    
    def update_stage(self, job_id: int, stage: str,
                     current: int, total: Optional[int] = None,
                     message: Optional[str] = None,
                     metric_label: Optional[str] = None,
                     metric_value: Optional[str] = None,
                     credits_burned_delta: float = 0.0) -> None:
        """Update progress within a stage"""
        job = self.jobs.get(job_id)
        if not job:
            return
        
        with self.lock:
            if stage in job.stages:
                sp = job.stages[stage]
                sp.progress_current = current
                if total is not None:
                    sp.progress_total = total
                if message:
                    sp.message = message
                if metric_label:
                    sp.metric_label = metric_label
                if metric_value:
                    sp.metric_value = metric_value
                if credits_burned_delta > 0:
                    sp.credits_burned += credits_burned_delta
                    job.credits_burned += credits_burned_delta
                    job.credits_remaining = max(0, job.credits_reserved - job.credits_burned)
                
                self._emit(job_id, "stage_progress", {
                    "stage": stage,
                    "stage_data": sp.to_dict(),
                    "overall_percent": job.compute_overall_percent(),
                    "credits": {
                        "burned": round(job.credits_burned, 2),
                        "remaining": round(job.credits_remaining, 2)
                    }
                })
    
    def complete_stage(self, job_id: int, stage: str,
                       message: Optional[str] = None,
                       credits_burned: float = 0.0) -> None:
        """Mark a stage as completed"""
        job = self.jobs.get(job_id)
        if not job:
            return
        
        with self.lock:
            if stage in job.stages:
                sp = job.stages[stage]
                sp.status = StageStatus.DONE
                sp.progress_current = sp.progress_total
                sp.completed_at = datetime.now().isoformat()
                if message:
                    sp.message = message
                if credits_burned > 0:
                    sp.credits_burned = credits_burned
                    job.credits_burned += credits_burned
                    job.credits_remaining = max(0, job.credits_reserved - job.credits_burned)
                
                self._emit(job_id, "stage_completed", {
                    "stage": stage,
                    "stage_data": sp.to_dict(),
                    "overall_percent": job.compute_overall_percent()
                })
    
    def fail_stage(self, job_id: int, stage: str, error: str) -> None:
        """Mark a stage as failed"""
        job = self.jobs.get(job_id)
        if not job:
            return
        
        with self.lock:
            if stage in job.stages:
                sp = job.stages[stage]
                sp.status = StageStatus.FAILED
                sp.message = error
            job.status = "failed"
            job.error_message = error
            
            self._emit(job_id, "stage_failed", {
                "stage": stage,
                "error": error,
                "overall_percent": job.compute_overall_percent()
            })
    
    def add_early_win(self, job_id: int, win_type: str, 
                      title: str, data: Any) -> None:
        """Add an early win (transcript preview, early picks, etc.)"""
        job = self.jobs.get(job_id)
        if not job:
            return
        
        with self.lock:
            win = EarlyWin(win_type=win_type, title=title, data=data)
            job.early_wins.append(win)
            
            self._emit(job_id, "early_win", win.to_dict())
    
    def update_clips_count(self, job_id: int, found: int = 0, 
                           rendered: int = 0) -> None:
        """Update clip counts"""
        job = self.jobs.get(job_id)
        if not job:
            return
        
        with self.lock:
            if found > 0:
                job.clips_found = found
            if rendered > 0:
                job.clips_rendered = rendered
            
            self._emit(job_id, "clips_update", {
                "clips_found": job.clips_found,
                "clips_rendered": job.clips_rendered
            })
    
    def complete_job(self, job_id: int, 
                     clips_total: int = 0,
                     credits_total: float = 0.0) -> None:
        """Mark job as completed"""
        job = self.jobs.get(job_id)
        if not job:
            return
        
        with self.lock:
            job.status = "completed"
            job.clips_rendered = clips_total
            if credits_total > 0:
                job.credits_burned = credits_total
            
            self._emit(job_id, "job_completed", {
                "clips_total": clips_total,
                "credits_used": round(job.credits_burned, 2),
                "overall_percent": 100
            })
    
    def fail_job(self, job_id: int, error: str, 
                 partial_results: Optional[Dict] = None) -> None:
        """Mark job as failed with optional partial results"""
        job = self.jobs.get(job_id)
        if not job:
            return
        
        with self.lock:
            job.status = "failed"
            job.error_message = error
            
            self._emit(job_id, "job_failed", {
                "error": error,
                "partial_results": partial_results or {},
                "credits_burned": round(job.credits_burned, 2)
            })
    
    def subscribe(self, job_id: int) -> queue.Queue:
        """Subscribe to events for a job"""
        with self.lock:
            if job_id not in self.subscribers:
                self.subscribers[job_id] = []
            q = queue.Queue()
            self.subscribers[job_id].append(q)
            return q
    
    def unsubscribe(self, job_id: int, q: queue.Queue) -> None:
        """Unsubscribe from job events"""
        with self.lock:
            if job_id in self.subscribers:
                try:
                    self.subscribers[job_id].remove(q)
                except ValueError:
                    pass
    
    def _emit(self, job_id: int, event_type: str, data: Dict) -> None:
        """Emit an event to all subscribers"""
        event = {
            "event_type": event_type,
            "job_id": job_id,
            "timestamp": datetime.now().isoformat(),
            "data": data
        }
        
        logging.debug(f"Progress event: {event_type} for job {job_id}")
        
        if job_id in self.subscribers:
            for q in self.subscribers[job_id]:
                try:
                    q.put_nowait(event)
                except queue.Full:
                    pass
    
    def get_full_state(self, job_id: int) -> Optional[Dict]:
        """Get full job state for initial load"""
        job = self.jobs.get(job_id)
        if job:
            return job.to_dict()
        return None


def generate_clip_reasons(clip_data: Dict) -> List[Dict]:
    """Generate human-readable reasons why a clip was chosen"""
    reasons = []
    
    score = clip_data.get('score', {})
    
    if isinstance(score, dict):
        hook = score.get('hook', 0)
        payoff = score.get('payoff', 0)
        clarity = score.get('clarity', 0)
        visual = score.get('visual_change', 0)
        emotion = score.get('emotion', 0)
    else:
        hook = clip_data.get('hook_score', 0)
        payoff = clip_data.get('payoff_score', 0)
        clarity = clip_data.get('clarity_score', 0)
        visual = clip_data.get('visual_score', 0)
        emotion = clip_data.get('emotion_score', 0)
    
    if hook > 0.7:
        reasons.append({"reason": "Strong hook detected", "score": hook, "icon": "hook"})
    elif hook > 0.5:
        reasons.append({"reason": "Good opening", "score": hook, "icon": "hook"})
    
    if payoff > 0.7:
        reasons.append({"reason": "Clear payoff within clip", "score": payoff, "icon": "payoff"})
    
    if clarity > 0.8:
        reasons.append({"reason": "High clarity score", "score": clarity, "icon": "clarity"})
    elif clarity > 0.6:
        reasons.append({"reason": "Good audio clarity", "score": clarity, "icon": "clarity"})
    
    if visual > 0.7:
        reasons.append({"reason": "Scene change aligned", "score": visual, "icon": "scene"})
    
    if emotion > 0.7:
        reasons.append({"reason": "High emotional moment", "score": emotion, "icon": "emotion"})
    
    duration = clip_data.get('duration', 0)
    if 25 <= duration <= 45:
        reasons.append({"reason": f"Optimal duration ({int(duration)}s)", "score": 0.8, "icon": "duration"})
    
    if len(reasons) < 2:
        overall = clip_data.get('total_score', clip_data.get('score', 0))
        if isinstance(overall, (int, float)) and overall > 0.6:
            reasons.append({"reason": "Strong overall score", "score": overall, "icon": "star"})
    
    return reasons[:5]


progress_emitter = ProgressEventEmitter()
