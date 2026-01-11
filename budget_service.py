"""
Credit Budget Service - Pre-authorization, checkpoint billing, and kill switch
Implements the margin protection system for pipeline jobs.
"""
import logging
import json
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, Tuple
from app import db

STAGE_COSTS = {
    "ingest": {"fixed": 0.5, "per_minute": 0.05},
    "probe": {"fixed": 0.1, "per_minute": 0.0},
    "timeline": {"fixed": 0.5, "per_minute": 0.1},
    "concepts": {"fixed": 0.3, "per_minute": 0.05},
    "candidates": {"fixed": 0.2, "per_minute": 0.02},
    "classification": {"fixed": 0.3, "per_minute": 0.05},
    "ranking": {"fixed": 0.1, "per_minute": 0.01},
    "rendering": {"fixed": 0.5, "per_minute": 0.15},
    "packaging": {"fixed": 0.2, "per_minute": 0.02},
}

RUNWAY_COSTS_PER_SECOND = {
    "gen4_turbo": 0.05,
    "gen4_aleph": 0.15,
    "veo3.1": 0.40,
}

RUNWAY_CREDIT_MULTIPLIER = 10

PIPELINE_STAGES = ["ingest", "probe", "timeline", "concepts", "candidates", 
                   "classification", "ranking", "rendering", "packaging"]

BUDGET_OVERAGE_THRESHOLD = 1.2


def estimate_runway_cost(model: str, duration_seconds: float) -> float:
    """Estimate credit cost for a Runway API operation."""
    cost_per_second = RUNWAY_COSTS_PER_SECOND.get(model, 0.15)
    dollar_cost = cost_per_second * duration_seconds
    credits = dollar_cost * RUNWAY_CREDIT_MULTIPLIER
    return round(credits, 2)


def get_runway_models() -> Dict[str, Dict[str, Any]]:
    """Get available Runway models with pricing info."""
    return {
        "gen4_turbo": {
            "name": "Gen-4 Turbo",
            "cost_per_second": 0.05,
            "credits_per_second": 0.5,
            "description": "Fast generation, good quality"
        },
        "gen4_aleph": {
            "name": "Gen-4 Aleph",
            "cost_per_second": 0.15,
            "credits_per_second": 1.5,
            "description": "Balanced quality and speed"
        },
        "veo3.1": {
            "name": "Veo 3.1",
            "cost_per_second": 0.40,
            "credits_per_second": 4.0,
            "description": "Premium cinema-grade quality"
        }
    }


class StageCostEstimator:
    """Estimates credit costs per pipeline stage"""
    
    def __init__(self, stage_costs: Optional[Dict] = None):
        self.stage_costs = stage_costs or STAGE_COSTS
    
    def estimate_stage(self, stage: str, duration_minutes: float, 
                       num_clips: int = 10) -> float:
        """Estimate cost for a single stage"""
        if stage not in self.stage_costs:
            return 0.5
        
        costs = self.stage_costs[stage]
        base = costs.get("fixed", 0.0)
        per_min = costs.get("per_minute", 0.0) * duration_minutes
        
        if stage == "rendering":
            per_min *= (num_clips / 10.0)
        
        return round(base + per_min, 2)
    
    def estimate_total(self, duration_minutes: float, num_clips: int = 10,
                       stages: Optional[list] = None) -> Tuple[float, Dict[str, float]]:
        """Estimate total cost across all stages"""
        stages = stages or PIPELINE_STAGES
        breakdown = {}
        total = 0.0
        
        for stage in stages:
            cost = self.estimate_stage(stage, duration_minutes, num_clips)
            breakdown[stage] = cost
            total += cost
        
        return round(total, 2), breakdown
    
    def estimate_from_video_path(self, video_path: str, num_clips: int = 10) -> Tuple[float, Dict]:
        """Get duration from video and estimate costs"""
        from services.security_utils import run_ffmpeg
        
        try:
            result = run_ffmpeg([
                'ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                '-of', 'default=noprint_wrappers=1:nokey=1', video_path
            ], timeout=30, context="probe_duration")
            
            duration_seconds = float(result.stdout.strip())
            duration_minutes = duration_seconds / 60.0
        except Exception as e:
            logging.warning(f"Could not probe video duration: {e}")
            duration_minutes = 10.0
        
        return self.estimate_total(duration_minutes, num_clips)


