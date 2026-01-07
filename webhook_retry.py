"""
Elite Webhook Retry System - Exponential backoff for external service webhooks.
Handles Stripe, payment, and other critical webhook retries reliably.
"""
import os
import time
import logging
import threading
import json
import hashlib
from datetime import datetime, timedelta
from typing import Callable, Dict, Any, Optional, List
from dataclasses import dataclass, field
from functools import wraps
import requests

logger = logging.getLogger(__name__)


@dataclass
class RetryConfig:
    """Configuration for retry behavior."""
    max_retries: int = 5
    base_delay_seconds: float = 1.0
    max_delay_seconds: float = 300.0
    exponential_base: float = 2.0
    jitter: bool = True


@dataclass
class WebhookJob:
    """Represents a webhook delivery attempt."""
    job_id: str
    url: str
    payload: Dict[str, Any]
    headers: Dict[str, str] = field(default_factory=dict)
    method: str = "POST"
    attempt: int = 0
    max_retries: int = 5
    next_retry_at: Optional[datetime] = None
    created_at: datetime = field(default_factory=datetime.now)
    last_error: Optional[str] = None
    status: str = "pending"


class WebhookRetryQueue:
    """
    In-memory webhook retry queue with exponential backoff.
    For production, consider backing with Redis or database.
    """
    
    def __init__(self, config: RetryConfig = None):
        self.config = config or RetryConfig()
        self.pending_jobs: Dict[str, WebhookJob] = {}
        self.completed_jobs: Dict[str, WebhookJob] = {}
        self.failed_jobs: Dict[str, WebhookJob] = {}
        self.lock = threading.RLock()
        self._running = False
        self._worker_thread: Optional[threading.Thread] = None
    
    def enqueue(
        self,
        url: str,
        payload: Dict[str, Any],
        headers: Dict[str, str] = None,
        job_id: str = None
    ) -> str:
        """Add a webhook to the retry queue."""
        if job_id is None:
            job_id = hashlib.md5(
                f"{url}{json.dumps(payload, sort_keys=True)}{time.time()}".encode()
            ).hexdigest()[:12]
        
        job = WebhookJob(
            job_id=job_id,
            url=url,
            payload=payload,
            headers=headers or {},
            max_retries=self.config.max_retries
        )
        
        with self.lock:
            self.pending_jobs[job_id] = job
        
        logger.info(f"Webhook job {job_id} enqueued for {url}")
        return job_id
    
    def _calculate_delay(self, attempt: int) -> float:
        """Calculate delay with exponential backoff and jitter."""
        import random
        delay = min(
            self.config.base_delay_seconds * (self.config.exponential_base ** attempt),
            self.config.max_delay_seconds
        )
        if self.config.jitter:
            delay *= (0.5 + random.random())
        return delay
    
    def _process_job(self, job: WebhookJob) -> bool:
        """Attempt to deliver a webhook."""
        try:
            response = requests.request(
                method=job.method,
                url=job.url,
                json=job.payload,
                headers={
                    "Content-Type": "application/json",
                    "X-Webhook-Attempt": str(job.attempt + 1),
                    "X-Webhook-Job-ID": job.job_id,
                    **job.headers
                },
                timeout=30
            )
            
            if response.status_code >= 200 and response.status_code < 300:
                logger.info(f"Webhook {job.job_id} delivered successfully (attempt {job.attempt + 1})")
                job.status = "completed"
                with self.lock:
                    self.completed_jobs[job.job_id] = job
                    if job.job_id in self.pending_jobs:
                        del self.pending_jobs[job.job_id]
                return True
            else:
                job.last_error = f"HTTP {response.status_code}: {response.text[:200]}"
                logger.warning(f"Webhook {job.job_id} failed: {job.last_error}")
                
        except requests.exceptions.Timeout:
            job.last_error = "Request timeout"
            logger.warning(f"Webhook {job.job_id} timed out")
        except requests.exceptions.ConnectionError as e:
            job.last_error = f"Connection error: {str(e)[:100]}"
            logger.warning(f"Webhook {job.job_id} connection failed: {e}")
        except Exception as e:
            job.last_error = str(e)[:200]
            logger.error(f"Webhook {job.job_id} error: {e}")
        
        job.attempt += 1
        
        if job.attempt >= job.max_retries:
            job.status = "failed"
            with self.lock:
                self.failed_jobs[job.job_id] = job
                if job.job_id in self.pending_jobs:
                    del self.pending_jobs[job.job_id]
            logger.error(f"Webhook {job.job_id} permanently failed after {job.attempt} attempts")
            return False
        
        delay = self._calculate_delay(job.attempt)
        job.next_retry_at = datetime.now() + timedelta(seconds=delay)
        job.status = "pending_retry"
        logger.info(f"Webhook {job.job_id} scheduled for retry in {delay:.1f}s (attempt {job.attempt + 1})")
        return False
    
    def process_pending(self):
        """Process all pending jobs that are ready for retry."""
        now = datetime.now()
        jobs_to_process = []
        
        with self.lock:
            for job in list(self.pending_jobs.values()):
                if job.next_retry_at is None or job.next_retry_at <= now:
                    jobs_to_process.append(job)
        
        for job in jobs_to_process:
            self._process_job(job)
    
    def start_worker(self, interval_seconds: float = 1.0):
        """Start background worker thread."""
        if self._running:
            return
        
        self._running = True
        
        def worker():
            while self._running:
                try:
                    self.process_pending()
                except Exception as e:
                    logger.error(f"Webhook worker error: {e}")
                time.sleep(interval_seconds)
        
        self._worker_thread = threading.Thread(target=worker, daemon=True)
        self._worker_thread.start()
        logger.info("Webhook retry worker started")
    
    def stop_worker(self):
        """Stop background worker thread."""
        self._running = False
        if self._worker_thread:
            self._worker_thread.join(timeout=5)
    
    def get_stats(self) -> Dict[str, Any]:
        """Get queue statistics."""
        with self.lock:
            return {
                "pending": len(self.pending_jobs),
                "completed": len(self.completed_jobs),
                "failed": len(self.failed_jobs),
                "config": {
                    "max_retries": self.config.max_retries,
                    "base_delay": self.config.base_delay_seconds,
                    "max_delay": self.config.max_delay_seconds
                }
            }


