"""
Video AI Billing Service - Handles credit deduction for Video AI operations.

Credit costs:
- FFmpeg operations: 0.5 credits per minute of processed video
- Runway generation: Based on model pricing (credits per second of generated output)
  - gen4_turbo: 0.5 credits/second ($0.05)
  - gen4_aleph: 1.5 credits/second ($0.15)
  - veo3.1: 4.0 credits/second ($0.40)
"""

import logging
from typing import Dict, Any, Tuple, Optional
from models import User, db

logger = logging.getLogger(__name__)

RUNWAY_CREDITS_PER_SECOND = {
    "gen4_turbo": 0.5,
    "gen4_aleph": 1.5,
    "veo3.1": 4.0,
    "veo3.1_fast": 1.5,
    "gen3a_turbo": 0.5,
}

FFMPEG_CREDITS_PER_MINUTE = 0.5

OPERATION_BASE_COSTS = {
    "analyze_video": 0.1,
    "apply_preset": 0.25,
    "add_image_overlay": 0.25,
    "add_broll": 0.5,
    "translate_audio": 2.0,
    "generate_subtitles": 0.5,
    "export_clip": 0.1,
}


class VideoAIBillingService:
    """Handles credit billing for Video AI operations."""
    
    def estimate_runway_cost(self, model: str, duration_seconds: float) -> float:
        """
        Estimate credits for Runway generation.
        
        Args:
            model: Runway model name
            duration_seconds: Duration of generated output
            
        Returns:
            Estimated credits
        """
        credits_per_second = RUNWAY_CREDITS_PER_SECOND.get(model, 1.5)
        return credits_per_second * duration_seconds
    
    def estimate_ffmpeg_cost(self, duration_minutes: float) -> float:
        """
        Estimate credits for FFmpeg processing.
        
        Args:
            duration_minutes: Duration of video being processed
            
        Returns:
            Estimated credits
        """
        return FFMPEG_CREDITS_PER_MINUTE * duration_minutes
    
    def estimate_operation_cost(self, operation: str, duration_minutes: float = 0, 
                                runway_model: str = None, runway_duration: float = 0) -> float:
        """
        Estimate total credits for an operation.
        
        Args:
            operation: Operation name (e.g., 'generate_video', 'execute_ffmpeg')
            duration_minutes: Video duration for FFmpeg operations
            runway_model: Runway model if using AI generation
            runway_duration: Duration of Runway output in seconds
            
        Returns:
            Total estimated credits
        """
        if operation == "generate_video" and runway_model:
            return self.estimate_runway_cost(runway_model, runway_duration or 5)
        
        if operation == "image_to_video" and runway_model:
            return self.estimate_runway_cost(runway_model, runway_duration or 5)
        
        if operation == "execute_ffmpeg":
            return max(0.5, self.estimate_ffmpeg_cost(duration_minutes))
        
        return OPERATION_BASE_COSTS.get(operation, 0.25)
    
    def check_credits(self, user_id: str, required_credits: float) -> Tuple[bool, float, str]:
        """
        Check if user has enough credits.
        
        Args:
            user_id: User ID
            required_credits: Credits needed for operation
            
        Returns:
            Tuple of (has_enough, available_credits, message)
        """
        user = User.query.get(user_id)
        if not user:
            return False, 0, "User not found"
        
        available = user.remaining_minutes
        
        if available < required_credits:
            return False, available, f"Insufficient credits. Need {required_credits:.1f}, have {available:.1f}. Please upgrade your plan or purchase more credits."
        
        return True, available, "OK"
    
    def deduct_credits(self, user_id: str, credits: float, operation: str, 
                       details: Optional[Dict[str, Any]] = None) -> Tuple[bool, float, str]:
        """
        Deduct credits from user account using dual-ledger approach.
        Fractional credits accumulate in video_ai_credits_pending, whole credits sync to credits_used.
        
        Args:
            user_id: User ID
            credits: Credits to deduct (can be fractional)
            operation: Operation name for logging
            details: Optional details about the operation
            
        Returns:
            Tuple of (success, actual_credits_deducted, message)
        """
        try:
            import math
            user = User.query.get(user_id)
            if not user:
                return False, 0, "User not found"
            
            current = user.remaining_minutes
            if current < credits:
                return False, 0, f"Insufficient credits: need {credits:.2f}, have {current:.2f}"
            
            pending = user.video_ai_credits_pending or 0.0
            new_pending = pending + credits
            
            whole_credits = int(new_pending)
            fractional_remainder = new_pending - whole_credits
            
            if whole_credits > 0:
                user.credits_used = (user.credits_used or 0) + whole_credits
            user.video_ai_credits_pending = fractional_remainder
            
            db.session.commit()
            
            logger.info(f"Video AI billing: User {user_id} charged {credits:.2f} credits for {operation}. "
                       f"Synced {whole_credits} whole credits, {fractional_remainder:.2f} pending. "
                       f"Balance: {user.remaining_minutes:.2f}")
            
            return True, credits, f"Charged {credits:.2f} credits"
            
        except Exception as e:
            db.session.rollback()
            logger.error(f"Failed to deduct credits: {e}")
            return False, 0, str(e)
    
    def refund_credits(self, user_id: str, credits: float, reason: str) -> Tuple[bool, str]:
        """
        Refund exact credits to user (for failed operations).
        Reverses the dual-ledger deduction by subtracting from pending first, then credits_used.
        
        Args:
            user_id: User ID
            credits: Exact credits to refund (same value passed to deduct_credits)
            reason: Reason for refund
            
        Returns:
            Tuple of (success, message)
        """
        try:
            user = User.query.get(user_id)
            if not user:
                return False, "User not found"
            
            pending = user.video_ai_credits_pending or 0.0
            
            if credits <= pending:
                user.video_ai_credits_pending = pending - credits
            else:
                remainder = credits - pending
                user.video_ai_credits_pending = 0.0
                user.credits_used = max(0, (user.credits_used or 0) - int(round(remainder)))
            
            db.session.commit()
            
            logger.info(f"Video AI refund: User {user_id} refunded {credits:.2f} credits. Reason: {reason}")
            
            return True, f"Refunded {credits:.2f} credits"
            
        except Exception as e:
            db.session.rollback()
            logger.error(f"Failed to refund credits: {e}")
            return False, str(e)
    
    def get_pricing_info(self) -> Dict[str, Any]:
        """Get pricing information for UI display."""
        return {
            "runway_models": {
                "gen4_turbo": {
                    "name": "Gen-4 Turbo",
                    "credits_per_second": 0.5,
                    "description": "Fast generation"
                },
                "gen4_aleph": {
                    "name": "Gen-4 Aleph", 
                    "credits_per_second": 1.5,
                    "description": "Premium quality"
                },
                "veo3.1": {
                    "name": "Veo 3.1",
                    "credits_per_second": 4.0,
                    "description": "Cinema-grade"
                }
            },
            "ffmpeg": {
                "credits_per_minute": 0.5,
                "description": "Basic video processing"
            },
            "base_operations": OPERATION_BASE_COSTS
        }


video_ai_billing_service = VideoAIBillingService()
