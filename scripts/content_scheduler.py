#!/usr/bin/env python3
"""
Frenzy Content Scheduler Bot
Automates scheduled content processing and clip generation
"""

import os
import sys
import json
import time
import logging
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

class ContentScheduler:
    def __init__(self):
        self.scheduled_jobs = []
        self.processed_videos = set()
    
    def add_job(self, video_id, scheduled_time, options=None):
        """Add a video processing job to the queue"""
        job = {
            'video_id': video_id,
            'scheduled_time': scheduled_time,
            'options': options or {},
            'status': 'pending',
            'created_at': datetime.utcnow().isoformat()
        }
        self.scheduled_jobs.append(job)
        logger.info(f"Scheduled job for video {video_id} at {scheduled_time}")
        return job
    
    def get_due_jobs(self):
        """Get all jobs that are due for processing"""
        now = datetime.utcnow()
        due = []
        for job in self.scheduled_jobs:
            if job['status'] == 'pending':
                scheduled = datetime.fromisoformat(job['scheduled_time'])
                if scheduled <= now:
                    due.append(job)
        return due
    
    def process_job(self, job):
        """Process a scheduled job"""
        from app import app, db
        from models import Video
        from routes import generate_clips_task
        
        video_id = job['video_id']
        options = job['options']
        
        with app.app_context():
            video = Video.query.get(video_id)
            if not video or not video.file_path:
                job['status'] = 'failed'
                job['error'] = 'Video not found'
                logger.error(f"Video {video_id} not found")
                return False
            
            if video_id in self.processed_videos:
                job['status'] = 'skipped'
                logger.info(f"Video {video_id} already processed")
                return True
            
            logger.info(f"Processing video {video_id}: {video.filename}")
            
            try:
                generate_clips_task(
                    video_id=video_id,
                    video_path=video.file_path,
                    num_clips=options.get('num_clips', 3),
                    add_captions=options.get('add_captions', True),
                    aspect_ratio=options.get('aspect_ratio', 'original'),
                    caption_style=options.get('caption_style', 'modern'),
                    animated_captions=options.get('animated_captions', True),
                    language=options.get('language', 'auto')
                )
                
                job['status'] = 'completed'
                job['completed_at'] = datetime.utcnow().isoformat()
                self.processed_videos.add(video_id)
                logger.info(f"Successfully processed video {video_id}")
                return True
            
            except Exception as e:
                job['status'] = 'failed'
                job['error'] = str(e)
                logger.error(f"Failed to process video {video_id}: {e}")
                return False
    
    def run_scheduler(self, check_interval=60):
        """Run the scheduler loop"""
        logger.info("Starting Frenzy Content Scheduler")
        logger.info(f"Check interval: {check_interval} seconds")
        
        while True:
            due_jobs = self.get_due_jobs()
            
            if due_jobs:
                logger.info(f"Found {len(due_jobs)} due jobs")
                for job in due_jobs:
                    self.process_job(job)
            
            time.sleep(check_interval)
    
    def save_state(self, filepath='scheduler_state.json'):
        """Save scheduler state to file"""
        state = {
            'scheduled_jobs': self.scheduled_jobs,
            'processed_videos': list(self.processed_videos),
            'saved_at': datetime.utcnow().isoformat()
        }
        with open(filepath, 'w') as f:
            json.dump(state, f, indent=2)
    
    def load_state(self, filepath='scheduler_state.json'):
        """Load scheduler state from file"""
        if os.path.exists(filepath):
            with open(filepath, 'r') as f:
                state = json.load(f)
                self.scheduled_jobs = state.get('scheduled_jobs', [])
                self.processed_videos = set(state.get('processed_videos', []))
                logger.info(f"Loaded {len(self.scheduled_jobs)} jobs from state")


if __name__ == '__main__':
    scheduler = ContentScheduler()
    scheduler.load_state()
    
    try:
        scheduler.run_scheduler()
    except KeyboardInterrupt:
        logger.info("Scheduler stopped")
        scheduler.save_state()