class CreditBudgetService:
    """Manages credit reservations, burns, and kill switch"""
    
    def __init__(self, estimator: Optional[StageCostEstimator] = None):
        self.estimator = estimator or StageCostEstimator()
    
    def check_user_balance(self, user_id: str, lock: bool = False) -> Tuple[float, float]:
        """Get user's available and total credits"""
        from models import User
        
        if lock:
            user = User.query.with_for_update().filter_by(id=user_id).first()
        else:
            user = User.query.get(user_id)
        if not user:
            return 0.0, 0.0
        
        limit = user.credits_limit or 30
        used = user.credits_used or 0
        available = max(0, limit - used)
        
        return available, limit
    
    def reserve(self, user_id: str, video_id: int, job_id: int,
                estimated_cost: float, duration_minutes: Optional[float] = None,
                num_clips: int = 10) -> Tuple[bool, Optional[str], Optional[int]]:
        """
        Reserve credits before starting expensive work.
        Returns (success, error_message, reservation_id)
        """
        from models import CreditReservation, CreditReservationStage, User, ClipGenerationJob
        
        available, limit = self.check_user_balance(user_id, lock=True)
        
        if estimated_cost > available:
            return False, f"Insufficient credits: need {estimated_cost:.1f}, have {available:.1f}", None
        
        expires_at = datetime.now() + timedelta(hours=2)
        
        reservation = CreditReservation(
            user_id=user_id,
            video_id=video_id,
            job_id=job_id,
            total_reserved=estimated_cost,
            consumed=0.0,
            remaining=estimated_cost,
            status='active',
            expires_at=expires_at,
            estimated_duration=duration_minutes,
            estimated_clips=num_clips,
            extra_data={'stages': PIPELINE_STAGES}
        )
        db.session.add(reservation)
        db.session.flush()
        
        _, breakdown = self.estimator.estimate_total(
            duration_minutes or 10.0, num_clips
        )
        
        for stage, stage_cost in breakdown.items():
            stage_record = CreditReservationStage(
                reservation_id=reservation.id,
                stage=stage,
                reserved_amount=stage_cost,
                burned_amount=0.0,
                status='pending'
            )
            db.session.add(stage_record)
        
        job = ClipGenerationJob.query.get(job_id)
        if job:
            job.reserved_credits = estimated_cost
            job.consumed_credits = 0.0
        
        db.session.commit()
        
        logging.info(f"Reserved {estimated_cost} credits for job {job_id} (reservation {reservation.id})")
        
        return True, None, reservation.id
    
    def burn_stage(self, reservation_id: int, stage: str, 
                   actual_units: Optional[float] = None) -> Tuple[bool, str]:
        """
        Burn credits for a completed stage.
        Returns (continue_allowed, message)
        Uses SELECT...FOR UPDATE to ensure atomic credit accounting.
        """
        from models import CreditReservation, CreditReservationStage, User, ClipGenerationJob
        
        reservation = CreditReservation.query.with_for_update().filter_by(id=reservation_id).first()
        if not reservation:
            return False, "Reservation not found"
        
        if reservation.status != 'active':
            return False, f"Reservation is {reservation.status}"
        
        stage_record = CreditReservationStage.query.with_for_update().filter_by(
            reservation_id=reservation_id,
            stage=stage
        ).first()
        
        if not stage_record:
            logging.warning(f"Stage {stage} not found in reservation {reservation_id}")
            return True, "Stage not tracked, continuing"
        
        burn_amount = actual_units if actual_units else stage_record.reserved_amount
        
        stage_record.burned_amount = burn_amount
        stage_record.actual_units = actual_units
        stage_record.status = 'burned'
        stage_record.burned_at = datetime.now()
        
        reservation.consumed += burn_amount
        reservation.remaining = reservation.total_reserved - reservation.consumed
        
        job = ClipGenerationJob.query.with_for_update().filter_by(id=reservation.job_id).first()
        if job:
            job.consumed_credits = reservation.consumed
        
        user = User.query.with_for_update().filter_by(id=reservation.user_id).first()
        if user:
            user.credits_used = (user.credits_used or 0) + burn_amount
        
        db.session.commit()
        
        logging.info(f"Burned {burn_amount} credits for stage {stage} (reservation {reservation_id})")
        
        if reservation.consumed > reservation.total_reserved * BUDGET_OVERAGE_THRESHOLD:
            return False, f"Budget exceeded ({reservation.consumed:.1f}/{reservation.total_reserved:.1f})"
        
        return True, f"Stage {stage} complete, {reservation.remaining:.1f} credits remaining"
    
    def check_budget(self, reservation_id: int) -> Tuple[bool, float, str]:
        """
        Check if job should continue based on remaining budget.
        Returns (can_continue, remaining, message)
        Uses SELECT...FOR UPDATE to prevent race conditions.
        """
        from models import CreditReservation
        
        reservation = CreditReservation.query.with_for_update().filter_by(id=reservation_id).first()
        if not reservation:
            return False, 0.0, "Reservation not found"
        
        if reservation.status != 'active':
            return False, 0.0, f"Reservation is {reservation.status}"
        
        remaining = reservation.total_reserved - reservation.consumed
        
        if remaining <= 0:
            return False, 0.0, "Budget exhausted"
        
        if reservation.consumed > reservation.total_reserved * BUDGET_OVERAGE_THRESHOLD:
            return False, remaining, "Budget exceeded threshold"
        
        return True, remaining, "OK"
    
    def trigger_kill_switch(self, reservation_id: int, reason: str) -> bool:
        """
        Terminate a job that exceeded its budget.
        Returns success status.
        Uses SELECT...FOR UPDATE for atomic state updates.
        """
        from models import CreditReservation, ClipGenerationJob
        
        reservation = CreditReservation.query.with_for_update().filter_by(id=reservation_id).first()
        if not reservation:
            return False
        
        reservation.status = 'terminated'
        
        job = ClipGenerationJob.query.with_for_update().filter_by(id=reservation.job_id).first()
        if job:
            job.needs_top_up = True
            job.terminated_reason = reason
            job.budget_exceeded_at = datetime.now()
            job.status = 'budget_exceeded'
        
        db.session.commit()
        
        logging.warning(f"Kill switch triggered for reservation {reservation_id}: {reason}")
        
        return True
    
    def release(self, reservation_id: int, status: str = 'completed') -> float:
        """
        Release a reservation and return unused credits.
        Returns amount of unused credits released.
        Uses SELECT...FOR UPDATE for atomic finalization.
        """
        from models import CreditReservation
        
        reservation = CreditReservation.query.with_for_update().filter_by(id=reservation_id).first()
        if not reservation:
            return 0.0
        
        unused = max(0, reservation.total_reserved - reservation.consumed)
        
        reservation.status = status
        reservation.remaining = 0
        
        db.session.commit()
        
        logging.info(f"Released reservation {reservation_id} with {unused:.1f} unused credits")
        
        return unused
    
    def fail_with_need_top_up(self, reservation_id: int, 
                               current_stage: str) -> None:
        """Mark job as needing top-up at specific stage"""
        from models import CreditReservation, ClipGenerationJob
        
        reservation = CreditReservation.query.with_for_update().filter_by(id=reservation_id).first()
        if not reservation:
            return
        
        reservation.status = 'needs_top_up'
        
        job = ClipGenerationJob.query.with_for_update().filter_by(id=reservation.job_id).first()
        if job:
            job.needs_top_up = True
            job.terminated_reason = f"Budget exhausted at {current_stage}"
            job.status = 'needs_top_up'
        
        db.session.commit()


