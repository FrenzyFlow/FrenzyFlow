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
    "analyze_video": 1,
    "apply_preset": 1,
    "add_image_overlay": 1,
    "add_broll": 1,
    "translate_audio": 3,
    "generate_subtitles": 1,
    "export_clip": 1,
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
            return max(1.0, self.estimate_ffmpeg_cost(duration_minutes))
        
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
                       details: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
        """
        Deduct credits from user account.
        Uses ceiling rounding to ensure we never undercharge.
        
        Args:
            user_id: User ID
            credits: Credits to deduct
            operation: Operation name for logging
            details: Optional details about the operation
            
        Returns:
            Tuple of (success, message)
        """
        try:
            import math
            user = User.query.get(user_id)
            if not user:
                return False, "User not found"
            
            credits_to_deduct = max(1, math.ceil(credits))
            
            current = user.remaining_minutes
            if current < credits_to_deduct:
                return False, f"Insufficient credits: need {credits_to_deduct}, have {int(current)}"
            
            user.credits_used = (user.credits_used or 0) + credits_to_deduct
            db.session.commit()
            
            logger.info(f"Video AI billing: User {user_id} charged {credits_to_deduct} credits for {operation}. "
                       f"Balance: {user.remaining_minutes:.0f}")
            
            return True, f"Charged {credits_to_deduct} credits"
            
        except Exception as e:
            db.session.rollback()
            logger.error(f"Failed to deduct credits: {e}")
            return False, str(e)
    
    def refund_credits(self, user_id: str, credits: float, reason: str) -> Tuple[bool, str]:
        """
        Refund credits to user (for failed operations).
        Uses same ceiling rounding as deduct to ensure exact refund.
        
        Args:
            user_id: User ID
            credits: Credits to refund (will be ceiling-rounded same as deduct)
            reason: Reason for refund
            
        Returns:
            Tuple of (success, message)
        """
        try:
            import math
            user = User.query.get(user_id)
            if not user:
                return False, "User not found"
            
            credits_to_refund = max(1, math.ceil(credits))
            
            user.credits_used = max(0, (user.credits_used or 0) - credits_to_refund)
            db.session.commit()
            
            logger.info(f"Video AI refund: User {user_id} refunded {credits_to_refund} credits. Reason: {reason}")
            
            return True, f"Refunded {credits_to_refund} credits"
            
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
