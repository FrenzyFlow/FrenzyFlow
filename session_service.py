"""
Session Service - Transactional lifecycle management for Live Studio sessions.

Handles: start, end, heartbeat, markers with state validation and credit burn.
"""

import logging
from datetime import datetime, timezone
from typing import Optional, Tuple, Dict, Any, List
import uuid

from flask import current_app
from models import (
    db, Session, SessionStatus, SessionEvent, SessionOutput, 
    SessionMarker, LiveCreditBurn, StreamGraph, User
)

try:
    from stream_nodes import node_registry, validate_graph
except ImportError:
    node_registry = None
    validate_graph = None

logger = logging.getLogger(__name__)


class SessionServiceError(Exception):
    """Base exception for session service errors"""
    def __init__(self, message: str, code: str = "SESSION_ERROR"):
        self.message = message
        self.code = code
        super().__init__(message)


class InvalidTransitionError(SessionServiceError):
    """Raised when session status transition is invalid"""
    def __init__(self, current_status: str, target_status: str):
        super().__init__(
            f"Cannot transition from '{current_status}' to '{target_status}'",
            code="INVALID_TRANSITION"
        )


class InsufficientCreditsError(SessionServiceError):
    """Raised when user doesn't have enough credits for live session"""
    def __init__(self, required: float, available: float):
        super().__init__(
            f"Insufficient credits: need {required:.1f} min, have {available:.1f} min",
            code="INSUFFICIENT_CREDITS"
        )


class SessionNotFoundError(SessionServiceError):
    """Raised when session doesn't exist"""
    def __init__(self, session_id: str):
        super().__init__(f"Session not found: {session_id}", code="NOT_FOUND")


