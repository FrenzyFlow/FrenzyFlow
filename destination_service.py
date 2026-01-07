"""
Destination Service for managing persistent stream destinations.
Handles OAuth flows, token refresh, and encrypted credential storage.
"""

import os
import base64
import hashlib
from datetime import datetime, timedelta
from typing import Optional, Tuple, Dict, List
from cryptography.fernet import Fernet
from models import db, StreamDestination, SessionDestination


def _get_encryption_key() -> bytes:
    """Get encryption key from environment, deriving from DATABASE_URL if not set.
    
    Security: Uses DATABASE_URL (unique per deployment) as a seed if 
    DESTINATION_ENCRYPTION_KEY is not explicitly set. This is preferable to
    a hardcoded default since DATABASE_URL changes per environment.
    """
    explicit_key = os.environ.get('DESTINATION_ENCRYPTION_KEY')
    if explicit_key:
        if len(explicit_key) == 44:
            return explicit_key.encode()
        return base64.urlsafe_b64encode(hashlib.sha256(explicit_key.encode()).digest())
    
    db_url = os.environ.get('DATABASE_URL')
    if not db_url:
        raise RuntimeError(
            "DESTINATION_ENCRYPTION_KEY or DATABASE_URL must be set for credential encryption"
        )
    return base64.urlsafe_b64encode(hashlib.sha256(db_url.encode()).digest())

ENCRYPTION_KEY = _get_encryption_key()
fernet = Fernet(ENCRYPTION_KEY)


PLATFORM_CONFIG = {
    'youtube': {
        'name': 'YouTube',
        'auth_type': 'oauth',
        'rtmp_url': 'rtmp://a.rtmp.youtube.com/live2',
        'oauth_scopes': ['https://www.googleapis.com/auth/youtube.force-ssl'],
        'capabilities': {
            'maxResolution': '1080p',
            'supportsScheduling': True,
            'supportsComments': True,
            'supportsReplays': True
        }
    },
    'twitch': {
        'name': 'Twitch',
        'auth_type': 'oauth',
        'rtmp_url': 'rtmp://live.twitch.tv/app',
        'oauth_scopes': ['channel:manage:broadcast', 'user:read:email'],
        'capabilities': {
            'maxResolution': '1080p',
            'supportsScheduling': False,
            'supportsComments': True,
            'supportsReplays': True
        }
    },
    'facebook': {
        'name': 'Facebook',
        'auth_type': 'oauth',
        'rtmp_url': 'rtmps://live-api-s.facebook.com:443/rtmp/',
        'oauth_scopes': ['publish_video', 'pages_manage_posts'],
        'capabilities': {
            'maxResolution': '1080p',
            'supportsScheduling': True,
            'supportsComments': True,
            'supportsReplays': True
        }
    },
    'linkedin': {
        'name': 'LinkedIn',
        'auth_type': 'oauth',
        'rtmp_url': None,
        'oauth_scopes': ['w_member_social'],
        'capabilities': {
            'maxResolution': '1080p',
            'supportsScheduling': False,
            'supportsComments': False,
            'supportsReplays': False
        }
    },
    'x': {
        'name': 'X (Twitter)',
        'auth_type': 'stream_key',
        'rtmp_url': 'rtmp://prod-fastly-us-east-1.video.twitter.com/customer/',
        'capabilities': {
            'maxResolution': '720p',
            'supportsScheduling': False,
            'supportsComments': False,
            'supportsReplays': True
        }
    },
    'instagram': {
        'name': 'Instagram',
        'auth_type': 'oauth',
        'rtmp_url': None,
        'oauth_scopes': ['instagram_content_publish'],
        'capabilities': {
            'maxResolution': '1080p',
            'supportsScheduling': False,
            'supportsComments': True,
            'supportsReplays': False
        }
    },
    'custom': {
        'name': 'Custom RTMP',
        'auth_type': 'stream_key',
        'rtmp_url': None,
        'capabilities': {
            'maxResolution': '1080p',
            'supportsScheduling': False,
            'supportsComments': False,
            'supportsReplays': False
        }
    }
}


