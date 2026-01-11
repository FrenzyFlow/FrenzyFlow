"""
Kill Switches Module - Emergency Controls for Frenzy

These switches can be activated within 60 seconds by setting environment variables.
No code deploy required - just set the env var and restart the workflow.

Environment Variables:
- KILL_GENERATION: Set to "true" to disable all AI generation (clips, voices, avatars)
- KILL_BILLING: Set to "true" to disable all payment/subscription actions
- KILL_NOTIFICATIONS: Set to "true" to disable all email/notification sending
- KILL_DOWNLOADS: Set to "true" to disable video downloads
- SYSTEM_BANNER: Set to a message to show emergency banner to all users
- MAINTENANCE_MODE: Set to "true" to put entire app in maintenance mode

Usage in routes:
    from kill_switches import check_generation, check_billing, get_system_banner
    
    if not check_generation():
        return jsonify({'error': 'Service temporarily unavailable', 'maintenance': True}), 503
"""

import os
import logging
from functools import wraps
from flask import jsonify, request

logger = logging.getLogger(__name__)


def is_generation_enabled():
    """Check if AI generation is enabled"""
    kill = os.environ.get('KILL_GENERATION', '').lower()
    return kill not in ('true', '1', 'yes', 'on')


def is_billing_enabled():
    """Check if billing/payment actions are enabled"""
    kill = os.environ.get('KILL_BILLING', '').lower()
    return kill not in ('true', '1', 'yes', 'on')


def is_notifications_enabled():
    """Check if notifications/emails are enabled"""
    kill = os.environ.get('KILL_NOTIFICATIONS', '').lower()
    return kill not in ('true', '1', 'yes', 'on')


def is_downloads_enabled():
    """Check if downloads are enabled"""
    kill = os.environ.get('KILL_DOWNLOADS', '').lower()
    return kill not in ('true', '1', 'yes', 'on')


def is_maintenance_mode():
    """Check if app is in maintenance mode"""
    maintenance = os.environ.get('MAINTENANCE_MODE', '').lower()
    return maintenance in ('true', '1', 'yes', 'on')


def get_system_banner():
    """Get system-wide emergency banner message if set"""
    banner = os.environ.get('SYSTEM_BANNER', '').strip()
    if banner:
        return {
            'type': 'system_emergency',
            'severity': 'error',
            'title': 'System Notice',
            'message': banner,
            'dismissible': False
        }
    return None


def get_kill_switch_status():
    """Get status of all kill switches for admin dashboard"""
    return {
        'generation_enabled': is_generation_enabled(),
        'billing_enabled': is_billing_enabled(),
        'notifications_enabled': is_notifications_enabled(),
        'downloads_enabled': is_downloads_enabled(),
        'maintenance_mode': is_maintenance_mode(),
        'system_banner': get_system_banner()
    }


def require_generation(f):
    """Decorator to block endpoint when generation is killed"""
    @wraps(f)
    def decorated(*args, **kwargs):
        if not is_generation_enabled():
            logger.warning(f"Generation blocked by kill switch: {f.__name__}")
            return jsonify({
                'error': 'AI generation is temporarily disabled for maintenance',
                'maintenance': True,
                'retry_later': True
            }), 503
        return f(*args, **kwargs)
    return decorated


def require_billing(f):
    """Decorator to block endpoint when billing is killed"""
    @wraps(f)
    def decorated(*args, **kwargs):
        if not is_billing_enabled():
            logger.warning(f"Billing blocked by kill switch: {f.__name__}")
            return jsonify({
                'error': 'Payment processing is temporarily disabled',
                'maintenance': True,
                'retry_later': True
            }), 503
        return f(*args, **kwargs)
    return decorated


def require_notifications(f):
    """Decorator to block endpoint when notifications are killed"""
    @wraps(f)
    def decorated(*args, **kwargs):
        if not is_notifications_enabled():
            logger.warning(f"Notifications blocked by kill switch: {f.__name__}")
            return jsonify({
                'error': 'Notifications are temporarily disabled',
                'maintenance': True,
                'retry_later': True
            }), 503
        return f(*args, **kwargs)
    return decorated


def require_downloads(f):
    """Decorator to block endpoint when downloads are killed"""
    @wraps(f)
    def decorated(*args, **kwargs):
        if not is_downloads_enabled():
            logger.warning(f"Downloads blocked by kill switch: {f.__name__}")
            return jsonify({
                'error': 'Downloads are temporarily disabled',
                'maintenance': True,
                'retry_later': True
            }), 503
        return f(*args, **kwargs)
    return decorated


def is_static_asset_path():
    """Check if request is for a static asset (should bypass DB-dependent checks)"""
    static_prefixes = ['/static/', '/avatars/', '/thumbnails/', '/favicon.ico', '/manifest.json', '/sw.js', '/offline.html']
    return any(request.path.startswith(p) for p in static_prefixes)


def check_maintenance_mode():
    """Middleware check for maintenance mode - returns response if in maintenance"""
    if is_maintenance_mode():
        # Health endpoints and static assets must always be accessible
        allowed_paths = ['/api/health', '/health', '/_health', '/api/kill-switches', '/static/', '/favicon.ico', '/avatars/', '/thumbnails/', '/manifest.json', '/sw.js', '/offline.html']
        if not any(request.path.startswith(p) for p in allowed_paths):
            return jsonify({
                'error': 'Frenzy is currently undergoing maintenance. Please try again later.',
                'maintenance': True,
                'retry_later': True
            }), 503
    return None


def is_health_check_path():
    """Check if current request is a health check - used to bypass authentication"""
    health_paths = ['/api/health', '/health', '/_health']
    return request.path in health_paths
