"""
Actions Registry - Contract-First Development

Every interactive UI element must map to a single action ID.
No button ships unless it calls a real endpoint and returns a real state change.

This module:
1. Defines all action IDs with their request/response contracts
2. Validates that all actions have backend handlers
3. Prevents mock/fake UI by requiring real implementations
"""

from dataclasses import dataclass, field
from typing import Optional, Dict, Any, Callable, List
from enum import Enum
import functools
import logging

logger = logging.getLogger(__name__)


class ActionStatus(Enum):
    """Status of an action implementation"""
    IMPLEMENTED = "implemented"
    STUB = "stub"  # Has handler but returns placeholder
    NOT_IMPLEMENTED = "not_implemented"


@dataclass
class ActionContract:
    """Defines the contract for an action"""
    action_id: str
    description: str
    request_schema: Dict[str, Any]
    response_schema: Dict[str, Any]
    handler: Optional[Callable] = None
    status: ActionStatus = ActionStatus.NOT_IMPLEMENTED
    requires_auth: bool = True
    requires_tier: Optional[str] = None
    credit_cost: float = 0.0


class ActionsRegistry:
    """
    Central registry for all application actions.
    Ensures no UI button exists without a real backend handler.
    """
    
    def __init__(self):
        self._actions: Dict[str, ActionContract] = {}
        self._register_all_actions()
    
    def _register_all_actions(self):
        """Register all action contracts"""
        
        # ============= Video Actions =============
        self.register(ActionContract(
            action_id="video.upload",
            description="Upload a video file",
            request_schema={
                "file": "File (multipart)",
                "filename": "string"
            },
            response_schema={
                "video_id": "integer",
                "slug": "string",
                "status": "string"
            },
            requires_auth=True,
            credit_cost=0.0
        ))
        
        self.register(ActionContract(
            action_id="video.download_url",
            description="Download video from URL",
            request_schema={
                "url": "string"
            },
            response_schema={
                "video_id": "integer",
                "slug": "string",
                "status": "string"
            },
            requires_auth=True,
            credit_cost=0.0
        ))
        
        self.register(ActionContract(
            action_id="video.delete",
            description="Delete a video",
            request_schema={
                "video_id": "integer"
            },
            response_schema={
                "success": "boolean"
            },
            requires_auth=True
        ))
        
        self.register(ActionContract(
            action_id="video.rename",
            description="Rename a video",
            request_schema={
                "video_id": "integer",
                "new_name": "string"
            },
            response_schema={
                "success": "boolean",
                "name": "string"
            },
            requires_auth=True
        ))
        
        # ============= Clip Generation Actions =============
        self.register(ActionContract(
            action_id="clip.generate",
            description="Generate clips from video using AI pipeline",
            request_schema={
                "video_id": "integer",
                "num_clips": "integer (optional, default 5)"
            },
            response_schema={
                "job_id": "string",
                "status": "string",
                "credits_reserved": "float"
            },
            requires_auth=True,
            requires_tier="free",
            credit_cost=5.0
        ))
        
        self.register(ActionContract(
            action_id="clip.get_progress",
            description="Get clip generation progress",
            request_schema={
                "video_id": "integer"
            },
            response_schema={
                "status": "string",
                "progress": "integer",
                "current_stage": "string",
                "stages": "object",
                "credits_burned": "float"
            },
            requires_auth=True
        ))
        
        self.register(ActionContract(
            action_id="clip.approve",
            description="Approve a generated clip",
            request_schema={
                "clip_id": "integer"
            },
            response_schema={
                "success": "boolean",
                "clip_id": "integer"
            },
            requires_auth=True
        ))
        
        self.register(ActionContract(
            action_id="clip.delete",
            description="Delete a clip",
            request_schema={
                "clip_id": "integer"
            },
            response_schema={
                "success": "boolean"
            },
            requires_auth=True
        ))
        
        self.register(ActionContract(
            action_id="clip.regenerate",
            description="Regenerate a clip with new settings",
            request_schema={
                "clip_id": "integer",
                "aspect_ratio": "string (optional)",
                "caption_style": "string (optional)"
            },
            response_schema={
                "success": "boolean",
                "new_clip_path": "string"
            },
            requires_auth=True,
            credit_cost=1.0
        ))
        
        # ============= Billing Actions =============
        self.register(ActionContract(
            action_id="billing.reserve_credits",
            description="Reserve credits before processing",
            request_schema={
                "user_id": "integer",
                "amount": "float",
                "job_id": "string"
            },
            response_schema={
                "reservation_id": "integer",
                "reserved": "float",
                "remaining": "float"
            },
            requires_auth=True
        ))
        
        self.register(ActionContract(
            action_id="billing.burn_credits",
            description="Burn reserved credits after stage completion",
            request_schema={
                "reservation_id": "integer",
                "stage": "string",
                "amount": "float"
            },
            response_schema={
                "burned": "float",
                "remaining_reserved": "float"
            },
            requires_auth=True
        ))
        
        self.register(ActionContract(
            action_id="billing.get_usage",
            description="Get user credit usage",
            request_schema={},
            response_schema={
                "credits_used": "float",
                "credits_remaining": "float",
                "tier": "string"
            },
            requires_auth=True
        ))
        
        # ============= Job Actions =============
        self.register(ActionContract(
            action_id="job.start",
            description="Start a processing job",
            request_schema={
                "job_type": "string",
                "target_id": "integer"
            },
            response_schema={
                "job_id": "string",
                "status": "string"
            },
            requires_auth=True
        ))
        
        self.register(ActionContract(
            action_id="job.get_status",
            description="Get job status",
            request_schema={
                "job_id": "string"
            },
            response_schema={
                "job_id": "string",
                "status": "string",
                "progress": "integer",
                "current_stage": "string",
                "error": "string (optional)"
            },
            requires_auth=True
        ))
        
        self.register(ActionContract(
            action_id="job.cancel",
            description="Cancel a running job",
            request_schema={
                "job_id": "string"
            },
            response_schema={
                "success": "boolean",
                "credits_refunded": "float"
            },
            requires_auth=True
        ))
        
        # ============= Avatar Actions =============
        self.register(ActionContract(
            action_id="avatar.generate",
            description="Generate avatar animation",
            request_schema={
                "avatar_id": "string",
                "motion_video": "File",
                "resolution": "string"
            },
            response_schema={
                "job_id": "string",
                "estimated_time": "integer",
                "credits_cost": "float"
            },
            requires_auth=True,
            requires_tier="pro",
            credit_cost=2.0
        ))
        
        # ============= Auth Actions =============
        self.register(ActionContract(
            action_id="auth.login",
            description="User login",
            request_schema={
                "provider": "string"
            },
            response_schema={
                "redirect_url": "string"
            },
            requires_auth=False
        ))
        
        self.register(ActionContract(
            action_id="auth.logout",
            description="User logout",
            request_schema={},
            response_schema={
                "success": "boolean"
            },
            requires_auth=True
        ))
    
    def register(self, contract: ActionContract):
        """Register an action contract"""
        self._actions[contract.action_id] = contract
    
    def bind_handler(self, action_id: str, handler: Callable, is_stub: bool = False):
        """Bind a handler function to an action"""
        if action_id not in self._actions:
            raise ValueError(f"Unknown action: {action_id}")
        
        self._actions[action_id].handler = handler
        self._actions[action_id].status = ActionStatus.STUB if is_stub else ActionStatus.IMPLEMENTED
    
    def get_action(self, action_id: str) -> Optional[ActionContract]:
        """Get an action contract by ID"""
        return self._actions.get(action_id)
    
    def get_all_actions(self) -> List[ActionContract]:
        """Get all registered actions"""
        return list(self._actions.values())
    
    def get_unimplemented(self) -> List[str]:
        """Get list of unimplemented action IDs"""
        return [
            action_id for action_id, contract in self._actions.items()
            if contract.status == ActionStatus.NOT_IMPLEMENTED
        ]
    
    def get_stubs(self) -> List[str]:
        """Get list of stub action IDs"""
        return [
            action_id for action_id, contract in self._actions.items()
            if contract.status == ActionStatus.STUB
        ]
    
    def validate_all_implemented(self) -> Dict[str, Any]:
        """Validate all actions are implemented"""
        unimplemented = self.get_unimplemented()
        stubs = self.get_stubs()
        
        return {
            "valid": len(unimplemented) == 0,
            "unimplemented": unimplemented,
            "stubs": stubs,
            "total_actions": len(self._actions),
            "implemented": len(self._actions) - len(unimplemented) - len(stubs)
        }
    
    def to_dict(self) -> Dict[str, Any]:
        """Export all actions as dict for frontend consumption"""
        return {
            action_id: {
                "description": contract.description,
                "request_schema": contract.request_schema,
                "response_schema": contract.response_schema,
                "requires_auth": contract.requires_auth,
                "requires_tier": contract.requires_tier,
                "credit_cost": contract.credit_cost,
                "status": contract.status.value
            }
            for action_id, contract in self._actions.items()
        }


# Global registry instance
actions_registry = ActionsRegistry()


def action(action_id: str, is_stub: bool = False):
    """
    Decorator to bind a handler to an action.
    
    Usage:
        @action("video.upload")
        def upload_video(request):
            ...
    """
    def decorator(func):
        actions_registry.bind_handler(action_id, func, is_stub)
        
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            contract = actions_registry.get_action(action_id)
            if contract and contract.status == ActionStatus.NOT_IMPLEMENTED:
                raise NotImplementedError(f"Action {action_id} is not implemented")
            return func(*args, **kwargs)
        
        return wrapper
    return decorator
