"""
Pipeline Recovery Service

Provides three recovery mechanisms for the clip generation pipeline:
1. Atomic commits - Saves clips to DB immediately after each render
2. Checkpoint resume - Resumes pipeline from last completed stage
3. Orphan recovery - Finds rendered clips not in DB and saves them

This ensures pipeline interruptions (server restarts, crashes) don't lose work.
"""

import os
import json
import logging
import shutil
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple
from datetime import datetime


class PipelineRecoveryService:
    """Handles recovery of interrupted clip generation pipelines."""
    
    def __init__(self, app=None, db=None):
        self.app = app
        self.db = db
        self.renders_dir = "renders"
        self.artifacts_dir = "artifacts"
        self.clips_dir = "clips"
    
    def save_clip_atomically(self, 
                             video_id: int,
                             clip_info: Dict[str, Any],
                             candidate: Dict[str, Any],
                             package: Optional[Dict[str, Any]] = None,
                             clip_number: int = 1) -> Optional[int]:
        """
        Save a clip to the database immediately after rendering.
        This is called after each clip is rendered, not at the end.
        
        Returns the clip ID if successful, None otherwise.
        """
        from models import Clip
        
        try:
            file_path = clip_info.get('output_path') or clip_info.get('file_path', '')
            
            if not file_path or not os.path.exists(file_path):
                logging.warning(f"Clip file not found for atomic save: {file_path}")
                return None
            
            scores = candidate.get('scores', {})
            final_score = candidate.get('final_score', scores.get('final_score', 0.5))
            hook_score = int(final_score * 100)
            
            clip_duration = candidate.get('duration', 0)
            clip_start = candidate.get('start', candidate.get('start_time', 0))
            clip_end = candidate.get('end', candidate.get('end_time', 0))
            if not clip_duration:
                clip_duration = clip_end - clip_start
            
            clip_title = ''
            clip_theme = 'general'
            hook_line = ''
            reasons_list = []
            platform_fit_obj = candidate.get('platform_fit', {'shorts': 0.8, 'reels': 0.8, 'tiktok': 0.8})
            
            if package:
                clip_title = package.get('title', '') or candidate.get('title', '') or f"Viral Moment #{clip_number}"
                clip_theme = package.get('theme', '') or candidate.get('theme', '') or 'general'
                hook_line = candidate.get('hook_line', '') or ''
                reasons_list = package.get('reasons', [])
            else:
                clip_title = candidate.get('title', '') or clip_info.get('title', '') or f"Viral Moment #{clip_number}"
                hook_line = candidate.get('hook_line', '') or ''
            
            if not reasons_list:
                if hook_score >= 70:
                    reasons_list = ["Strong performance signals", "Good engagement potential"]
                elif hook_score >= 50:
                    reasons_list = ["Moderate engagement potential"]
                else:
                    reasons_list = ["Low confidence - manual review recommended"]
            
            classifications = candidate.get('classifications', {})
            
            new_clip = Clip(
                video_id=video_id,
                clip_number=clip_number,
                title=clip_title,
                theme=clip_theme,
                hook_line=hook_line,
                reasons=json.dumps(reasons_list),
                platform_fit=json.dumps(platform_fit_obj),
                file_path=file_path,
                start_time=clip_start,
                end_time=clip_end,
                duration=clip_duration,
                transcript_text=candidate.get('transcript', ''),
                hook_score=hook_score,
                reason=package.get('description', '') if package else '',
                status='rendering',
                hook=scores.get('hook', 0),
                flow=scores.get('payoff', 0),
                value=scores.get('clarity', 0),
                trend=scores.get('emotion', 0),
                visual_engagement=scores.get('visual_change', 0),
                visual_quality=scores.get('subtitle_readability', 0),
                visual_dynamics=0.0,
                visual_score=final_score,
                visual_notes=json.dumps(classifications),
                trend_enhanced=final_score
            )
            
            self.db.session.add(new_clip)
            self.db.session.commit()
            
            logging.info(f"Atomically saved clip {new_clip.id} for video {video_id}")
            return new_clip.id
            
        except Exception as e:
            logging.error(f"Failed to atomically save clip: {e}")
            self.db.session.rollback()
            return None
    
    def finalize_clips(self, video_id: int, packages: List[Dict[str, Any]]) -> int:
        """
        Finalize clips after packaging is complete.
        Updates status to 'created' and adds metadata from packages.
        
        Returns count of clips finalized.
        """
        from models import Clip
        
        try:
            clips = Clip.query.filter_by(video_id=video_id, status='rendering').all()
            
            package_lookup = {p.get('candidate_id'): p for p in packages}
            
            finalized = 0
            for clip in clips:
                clip.status = 'created'
                
                pkg = None
                for p in packages:
                    if p.get('rank') == clip.clip_number:
                        pkg = p
                        break
                
                if pkg:
                    if not clip.title or clip.title.startswith('Viral Moment'):
                        clip.title = pkg.get('title', clip.title)
                    clip.reason = pkg.get('description', clip.reason)
                    clip.best_platform = pkg.get('best_platform', 'all')
                    clip.trend_matches = json.dumps(pkg.get('hashtags', []))
                    clip.trend_opportunities = json.dumps(pkg.get('trend_hooks', []))
                
                finalized += 1
            
            self.db.session.commit()
            logging.info(f"Finalized {finalized} clips for video {video_id}")
            return finalized
            
        except Exception as e:
            logging.error(f"Failed to finalize clips: {e}")
            self.db.session.rollback()
            return 0
    
    def get_checkpoint(self, video_id: int) -> Optional[Dict[str, Any]]:
        """
        Get the last checkpoint for a video's pipeline.
        Returns checkpoint data if found.
        """
        checkpoint_path = os.path.join(self.artifacts_dir, str(video_id), "checkpoint.json")
        
        if os.path.exists(checkpoint_path):
            try:
                with open(checkpoint_path, 'r') as f:
                    return json.load(f)
            except Exception as e:
                logging.error(f"Failed to read checkpoint for video {video_id}: {e}")
        
        return None
    
    def can_resume(self, video_id: int) -> Tuple[bool, str]:
        """
        Check if a pipeline can be resumed.
        Returns (can_resume, resume_stage).
        """
        checkpoint = self.get_checkpoint(video_id)
        
        if not checkpoint:
            return False, "No checkpoint found"
        
        last_stage = checkpoint.get('last_completed_stage')
        
        if last_stage == 'packaging':
            return False, "Pipeline already completed"
        
        if last_stage in ['timeline', 'angles', 'concepts', 'candidates', 
                          'classification', 'ranking', 'rendering']:
            return True, last_stage
        
        return False, f"Unknown stage: {last_stage}"
    
    def recover_orphaned_clips(self, video_id: int, video_slug: Optional[str] = None) -> Dict[str, Any]:
        """
        Find rendered clips that exist on disk but not in the database.
        Attempts to recover them using available artifact data.
        
        Returns recovery status with counts.
        """
        from models import Clip, Video
        
        result = {
            'video_id': video_id,
            'clips_found_on_disk': 0,
            'clips_in_database': 0,
            'clips_recovered': 0,
            'errors': []
        }
        
        try:
            video = Video.query.get(video_id)
            if not video:
                result['errors'].append(f"Video {video_id} not found")
                return result
            
            if not video_slug:
                video_slug = Path(video.file_path).stem if video.file_path else str(video_id)
            
            render_dirs = [
                os.path.join(self.renders_dir, video_slug),
                os.path.join(self.renders_dir, str(video_id)),
                os.path.join(self.clips_dir, video_slug),
                os.path.join(self.clips_dir, str(video_id))
            ]
            
            rendered_files = []
            for render_dir in render_dirs:
                if os.path.exists(render_dir):
                    for f in os.listdir(render_dir):
                        if f.endswith('.mp4') and 'clip' in f.lower():
                            full_path = os.path.join(render_dir, f)
                            if os.path.isfile(full_path):
                                rendered_files.append(full_path)
            
            result['clips_found_on_disk'] = len(rendered_files)
            
            existing_clips = Clip.query.filter_by(video_id=video_id).all()
            result['clips_in_database'] = len(existing_clips)
            existing_paths = {c.file_path for c in existing_clips if c.file_path}
            
            orphaned_files = [f for f in rendered_files if f not in existing_paths]
            
            if not orphaned_files:
                return result
            
            artifacts_dir = os.path.join(self.artifacts_dir, str(video_id))
            candidates_path = os.path.join(artifacts_dir, "candidates_scored.json")
            packages_path = os.path.join(artifacts_dir, "packages.json")
            edit_plan_path = os.path.join(self.renders_dir, video_slug, "edit_plan.json")
            
            candidates = []
            packages = []
            edit_plan_clips = []
            
            if os.path.exists(candidates_path):
                with open(candidates_path, 'r') as f:
                    data = json.load(f)
                    candidates = data.get('candidates', [])
            
            if os.path.exists(packages_path):
                with open(packages_path, 'r') as f:
                    data = json.load(f)
                    packages = data.get('packages', [])
            
            if os.path.exists(edit_plan_path):
                with open(edit_plan_path, 'r') as f:
                    data = json.load(f)
                    edit_plan_clips = data.get('clips', [])
                    is_render_complete = data.get('is_complete', False)
                    
                    if edit_plan_clips and not is_render_complete:
                        logging.info(f"Found incomplete edit_plan with {len(edit_plan_clips)} clips for video {video_id}")
            
            candidate_lookup = {c.get('candidate_id'): c for c in candidates}
            package_lookup = {p.get('candidate_id'): p for p in packages}
            
            for orphan_path in orphaned_files:
                try:
                    filename = os.path.basename(orphan_path)
                    
                    clip_num = 1
                    import re
                    num_match = re.search(r'clip[_-]?(\d+)', filename, re.IGNORECASE)
                    if num_match:
                        clip_num = int(num_match.group(1))
                    
                    candidate = None
                    package = None
                    
                    for ep_clip in edit_plan_clips:
                        if ep_clip.get('clip_number') == clip_num:
                            cid = ep_clip.get('candidate_id')
                            candidate = candidate_lookup.get(cid)
                            package = package_lookup.get(cid)
                            break
                    
                    if not candidate and clip_num <= len(candidates):
                        candidate = candidates[clip_num - 1]
                        cid = candidate.get('candidate_id')
                        package = package_lookup.get(cid)
                    
                    if candidate:
                        clip_info = {
                            'output_path': orphan_path,
                            'clip_number': clip_num
                        }
                        
                        clip_id = self.save_clip_atomically(
                            video_id=video_id,
                            clip_info=clip_info,
                            candidate=candidate,
                            package=package,
                            clip_number=clip_num
                        )
                        
                        if clip_id:
                            from models import Clip
                            clip = Clip.query.get(clip_id)
                            if clip:
                                clip.status = 'created'
                                self.db.session.commit()
                            result['clips_recovered'] += 1
                    else:
                        scores_dict = {'hook': 0.7, 'payoff': 0.6}
                        candidate = {
                            'start': 0,
                            'end': 30,
                            'duration': 30,
                            'final_score': 0.7,
                            'scores': scores_dict,
                            'transcript': '',
                            'title': f'Recovered Clip #{clip_num}',
                            'classifications': {}
                        }
                        
                        clip_info = {
                            'output_path': orphan_path,
                            'clip_number': clip_num
                        }
                        
                        clip_id = self.save_clip_atomically(
                            video_id=video_id,
                            clip_info=clip_info,
                            candidate=candidate,
                            package=None,
                            clip_number=clip_num
                        )
                        
                        if clip_id:
                            from models import Clip
                            clip = Clip.query.get(clip_id)
                            if clip:
                                clip.status = 'created'
                                self.db.session.commit()
                            result['clips_recovered'] += 1
                
                except Exception as e:
                    result['errors'].append(f"Failed to recover {orphan_path}: {str(e)}")
            
            return result
            
        except Exception as e:
            result['errors'].append(f"Recovery failed: {str(e)}")
            logging.error(f"Orphan recovery failed for video {video_id}: {e}")
            return result
    
    def run_recovery_scan(self) -> Dict[str, Any]:
        """
        Scan all videos for orphaned clips and attempt recovery.
        Returns summary of all recoveries.
        """
        from models import Video, ClipGenerationJob
        
        result = {
            'videos_scanned': 0,
            'videos_with_orphans': 0,
            'total_clips_recovered': 0,
            'details': []
        }
        
        try:
            stale_jobs = ClipGenerationJob.query.filter(
                ClipGenerationJob.status.in_(['rendering', 'packaging']),
                ClipGenerationJob.completed_at.is_(None)
            ).all()
            
            for job in stale_jobs:
                result['videos_scanned'] += 1
                
                recovery = self.recover_orphaned_clips(job.video_id)
                
                if recovery['clips_recovered'] > 0:
                    result['videos_with_orphans'] += 1
                    result['total_clips_recovered'] += recovery['clips_recovered']
                    
                    job.status = 'completed'
                    job.current_step = 'recovered'
                    job.progress_percent = 100
                    job.completed_at = datetime.utcnow()
                    job.clips_completed = recovery['clips_in_database'] + recovery['clips_recovered']
                    self.db.session.commit()
                
                result['details'].append(recovery)
            
            return result
            
        except Exception as e:
            result['errors'] = [str(e)]
            logging.error(f"Recovery scan failed: {e}")
            return result


pipeline_recovery = None

def get_recovery_service():
    """Get the singleton recovery service instance."""
    global pipeline_recovery
    if pipeline_recovery is None:
        from app import app, db
        pipeline_recovery = PipelineRecoveryService(app, db)
    return pipeline_recovery
