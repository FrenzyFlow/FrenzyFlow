"""
RQ Job Queue Service - Background job processing for clip generation.

Uses Redis Queue (RQ) for truly non-blocking background processing.
Jobs run in a separate worker process, freeing up the web server.
"""

import os
import json
import logging
from typing import Optional, Dict, Any, Callable
from datetime import datetime
import redis
from rq import Queue, Worker, Retry
from rq.job import Job

logger = logging.getLogger(__name__)


def get_queue_name() -> str:
    """Get environment-scoped queue name to prevent cross-environment job processing."""
    env = os.environ.get('REPLIT_DEPLOYMENT', 'development')
    if env == '1' or env.lower() == 'production':
        return 'clips:prod'
    return 'clips:dev'


class JobQueueService:
    """Manages background job queuing and status tracking."""
    
    QUEUE_NAME = get_queue_name()
    PROGRESS_KEY_PREFIX = "job_progress:"
    JOB_TIMEOUT = 3600
    
    def __init__(self, redis_url: Optional[str] = None):
        self.redis_url = redis_url or os.environ.get('REDIS_URL')
        if not self.redis_url:
            logger.warning("REDIS_URL not set, job queue disabled")
            self.enabled = False
            self.redis_conn = None
            self.queue = None
        else:
            try:
                self.redis_conn = redis.from_url(self.redis_url)
                self.redis_conn.ping()
                self.queue = Queue(self.QUEUE_NAME, connection=self.redis_conn)
                self.enabled = True
                logger.info(f"Job queue initialized with Redis")
            except Exception as e:
                logger.error(f"Failed to connect to Redis: {e}")
                self.enabled = False
                self.redis_conn = None
                self.queue = None
    
    def enqueue_clip_generation(self, 
                                 video_id: int,
                                 video_path: str,
                                 num_clips: int = 10,
                                 add_captions: bool = True,
                                 caption_style: str = "modern",
                                 aspect_ratio: str = "9:16",
                                 user_id: Optional[int] = None,
                                 job_id: Optional[int] = None,
                                 apply_watermark: bool = False,
                                 custom_logo_path: Optional[str] = None) -> Optional[str]:
        """
        Queue a clip generation job.
        
        Returns the RQ job ID if successful, None if queue is disabled.
        """
        if not self.enabled:
            logger.warning("Job queue disabled, returning None")
            return None
        
        job_meta = {
            'video_id': video_id,
            'video_path': video_path,
            'num_clips': num_clips,
            'add_captions': add_captions,
            'caption_style': caption_style,
            'aspect_ratio': aspect_ratio,
            'user_id': user_id,
            'db_job_id': job_id,
            'apply_watermark': apply_watermark,
            'custom_logo_path': custom_logo_path,
            'queued_at': datetime.utcnow().isoformat()
        }
        
        rq_job = self.queue.enqueue(
            run_clip_pipeline_job,
            kwargs=job_meta,
            job_timeout=self.JOB_TIMEOUT,
            result_ttl=86400,
            failure_ttl=86400,
            meta={'video_id': video_id, 'user_id': user_id},
            retry=Retry(max=2, interval=[30, 60])
        )
        
        self._set_progress(rq_job.id, {
            'status': 'queued',
            'stage': 'pending',
            'progress': 0,
            'video_id': video_id,
            'queued_at': job_meta['queued_at']
        })
        
        logger.info(f"Enqueued clip generation job {rq_job.id} for video {video_id}")
        return rq_job.id
    
    def get_job_status(self, rq_job_id: str) -> Optional[Dict[str, Any]]:
        """Get the status of a queued job."""
        if not self.enabled:
            return None
        
        try:
            job = Job.fetch(rq_job_id, connection=self.redis_conn)
            progress = self._get_progress(rq_job_id)
            
            status = {
                'rq_job_id': rq_job_id,
                'status': job.get_status(),
                'enqueued_at': job.enqueued_at.isoformat() if job.enqueued_at else None,
                'started_at': job.started_at.isoformat() if job.started_at else None,
                'ended_at': job.ended_at.isoformat() if job.ended_at else None,
                'result': job.result,
                'exc_info': str(job.exc_info) if job.exc_info else None,
                'progress': progress
            }
            return status
        except Exception as e:
            logger.error(f"Failed to get job status: {e}")
            return None
    
    def update_progress(self, rq_job_id: str, stage: str, progress: int, 
                        extra: Optional[Dict] = None):
        """Update job progress (called from within the worker)."""
        if not self.redis_conn:
            return
        
        data = {
            'status': 'processing',
            'stage': stage,
            'progress': progress,
            'updated_at': datetime.utcnow().isoformat()
        }
        if extra:
            data.update(extra)
        
        self._set_progress(rq_job_id, data)
    
    def _set_progress(self, rq_job_id: str, data: Dict):
        """Store progress data in Redis."""
        if not self.redis_conn:
            return
        key = f"{self.PROGRESS_KEY_PREFIX}{rq_job_id}"
        self.redis_conn.setex(key, 86400, json.dumps(data))
    
    def _get_progress(self, rq_job_id: str) -> Optional[Dict]:
        """Get progress data from Redis."""
        if not self.redis_conn:
            return None
        key = f"{self.PROGRESS_KEY_PREFIX}{rq_job_id}"
        data = self.redis_conn.get(key)
        if data:
            return json.loads(data)
        return None
    
    def get_queue_stats(self) -> Dict[str, Any]:
        """Get queue statistics."""
        if not self.enabled:
            return {'enabled': False}
        
        return {
            'enabled': True,
            'queue_name': self.QUEUE_NAME,
            'pending_jobs': len(self.queue),
            'failed_jobs': self.queue.failed_job_registry.count,
            'finished_jobs': self.queue.finished_job_registry.count
        }