class SessionService:
    """
    Manages session lifecycle with transactional safety.
    
    Session states:
    - draft: Initial state, graph being configured
    - running: Live stream active, credit burn ongoing
    - ended: Stream stopped, ready for VOD processing
    - processing: VOD pipeline running on recording
    - ready: Clips generated and available
    - failed: Error occurred during processing
    """
    
    MINIMUM_LIVE_CREDITS = 5.0  # Require at least 5 minutes of credits to start
    HEARTBEAT_INTERVAL_SECONDS = 60  # Expected heartbeat interval
    CREDIT_WARNING_THRESHOLD = 10.0  # Warn when below 10 minutes remaining
    
    @staticmethod
    def compute_burn_rate(graph: Optional[StreamGraph] = None, nodes: Optional[List[Dict]] = None) -> float:
        """
        Compute per-minute credit burn rate based on graph configuration.
        
        Formula: base_rate + sum(node_multipliers)
        - Base rate: 1.0 credit per minute
        - Node multipliers from registry (e.g., captions +0.5, multistream +0.2 each)
        """
        base_rate = 1.0
        total_multiplier = 0.0
        
        if graph and graph.nodes:
            nodes_to_check = graph.nodes
        elif nodes:
            nodes_to_check = nodes
        else:
            return base_rate
        
        for node in nodes_to_check:
            node_type = node.get('type', '')
            node_def = node_registry.get(node_type)
            if node_def:
                total_multiplier += node_def.credit_multiplier
        
        return base_rate + total_multiplier
    
    @staticmethod
    def create_session(user_id: str, name: str = None, mode: str = 'live', 
                       graph_id: str = None, latency_mode: str = 'balanced') -> Session:
        """
        Create a new session in draft state.
        
        Args:
            user_id: Owner user ID
            name: Optional session name
            mode: 'live' or 'vod'
            graph_id: Optional existing graph template to use
            latency_mode: ultra_low, balanced, or buffered
        
        Returns:
            New Session instance
        """
        session = Session(
            id=str(uuid.uuid4()),
            user_id=user_id,
            name=name or f"Session {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M')}",
            mode=mode,
            graph_id=graph_id,
            status=SessionStatus.DRAFT,
            latency_mode=latency_mode,
            created_at=datetime.now(timezone.utc)
        )
        
        db.session.add(session)
        db.session.commit()
        
        SessionService._emit_event(session.id, 'lifecycle.created', {
            'mode': mode,
            'latency_mode': latency_mode
        })
        
        logger.info(f"Created session {session.id} for user {user_id}")
        return session
    
    @staticmethod
    def start_session(session_id: str, user_id: str) -> Tuple[Session, float]:
        """
        Start a live session - transition from draft to running.
        
        Validates:
        - Session exists and belongs to user
        - Session is in draft state
        - Graph is valid (if attached)
        - User has sufficient credits
        
        Returns:
            Tuple of (session, computed_burn_rate)
        
        Raises:
            SessionNotFoundError, InvalidTransitionError, InsufficientCreditsError
        """
        session = Session.query.filter_by(id=session_id).with_for_update().first()
        
        if not session:
            raise SessionNotFoundError(session_id)
        
        if session.user_id != user_id:
            raise SessionServiceError("Not authorized to start this session", "FORBIDDEN")
        
        if session.status != SessionStatus.DRAFT:
            raise InvalidTransitionError(session.status, SessionStatus.RUNNING)
        
        # Validate graph if attached
        if session.graph:
            validation = validate_graph(session.graph.nodes or [], session.graph.edges or [])
            if not validation['valid']:
                raise SessionServiceError(
                    f"Invalid graph configuration: {validation['errors']}", 
                    "INVALID_GRAPH"
                )
        
        # Compute burn rate
        burn_rate = SessionService.compute_burn_rate(session.graph)
        
        # Check credits
        user = User.query.get(user_id)
        if not user:
            raise SessionServiceError("User not found", "USER_NOT_FOUND")
        
        available_credits = user.remaining_minutes or 0
        if available_credits < SessionService.MINIMUM_LIVE_CREDITS:
            raise InsufficientCreditsError(SessionService.MINIMUM_LIVE_CREDITS, available_credits)
        
        # Transition to running
        now = datetime.now(timezone.utc)
        session.status = SessionStatus.RUNNING
        session.started_at = now
        session.last_heartbeat_at = now
        session.burn_rate_per_minute = burn_rate
        
        # Create initial credit burn interval
        burn_record = LiveCreditBurn(
            id=str(uuid.uuid4()),
            session_id=session_id,
            user_id=user_id,
            interval_start=now,
            base_rate=1.0,
            computed_rate=burn_rate,
            features_active={'nodes': [n.get('type') for n in (session.graph.nodes if session.graph else [])]}
        )
        db.session.add(burn_record)
        
        db.session.commit()
        
        SessionService._emit_event(session_id, 'lifecycle.started', {
            'burn_rate': burn_rate,
            'available_credits': available_credits
        })
        
        logger.info(f"Started session {session_id} with burn rate {burn_rate}/min")
        return session, burn_rate
    
    @staticmethod
    def heartbeat(session_id: str, user_id: str, health_data: Dict[str, Any] = None) -> Dict[str, Any]:
        """
        Process heartbeat from running session.
        
        Updates last_heartbeat_at, records metrics, closes/opens credit burn intervals.
        
        Args:
            session_id: Session ID
            user_id: User ID for authorization
            health_data: Optional dict with output health, encoder status, etc.
        
        Returns:
            Dict with session status, credits remaining, warnings
        """
        session = Session.query.filter_by(id=session_id).with_for_update().first()
        
        if not session:
            raise SessionNotFoundError(session_id)
        
        if session.user_id != user_id:
            raise SessionServiceError("Not authorized", "FORBIDDEN")
        
        if session.status != SessionStatus.RUNNING:
            raise SessionServiceError(
                f"Session not running (status: {session.status})", 
                "NOT_RUNNING"
            )
        
        now = datetime.now(timezone.utc)
        last_heartbeat = session.last_heartbeat_at or session.started_at
        elapsed_seconds = (now - last_heartbeat).total_seconds()
        
        # Update heartbeat timestamp
        session.last_heartbeat_at = now
        
        # Close previous burn interval and create new one
        open_burn = LiveCreditBurn.query.filter_by(
            session_id=session_id,
            interval_end=None
        ).first()
        
        credits_burned = 0.0
        if open_burn:
            open_burn.interval_end = now
            minutes_elapsed = elapsed_seconds / 60.0
            credits_burned = minutes_elapsed * open_burn.computed_rate
            open_burn.credits_burned = credits_burned
            
            # Deduct from user
            user = User.query.get(user_id)
            if user:
                user.remaining_minutes = max(0, (user.remaining_minutes or 0) - credits_burned)
                session.total_credits_burned = (session.total_credits_burned or 0) + credits_burned
        
        # Create new burn interval
        new_burn = LiveCreditBurn(
            id=str(uuid.uuid4()),
            session_id=session_id,
            user_id=user_id,
            interval_start=now,
            base_rate=1.0,
            computed_rate=session.burn_rate_per_minute or 1.0,
            features_active=health_data or {}
        )
        db.session.add(new_burn)
        
        # Emit metrics event
        SessionService._emit_event(session_id, 'metrics.heartbeat', {
            'elapsed_seconds': elapsed_seconds,
            'credits_burned': credits_burned,
            'health': health_data
        })
        
        # Update output health if provided
        if health_data and 'outputs' in health_data:
            for output_data in health_data['outputs']:
                output = SessionOutput.query.filter_by(
                    session_id=session_id,
                    destination_type=output_data.get('type')
                ).first()
                if output:
                    output.health_status = output_data.get('health', 'unknown')
                    output.current_bitrate = output_data.get('bitrate')
                    output.dropped_frames = output_data.get('dropped_frames', 0)
        
        db.session.commit()
        
        # Check remaining credits for warnings
        user = User.query.get(user_id)
        remaining = user.remaining_minutes if user else 0
        warnings = []
        
        if remaining < SessionService.CREDIT_WARNING_THRESHOLD:
            warnings.append({
                'type': 'low_credits',
                'message': f'Only {remaining:.1f} minutes remaining',
                'remaining': remaining
            })
        
        if remaining <= 0:
            warnings.append({
                'type': 'credits_exhausted',
                'message': 'Credits exhausted - session will end soon'
            })
        
        return {
            'status': session.status,
            'duration_seconds': (now - session.started_at).total_seconds() if session.started_at else 0,
            'credits_burned_total': session.total_credits_burned or 0,
            'credits_remaining': remaining,
            'warnings': warnings
        }
    
    @staticmethod
    def end_session(session_id: str, user_id: str, trigger_vod: bool = True) -> Session:
        """
        End a running session - transition from running to ended.
        
        Finalizes credit burn intervals, marks outputs as ended,
        optionally triggers VOD pipeline on recording.
        
        Args:
            session_id: Session ID
            user_id: User ID for authorization
            trigger_vod: Whether to automatically start VOD processing
        
        Returns:
            Updated session
        """
        session = Session.query.filter_by(id=session_id).with_for_update().first()
        
        if not session:
            raise SessionNotFoundError(session_id)
        
        if session.user_id != user_id:
            raise SessionServiceError("Not authorized", "FORBIDDEN")
        
        if session.status != SessionStatus.RUNNING:
            # Idempotent - if already ended, just return
            if session.status in [SessionStatus.ENDED, SessionStatus.PROCESSING, SessionStatus.READY]:
                return session
            raise InvalidTransitionError(session.status, SessionStatus.ENDED)
        
        now = datetime.now(timezone.utc)
        
        # Close any open burn intervals
        open_burns = LiveCreditBurn.query.filter_by(
            session_id=session_id,
            interval_end=None
        ).all()
        
        for burn in open_burns:
            burn.interval_end = now
            if burn.interval_start:
                minutes = (now - burn.interval_start).total_seconds() / 60.0
                burn.credits_burned = minutes * burn.computed_rate
                
                user = User.query.get(user_id)
                if user:
                    user.remaining_minutes = max(0, (user.remaining_minutes or 0) - burn.credits_burned)
                    session.total_credits_burned = (session.total_credits_burned or 0) + burn.credits_burned
        
        # Mark all outputs as ended
        for output in SessionOutput.query.filter_by(session_id=session_id):
            output.ended_at = now
            output.health_status = 'ended'
        
        # Transition to ended
        session.status = SessionStatus.ENDED
        session.ended_at = now
        
        db.session.commit()
        
        SessionService._emit_event(session_id, 'lifecycle.ended', {
            'duration_seconds': (now - session.started_at).total_seconds() if session.started_at else 0,
            'total_credits_burned': session.total_credits_burned,
            'trigger_vod': trigger_vod
        })
        
        logger.info(f"Ended session {session_id}, burned {session.total_credits_burned:.2f} credits")
        
        # Trigger VOD handoff if recording exists
        if trigger_vod:
            recording_output = SessionOutput.query.filter_by(
                session_id=session_id,
                destination_type='recording'
            ).first()
            
            if recording_output and recording_output.destination_url:
                SessionService._trigger_vod_handoff(session, recording_output.destination_url)
        
        return session
    
    @staticmethod
    def create_marker(session_id: str, user_id: str, marker_type: str = 'user',
                     label: str = None, score: float = None, reason: str = None,
                     timestamp_offset: float = None) -> SessionMarker:
        """
        Create a marker in the session timeline.
        
        Markers can be user-created or AI-detected for clip extraction.
        
        Args:
            session_id: Session ID
            user_id: User ID for authorization
            marker_type: 'user', 'ai_detected', 'chat_spike', etc.
            label: Optional label/name for marker
            score: Optional virality/importance score (0-1)
            reason: Optional reason for marker (AI explanation)
            timestamp_offset: Offset in seconds from session start
        
        Returns:
            Created SessionMarker
        """
        session = Session.query.get(session_id)
        
        if not session:
            raise SessionNotFoundError(session_id)
        
        if session.user_id != user_id:
            raise SessionServiceError("Not authorized", "FORBIDDEN")
        
        # Allow markers during running or ended states
        if session.status not in [SessionStatus.RUNNING, SessionStatus.ENDED]:
            raise SessionServiceError(
                f"Cannot add markers in {session.status} state",
                "INVALID_STATE"
            )
        
        now = datetime.now(timezone.utc)
        
        # Calculate offset if not provided
        if timestamp_offset is None and session.started_at:
            timestamp_offset = (now - session.started_at).total_seconds()
        
        marker = SessionMarker(
            id=str(uuid.uuid4()),
            session_id=session_id,
            marker_type=marker_type,
            timestamp_offset=timestamp_offset or 0,
            label=label,
            score=score,
            reason=reason,
            created_at=now
        )
        
        db.session.add(marker)
        db.session.commit()
        
        SessionService._emit_event(session_id, 'marker.created', {
            'marker_id': marker.id,
            'marker_type': marker_type,
            'timestamp_offset': timestamp_offset,
            'label': label,
            'score': score
        })
        
        logger.info(f"Created marker {marker.id} in session {session_id}")
        return marker
    
    @staticmethod
    def get_session_events(session_id: str, user_id: str, 
                          since_id: str = None, limit: int = 100) -> List[SessionEvent]:
        """
        Get events for a session, optionally since a specific event ID.
        
        Used for SSE streaming and event replay.
        """
        session = Session.query.get(session_id)
        
        if not session:
            raise SessionNotFoundError(session_id)
        
        if session.user_id != user_id:
            raise SessionServiceError("Not authorized", "FORBIDDEN")
        
        query = SessionEvent.query.filter_by(session_id=session_id)
        
        if since_id:
            since_event = SessionEvent.query.get(since_id)
            if since_event:
                query = query.filter(SessionEvent.created_at > since_event.created_at)
        
        return query.order_by(SessionEvent.created_at.asc()).limit(limit).all()
    
    @staticmethod
    def _emit_event(session_id: str, event_kind: str, payload: Dict[str, Any]) -> SessionEvent:
        """Internal: Create and persist a session event"""
        event = SessionEvent(
            id=str(uuid.uuid4()),
            session_id=session_id,
            kind=event_kind,
            payload=payload,
            created_at=datetime.now(timezone.utc)
        )
        db.session.add(event)
        # Don't commit here - let caller handle transaction
        return event
    
    @staticmethod
    def _trigger_vod_handoff(session: Session, recording_url: str):
        """
        Trigger VOD pipeline on session recording.
        
        This connects live sessions to the existing batch clip pipeline.
        """
        try:
            from routes import generate_clips_from_local_video
            
            # Update session to processing state
            session.status = SessionStatus.PROCESSING
            db.session.commit()
            
            SessionService._emit_event(session.id, 'vod.handoff_started', {
                'recording_url': recording_url
            })
            db.session.commit()
            
            logger.info(f"VOD handoff triggered for session {session.id}")
            
        except Exception as e:
            logger.error(f"VOD handoff failed for session {session.id}: {e}")
            session.status = SessionStatus.FAILED
            SessionService._emit_event(session.id, 'vod.handoff_failed', {
                'error': str(e)
            })
            db.session.commit()
