"""
Job Inspector - Observability for Pipeline Jobs

Provides:
- Correlation ID per job
- Structured logs per stage
- Job event stream stored in DB
- Admin screen data for debugging

This makes debugging fast by showing exactly where flows break.
"""

import os
import json
import logging
from datetime import datetime, timedelta
from dataclasses import dataclass, asdict
from typing import Optional, Dict, Any, List
from enum import Enum

logger = logging.getLogger(__name__)


class JobEventType(Enum):
    """Types of job events"""
    JOB_CREATED = "job_created"
    JOB_STARTED = "job_started"
    JOB_COMPLETED = "job_completed"
    JOB_FAILED = "job_failed"
    JOB_CANCELLED = "job_cancelled"
    STAGE_STARTED = "stage_started"
    STAGE_COMPLETED = "stage_completed"
    STAGE_FAILED = "stage_failed"
    WORKER_HEARTBEAT = "worker_heartbeat"
    CREDITS_RESERVED = "credits_reserved"
    CREDITS_BURNED = "credits_burned"
    CREDITS_REFUNDED = "credits_refunded"
    ARTIFACT_CREATED = "artifact_created"
    ERROR = "error"
    WARNING = "warning"


@dataclass
class JobEvent:
    """A single event in a job's lifecycle"""
    event_id: str
    job_id: str
    event_type: JobEventType
    timestamp: datetime
    stage: Optional[str] = None
    message: Optional[str] = None
    data: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    worker_id: Optional[str] = None
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "event_id": self.event_id,
            "job_id": self.job_id,
            "event_type": self.event_type.value,
            "timestamp": self.timestamp.isoformat(),
            "stage": self.stage,
            "message": self.message,
            "data": self.data,
            "error": self.error,
            "worker_id": self.worker_id
        }


@dataclass
class JobSummary:
    """Summary of a job for the inspector"""
    job_id: str
    job_type: str
    status: str
    created_at: datetime
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    current_stage: Optional[str] = None
    progress: int = 0
    credits_reserved: float = 0.0
    credits_burned: float = 0.0
    last_heartbeat: Optional[datetime] = None
    last_error: Optional[str] = None
    artifact_count: int = 0
    video_id: Optional[int] = None
    user_id: Optional[int] = None
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "job_id": self.job_id,
            "job_type": self.job_type,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "current_stage": self.current_stage,
            "progress": self.progress,
            "credits_reserved": self.credits_reserved,
            "credits_burned": self.credits_burned,
            "last_heartbeat": self.last_heartbeat.isoformat() if self.last_heartbeat else None,
            "last_error": self.last_error,
            "artifact_count": self.artifact_count,
            "video_id": self.video_id,
            "user_id": self.user_id,
            "duration_seconds": self._get_duration()
        }
    
    def _get_duration(self) -> Optional[float]:
        if not self.started_at:
            return None
        end = self.completed_at or datetime.utcnow()
        return (end - self.started_at).total_seconds()