def run_clip_pipeline_job(video_id: int,
                          video_path: str,
                          num_clips: int = 10,
                          add_captions: bool = True,
                          caption_style: str = "modern",
                          aspect_ratio: str = "9:16",
                          user_id: Optional[int] = None,
                          db_job_id: Optional[int] = None,
                          apply_watermark: bool = False,
                          custom_logo_path: Optional[str] = None,
                          **kwargs) -> Dict[str, Any]:
    """
    The actual clip generation job that runs in the RQ worker.
    
    This function is executed in a separate process by the RQ worker.
    """
    import logging
    from rq import get_current_job
    from flask_socketio import SocketIO
    from pipeline_workers.orchestrator import ClipPipelineOrchestrator
    
    logging.basicConfig(level=logging.INFO)
    logger = logging.getLogger(__name__)
    
    current_job = get_current_job()
    rq_job_id = current_job.id if current_job else None
    
    logger.info(f"Starting clip pipeline job for video {video_id}")
    
    redis_url = os.environ.get('REDIS_URL')
    redis_conn = redis.from_url(redis_url) if redis_url else None
    
    external_socketio = None
    if redis_url:
        try:
            external_socketio = SocketIO(message_queue=redis_url)
        except Exception as e:
            logger.warning(f"Could not create external SocketIO: {e}")
    
    def update_progress(pipeline_progress):
        """Progress callback that updates Redis, database and Socket.IO."""
        nonlocal external_socketio
        stage_name = pipeline_progress.current_stage.value if hasattr(pipeline_progress.current_stage, 'value') else str(pipeline_progress.current_stage)
        progress_data = pipeline_progress.to_dict()
        
        stage_weights = {
            'timeline': (0, 30),
            'vision': (30, 50),
            'angles': (50, 55),
            'concepts': (55, 60),
            'candidates': (60, 65),
            'classification': (65, 70),
            'ranking': (70, 75),
            'rendering': (75, 95),
            'packaging': (95, 100)
        }
        
        if stage_name in stage_weights:
            base, ceiling = stage_weights[stage_name]
            stage_progress = progress_data.get(f'{stage_name}_progress', 0)
            avg_progress = base + int((ceiling - base) * stage_progress / 100)
        else:
            avg_progress = int((progress_data.get('timeline_progress', 0) + 
                               progress_data.get('vision_progress', 0) + 
                               progress_data.get('rendering_progress', 0)) / 3)
        
        progress_event = {
            'status': 'processing',
            'stage': stage_name,
            'progress': avg_progress,
            'video_id': video_id,
            'rq_job_id': rq_job_id,
            'updated_at': datetime.utcnow().isoformat()
        }
        
        if redis_conn and rq_job_id:
            key = f"job_progress:{rq_job_id}"
            redis_conn.setex(key, 86400, json.dumps(progress_event))
        
        if external_socketio and user_id:
            try:
                external_socketio.emit('clip_progress', progress_event, room=f"user_{user_id}")
            except Exception as e:
                logger.debug(f"Socket.IO emit failed: {e}")
        
        if db_job_id:
            try:
                from models import ClipGenerationJob
                from app import app, db
                with app.app_context():
                    job = ClipGenerationJob.query.get(db_job_id)
                    if job:
                        job.progress_percent = avg_progress
                        job.current_step = stage_name
                        job.status = 'processing'
                        job.message = f"Stage: {stage_name} ({avg_progress}%)"
                        db.session.commit()
            except Exception as e:
                logger.warning(f"Could not update db progress: {e}")
        
        logger.info(f"[{stage_name}] {avg_progress}%")
    
    try:
        from pathlib import Path
        artifacts_dir = f"artifacts/video_{video_id}"
        output_dir = f"renders/video_{video_id}"
        os.makedirs(artifacts_dir, exist_ok=True)
        os.makedirs(output_dir, exist_ok=True)
        
        orchestrator = ClipPipelineOrchestrator(
            video_path=video_path,
            artifacts_dir=artifacts_dir,
            output_dir=output_dir,
            db_pipeline_run_id=db_job_id,
            apply_watermark=apply_watermark,
            custom_logo_path=custom_logo_path
        )
        
        result = orchestrator.run(
            progress_callback=update_progress,
            max_clips=num_clips,
            video_id=video_id
        )
        
        # Load clips from edit_plan.json (orchestrator returns result dict, not clips list)
        clips = []
        render_dir = result.get('render_dir') if isinstance(result, dict) else None
        if not render_dir:
            # Fallback: construct render_dir path
            video_basename = os.path.splitext(os.path.basename(video_path))[0]
            render_dir = os.path.join(output_dir, video_basename)
        
        edit_plan_path = os.path.join(render_dir, "edit_plan.json") if render_dir else None
        if edit_plan_path and os.path.exists(edit_plan_path):
            try:
                with open(edit_plan_path, 'r') as f:
                    edit_plan = json.load(f)
                    clips = edit_plan.get('clips', [])
                    logger.info(f"Loaded {len(clips)} clips from edit_plan.json")
            except Exception as e:
                logger.warning(f"Could not load edit_plan.json: {e}")
        
        clips_count = len(clips) if clips else 0
        
        if clips and clips_count > 0:
            from models import Clip
            from app import app, db
            with app.app_context():
                for clip_data in clips:
                    existing = Clip.query.filter_by(
                        video_id=video_id,
                        clip_number=clip_data.get('clip_number', 0)
                    ).first()
                    
                    if existing:
                        existing.file_path = clip_data.get('file_path')
                        existing.start_time = clip_data.get('start')
                        existing.end_time = clip_data.get('end')
                        existing.duration = clip_data.get('duration')
                        existing.hook_score = clip_data.get('final_score', 0) * 100
                        existing.transcript_text = clip_data.get('transcript', '')
                        existing.thumbnail_path = clip_data.get('thumbnail_path')
                        existing.hook_line = clip_data.get('hook_text')
                        existing.status = 'rendered'
                        existing.caption_style = caption_style
                        logger.info(f"Updated existing clip {existing.id} for video {video_id}")
                    else:
                        new_clip = Clip(
                            video_id=video_id,
                            clip_number=clip_data.get('clip_number', 0),
                            file_path=clip_data.get('file_path'),
                            start_time=clip_data.get('start'),
                            end_time=clip_data.get('end'),
                            duration=clip_data.get('duration'),
                            hook_score=clip_data.get('final_score', 0) * 100,
                            transcript_text=clip_data.get('transcript', ''),
                            thumbnail_path=clip_data.get('thumbnail_path'),
                            hook_line=clip_data.get('hook_text'),
                            status='rendered',
                            caption_style=caption_style
                        )
                        db.session.add(new_clip)
                        logger.info(f"Created new clip for video {video_id}, clip #{clip_data.get('clip_number')}")
                
                db.session.commit()
                logger.info(f"Saved {clips_count} clips to database for video {video_id}")
        
        completion_event = {
            'status': 'completed',
            'stage': 'completed',
            'progress': 100,
            'video_id': video_id,
            'rq_job_id': rq_job_id,
            'clips_generated': clips_count,
            'completed_at': datetime.utcnow().isoformat()
        }
        
        if redis_conn and rq_job_id:
            key = f"job_progress:{rq_job_id}"
            redis_conn.setex(key, 86400, json.dumps(completion_event))
        
        if external_socketio and user_id:
            try:
                external_socketio.emit('clip_job_completed', completion_event, room=f"user_{user_id}")
            except Exception as e:
                logger.debug(f"Socket.IO completion emit failed: {e}")
        
        # Update database job status on completion
        if db_job_id:
            try:
                from models import ClipGenerationJob
                from app import app, db
                with app.app_context():
                    job = ClipGenerationJob.query.get(db_job_id)
                    if job:
                        if clips_count > 0:
                            job.status = 'completed'
                            job.message = f'Generated {clips_count} clips'
                        else:
                            job.status = 'error'
                            job.message = 'No clips generated - quality gates rejected all candidates'
                            job.error_message = 'Quality gates rejected all candidates. Try a different video or adjust settings.'
                        job.progress_percent = 100
                        job.clips_completed = clips_count
                        job.completed_at = datetime.utcnow()
                        db.session.commit()
            except Exception as db_err:
                logger.error(f"Failed to update job status in DB on completion: {db_err}")
        
        logger.info(f"Completed clip pipeline for video {video_id}, generated {clips_count} clips")
        
        return {
            'success': True,
            'video_id': video_id,
            'clips_generated': clips_count
        }
        
    except Exception as e:
        logger.error(f"Clip pipeline failed for video {video_id}: {e}")
        
        if redis_conn and rq_job_id:
            key = f"job_progress:{rq_job_id}"
            data = {
                'status': 'failed',
                'stage': 'error',
                'progress': 0,
                'video_id': video_id,
                'error': str(e),
                'failed_at': datetime.utcnow().isoformat()
            }
            redis_conn.setex(key, 86400, json.dumps(data))
        
        if db_job_id:
            try:
                from models import ClipGenerationJob
                from app import app, db
                with app.app_context():
                    job = ClipGenerationJob.query.get(db_job_id)
                    if job:
                        job.status = 'failed'
                        job.error_message = str(e)
                        job.completed_at = datetime.utcnow()
                        db.session.commit()
            except Exception as db_err:
                logger.error(f"Failed to update job status in DB: {db_err}")
        
        raise


job_queue = None

def get_job_queue() -> JobQueueService:
    """Get the singleton job queue instance."""
    global job_queue
    if job_queue is None:
        job_queue = JobQueueService()
    return job_queue
