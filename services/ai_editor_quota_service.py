"""
AI Editor Quota Service

Manages rate limiting for AI Editor operations to maintain 60-70% profit margins
on Replicate API costs. Tracks usage per user per billing month and enforces
tier-based limits.

Limits (65% margin target @ ~$0.18/min blended cost):
- Starter ($15/mo): 20 min/month, 6 min/day burst
- Pro ($29/mo): 45 min/month, 12 min/day burst
- Business ($79/mo): 120 min/month, 30 min/day burst
"""

from datetime import datetime, date
from typing import Optional, Dict, Tuple
from app import db
from models import AIEditorUsage, User
from stripe_service import get_ai_editor_limits, normalize_tier


class AIEditorQuotaService:
    
    COST_PER_MINUTE = 0.18
    
    @staticmethod
    def get_current_billing_month() -> str:
        """Get current billing month as YYYY-MM string"""
        return datetime.now().strftime('%Y-%m')
    
    @staticmethod
    def get_today_key() -> str:
        """Get today's date as YYYY-MM-DD string"""
        return date.today().isoformat()
    
    @classmethod
    def get_usage(cls, user_id: str) -> Dict:
        """
        Get current usage stats for a user.
        
        Returns:
            dict with:
                - monthly_used_minutes: float
                - monthly_limit_minutes: int
                - monthly_remaining_minutes: float
                - daily_used_minutes: float
                - daily_limit_minutes: int
                - daily_remaining_minutes: float
                - tier: str
                - can_use: bool
                - message: str (if can't use)
        """
        user = User.query.get(user_id)
        if not user:
            return {
                'monthly_used_minutes': 0,
                'monthly_limit_minutes': 0,
                'monthly_remaining_minutes': 0,
                'daily_used_minutes': 0,
                'daily_limit_minutes': 0,
                'daily_remaining_minutes': 0,
                'tier': 'free',
                'can_use': False,
                'message': 'User not found'
            }
        
        tier = normalize_tier(user.subscription_tier)
        limits = get_ai_editor_limits(tier)
        monthly_limit = limits['monthly_minutes']
        daily_limit = limits['daily_minutes']
        
        billing_month = cls.get_current_billing_month()
        today = cls.get_today_key()
        
        monthly_usage = db.session.query(
            db.func.sum(AIEditorUsage.duration_seconds)
        ).filter(
            AIEditorUsage.user_id == user_id,
            AIEditorUsage.billing_month == billing_month,
            AIEditorUsage.status == 'completed'
        ).scalar() or 0
        
        daily_usage = db.session.query(
            db.func.sum(AIEditorUsage.duration_seconds)
        ).filter(
            AIEditorUsage.user_id == user_id,
            db.func.date(AIEditorUsage.occurred_at) == today,
            AIEditorUsage.status == 'completed'
        ).scalar() or 0
        
        monthly_used_min = monthly_usage / 60.0
        daily_used_min = daily_usage / 60.0
        
        monthly_remaining = max(0, monthly_limit - monthly_used_min)
        daily_remaining = max(0, daily_limit - daily_used_min)
        
        can_use = True
        message = ''
        
        if monthly_limit == 0:
            can_use = False
            message = 'AI Editor is not available on your current plan. Upgrade to Starter or higher to access AI editing features.'
        elif monthly_used_min >= monthly_limit:
            can_use = False
            message = f'You\'ve used all {monthly_limit} AI Editor minutes this month. Upgrade for more capacity or wait until next month.'
        elif daily_used_min >= daily_limit:
            can_use = False
            message = f'You\'ve reached your daily limit of {daily_limit} AI Editor minutes. Try again tomorrow or upgrade for higher limits.'
        
        return {
            'monthly_used_minutes': round(monthly_used_min, 2),
            'monthly_limit_minutes': monthly_limit,
            'monthly_remaining_minutes': round(monthly_remaining, 2),
            'daily_used_minutes': round(daily_used_min, 2),
            'daily_limit_minutes': daily_limit,
            'daily_remaining_minutes': round(daily_remaining, 2),
            'tier': tier,
            'can_use': can_use,
            'message': message
        }
    
    @classmethod
    def check_quota(cls, user_id: str, estimated_duration_seconds: float = 60) -> Tuple[bool, str]:
        """
        Check if user has quota for an operation.
        
        Args:
            user_id: User ID
            estimated_duration_seconds: Estimated duration of the operation
            
        Returns:
            Tuple of (allowed: bool, message: str)
        """
        usage = cls.get_usage(user_id)
        
        if not usage['can_use']:
            return False, usage['message']
        
        estimated_minutes = estimated_duration_seconds / 60.0
        
        if estimated_minutes > usage['monthly_remaining_minutes']:
            return False, f'This operation would exceed your monthly limit. You have {usage["monthly_remaining_minutes"]:.1f} minutes remaining.'
        
        if estimated_minutes > usage['daily_remaining_minutes']:
            return False, f'This operation would exceed your daily limit. You have {usage["daily_remaining_minutes"]:.1f} minutes remaining today.'
        
        return True, 'OK'
    
    @classmethod
    def record_usage(
        cls,
        user_id: str,
        operation_type: str,
        duration_seconds: float,
        clip_id: Optional[int] = None,
        status: str = 'completed'
    ) -> AIEditorUsage:
        """
        Record AI Editor usage for a user.
        
        Args:
            user_id: User ID
            operation_type: Type of operation (e.g., 'broll_insert', 'lip_sync', 'face_swap')
            duration_seconds: Duration of the operation in seconds
            clip_id: Optional clip ID the operation was performed on
            status: Status of the operation ('pending', 'completed', 'failed')
            
        Returns:
            AIEditorUsage record
        """
        estimated_cost = (duration_seconds / 60.0) * cls.COST_PER_MINUTE
        
        usage = AIEditorUsage(
            user_id=user_id,
            clip_id=clip_id,
            operation_type=operation_type,
            duration_seconds=duration_seconds,
            estimated_cost_usd=estimated_cost,
            billing_month=cls.get_current_billing_month(),
            status=status,
            occurred_at=datetime.now()
        )
        
        db.session.add(usage)
        db.session.commit()
        
        return usage
    
    @classmethod
    def update_usage_status(cls, usage_id: int, status: str, actual_duration: Optional[float] = None) -> Optional[AIEditorUsage]:
        """
        Update status and optionally duration of a usage record.
        
        Args:
            usage_id: ID of the usage record
            status: New status
            actual_duration: Actual duration if different from estimate
            
        Returns:
            Updated record or None if not found
        """
        usage = AIEditorUsage.query.get(usage_id)
        if not usage:
            return None
        
        usage.status = status
        if actual_duration is not None:
            usage.duration_seconds = actual_duration
            usage.estimated_cost_usd = (actual_duration / 60.0) * cls.COST_PER_MINUTE
        
        db.session.commit()
        return usage
    
    @classmethod
    def get_user_history(cls, user_id: str, limit: int = 50) -> list:
        """
        Get recent AI Editor usage history for a user.
        
        Args:
            user_id: User ID
            limit: Maximum number of records to return
            
        Returns:
            List of usage records as dicts
        """
        records = AIEditorUsage.query.filter_by(
            user_id=user_id
        ).order_by(
            AIEditorUsage.occurred_at.desc()
        ).limit(limit).all()
        
        return [r.to_dict() for r in records]


ai_editor_quota_service = AIEditorQuotaService()