class PipelineBudgetManager:
    """Wrapper for orchestrator integration with budget controls"""
    
    def __init__(self, user_id: str, video_id: int, job_id: int):
        self.user_id = user_id
        self.video_id = video_id
        self.job_id = job_id
        self.reservation_id = None
        self.budget_service = CreditBudgetService()
        self.is_active = True
    
    def initialize(self, video_path: str, num_clips: int = 10) -> Tuple[bool, str]:
        """Initialize budget with estimation and reservation"""
        try:
            estimated_cost, breakdown = self.budget_service.estimator.estimate_from_video_path(
                video_path, num_clips
            )
            
            success, error, reservation_id = self.budget_service.reserve(
                self.user_id, self.video_id, self.job_id,
                estimated_cost, num_clips=num_clips
            )
            
            if not success:
                self.is_active = False
                return False, error
            
            self.reservation_id = reservation_id
            return True, f"Reserved {estimated_cost} credits"
            
        except Exception as e:
            logging.error(f"Budget initialization failed: {e}")
            self.is_active = False
            return False, str(e)
    
    def authorize_stage(self, stage: str) -> Tuple[bool, str]:
        """Check if stage can proceed based on remaining budget"""
        if not self.is_active or not self.reservation_id:
            return True, "No budget tracking"
        
        can_continue, remaining, message = self.budget_service.check_budget(
            self.reservation_id
        )
        
        if not can_continue:
            self.budget_service.trigger_kill_switch(
                self.reservation_id,
                f"Budget check failed before {stage}: {message}"
            )
            self.is_active = False
            return False, message or "Budget check failed"
        
        return True, f"Stage {stage} authorized, {remaining:.1f} credits remaining"
    
    def complete_stage(self, stage: str, actual_cost: Optional[float] = None) -> Tuple[bool, str]:
        """Mark stage complete and burn credits"""
        if not self.is_active or not self.reservation_id:
            return True, "No budget tracking"
        
        can_continue, message = self.budget_service.burn_stage(
            self.reservation_id, stage, actual_cost
        )
        
        if not can_continue:
            self.budget_service.trigger_kill_switch(
                self.reservation_id,
                f"Budget exceeded after {stage}: {message}"
            )
            self.is_active = False
        
        return can_continue, message
    
    def finalize(self, success: bool = True) -> None:
        """Complete the reservation"""
        if not self.reservation_id:
            return
        
        status = 'completed' if success else 'failed'
        self.budget_service.release(self.reservation_id, status)
        self.is_active = False