class JobInspector:
    """
    Observability service for tracking and debugging jobs.
    
    Features:
    - Track all job events
    - Store structured logs
    - Provide admin inspection data
    - Calculate health metrics
    """
    
    def __init__(self, db=None):
        self.db = db
        self._events_cache: Dict[str, List[JobEvent]] = {}
        self._summaries_cache: Dict[str, JobSummary] = {}
    
    def create_job(self, job_id: str, job_type: str, 
                   video_id: Optional[int] = None,
                   user_id: Optional[int] = None) -> JobSummary:
        """Create a new job and return summary"""
        summary = JobSummary(
            job_id=job_id,
            job_type=job_type,
            status="created",
            created_at=datetime.utcnow(),
            video_id=video_id,
            user_id=user_id
        )
        
        self._summaries_cache[job_id] = summary
        self._events_cache[job_id] = []
        
        self._log_event(job_id, JobEventType.JOB_CREATED, 
                       message=f"Job {job_type} created")
        
        return summary
    
    def start_job(self, job_id: str) -> Optional[JobSummary]:
        """Mark job as started"""
        summary = self._summaries_cache.get(job_id)
        if not summary:
            return None
        
        summary.status = "running"
        summary.started_at = datetime.utcnow()
        
        self._log_event(job_id, JobEventType.JOB_STARTED,
                       message="Job started")
        
        return summary
    
    def complete_job(self, job_id: str, success: bool = True,
                     error: Optional[str] = None) -> Optional[JobSummary]:
        """Mark job as completed"""
        summary = self._summaries_cache.get(job_id)
        if not summary:
            return None
        
        summary.status = "completed" if success else "failed"
        summary.completed_at = datetime.utcnow()
        summary.progress = 100 if success else summary.progress
        
        if error:
            summary.last_error = error
        
        event_type = JobEventType.JOB_COMPLETED if success else JobEventType.JOB_FAILED
        self._log_event(job_id, event_type, 
                       message=f"Job {'completed' if success else 'failed'}",
                       error=error)
        
        return summary
    
    def start_stage(self, job_id: str, stage: str, 
                    message: Optional[str] = None) -> None:
        """Log stage start"""
        summary = self._summaries_cache.get(job_id)
        if summary:
            summary.current_stage = stage
        
        self._log_event(job_id, JobEventType.STAGE_STARTED,
                       stage=stage, message=message or f"Stage {stage} started")
    
    def complete_stage(self, job_id: str, stage: str,
                       message: Optional[str] = None,
                       data: Optional[Dict[str, Any]] = None) -> None:
        """Log stage completion"""
        self._log_event(job_id, JobEventType.STAGE_COMPLETED,
                       stage=stage, message=message or f"Stage {stage} completed",
                       data=data)
    
    def fail_stage(self, job_id: str, stage: str, error: str) -> None:
        """Log stage failure"""
        summary = self._summaries_cache.get(job_id)
        if summary:
            summary.last_error = error
        
        self._log_event(job_id, JobEventType.STAGE_FAILED,
                       stage=stage, error=error)
    
    def update_progress(self, job_id: str, progress: int,
                        stage: Optional[str] = None) -> None:
        """Update job progress"""
        summary = self._summaries_cache.get(job_id)
        if summary:
            summary.progress = progress
            if stage:
                summary.current_stage = stage
    
    def heartbeat(self, job_id: str, worker_id: str) -> None:
        """Record worker heartbeat"""
        summary = self._summaries_cache.get(job_id)
        if summary:
            summary.last_heartbeat = datetime.utcnow()
        
        self._log_event(job_id, JobEventType.WORKER_HEARTBEAT,
                       worker_id=worker_id)
    
    def log_credits(self, job_id: str, event_type: str,
                    amount: float, remaining: float) -> None:
        """Log credit events"""
        summary = self._summaries_cache.get(job_id)
        if summary:
            if event_type == "reserved":
                summary.credits_reserved = amount
            elif event_type == "burned":
                summary.credits_burned += amount
        
        evt_type = {
            "reserved": JobEventType.CREDITS_RESERVED,
            "burned": JobEventType.CREDITS_BURNED,
            "refunded": JobEventType.CREDITS_REFUNDED
        }.get(event_type, JobEventType.CREDITS_BURNED)
        
        self._log_event(job_id, evt_type,
                       data={"amount": amount, "remaining": remaining})
    
    def log_artifact(self, job_id: str, artifact_type: str,
                     path: str) -> None:
        """Log artifact creation"""
        summary = self._summaries_cache.get(job_id)
        if summary:
            summary.artifact_count += 1
        
        self._log_event(job_id, JobEventType.ARTIFACT_CREATED,
                       data={"type": artifact_type, "path": path})
    
    def log_error(self, job_id: str, error: str,
                  stage: Optional[str] = None) -> None:
        """Log an error"""
        summary = self._summaries_cache.get(job_id)
        if summary:
            summary.last_error = error
        
        self._log_event(job_id, JobEventType.ERROR,
                       stage=stage, error=error)
    
    def log_warning(self, job_id: str, message: str,
                    stage: Optional[str] = None) -> None:
        """Log a warning"""
        self._log_event(job_id, JobEventType.WARNING,
                       stage=stage, message=message)
    
    def _log_event(self, job_id: str, event_type: JobEventType,
                   stage: Optional[str] = None,
                   message: Optional[str] = None,
                   data: Optional[Dict[str, Any]] = None,
                   error: Optional[str] = None,
                   worker_id: Optional[str] = None) -> None:
        """Internal method to log an event"""
        import uuid
        
        event = JobEvent(
            event_id=str(uuid.uuid4())[:8],
            job_id=job_id,
            event_type=event_type,
            timestamp=datetime.utcnow(),
            stage=stage,
            message=message,
            data=data,
            error=error,
            worker_id=worker_id
        )
        
        if job_id not in self._events_cache:
            self._events_cache[job_id] = []
        
        self._events_cache[job_id].append(event)
        
        # Keep only last 1000 events per job
        if len(self._events_cache[job_id]) > 1000:
            self._events_cache[job_id] = self._events_cache[job_id][-1000:]
        
        # Also log to standard logger
        log_level = logging.ERROR if error else logging.INFO
        logger.log(log_level, f"[{job_id}] {event_type.value}: {message or error or ''}")
    
    def get_job_summary(self, job_id: str) -> Optional[JobSummary]:
        """Get job summary"""
        return self._summaries_cache.get(job_id)
    
    def get_job_events(self, job_id: str, 
                       limit: int = 100,
                       event_types: Optional[List[JobEventType]] = None) -> List[JobEvent]:
        """Get job events"""
        events = self._events_cache.get(job_id, [])
        
        if event_types:
            events = [e for e in events if e.event_type in event_types]
        
        return events[-limit:]
    
    def get_recent_jobs(self, limit: int = 50,
                        status: Optional[str] = None,
                        job_type: Optional[str] = None) -> List[JobSummary]:
        """Get recent jobs"""
        summaries = list(self._summaries_cache.values())
        
        if status:
            summaries = [s for s in summaries if s.status == status]
        
        if job_type:
            summaries = [s for s in summaries if s.job_type == job_type]
        
        # Sort by created_at descending
        summaries.sort(key=lambda s: s.created_at, reverse=True)
        
        return summaries[:limit]
    
    def get_stale_jobs(self, stale_threshold_minutes: int = 10) -> List[JobSummary]:
        """Get jobs that haven't had a heartbeat in a while"""
        threshold = datetime.utcnow() - timedelta(minutes=stale_threshold_minutes)
        
        stale = []
        for summary in self._summaries_cache.values():
            if summary.status == "running":
                if not summary.last_heartbeat or summary.last_heartbeat < threshold:
                    stale.append(summary)
        
        return stale
    
    def get_health_metrics(self) -> Dict[str, Any]:
        """Get overall job health metrics"""
        summaries = list(self._summaries_cache.values())
        
        # Calculate metrics
        total = len(summaries)
        running = len([s for s in summaries if s.status == "running"])
        completed = len([s for s in summaries if s.status == "completed"])
        failed = len([s for s in summaries if s.status == "failed"])
        stale = len(self.get_stale_jobs())
        
        # Average duration for completed jobs
        completed_jobs = [s for s in summaries if s.status == "completed" and s.started_at and s.completed_at]
        avg_duration = 0
        if completed_jobs:
            durations = [(s.completed_at - s.started_at).total_seconds() for s in completed_jobs]
            avg_duration = sum(durations) / len(durations)
        
        # Total credits
        total_credits_reserved = sum(s.credits_reserved for s in summaries)
        total_credits_burned = sum(s.credits_burned for s in summaries)
        
        return {
            "total_jobs": total,
            "running": running,
            "completed": completed,
            "failed": failed,
            "stale": stale,
            "success_rate": (completed / total * 100) if total > 0 else 0,
            "average_duration_seconds": avg_duration,
            "total_credits_reserved": total_credits_reserved,
            "total_credits_burned": total_credits_burned,
            "credit_efficiency": (total_credits_burned / total_credits_reserved * 100) if total_credits_reserved > 0 else 0
        }
    
    def get_inspector_data(self, job_id: str) -> Dict[str, Any]:
        """Get full inspector data for a job (for admin screen)"""
        summary = self.get_job_summary(job_id)
        if not summary:
            return {"error": "Job not found"}
        
        events = self.get_job_events(job_id, limit=200)
        
        # Group events by stage
        stages = {}
        for event in events:
            if event.stage:
                if event.stage not in stages:
                    stages[event.stage] = {"events": [], "status": "pending"}
                stages[event.stage]["events"].append(event.to_dict())
                
                if event.event_type == JobEventType.STAGE_COMPLETED:
                    stages[event.stage]["status"] = "completed"
                elif event.event_type == JobEventType.STAGE_FAILED:
                    stages[event.stage]["status"] = "failed"
                elif event.event_type == JobEventType.STAGE_STARTED:
                    if stages[event.stage]["status"] == "pending":
                        stages[event.stage]["status"] = "running"
        
        return {
            "summary": summary.to_dict(),
            "stages": stages,
            "events": [e.to_dict() for e in events],
            "event_count": len(events)
        }


# Global inspector instance
job_inspector = JobInspector()