webhook_queue = WebhookRetryQueue()


def with_retry(
    url: str,
    payload: Dict[str, Any],
    headers: Dict[str, str] = None,
    sync: bool = False
) -> str:
    """
    Send a webhook with automatic retry handling.
    
    Args:
        url: Target webhook URL
        payload: JSON payload
        headers: Optional headers
        sync: If True, attempt delivery synchronously first
    
    Returns:
        Job ID for tracking
    """
    job_id = webhook_queue.enqueue(url, payload, headers)
    
    if sync:
        webhook_queue.process_pending()
    
    return job_id


def send_stripe_webhook(event_type: str, data: Dict[str, Any]) -> str:
    """Send a Stripe-style webhook event."""
    webhook_url = os.environ.get('STRIPE_WEBHOOK_URL')
    if not webhook_url:
        logger.warning("STRIPE_WEBHOOK_URL not configured")
        return None
    
    payload = {
        "type": event_type,
        "data": data,
        "created": int(time.time())
    }
    
    return with_retry(webhook_url, payload, sync=True)


def send_notification_webhook(
    event_type: str,
    user_id: str,
    data: Dict[str, Any]
) -> Optional[str]:
    """Send a notification webhook for internal events."""
    webhook_url = os.environ.get('NOTIFICATION_WEBHOOK_URL')
    if not webhook_url:
        return None
    
    payload = {
        "event": event_type,
        "user_id": user_id,
        "data": data,
        "timestamp": datetime.now().isoformat()
    }
    
    return with_retry(webhook_url, payload)