budget_service = CreditBudgetService()


# =============================================================================
# LIVE STREAMING - Per-Minute Continuous Credit Burn
# =============================================================================

LIVE_BASE_RATE = 1.0  # Base credits per minute for live streaming

LIVE_FEATURE_MULTIPLIERS = {
    "captions_live": 0.5,      # Live AI captions add 50% to base rate
    "multistream": 0.2,        # Each additional stream destination
    "ring_buffer": 0.3,        # Ring buffer for live clipping
    "recording": 0.1,          # Local recording
    "hls_preview": 0.05,       # HLS preview stream
    "ai_scene_detect": 0.4,    # AI scene detection during live
    "ai_clip_detect": 0.5,     # AI clip candidate detection
    "encoder_hq": 0.2,         # High quality encoding
    "noise_gate": 0.02,        # Audio noise gate
    "watermark": 0.05,         # Watermark overlay
}

CREDIT_WARNING_THRESHOLDS = {
    "low": 10.0,       # Warn when below 10 minutes
    "critical": 5.0,   # Critical warning below 5 minutes
    "exhausted": 1.0,  # Near-exhaustion warning
}

FEATURE_DOWNGRADE_LADDER = [
    # Order of features to disable when running low on credits
    ("ai_clip_detect", "Live clip detection disabled"),
    ("ai_scene_detect", "Live scene detection disabled"),
    ("captions_live", "Live captions disabled"),
    ("ring_buffer", "Live clipping buffer disabled"),
    ("hls_preview", "Preview stream disabled"),
]


