"""
Participant Service for Live Studio
Handles backstage/onstage management, invites, and real-time events.
"""

import jwt
import secrets
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Tuple
from flask import current_app
from app import db
from models import Session, SessionParticipant, StageLayout, SessionInvite, SessionEvent


class ParticipantService:
    
    VALID_ROLES = ['host', 'producer', 'guest']
    VALID_STATES = ['waiting_room', 'backstage', 'onstage', 'removed']
    VALID_AUDIO_STATES = ['muted', 'live']
    VALID_VIDEO_STATES = ['off', 'live']
    VALID_LAYOUT_TYPES = ['grid', 'spotlight', 'sidebar', 'presentation']
    
    @staticmethod
    def _emit_event(session_id: str, event_kind: str, payload: dict):
        """Emit a session event for real-time updates."""
        event = SessionEvent(
            session_id=session_id,
            kind=event_kind,
            payload=payload
        )
        db.session.add(event)
        db.session.commit()
        return event
    
    @staticmethod
    def create_host_participant(session: Session, user_id: str, display_name: str) -> SessionParticipant:
        """Create the host participant when session is created."""
        participant = SessionParticipant(
            session_id=session.id,
            user_id=user_id,
            display_name=display_name,
            role='host',
            state='backstage',
            audio_state='muted',
            video_state='off',
            joined_at=datetime.now()
        )
        db.session.add(participant)
        
        layout = StageLayout(
            session_id=session.id,
            layout_type='grid',
            max_positions=6,
            positions=[]
        )
        db.session.add(layout)
        
        db.session.commit()
        
        ParticipantService._emit_event(session.id, 'participant.joined', {
            'participant': participant.to_dict()
        })
        
        return participant
    
    @staticmethod
    def generate_invite_link(session_id: str, role_hint: str = 'guest', 
                            expires_hours: int = 24, max_uses: int = 0,
                            label: str = None, created_by_user_id: str = None) -> Tuple[str, SessionInvite]:
        """
        Generate an invite link for a guest.
        max_uses=0 means unlimited uses.
        """
        session = Session.query.get(session_id)
        if not session:
            raise ValueError("Session not found")
        
        if role_hint not in ParticipantService.VALID_ROLES:
            role_hint = 'guest'
        
        nonce = secrets.token_urlsafe(16)
        expires_at = datetime.now() + timedelta(hours=expires_hours)
        
        secret_key = current_app.config.get('SECRET_KEY', 'dev-secret-key')
        
        token_payload = {
            'session_id': session_id,
            'role_hint': role_hint,
            'nonce': nonce,
            'exp': expires_at.timestamp()
        }
        token = jwt.encode(token_payload, secret_key, algorithm='HS256')
        
        invite = SessionInvite(
            session_id=session_id,
            token=token,
            role_hint=role_hint,
            expires_at=expires_at,
            max_uses=max_uses,
            label=label or f"Guest Link",
            created_by_user_id=created_by_user_id
        )
        db.session.add(invite)
        db.session.commit()
        
        return token, invite
    
    @staticmethod
    def validate_invite(token: str) -> Tuple[bool, Optional[Dict], Optional[str], Optional[SessionInvite]]:
        """Validate an invite token. Returns (valid, payload, error, invite)."""
        try:
            secret_key = current_app.config.get('SECRET_KEY', 'dev-secret-key')
            payload = jwt.decode(token, secret_key, algorithms=['HS256'])
            
            invite = SessionInvite.query.filter_by(token=token).first()
            if not invite:
                return False, None, "Invite not found", None
            
            if not invite.can_be_used():
                if invite.revoked:
                    return False, None, "Invite has been revoked", invite
                if invite.expires_at < datetime.now():
                    return False, None, "Invite has expired", invite
                return False, None, "Invite has reached maximum uses", invite
            
            session = Session.query.get(invite.session_id)
            if not session or session.status == 'ended':
                return False, None, "Session is not available", invite
            
            return True, payload, None, invite
            
        except jwt.ExpiredSignatureError:
            return False, None, "Invite has expired", None
        except jwt.InvalidTokenError as e:
            return False, None, f"Invalid invite: {str(e)}", None
    
    @staticmethod
    def redeem_invite(token: str, user_id: Optional[str], display_name: str, 
                     use_waiting_room: bool = False) -> SessionParticipant:
        """
        Redeem an invite and create a participant.
        If use_waiting_room is True, participant starts in waiting_room state.
        Otherwise starts in backstage.
        """
        valid, payload, error, invite = ParticipantService.validate_invite(token)
        if not valid:
            raise ValueError(error)
        
        initial_state = 'waiting_room' if use_waiting_room else 'backstage'
        
        participant = SessionParticipant(
            session_id=invite.session_id,
            user_id=user_id,
            display_name=display_name,
            role=payload.get('role_hint', 'guest'),
            state=initial_state,
            audio_state='muted',
            video_state='off',
            invite_token=token,
            joined_at=datetime.now()
        )
        db.session.add(participant)
        db.session.flush()
        
        invite.record_use(participant.id)
        
        db.session.commit()
        
        event_kind = 'participant.waiting' if use_waiting_room else 'participant.joined'
        ParticipantService._emit_event(invite.session_id, event_kind, {
            'participant': participant.to_dict()
        })
        
        return participant
    
    @staticmethod
    def approve_from_waiting_room(session_id: str, participant_id: str, 
                                  approver_user_id: str) -> SessionParticipant:
        """Move a participant from waiting room to backstage."""
        participant = SessionParticipant.query.filter_by(
            session_id=session_id, id=participant_id
        ).first()
        
        if not participant:
            raise ValueError("Participant not found")
        
        if participant.state != 'waiting_room':
            raise ValueError("Participant is not in waiting room")
        
        participant.state = 'backstage'
        db.session.commit()
        
        ParticipantService._emit_event(session_id, 'participant.approved', {
            'participant': participant.to_dict(),
            'approvedBy': approver_user_id
        })
        
        return participant
    
    @staticmethod
    def deny_from_waiting_room(session_id: str, participant_id: str,
                               denier_user_id: str) -> SessionParticipant:
        """Remove a participant from waiting room."""
        participant = SessionParticipant.query.filter_by(
            session_id=session_id, id=participant_id
        ).first()
        
        if not participant:
            raise ValueError("Participant not found")
        
        participant.state = 'removed'
        db.session.commit()
        
        ParticipantService._emit_event(session_id, 'participant.denied', {
            'participant': participant.to_dict(),
            'deniedBy': denier_user_id
        })
        
        return participant
    
    @staticmethod
    def revoke_invite(invite_id: int, revoker_user_id: str) -> SessionInvite:
        """Revoke an invite so it can no longer be used."""
        invite = SessionInvite.query.get(invite_id)
        if not invite:
            raise ValueError("Invite not found")
        
        invite.revoked = True
        db.session.commit()
        
        ParticipantService._emit_event(invite.session_id, 'invite.revoked', {
            'inviteId': invite.id,
            'revokedBy': revoker_user_id
        })
        
        return invite
    
    @staticmethod
    def regenerate_invite(invite_id: int, user_id: str) -> Tuple[str, SessionInvite]:
        """Revoke existing invite and generate a new one with same settings."""
        old_invite = SessionInvite.query.get(invite_id)
        if not old_invite:
            raise ValueError("Invite not found")
        
        old_invite.revoked = True
        
        remaining_hours = max(1, int((old_invite.expires_at - datetime.now()).total_seconds() / 3600))
        
        token, new_invite = ParticipantService.generate_invite_link(
            session_id=old_invite.session_id,
            role_hint=old_invite.role_hint,
            expires_hours=remaining_hours,
            max_uses=old_invite.max_uses,
            label=old_invite.label,
            created_by_user_id=user_id
        )
        
        return token, new_invite
    
    @staticmethod
    def get_participants(session_id: str, state: Optional[str] = None) -> List[SessionParticipant]:
        """Get all participants for a session, optionally filtered by state."""
        query = SessionParticipant.query.filter_by(session_id=session_id)
        
        if state:
            query = query.filter_by(state=state)
        else:
            query = query.filter(SessionParticipant.state != 'removed')
        
        return query.order_by(SessionParticipant.stage_position.asc().nullsfirst()).all()
    
    @staticmethod
    def get_participant(participant_id: str) -> Optional[SessionParticipant]:
        """Get a participant by ID."""
        return SessionParticipant.query.get(participant_id)
    
    @staticmethod
    def admit_to_studio(participant_id: str) -> SessionParticipant:
        """Admit a guest to the studio (backstage)."""
        participant = SessionParticipant.query.get(participant_id)
        if not participant:
            raise ValueError("Participant not found")
        
        if participant.state == 'removed':
            raise ValueError("Cannot admit removed participant")
        
        participant.state = 'backstage'
        participant.joined_at = datetime.now()
        db.session.commit()
        
        ParticipantService._emit_event(participant.session_id, 'participant.state_changed', {
            'participant': participant.to_dict(),
            'previousState': 'removed',
            'newState': 'backstage'
        })
        
        return participant
    
    @staticmethod
    def kick_participant(participant_id: str) -> SessionParticipant:
        """Kick a participant from the session."""
        participant = SessionParticipant.query.get(participant_id)
        if not participant:
            raise ValueError("Participant not found")
        
        if participant.role == 'host':
            raise ValueError("Cannot kick the host")
        
        previous_state = participant.state
        participant.state = 'removed'
        participant.left_at = datetime.now()
        participant.stage_position = None
        participant.is_pinned = False
        participant.is_spotlight = False
        db.session.commit()
        
        ParticipantService._update_layout_after_removal(participant)
        
        ParticipantService._emit_event(participant.session_id, 'participant.left', {
            'participant': participant.to_dict(),
            'reason': 'kicked'
        })
        
        return participant
    
    @staticmethod
    def rename_participant(participant_id: str, new_name: str) -> SessionParticipant:
        """Rename a participant."""
        participant = SessionParticipant.query.get(participant_id)
        if not participant:
            raise ValueError("Participant not found")
        
        old_name = participant.display_name
        participant.display_name = new_name[:100]
        db.session.commit()
        
        ParticipantService._emit_event(participant.session_id, 'participant.state_changed', {
            'participant': participant.to_dict(),
            'change': 'renamed',
            'oldName': old_name
        })
        
        return participant
    
    @staticmethod
    def set_role(participant_id: str, role: str) -> SessionParticipant:
        """Set a participant's role."""
        if role not in ParticipantService.VALID_ROLES:
            raise ValueError(f"Invalid role: {role}")
        
        participant = SessionParticipant.query.get(participant_id)
        if not participant:
            raise ValueError("Participant not found")
        
        old_role = participant.role
        participant.role = role
        db.session.commit()
        
        ParticipantService._emit_event(participant.session_id, 'participant.state_changed', {
            'participant': participant.to_dict(),
            'change': 'role_changed',
            'oldRole': old_role
        })
        
        return participant
    
    @staticmethod
    def move_to_stage(participant_id: str) -> SessionParticipant:
        """Move a participant from backstage to onstage."""
        participant = SessionParticipant.query.get(participant_id)
        if not participant:
            raise ValueError("Participant not found")
        
        if participant.state != 'backstage':
            raise ValueError("Participant must be backstage to move to stage")
        
        layout = StageLayout.query.filter_by(session_id=participant.session_id).first()
        if layout:
            onstage_count = SessionParticipant.query.filter_by(
                session_id=participant.session_id,
                state='onstage'
            ).count()
            
            if onstage_count >= layout.max_positions:
                raise ValueError("Stage is full")
            
            participant.stage_position = onstage_count
            
            positions = layout.positions or []
            positions.append({
                'participantId': participant.id,
                'position': onstage_count
            })
            layout.positions = positions
        
        previous_state = participant.state
        participant.state = 'onstage'
        db.session.commit()
        
        ParticipantService._emit_event(participant.session_id, 'participant.state_changed', {
            'participant': participant.to_dict(),
            'previousState': previous_state,
            'newState': 'onstage'
        })
        
        if layout:
            ParticipantService._emit_event(participant.session_id, 'stage.layout_changed', {
                'layout': layout.to_dict()
            })
        
        return participant
    
    @staticmethod
    def move_to_backstage(participant_id: str) -> SessionParticipant:
        """Move a participant from onstage to backstage."""
        participant = SessionParticipant.query.get(participant_id)
        if not participant:
            raise ValueError("Participant not found")
        
        if participant.state != 'onstage':
            raise ValueError("Participant must be onstage to move to backstage")
        
        previous_state = participant.state
        participant.state = 'backstage'
        participant.stage_position = None
        participant.is_pinned = False
        participant.is_spotlight = False
        db.session.commit()
        
        ParticipantService._update_layout_after_removal(participant)
        
        ParticipantService._emit_event(participant.session_id, 'participant.state_changed', {
            'participant': participant.to_dict(),
            'previousState': previous_state,
            'newState': 'backstage'
        })
        
        return participant
    
    @staticmethod
    def _update_layout_after_removal(participant: SessionParticipant):
        """Update stage layout after a participant is removed from stage."""
        layout = StageLayout.query.filter_by(session_id=participant.session_id).first()
        if not layout:
            return
        
        positions = layout.positions or []
        positions = [p for p in positions if p.get('participantId') != participant.id]
        
        for i, pos in enumerate(positions):
            pos['position'] = i
            p = SessionParticipant.query.get(pos['participantId'])
            if p:
                p.stage_position = i
        
        layout.positions = positions
        
        if layout.pinned_participant_id == participant.id:
            layout.pinned_participant_id = None
        if layout.spotlight_participant_id == participant.id:
            layout.spotlight_participant_id = None
        
        db.session.commit()
        
        ParticipantService._emit_event(participant.session_id, 'stage.layout_changed', {
            'layout': layout.to_dict()
        })
    
    @staticmethod
    def mute_participant(participant_id: str) -> SessionParticipant:
        """Mute a participant's audio."""
        participant = SessionParticipant.query.get(participant_id)
        if not participant:
            raise ValueError("Participant not found")
        
        participant.audio_state = 'muted'
        db.session.commit()
        
        ParticipantService._emit_event(participant.session_id, 'participant.media_changed', {
            'participant': participant.to_dict(),
            'change': 'audio_muted'
        })
        
        return participant
    
    @staticmethod
    def unmute_participant(participant_id: str) -> SessionParticipant:
        """Unmute a participant's audio."""
        participant = SessionParticipant.query.get(participant_id)
        if not participant:
            raise ValueError("Participant not found")
        
        participant.audio_state = 'live'
        db.session.commit()
        
        ParticipantService._emit_event(participant.session_id, 'participant.media_changed', {
            'participant': participant.to_dict(),
            'change': 'audio_unmuted'
        })
        
        return participant
    
    @staticmethod
    def disable_video(participant_id: str) -> SessionParticipant:
        """Disable a participant's video."""
        participant = SessionParticipant.query.get(participant_id)
        if not participant:
            raise ValueError("Participant not found")
        
        participant.video_state = 'off'
        db.session.commit()
        
        ParticipantService._emit_event(participant.session_id, 'participant.media_changed', {
            'participant': participant.to_dict(),
            'change': 'video_disabled'
        })
        
        return participant
    
    @staticmethod
    def enable_video(participant_id: str) -> SessionParticipant:
        """Enable a participant's video."""
        participant = SessionParticipant.query.get(participant_id)
        if not participant:
            raise ValueError("Participant not found")
        
        participant.video_state = 'live'
        db.session.commit()
        
        ParticipantService._emit_event(participant.session_id, 'participant.media_changed', {
            'participant': participant.to_dict(),
            'change': 'video_enabled'
        })
        
        return participant
    
    @staticmethod
    def pin_speaker(session_id: str, participant_id: str) -> StageLayout:
        """Pin a speaker (makes them prominent in layout)."""
        layout = StageLayout.query.filter_by(session_id=session_id).first()
        if not layout:
            raise ValueError("Session layout not found")
        
        participant = SessionParticipant.query.get(participant_id)
        if not participant or participant.session_id != session_id:
            raise ValueError("Participant not found in session")
        
        if participant.state != 'onstage':
            raise ValueError("Can only pin onstage participants")
        
        if layout.pinned_participant_id:
            old_pinned = SessionParticipant.query.get(layout.pinned_participant_id)
            if old_pinned:
                old_pinned.is_pinned = False
        
        layout.pinned_participant_id = participant_id
        participant.is_pinned = True
        db.session.commit()
        
        ParticipantService._emit_event(session_id, 'stage.layout_changed', {
            'layout': layout.to_dict(),
            'action': 'pin',
            'participantId': participant_id
        })
        
        return layout
    
    @staticmethod
    def unpin_speaker(session_id: str) -> StageLayout:
        """Unpin the current pinned speaker."""
        layout = StageLayout.query.filter_by(session_id=session_id).first()
        if not layout:
            raise ValueError("Session layout not found")
        
        if layout.pinned_participant_id:
            old_pinned = SessionParticipant.query.get(layout.pinned_participant_id)
            if old_pinned:
                old_pinned.is_pinned = False
        
        layout.pinned_participant_id = None
        db.session.commit()
        
        ParticipantService._emit_event(session_id, 'stage.layout_changed', {
            'layout': layout.to_dict(),
            'action': 'unpin'
        })
        
        return layout
    
    @staticmethod
    def spotlight_speaker(session_id: str, participant_id: str) -> StageLayout:
        """Spotlight a speaker (full-screen focus)."""
        layout = StageLayout.query.filter_by(session_id=session_id).first()
        if not layout:
            raise ValueError("Session layout not found")
        
        participant = SessionParticipant.query.get(participant_id)
        if not participant or participant.session_id != session_id:
            raise ValueError("Participant not found in session")
        
        if participant.state != 'onstage':
            raise ValueError("Can only spotlight onstage participants")
        
        if layout.spotlight_participant_id:
            old_spot = SessionParticipant.query.get(layout.spotlight_participant_id)
            if old_spot:
                old_spot.is_spotlight = False
        
        layout.spotlight_participant_id = participant_id
        layout.layout_type = 'spotlight'
        participant.is_spotlight = True
        db.session.commit()
        
        ParticipantService._emit_event(session_id, 'stage.layout_changed', {
            'layout': layout.to_dict(),
            'action': 'spotlight',
            'participantId': participant_id
        })
        
        return layout
    
    @staticmethod
    def remove_spotlight(session_id: str) -> StageLayout:
        """Remove spotlight and return to grid layout."""
        layout = StageLayout.query.filter_by(session_id=session_id).first()
        if not layout:
            raise ValueError("Session layout not found")
        
        if layout.spotlight_participant_id:
            old_spot = SessionParticipant.query.get(layout.spotlight_participant_id)
            if old_spot:
                old_spot.is_spotlight = False
        
        layout.spotlight_participant_id = None
        layout.layout_type = 'grid'
        db.session.commit()
        
        ParticipantService._emit_event(session_id, 'stage.layout_changed', {
            'layout': layout.to_dict(),
            'action': 'remove_spotlight'
        })
        
        return layout
    
    @staticmethod
    def swap_positions(session_id: str, participant_id_1: str, participant_id_2: str) -> StageLayout:
        """Swap positions of two onstage participants."""
        layout = StageLayout.query.filter_by(session_id=session_id).first()
        if not layout:
            raise ValueError("Session layout not found")
        
        p1 = SessionParticipant.query.get(participant_id_1)
        p2 = SessionParticipant.query.get(participant_id_2)
        
        if not p1 or not p2:
            raise ValueError("Participant not found")
        
        if p1.session_id != session_id or p2.session_id != session_id:
            raise ValueError("Participants not in session")
        
        if p1.state != 'onstage' or p2.state != 'onstage':
            raise ValueError("Both participants must be onstage")
        
        p1.stage_position, p2.stage_position = p2.stage_position, p1.stage_position
        
        positions = layout.positions or []
        for pos in positions:
            if pos.get('participantId') == participant_id_1:
                pos['position'] = p1.stage_position
            elif pos.get('participantId') == participant_id_2:
                pos['position'] = p2.stage_position
        
        layout.positions = positions
        db.session.commit()
        
        ParticipantService._emit_event(session_id, 'stage.layout_changed', {
            'layout': layout.to_dict(),
            'action': 'swap',
            'participants': [participant_id_1, participant_id_2]
        })
        
        return layout
    
    @staticmethod
    def update_health(participant_id: str, health_score: float) -> SessionParticipant:
        """Update a participant's connection health score."""
        participant = SessionParticipant.query.get(participant_id)
        if not participant:
            raise ValueError("Participant not found")
        
        old_health = participant.health_score
        participant.health_score = max(0.0, min(1.0, health_score))
        participant.last_seen_at = datetime.now()
        db.session.commit()
        
        health_changed_significantly = abs(old_health - participant.health_score) > 0.2
        if health_changed_significantly:
            ParticipantService._emit_event(participant.session_id, 'participant.health_changed', {
                'participant': participant.to_dict(),
                'oldHealth': old_health,
                'newHealth': participant.health_score
            })
        
        return participant
    
    @staticmethod
    def set_layout_type(session_id: str, layout_type: str) -> StageLayout:
        """Set the stage layout type."""
        if layout_type not in ParticipantService.VALID_LAYOUT_TYPES:
            raise ValueError(f"Invalid layout type: {layout_type}")
        
        layout = StageLayout.query.filter_by(session_id=session_id).first()
        if not layout:
            raise ValueError("Session layout not found")
        
        layout.layout_type = layout_type
        db.session.commit()
        
        ParticipantService._emit_event(session_id, 'stage.layout_changed', {
            'layout': layout.to_dict(),
            'action': 'layout_type_changed'
        })
        
        return layout
    
    @staticmethod
    def end_session_participants(session_id: str):
        """Mark all participants as removed when session ends."""
        participants = SessionParticipant.query.filter(
            SessionParticipant.session_id == session_id,
            SessionParticipant.state != 'removed'
        ).all()
        
        for participant in participants:
            participant.state = 'removed'
            participant.left_at = datetime.now()
            
            ParticipantService._emit_event(session_id, 'participant.left', {
                'participant': participant.to_dict(),
                'reason': 'session_ended'
            })
        
        invites = SessionInvite.query.filter_by(session_id=session_id, is_used=False).all()
        for invite in invites:
            invite.revoked = True
        
        db.session.commit()
    
    @staticmethod
    def get_session_state(session_id: str) -> Dict:
        """Get full session state including all participants and layout."""
        backstage = ParticipantService.get_participants(session_id, 'backstage')
        onstage = ParticipantService.get_participants(session_id, 'onstage')
        layout = StageLayout.query.filter_by(session_id=session_id).first()
        
        return {
            'backstage': [p.to_dict() for p in backstage],
            'onstage': [p.to_dict() for p in onstage],
            'layout': layout.to_dict() if layout else None
        }
