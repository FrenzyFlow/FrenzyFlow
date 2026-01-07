"""
Elite Metrics Service - Real-time processing stats and health monitoring.
Provides observability into system performance and processing queue.
"""
import os
import time
import threading
import logging
from datetime import datetime, timedelta
from typing import Dict, Any, Optional, List
from dataclasses import dataclass, field
from collections import deque
import statistics

logger = logging.getLogger(__name__)


@dataclass
class RequestMetric:
    """Single request metric."""
    path: str
    method: str
    status_code: int
    duration_ms: float
    timestamp: datetime = field(default_factory=datetime.now)


@dataclass 
class ProcessingMetric:
    """Video/clip processing metric."""
    job_type: str
    job_id: str
    duration_ms: float
    success: bool
    error: Optional[str] = None
    timestamp: datetime = field(default_factory=datetime.now)


class MetricsCollector:
    """
    Collects and aggregates metrics for monitoring.
    Uses circular buffers for memory efficiency.
    """
    
    def __init__(self, max_samples: int = 10000):
        self.max_samples = max_samples
        self.request_metrics: deque = deque(maxlen=max_samples)
        self.processing_metrics: deque = deque(maxlen=max_samples)
        self.error_counts: Dict[str, int] = {}
        self.lock = threading.RLock()
        self._start_time = datetime.now()
        
        self._counters = {
            "requests_total": 0,
            "requests_success": 0,
            "requests_error": 0,
            "clips_generated": 0,
            "clips_failed": 0,
            "videos_downloaded": 0,
            "videos_failed": 0,
            "cache_hits": 0,
            "cache_misses": 0,
        }
    
    def record_request(
        self,
        path: str,
        method: str,
        status_code: int,
        duration_ms: float
    ):
        """Record an HTTP request metric."""
        metric = RequestMetric(
            path=path,
            method=method,
            status_code=status_code,
            duration_ms=duration_ms
        )
        with self.lock:
            self.request_metrics.append(metric)
            self._counters["requests_total"] += 1
            if status_code < 400:
                self._counters["requests_success"] += 1
            else:
                self._counters["requests_error"] += 1
    
    def record_processing(
        self,
        job_type: str,
        job_id: str,
        duration_ms: float,
        success: bool,
        error: str = None
    ):
        """Record a processing job metric."""
        metric = ProcessingMetric(
            job_type=job_type,
            job_id=job_id,
            duration_ms=duration_ms,
            success=success,
            error=error
        )
        with self.lock:
            self.processing_metrics.append(metric)
            if job_type == "clip":
                if success:
                    self._counters["clips_generated"] += 1
                else:
                    self._counters["clips_failed"] += 1
            elif job_type == "download":
                if success:
                    self._counters["videos_downloaded"] += 1
                else:
                    self._counters["videos_failed"] += 1
    
    def record_cache(self, hit: bool):
        """Record a cache hit or miss."""
        with self.lock:
            if hit:
                self._counters["cache_hits"] += 1
            else:
                self._counters["cache_misses"] += 1
    
    def increment(self, counter: str, amount: int = 1):
        """Increment a counter."""
        with self.lock:
            if counter in self._counters:
                self._counters[counter] += amount
    
    def get_request_stats(self, window_minutes: int = 5) -> Dict[str, Any]:
        """Get request statistics for the last N minutes."""
        cutoff = datetime.now() - timedelta(minutes=window_minutes)
        
        with self.lock:
            recent = [m for m in self.request_metrics if m.timestamp >= cutoff]
        
        if not recent:
            return {
                "window_minutes": window_minutes,
                "request_count": 0,
                "avg_duration_ms": 0,
                "p50_ms": 0,
                "p95_ms": 0,
                "p99_ms": 0,
                "error_rate": 0
            }
        
        durations = [m.duration_ms for m in recent]
        errors = sum(1 for m in recent if m.status_code >= 400)
        sorted_durations = sorted(durations)
        
        def percentile(data, p):
            if not data:
                return 0
            idx = int(len(data) * p / 100)
            return data[min(idx, len(data) - 1)]
        
        return {
            "window_minutes": window_minutes,
            "request_count": len(recent),
            "requests_per_minute": len(recent) / window_minutes,
            "avg_duration_ms": round(statistics.mean(durations), 2),
            "p50_ms": round(percentile(sorted_durations, 50), 2),
            "p95_ms": round(percentile(sorted_durations, 95), 2),
            "p99_ms": round(percentile(sorted_durations, 99), 2),
            "error_count": errors,
            "error_rate": round(errors / len(recent) * 100, 2)
        }
    
    def get_processing_stats(self, window_minutes: int = 60) -> Dict[str, Any]:
        """Get processing statistics for the last N minutes."""
        cutoff = datetime.now() - timedelta(minutes=window_minutes)
        
        with self.lock:
            recent = [m for m in self.processing_metrics if m.timestamp >= cutoff]
        
        clip_jobs = [m for m in recent if m.job_type == "clip"]
        download_jobs = [m for m in recent if m.job_type == "download"]
        
        def job_stats(jobs):
            if not jobs:
                return {"count": 0, "success_rate": 0, "avg_duration_ms": 0}
            success = sum(1 for j in jobs if j.success)
            durations = [j.duration_ms for j in jobs]
            return {
                "count": len(jobs),
                "success": success,
                "failed": len(jobs) - success,
                "success_rate": round(success / len(jobs) * 100, 2),
                "avg_duration_ms": round(statistics.mean(durations), 2) if durations else 0
            }
        
        return {
            "window_minutes": window_minutes,
            "clips": job_stats(clip_jobs),
            "downloads": job_stats(download_jobs),
            "total_jobs": len(recent)
        }
    
    def get_counters(self) -> Dict[str, int]:
        """Get all counters."""
        with self.lock:
            return self._counters.copy()
    
    def get_cache_stats(self) -> Dict[str, Any]:
        """Get cache hit/miss statistics."""
        with self.lock:
            hits = self._counters["cache_hits"]
            misses = self._counters["cache_misses"]
            total = hits + misses
        
        return {
            "hits": hits,
            "misses": misses,
            "total": total,
            "hit_rate": round(hits / total * 100, 2) if total > 0 else 0
        }
    
    def get_uptime(self) -> Dict[str, Any]:
        """Get uptime information."""
        uptime = datetime.now() - self._start_time
        return {
            "started_at": self._start_time.isoformat(),
            "uptime_seconds": int(uptime.total_seconds()),
            "uptime_human": str(uptime).split('.')[0]
        }
    
    def get_dashboard_data(self) -> Dict[str, Any]:
        """Get all metrics for dashboard display."""
        return {
            "uptime": self.get_uptime(),
            "requests": self.get_request_stats(5),
            "processing": self.get_processing_stats(60),
            "cache": self.get_cache_stats(),
            "counters": self.get_counters()
        }
    
    def reset(self):
        """Reset all metrics."""
        with self.lock:
            self.request_metrics.clear()
            self.processing_metrics.clear()
            self.error_counts.clear()
            for key in self._counters:
                self._counters[key] = 0


metrics = MetricsCollector()


def record_request_metric(path: str, method: str, status_code: int, duration_ms: float):
    """Convenience function to record request metric."""
    metrics.record_request(path, method, status_code, duration_ms)


def record_processing_metric(job_type: str, job_id: str, duration_ms: float, success: bool, error: str = None):
    """Convenience function to record processing metric."""
    metrics.record_processing(job_type, job_id, duration_ms, success, error)