class LiveCreditBurnService:
    """
    Manages continuous per-minute credit burn for live sessions.
    
    Burn formula: base_rate + sum(feature_multipliers)
    - Base rate: 1.0 credit per minute
    - Feature multipliers from LIVE_FEATURE_MULTIPLIERS
    """
    
    def __init__(self):
        self.base_rate = LIVE_BASE_RATE
        self.feature_multipliers = LIVE_FEATURE_MULTIPLIERS
    
    def compute_burn_rate(self, active_features: list = None, 
                          multistream_count: int = 1) -> float:
        """
        Compute per-minute credit burn rate based on active features.
        
        Args:
            active_features: List of feature keys from LIVE_FEATURE_MULTIPLIERS
            multistream_count: Number of stream destinations (1 = single stream)
        
        Returns:
            Credits per minute burn rate
        """
        rate = self.base_rate
        
        if active_features:
            for feature in active_features:
                if feature == "multistream":
                    rate += self.feature_multipliers.get(feature, 0) * max(0, multistream_count - 1)
                elif feature in self.feature_multipliers:
                    rate += self.feature_multipliers[feature]
        
        return round(rate, 2)
    
    def compute_rate_from_nodes(self, nodes: list = None) -> float:
        """
        Compute burn rate from stream graph nodes.
        Maps node types to feature multipliers.
        """
        if not nodes:
            return self.base_rate
        
        active_features = []
        multistream_count = 0
        
        for node in nodes:
            node_type = node.get('type', '')
            
            if node_type == 'ai.captions_live':
                active_features.append('captions_live')
            elif node_type == 'xform.ring_buffer':
                active_features.append('ring_buffer')
            elif node_type == 'output.recording':
                active_features.append('recording')
            elif node_type == 'output.preview_hls':
                active_features.append('hls_preview')
            elif node_type == 'ai.scene_detect_vod':
                active_features.append('ai_scene_detect')
            elif node_type == 'ai.clip_candidates':
                active_features.append('ai_clip_detect')
            elif node_type == 'xform.encoder':
                if node.get('config', {}).get('quality') == 'high':
                    active_features.append('encoder_hq')
            elif node_type == 'xform.noise_gate':
                active_features.append('noise_gate')
            elif node_type == 'xform.watermark':
                active_features.append('watermark')
            elif node_type == 'output.rtmp_out':
                multistream_count += 1
        
        if multistream_count > 1:
            active_features.append('multistream')
        
        return self.compute_burn_rate(active_features, multistream_count)
    
    def check_credits(self, user_id: str) -> dict:
        """
        Check user's available credits and return warning status.
        """
        from models import User
        
        user = User.query.get(user_id)
        if not user:
            return {
                'remaining': 0,
                'warning_level': 'exhausted',
                'message': 'User not found',
                'can_continue': False
            }
        
        remaining = user.remaining_minutes or 0
        
        warning_level = None
        message = None
        can_continue = True
        
        if remaining <= CREDIT_WARNING_THRESHOLDS['exhausted']:
            warning_level = 'exhausted'
            message = f'Credits nearly exhausted ({remaining:.1f} min remaining)'
            can_continue = False
        elif remaining <= CREDIT_WARNING_THRESHOLDS['critical']:
            warning_level = 'critical'
            message = f'Critical: Only {remaining:.1f} minutes remaining'
        elif remaining <= CREDIT_WARNING_THRESHOLDS['low']:
            warning_level = 'low'
            message = f'Low credits: {remaining:.1f} minutes remaining'
        
        return {
            'remaining': remaining,
            'warning_level': warning_level,
            'message': message,
            'can_continue': can_continue
        }
    
    def burn_interval(self, session_id: str, user_id: str,
                      interval_seconds: float, burn_rate: float) -> dict:
        """
        Burn credits for a live streaming interval.
        """
        from models import User, Session, LiveCreditBurn
        import uuid
        
        minutes = interval_seconds / 60.0
        burn_amount = minutes * burn_rate
        
        user = User.query.with_for_update().filter_by(id=user_id).first()
        if not user:
            return {'success': False, 'error': 'User not found'}
        
        previous_balance = user.remaining_minutes or 0
        user.remaining_minutes = max(0, previous_balance - burn_amount)
        
        session = Session.query.with_for_update().filter_by(id=session_id).first()
        if session:
            session.total_credits_burned = (session.total_credits_burned or 0) + burn_amount
        
        burn_record = LiveCreditBurn(
            id=str(uuid.uuid4()),
            session_id=session_id,
            user_id=user_id,
            interval_start=datetime.now() - timedelta(seconds=interval_seconds),
            interval_end=datetime.now(),
            base_rate=self.base_rate,
            computed_rate=burn_rate,
            credits_burned=burn_amount
        )
        db.session.add(burn_record)
        db.session.commit()
        
        credit_status = self.check_credits(user_id)
        
        return {
            'success': True,
            'burned': round(burn_amount, 3),
            'remaining': credit_status['remaining'],
            'warning_level': credit_status['warning_level'],
            'message': credit_status['message'],
            'can_continue': credit_status['can_continue']
        }
    
    def get_downgrade_recommendations(self, user_id: str, current_rate: float) -> list:
        """
        Get feature downgrade recommendations based on remaining credits.
        """
        credit_status = self.check_credits(user_id)
        remaining = credit_status['remaining']
        
        if credit_status['warning_level'] is None:
            return []
        
        recommendations = []
        estimated_time_remaining = remaining / current_rate if current_rate > 0 else 0
        
        for feature, message in FEATURE_DOWNGRADE_LADDER:
            if feature in self.feature_multipliers:
                savings = self.feature_multipliers[feature]
                new_rate = current_rate - savings
                new_time = remaining / new_rate if new_rate > 0 else 0
                time_gained = new_time - estimated_time_remaining
                
                recommendations.append({
                    'feature': feature,
                    'message': message,
                    'current_multiplier': savings,
                    'time_gained_minutes': round(time_gained, 1),
                    'new_rate': round(new_rate, 2)
                })
        
        return recommendations
    
    def get_session_burn_summary(self, session_id: str) -> dict:
        """Get summary of credit burns for a session."""
        from models import LiveCreditBurn, Session
        
        session = Session.query.get(session_id)
        if not session:
            return {'error': 'Session not found'}
        
        burns = LiveCreditBurn.query.filter_by(session_id=session_id).all()
        
        total_burned = sum(b.credits_burned or 0 for b in burns)
        total_intervals = len(burns)
        
        avg_rate = sum(b.computed_rate or 0 for b in burns) / total_intervals if total_intervals > 0 else 0
        
        if session.started_at and session.ended_at:
            duration = (session.ended_at - session.started_at).total_seconds()
        elif session.started_at:
            duration = (datetime.now() - session.started_at).total_seconds()
        else:
            duration = 0
        
        return {
            'session_id': session_id,
            'total_burned': round(total_burned, 2),
            'intervals': total_intervals,
            'average_rate': round(avg_rate, 2),
            'duration_seconds': duration,
            'duration_minutes': round(duration / 60, 1)
        }


live_credit_service = LiveCreditBurnService()
