"""
Replicate Job Manager Service
Provides persistent job tracking, real-time progress streaming, and recovery for Replicate predictions.
"""

import os
import time
import uuid
import replicate
from datetime import datetime
from typing import Dict, Optional, Any, Callable
from flask_socketio import emit


class ReplicateJobManager:
    """
    Manages Replicate API predictions with:
    - Persistent job state in database
    - Real-time progress streaming via Socket.IO
    - Polling fallback for page refresh recovery
    - Debug mode for diagnostics
    """
    
    def __init__(self, db, socketio):
        self.db = db
        self.socketio = socketio
        self.replicate_token = os.environ.get('REPLICATE_API_TOKEN')
    
    def create_job(
        self,
        user_id: str,
        model: str,
        job_type: str,
        input_data: Dict[str, Any],
        metadata: Optional[Dict[str, Any]] = None
    ) -> str:
        """
        Create a new Replicate job record.
        
        Args:
            user_id: User who initiated the job
            model: Replicate model identifier
            job_type: Type of job (broll, face_swap, background_removal, etc.)
            input_data: Input parameters for the model
            metadata: Optional additional metadata
            
        Returns:
            Job ID
        """
        from models import ReplicateJob
        
        job = ReplicateJob(
            id=str(uuid.uuid4()),
            user_id=user_id,
            model=model,
            job_type=job_type,
            input_data=input_data,
            job_metadata=metadata or {},
            status='pending',
            progress=0,
            message='Initializing...'
        )
        
        self.db.session.add(job)
        self.db.session.commit()
        
        self._emit_progress(user_id, job.id, 0, 'pending', 'Job created')
        
        return job.id
    
    def run_prediction(
        self,
        job_id: str,
        progress_callback: Optional[Callable[[int, str], None]] = None
    ) -> Optional[str]:
        """
        Run a Replicate prediction with real-time progress updates.
        
        Args:
            job_id: ID of the job to run
            progress_callback: Optional additional callback for progress updates
            
        Returns:
            Output URL if successful, None otherwise
        """
        from models import ReplicateJob
        
        job = ReplicateJob.query.get(job_id)
        if not job:
            print(f"[ReplicateJobManager] Job not found: {job_id}")
            return None
        
        if not self.replicate_token:
            self._update_job_error(job, "Replicate API token not configured")
            return None
        
        os.environ["REPLICATE_API_TOKEN"] = self.replicate_token
        
        try:
            job.status = 'starting'
            job.progress = 5
            job.message = 'Starting prediction...'
            job.started_at = datetime.now()
            self.db.session.commit()
            
            self._emit_progress(job.user_id, job_id, 5, 'starting', 'Starting prediction...')
            if progress_callback:
                progress_callback(5, 'starting')
            
            model = job.model
            inputs = job.input_data or {}
            
            if ":" in model and len(model.split(":")[1]) > 20:
                version_hash = model.split(":")[1]
                prediction = replicate.predictions.create(
                    version=version_hash,
                    input=inputs
                )
            else:
                prediction = replicate.models.predictions.create(
                    model=model,
                    input=inputs
                )
            
            job.prediction_id = prediction.id
            job.replicate_status = prediction.status
            self.db.session.commit()
            
            print(f"[ReplicateJobManager] Prediction created: {prediction.id}")
            
            start_time = time.time()
            last_progress = 5
            last_emit_time = 0
            
            while prediction.status not in ["succeeded", "failed", "canceled"]:
                time.sleep(2)
                prediction.reload()
                elapsed = time.time() - start_time
                
                if prediction.status == "starting":
                    progress = min(10, 5 + int(elapsed / 3))
                elif prediction.status == "processing":
                    progress = min(90, 10 + int(elapsed / 2))
                else:
                    progress = last_progress
                
                if progress < last_progress:
                    progress = last_progress
                
                now = time.time()
                should_emit = (
                    progress > last_progress or 
                    (now - last_emit_time > 3)
                )
                
                if should_emit:
                    last_progress = progress
                    last_emit_time = now
                    
                    message = f"{prediction.status.title()}... {progress}%"
                    
                    job.status = prediction.status
                    job.progress = progress
                    job.message = message
                    job.replicate_status = prediction.status
                    job.replicate_logs = str(prediction.logs)[:2000] if prediction.logs else None
                    self.db.session.commit()
                    
                    self._emit_progress(job.user_id, job_id, progress, prediction.status, message)
                    if progress_callback:
                        progress_callback(progress, prediction.status)
                
                if elapsed > 360:
                    self._update_job_error(job, "Prediction timed out after 6 minutes")
                    if progress_callback:
                        progress_callback(0, "timeout")
                    return None
            
            if prediction.status == "succeeded":
                job.status = 'succeeded'
                job.progress = 95
                job.message = 'Downloading result...'
                job.replicate_status = 'succeeded'
                self.db.session.commit()
                
                self._emit_progress(job.user_id, job_id, 95, 'downloading', 'Downloading result...')
                if progress_callback:
                    progress_callback(95, 'downloading')
                
                output = prediction.output
                if isinstance(output, list):
                    output_url = output[0] if output else None
                else:
                    output_url = output
                
                job.output_url = output_url
                job.progress = 100
                job.message = 'Complete'
                job.completed_at = datetime.now()
                self.db.session.commit()
                
                self._emit_progress(job.user_id, job_id, 100, 'succeeded', 'Complete', output_url)
                if progress_callback:
                    progress_callback(100, 'complete')
                
                return output_url
                
            elif prediction.status == "failed":
                error_msg = str(prediction.error) if prediction.error else "Unknown error"
                self._update_job_error(job, error_msg)
                if progress_callback:
                    progress_callback(0, f"failed: {error_msg[:100]}")
                return None
            else:
                self._update_job_error(job, "Prediction canceled")
                if progress_callback:
                    progress_callback(0, "canceled")
                return None
                
        except replicate.exceptions.ReplicateError as e:
            self._update_job_error(job, f"API error: {str(e)}")
            if progress_callback:
                progress_callback(0, f"API error: {str(e)[:100]}")
            return None
        except Exception as e:
            self._update_job_error(job, str(e))
            if progress_callback:
                progress_callback(0, f"error: {str(e)[:100]}")
            return None
    
    def get_job_status(self, job_id: str) -> Optional[Dict[str, Any]]:
        """Get current job status for polling fallback."""
        from models import ReplicateJob
        
        job = ReplicateJob.query.get(job_id)
        if not job:
            return None
        
        return job.to_dict()
    
    def get_user_jobs(self, user_id: str, limit: int = 10) -> list:
        """Get recent jobs for a user."""
        from models import ReplicateJob
        
        jobs = ReplicateJob.query.filter_by(user_id=user_id)\
            .order_by(ReplicateJob.created_at.desc())\
            .limit(limit)\
            .all()
        
        return [job.to_dict() for job in jobs]
    
    def get_active_jobs(self, user_id: str) -> list:
        """Get currently running jobs for a user."""
        from models import ReplicateJob
        
        active_statuses = ['pending', 'starting', 'processing']
        jobs = ReplicateJob.query.filter(
            ReplicateJob.user_id == user_id,
            ReplicateJob.status.in_(active_statuses)
        ).order_by(ReplicateJob.created_at.desc()).all()
        
        return [job.to_dict() for job in jobs]
    
    def resume_stale_job(self, job_id: str) -> bool:
        """
        Check and resume a stale job by querying Replicate directly.
        Useful for recovering after page refresh.
        """
        from models import ReplicateJob
        
        job = ReplicateJob.query.get(job_id)
        if not job or not job.prediction_id:
            return False
        
        if not self.replicate_token:
            return False
        
        os.environ["REPLICATE_API_TOKEN"] = self.replicate_token
        
        try:
            prediction = replicate.predictions.get(job.prediction_id)
            
            job.replicate_status = prediction.status
            
            if prediction.status == "succeeded":
                output = prediction.output
                if isinstance(output, list):
                    output_url = output[0] if output else None
                else:
                    output_url = output
                
                job.status = 'succeeded'
                job.progress = 100
                job.message = 'Complete'
                job.output_url = output_url
                job.completed_at = datetime.now()
                self.db.session.commit()
                
                self._emit_progress(job.user_id, job_id, 100, 'succeeded', 'Complete', output_url)
                return True
                
            elif prediction.status == "failed":
                error_msg = str(prediction.error) if prediction.error else "Unknown error"
                job.status = 'failed'
                job.progress = 0
                job.message = 'Failed'
                job.error_message = error_msg
                job.completed_at = datetime.now()
                self.db.session.commit()
                
                self._emit_progress(job.user_id, job_id, 0, 'failed', error_msg[:100])
                return False
                
            elif prediction.status == "canceled":
                job.status = 'canceled'
                job.progress = 0
                job.message = 'Canceled'
                job.completed_at = datetime.now()
                self.db.session.commit()
                return False
            else:
                return True
                
        except Exception as e:
            print(f"[ReplicateJobManager] Resume error: {e}")
            return False
    
    def _emit_progress(
        self,
        user_id: str,
        job_id: str,
        progress: int,
        status: str,
        message: str,
        output_url: Optional[str] = None
    ):
        """Emit progress update via Socket.IO to user room."""
        room = f"user_{user_id}"
        
        data = {
            'job_id': job_id,
            'progress': progress,
            'status': status,
            'message': message,
            'timestamp': datetime.now().isoformat()
        }
        
        if output_url:
            data['output_url'] = output_url
        
        try:
            self.socketio.emit('replicate_job_progress', data, room=room)
        except Exception as e:
            print(f"[ReplicateJobManager] Emit error: {e}")
    
    def _update_job_error(self, job, error_msg: str):
        """Update job with error status."""
        job.status = 'failed'
        job.progress = 0
        job.message = 'Failed'
        job.error_message = error_msg[:500]
        job.completed_at = datetime.now()
        self.db.session.commit()
        
        self._emit_progress(job.user_id, job.id, 0, 'failed', error_msg[:100])


replicate_job_manager = None

def get_replicate_job_manager():
    """Get or create the singleton job manager instance."""
    global replicate_job_manager
    if replicate_job_manager is None:
        from app import db, socketio
        replicate_job_manager = ReplicateJobManager(db, socketio)
    return replicate_job_manager