class DestinationService:
    """Service for managing stream destinations with persistent OAuth and stream keys."""
    
    @staticmethod
    def encrypt_value(value: str) -> str:
        """Encrypt a sensitive value for storage."""
        if not value:
            return None
        return fernet.encrypt(value.encode()).decode()
    
    @staticmethod
    def decrypt_value(encrypted: str) -> str:
        """Decrypt a stored value."""
        if not encrypted:
            return None
        try:
            return fernet.decrypt(encrypted.encode()).decode()
        except Exception:
            return None
    
    @staticmethod
    def get_platform_config(platform: str) -> dict:
        """Get configuration for a platform."""
        return PLATFORM_CONFIG.get(platform, PLATFORM_CONFIG['custom'])
    
    @staticmethod
    def get_user_destinations(user_id: str, include_inactive: bool = False) -> List[StreamDestination]:
        """Get all destinations for a user."""
        query = StreamDestination.query.filter_by(user_id=user_id)
        if not include_inactive:
            query = query.filter_by(is_active=True)
        return query.order_by(StreamDestination.platform, StreamDestination.created_at.desc()).all()
    
    @staticmethod
    def get_destination(destination_id: int, user_id: str = None) -> Optional[StreamDestination]:
        """Get a specific destination, optionally verifying ownership."""
        dest = StreamDestination.query.get(destination_id)
        if dest and user_id and dest.user_id != user_id:
            return None
        return dest
    
    @staticmethod
    def create_stream_key_destination(
        user_id: str,
        platform: str,
        name: str,
        rtmp_url: str,
        stream_key: str,
        account_name: str = None
    ) -> StreamDestination:
        """Create a new stream key destination (YouTube, Twitch, custom RTMP)."""
        config = PLATFORM_CONFIG.get(platform, PLATFORM_CONFIG['custom'])
        
        if platform != 'custom' and not rtmp_url:
            rtmp_url = config.get('rtmp_url', '')
        
        destination = StreamDestination(
            user_id=user_id,
            name=name,
            display_name=name,
            platform=platform,
            auth_type='stream_key',
            account_name=account_name,
            rtmp_url=rtmp_url,
            stream_key_encrypted=DestinationService.encrypt_value(stream_key),
            capabilities=config.get('capabilities', {}),
            status='connected'
        )
        
        db.session.add(destination)
        db.session.commit()
        return destination
    
    @staticmethod
    def create_oauth_destination(
        user_id: str,
        platform: str,
        account_id: str,
        account_name: str,
        access_token: str,
        refresh_token: str = None,
        expires_at: datetime = None,
        profile_image_url: str = None,
        scope: str = None
    ) -> StreamDestination:
        """Create a new OAuth-connected destination."""
        config = PLATFORM_CONFIG.get(platform, {})
        
        existing = StreamDestination.query.filter_by(
            user_id=user_id,
            platform=platform,
            account_id=account_id
        ).first()
        
        if existing:
            existing.oauth_access_token = DestinationService.encrypt_value(access_token)
            if refresh_token:
                existing.oauth_refresh_token = DestinationService.encrypt_value(refresh_token)
            existing.oauth_expires_at = expires_at
            existing.oauth_scope = scope
            existing.account_name = account_name
            existing.profile_image_url = profile_image_url
            existing.status = 'connected'
            existing.reconnect_required = False
            existing.last_error = None
            existing.is_active = True
            db.session.commit()
            return existing
        
        destination = StreamDestination(
            user_id=user_id,
            name=f"{account_name} ({platform})",
            display_name=account_name,
            platform=platform,
            auth_type='oauth',
            account_id=account_id,
            account_name=account_name,
            profile_image_url=profile_image_url,
            rtmp_url=config.get('rtmp_url'),
            oauth_access_token=DestinationService.encrypt_value(access_token),
            oauth_refresh_token=DestinationService.encrypt_value(refresh_token) if refresh_token else None,
            oauth_expires_at=expires_at,
            oauth_scope=scope,
            capabilities=config.get('capabilities', {}),
            status='connected'
        )
        
        db.session.add(destination)
        db.session.commit()
        return destination
    
    @staticmethod
    def update_destination(
        destination_id: int,
        user_id: str,
        name: str = None,
        rtmp_url: str = None,
        stream_key: str = None
    ) -> Optional[StreamDestination]:
        """Update a destination's details."""
        dest = DestinationService.get_destination(destination_id, user_id)
        if not dest:
            return None
        
        if name:
            dest.name = name
            dest.display_name = name
        if rtmp_url:
            dest.rtmp_url = rtmp_url
        if stream_key:
            dest.stream_key_encrypted = DestinationService.encrypt_value(stream_key)
        
        db.session.commit()
        return dest
    
    @staticmethod
    def disconnect_destination(destination_id: int, user_id: str) -> bool:
        """Soft-delete a destination (mark inactive)."""
        dest = DestinationService.get_destination(destination_id, user_id)
        if not dest:
            return False
        
        dest.is_active = False
        dest.status = 'disconnected'
        db.session.commit()
        return True
    
    @staticmethod
    def delete_destination(destination_id: int, user_id: str) -> bool:
        """Permanently delete a destination."""
        dest = DestinationService.get_destination(destination_id, user_id)
        if not dest:
            return False
        
        db.session.delete(dest)
        db.session.commit()
        return True
    
    @staticmethod
    def mark_reconnect_required(destination_id: int, error: str = None) -> bool:
        """Mark a destination as needing reconnection."""
        dest = StreamDestination.query.get(destination_id)
        if not dest:
            return False
        
        dest.reconnect_required = True
        dest.status = 'expired'
        dest.last_error = error
        dest.last_status_check = datetime.now()
        db.session.commit()
        return True
    
    @staticmethod
    def get_stream_credentials(destination_id: int, user_id: str) -> Optional[Dict]:
        """Get decrypted stream credentials for a destination."""
        dest = DestinationService.get_destination(destination_id, user_id)
        if not dest or not dest.is_active:
            return None
        
        if dest.reconnect_required:
            return {'error': 'reconnect_required', 'message': 'Please reconnect this destination'}
        
        if dest.auth_type == 'stream_key':
            stream_key = DestinationService.decrypt_value(dest.stream_key_encrypted)
            return {
                'rtmpUrl': dest.rtmp_url,
                'streamKey': stream_key,
                'fullUrl': f"{dest.rtmp_url}/{stream_key}" if stream_key else dest.rtmp_url
            }
        else:
            if dest.needs_token_refresh():
                refreshed = DestinationService.refresh_oauth_token(dest)
                if not refreshed:
                    return {'error': 'token_expired', 'message': 'OAuth token expired'}
            
            access_token = DestinationService.decrypt_value(dest.oauth_access_token)
            return {
                'accessToken': access_token,
                'rtmpUrl': dest.rtmp_url,
                'platform': dest.platform
            }
    
    @staticmethod
    def refresh_oauth_token(destination: StreamDestination) -> bool:
        """Refresh OAuth token for a destination using platform-specific adapter.
        
        Returns True if token was refreshed successfully.
        On failure, marks destination as needing reconnection.
        """
        import requests
        
        if destination.auth_type != 'oauth' or not destination.oauth_refresh_token:
            return False
        
        refresh_token = DestinationService.decrypt_value(destination.oauth_refresh_token)
        if not refresh_token:
            DestinationService.mark_reconnect_required(
                destination.id, 
                'No refresh token available'
            )
            return False
        
        platform_adapters = {
            'youtube': DestinationService._refresh_google_token,
            'facebook': DestinationService._refresh_facebook_token,
            'instagram': DestinationService._refresh_facebook_token,
            'twitch': DestinationService._refresh_twitch_token,
            'linkedin': DestinationService._refresh_linkedin_token,
        }
        
        adapter = platform_adapters.get(destination.platform)
        if not adapter:
            DestinationService.mark_reconnect_required(
                destination.id,
                f'No refresh adapter for platform: {destination.platform}'
            )
            return False
        
        try:
            new_tokens = adapter(refresh_token)
            if new_tokens and new_tokens.get('access_token'):
                destination.oauth_access_token = DestinationService.encrypt_value(
                    new_tokens['access_token']
                )
                if new_tokens.get('refresh_token'):
                    destination.oauth_refresh_token = DestinationService.encrypt_value(
                        new_tokens['refresh_token']
                    )
                expires_in = new_tokens.get('expires_in', 3600)
                destination.oauth_expires_at = datetime.now() + timedelta(seconds=expires_in)
                destination.status = 'connected'
                destination.reconnect_required = False
                destination.last_error = None
                db.session.commit()
                return True
            else:
                DestinationService.mark_reconnect_required(
                    destination.id,
                    f'Token refresh returned no valid tokens for {destination.platform}'
                )
                return False
        except Exception as e:
            DestinationService.mark_reconnect_required(
                destination.id,
                f'Token refresh failed: {str(e)}'
            )
            return False
    
    @staticmethod
    def _refresh_google_token(refresh_token: str) -> Optional[Dict]:
        """Refresh Google OAuth token (YouTube)."""
        import requests
        client_id = os.environ.get('GOOGLE_CLIENT_ID')
        client_secret = os.environ.get('GOOGLE_CLIENT_SECRET')
        
        if not client_id or not client_secret:
            return None
        
        response = requests.post(
            'https://oauth2.googleapis.com/token',
            data={
                'client_id': client_id,
                'client_secret': client_secret,
                'refresh_token': refresh_token,
                'grant_type': 'refresh_token'
            },
            timeout=30
        )
        
        if response.status_code == 200:
            return response.json()
        return None
    
    @staticmethod
    def _refresh_facebook_token(refresh_token: str) -> Optional[Dict]:
        """Refresh Facebook OAuth token (Facebook/Instagram).
        
        Note: Facebook long-lived tokens don't use traditional refresh.
        This exchanges a token for a new long-lived one.
        """
        import requests
        client_id = os.environ.get('FACEBOOK_APP_ID')
        client_secret = os.environ.get('FACEBOOK_APP_SECRET')
        
        if not client_id or not client_secret:
            return None
        
        response = requests.get(
            'https://graph.facebook.com/v18.0/oauth/access_token',
            params={
                'grant_type': 'fb_exchange_token',
                'client_id': client_id,
                'client_secret': client_secret,
                'fb_exchange_token': refresh_token
            },
            timeout=30
        )
        
        if response.status_code == 200:
            data = response.json()
            return {
                'access_token': data.get('access_token'),
                'expires_in': data.get('expires_in', 5184000),
                'refresh_token': data.get('access_token')
            }
        return None
    
    @staticmethod
    def _refresh_twitch_token(refresh_token: str) -> Optional[Dict]:
        """Refresh Twitch OAuth token."""
        import requests
        client_id = os.environ.get('TWITCH_CLIENT_ID')
        client_secret = os.environ.get('TWITCH_CLIENT_SECRET')
        
        if not client_id or not client_secret:
            return None
        
        response = requests.post(
            'https://id.twitch.tv/oauth2/token',
            data={
                'client_id': client_id,
                'client_secret': client_secret,
                'refresh_token': refresh_token,
                'grant_type': 'refresh_token'
            },
            timeout=30
        )
        
        if response.status_code == 200:
            return response.json()
        return None
    
    @staticmethod
    def _refresh_linkedin_token(refresh_token: str) -> Optional[Dict]:
        """Refresh LinkedIn OAuth token."""
        import requests
        client_id = os.environ.get('LINKEDIN_CLIENT_ID')
        client_secret = os.environ.get('LINKEDIN_CLIENT_SECRET')
        
        if not client_id or not client_secret:
            return None
        
        response = requests.post(
            'https://www.linkedin.com/oauth/v2/accessToken',
            data={
                'client_id': client_id,
                'client_secret': client_secret,
                'refresh_token': refresh_token,
                'grant_type': 'refresh_token'
            },
            headers={'Content-Type': 'application/x-www-form-urlencoded'},
            timeout=30
        )
        
        if response.status_code == 200:
            return response.json()
        return None
    
    @staticmethod
    def attach_destination_to_session(
        session_id: str,
        destination_id: int,
        user_id: str
    ) -> Optional[SessionDestination]:
        """Attach a destination to a session for streaming."""
        dest = DestinationService.get_destination(destination_id, user_id)
        if not dest or not dest.is_active or dest.reconnect_required:
            return None
        
        existing = SessionDestination.query.filter_by(
            session_id=session_id,
            destination_id=destination_id
        ).first()
        
        if existing:
            return existing
        
        session_dest = SessionDestination(
            session_id=session_id,
            destination_id=destination_id,
            stream_status='pending'
        )
        
        db.session.add(session_dest)
        db.session.commit()
        return session_dest
    
    @staticmethod
    def detach_destination_from_session(session_id: str, destination_id: int) -> bool:
        """Remove a destination from a session."""
        link = SessionDestination.query.filter_by(
            session_id=session_id,
            destination_id=destination_id
        ).first()
        
        if not link:
            return False
        
        db.session.delete(link)
        db.session.commit()
        return True
    
    @staticmethod
    def get_session_destinations(session_id: str) -> List[SessionDestination]:
        """Get all destinations attached to a session."""
        return SessionDestination.query.filter_by(session_id=session_id).all()
    
    @staticmethod
    def update_stream_status(
        session_id: str,
        destination_id: int,
        status: str,
        metrics: dict = None,
        error: str = None
    ) -> bool:
        """Update the streaming status for a session destination."""
        link = SessionDestination.query.filter_by(
            session_id=session_id,
            destination_id=destination_id
        ).first()
        
        if not link:
            return False
        
        link.stream_status = status
        if status == 'streaming' and not link.started_at:
            link.started_at = datetime.now()
        elif status in ['stopped', 'error'] and not link.ended_at:
            link.ended_at = datetime.now()
        
        if metrics:
            current_metrics = link.metrics or {}
            current_metrics.update(metrics)
            link.metrics = current_metrics
        
        if error:
            link.error_reason = error
            link.retry_count = (link.retry_count or 0) + 1
        
        link.destination.last_used_at = datetime.now()
        
        db.session.commit()
        return True
    
    @staticmethod
    def get_active_destinations_for_streaming(user_id: str) -> List[StreamDestination]:
        """Get destinations that are ready for streaming (no reconnect required)."""
        return StreamDestination.query.filter_by(
            user_id=user_id,
            is_active=True,
            reconnect_required=False
        ).filter(
            StreamDestination.status.in_(['connected', 'active'])
        ).all()
