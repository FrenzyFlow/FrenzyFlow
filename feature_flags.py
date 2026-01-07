"""
Feature Flags System

Controls which features are enabled/disabled.
Incomplete features stay behind flags - no dead sliders or fake UI.

Flags are read from environment and database.
Frontend reads flags from backend to hide/show controls.
"""

import os
import json
import logging
from dataclasses import dataclass, field
from typing import Dict, Any, Optional, List
from enum import Enum

logger = logging.getLogger(__name__)


class FlagStatus(Enum):
    """Status of a feature flag"""
    ENABLED = "enabled"
    DISABLED = "disabled"
    BETA = "beta"  # Enabled for beta users only
    TIER_GATED = "tier_gated"  # Enabled for specific tiers


@dataclass
class FeatureFlag:
    """Definition of a feature flag"""
    flag_id: str
    name: str
    description: str
    default_status: FlagStatus = FlagStatus.DISABLED
    current_status: FlagStatus = None
    required_tier: Optional[str] = None
    beta_percentage: float = 0.0  # % of users who see it in beta
    dependencies: List[str] = field(default_factory=list)
    
    def __post_init__(self):
        if self.current_status is None:
            self.current_status = self.default_status


class FeatureFlagsService:
    """
    Manages feature flags for the application.
    
    Features:
    - Environment-based overrides
    - Tier-based gating
    - Beta rollout support
    - Dependency checking
    """
    
    def __init__(self):
        self._flags: Dict[str, FeatureFlag] = {}
        self._register_all_flags()
        self._load_overrides()
    
    def _register_all_flags(self):
        """Register all feature flags"""
        
        # ============= Core Features =============
        self.register(FeatureFlag(
            flag_id="enable_clip_generation",
            name="AI Clip Generation",
            description="Enable AI-powered clip generation from videos",
            default_status=FlagStatus.ENABLED
        ))
        
        self.register(FeatureFlag(
            flag_id="enable_url_ingest",
            name="URL Video Download",
            description="Enable downloading videos from URLs",
            default_status=FlagStatus.ENABLED
        ))
        
        self.register(FeatureFlag(
            flag_id="enable_direct_upload",
            name="Direct Video Upload",
            description="Enable direct file upload",
            default_status=FlagStatus.ENABLED
        ))
        
        # ============= AI Features =============
        self.register(FeatureFlag(
            flag_id="enable_transcription",
            name="AI Transcription",
            description="Enable Whisper-based transcription",
            default_status=FlagStatus.ENABLED
        ))
        
        self.register(FeatureFlag(
            flag_id="enable_diarization",
            name="Speaker Diarization",
            description="Enable speaker detection and labeling",
            default_status=FlagStatus.ENABLED
        ))
        
        self.register(FeatureFlag(
            flag_id="enable_scene_detection",
            name="Scene Detection",
            description="Enable visual scene boundary detection",
            default_status=FlagStatus.ENABLED
        ))
        
        self.register(FeatureFlag(
            flag_id="enable_ocr",
            name="OCR Text Detection",
            description="Enable on-screen text detection",
            default_status=FlagStatus.DISABLED,
            required_tier="pro"
        ))
        
        self.register(FeatureFlag(
            flag_id="enable_broll_slots",
            name="B-Roll Slot Detection",
            description="Enable automatic B-roll insertion points",
            default_status=FlagStatus.DISABLED,
            required_tier="agency"
        ))
        
        self.register(FeatureFlag(
            flag_id="enable_face_tracking",
            name="Face Tracking Auto-Reframe",
            description="Enable face-tracking for auto-reframe",
            default_status=FlagStatus.ENABLED,
            required_tier="pro"
        ))
        
        # ============= Caption Features =============
        self.register(FeatureFlag(
            flag_id="enable_animated_captions",
            name="Animated Captions",
            description="Enable animated caption styles",
            default_status=FlagStatus.ENABLED
        ))
        
        self.register(FeatureFlag(
            flag_id="enable_caption_translation",
            name="Caption Translation",
            description="Enable multi-language caption translation",
            default_status=FlagStatus.DISABLED,
            required_tier="pro"
        ))
        
        self.register(FeatureFlag(
            flag_id="enable_filler_removal",
            name="Filler Word Removal",
            description="Enable automatic filler word removal",
            default_status=FlagStatus.ENABLED,
            required_tier="pro"
        ))
        
        # ============= Voiceover Features =============
        self.register(FeatureFlag(
            flag_id="enable_voiceover",
            name="AI Voiceover",
            description="Enable ElevenLabs voiceover generation",
            default_status=FlagStatus.ENABLED,
            required_tier="pro"
        ))
        
        self.register(FeatureFlag(
            flag_id="enable_voice_cloning",
            name="Voice Cloning",
            description="Enable custom voice cloning",
            default_status=FlagStatus.DISABLED,
            required_tier="agency"
        ))
        
        # ============= Avatar Features =============
        self.register(FeatureFlag(
            flag_id="enable_avatar_studio",
            name="Live Avatar Studio",
            description="Enable AI avatar animation",
            default_status=FlagStatus.ENABLED,
            required_tier="pro"
        ))
        
        self.register(FeatureFlag(
            flag_id="enable_avatar_720p",
            name="720p Avatar Rendering",
            description="Enable high-resolution avatar rendering",
            default_status=FlagStatus.ENABLED,
            required_tier="agency"
        ))
        
        # ============= Advanced Features =============
        self.register(FeatureFlag(
            flag_id="enable_trend_matching",
            name="Trend Matching",
            description="Enable social media trend matching for clips",
            default_status=FlagStatus.ENABLED,
            required_tier="pro"
        ))
        
        self.register(FeatureFlag(
            flag_id="enable_topic_search",
            name="Natural Language Topic Search",
            description="Enable searching clips by topic description",
            default_status=FlagStatus.ENABLED,
            required_tier="pro"
        ))
        
        self.register(FeatureFlag(
            flag_id="enable_batch_processing",
            name="Batch Processing",
            description="Enable processing multiple videos at once",
            default_status=FlagStatus.DISABLED,
            required_tier="agency"
        ))
        
        self.register(FeatureFlag(
            flag_id="enable_api_access",
            name="API Access",
            description="Enable programmatic API access",
            default_status=FlagStatus.DISABLED,
            required_tier="agency"
        ))
        
        # ============= Beta Features =============
        self.register(FeatureFlag(
            flag_id="enable_live_studio",
            name="Live Streaming Studio",
            description="Enable live streaming with RTMP",
            default_status=FlagStatus.BETA,
            beta_percentage=10.0
        ))
        
        self.register(FeatureFlag(
            flag_id="enable_auto_scheduler",
            name="Auto Post Scheduler",
            description="Enable automatic social media posting",
            default_status=FlagStatus.DISABLED
        ))
    
    def register(self, flag: FeatureFlag):
        """Register a feature flag"""
        self._flags[flag.flag_id] = flag
    
    def _load_overrides(self):
        """Load flag overrides from environment"""
        for flag_id in self._flags:
            env_key = f"FLAG_{flag_id.upper()}"
            env_value = os.environ.get(env_key)
            
            if env_value:
                try:
                    status = FlagStatus(env_value.lower())
                    self._flags[flag_id].current_status = status
                    logger.info(f"Flag {flag_id} overridden to {status.value}")
                except ValueError:
                    logger.warning(f"Invalid flag value for {env_key}: {env_value}")
    
    def is_enabled(self, flag_id: str, user_tier: Optional[str] = None, 
                   user_id: Optional[int] = None) -> bool:
        """Check if a feature is enabled for a user"""
        flag = self._flags.get(flag_id)
        if not flag:
            logger.warning(f"Unknown flag: {flag_id}")
            return False
        
        status = flag.current_status
        
        if status == FlagStatus.DISABLED:
            return False
        
        if status == FlagStatus.ENABLED:
            # Check tier requirement
            if flag.required_tier and user_tier:
                tier_order = ['free', 'pro', 'agency']
                if tier_order.index(user_tier) < tier_order.index(flag.required_tier):
                    return False
            return True
        
        if status == FlagStatus.TIER_GATED:
            if not user_tier or not flag.required_tier:
                return False
            tier_order = ['free', 'pro', 'agency']
            return tier_order.index(user_tier) >= tier_order.index(flag.required_tier)
        
        if status == FlagStatus.BETA:
            if not user_id:
                return False
            # Deterministic beta assignment based on user_id
            return (user_id % 100) < flag.beta_percentage
        
        return False
    
    def get_flag(self, flag_id: str) -> Optional[FeatureFlag]:
        """Get a feature flag by ID"""
        return self._flags.get(flag_id)
    
    def get_all_flags(self) -> List[FeatureFlag]:
        """Get all feature flags"""
        return list(self._flags.values())
    
    def get_enabled_for_user(self, user_tier: Optional[str] = None,
                             user_id: Optional[int] = None) -> Dict[str, bool]:
        """Get all flags and their status for a user"""
        return {
            flag_id: self.is_enabled(flag_id, user_tier, user_id)
            for flag_id in self._flags
        }
    
    def to_dict(self) -> Dict[str, Any]:
        """Export all flags as dict"""
        return {
            flag_id: {
                "name": flag.name,
                "description": flag.description,
                "status": flag.current_status.value,
                "required_tier": flag.required_tier
            }
            for flag_id, flag in self._flags.items()
        }


# Global service instance
feature_flags = FeatureFlagsService()


def require_flag(flag_id: str):
    """
    Decorator to require a feature flag for a route.
    
    Usage:
        @require_flag("enable_avatar_studio")
        def avatar_studio():
            ...
    """
    def decorator(func):
        import functools
        from flask import g, abort
        
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            user_tier = getattr(g, 'user_tier', 'free') if hasattr(g, 'user_tier') else 'free'
            user_id = getattr(g, 'user_id', None) if hasattr(g, 'user_id') else None
            
            if not feature_flags.is_enabled(flag_id, user_tier, user_id):
                abort(403, f"Feature not available")
            
            return func(*args, **kwargs)
        
        return wrapper
    return decorator
