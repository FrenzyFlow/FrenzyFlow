"""
Support Diagnostics Service
Provides real-time diagnostic tools for the AI support assistant.
Allows checking user credits, video status, URL validation, etc.
"""

import os
import json
import logging
import subprocess
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List

logger = logging.getLogger(__name__)


def get_user_overview(user_id: str) -> Dict[str, Any]:
    """Get user account overview including credits, subscription, and activity."""
    from models import User, Video, Clip, CreditTransaction
    
    try:
        user = User.query.get(user_id)
        if not user:
            return {'error': 'User not found'}
        
        videos_count = Video.query.filter_by(user_id=user_id).count()
        clips_count = Clip.query.join(Video).filter(Video.user_id == user_id).count()
        
        recent_videos = Video.query.filter_by(user_id=user_id)\
            .order_by(Video.created_at.desc()).limit(3).all()
        
        return {
            'subscription_tier': user.subscription_tier or 'free',
            'credits_used': user.credits_used or 0,
            'credits_limit': user.credits_limit or 60,
            'credits_remaining': (user.credits_limit or 60) - (user.credits_used or 0),
            'total_videos': videos_count,
            'total_clips': clips_count,
            'account_created': user.created_at.strftime('%Y-%m-%d') if user.created_at else 'Unknown',
            'email_verified': bool(user.email),
            'recent_videos': [
                {
                    'title': v.title or v.filename or 'Untitled',
                    'status': v.status,
                    'created': v.created_at.strftime('%Y-%m-%d %H:%M') if v.created_at else None
                } for v in recent_videos
            ]
        }
    except Exception as e:
        logger.error(f"Error getting user overview: {e}")
        return {'error': str(e)}


def get_recent_activity(user_id: str, limit: int = 5) -> Dict[str, Any]:
    """Get user's recent activity including videos, clips, and jobs."""
    from models import Video, Clip, ClipGenerationJob, DownloadJob
    
    try:
        recent_videos = Video.query.filter_by(user_id=user_id)\
            .order_by(Video.created_at.desc()).limit(limit).all()
        
        recent_jobs = ClipGenerationJob.query.join(Video)\
            .filter(Video.user_id == user_id)\
            .order_by(ClipGenerationJob.created_at.desc()).limit(limit).all()
        
        recent_downloads = DownloadJob.query.filter_by(user_id=user_id)\
            .order_by(DownloadJob.created_at.desc()).limit(limit).all()
        
        return {
            'recent_videos': [
                {
                    'id': v.id,
                    'title': v.title or v.filename or 'Untitled',
                    'status': v.status,
                    'duration': v.duration,
                    'created': v.created_at.strftime('%Y-%m-%d %H:%M') if v.created_at else None,
                    'error': v.error_message if hasattr(v, 'error_message') else None
                } for v in recent_videos
            ],
            'recent_clip_jobs': [
                {
                    'id': j.id,
                    'status': j.status,
                    'clips_generated': j.clips_generated,
                    'error': j.error_message if hasattr(j, 'error_message') else None,
                    'created': j.created_at.strftime('%Y-%m-%d %H:%M') if j.created_at else None
                } for j in recent_jobs
            ],
            'recent_downloads': [
                {
                    'id': d.id,
                    'url': d.url[:50] + '...' if d.url and len(d.url) > 50 else d.url,
                    'status': d.status,
                    'error': d.error if hasattr(d, 'error') else None,
                    'created': d.created_at.strftime('%Y-%m-%d %H:%M') if d.created_at else None
                } for d in recent_downloads
            ]
        }
    except Exception as e:
        logger.error(f"Error getting recent activity: {e}")
        return {'error': str(e)}


def check_video_status(user_id: str, video_id: Optional[str] = None) -> Dict[str, Any]:
    """Check status of a specific video or the user's most recent video."""
    from models import Video, ClipGenerationJob, DownloadJob
    
    try:
        if video_id:
            video = Video.query.filter_by(id=video_id, user_id=user_id).first()
        else:
            video = Video.query.filter_by(user_id=user_id)\
                .order_by(Video.created_at.desc()).first()
        
        if not video:
            return {'error': 'No video found', 'has_videos': False}
        
        download_job = DownloadJob.query.filter_by(video_id=video.id)\
            .order_by(DownloadJob.created_at.desc()).first()
        
        clip_job = ClipGenerationJob.query.filter_by(video_id=video.id)\
            .order_by(ClipGenerationJob.created_at.desc()).first()
        
        result = {
            'video_id': video.id,
            'title': video.title or video.filename or 'Untitled',
            'status': video.status,
            'duration': video.duration,
            'created': video.created_at.strftime('%Y-%m-%d %H:%M') if video.created_at else None,
            'file_exists': bool(video.file_path and os.path.exists(video.file_path)) if video.file_path else False
        }
        
        if download_job:
            result['download'] = {
                'status': download_job.status,
                'progress': download_job.progress,
                'error': download_job.error if hasattr(download_job, 'error') else None
            }
        
        if clip_job:
            result['clip_generation'] = {
                'status': clip_job.status,
                'clips_generated': clip_job.clips_generated,
                'error': clip_job.error_message if hasattr(clip_job, 'error_message') else None
            }
        
        return result
    except Exception as e:
        logger.error(f"Error checking video status: {e}")
        return {'error': str(e)}


ALLOWED_DOMAINS = [
    'youtube.com', 'youtu.be', 'www.youtube.com', 'm.youtube.com',
    'tiktok.com', 'www.tiktok.com', 'vm.tiktok.com',
    'instagram.com', 'www.instagram.com',
    'twitter.com', 'www.twitter.com', 'x.com', 'www.x.com',
    'vimeo.com', 'www.vimeo.com', 'player.vimeo.com',
    'facebook.com', 'www.facebook.com', 'fb.watch',
    'reddit.com', 'www.reddit.com', 'v.redd.it',
    'twitch.tv', 'www.twitch.tv', 'clips.twitch.tv',
    'dailymotion.com', 'www.dailymotion.com'
]


def validate_url(url: str) -> Dict[str, Any]:
    """Validate if a URL is accessible and supported for download."""
    import re
    from urllib.parse import urlparse
    
    if not url:
        return {'valid': False, 'error': 'No URL provided'}
    
    url = url.strip()
    if len(url) > 2048:
        return {'valid': False, 'error': 'URL too long'}
    
    if not url.startswith(('http://', 'https://')):
        return {'valid': False, 'error': 'URL must start with http:// or https://'}
    
    try:
        parsed = urlparse(url)
        if not parsed.netloc:
            return {'valid': False, 'error': 'Invalid URL format'}
        
        hostname = parsed.hostname.lower() if parsed.hostname else ''
        if not any(hostname == domain or hostname.endswith('.' + domain) for domain in ALLOWED_DOMAINS):
            return {
                'valid': False,
                'error': 'Unsupported platform',
                'suggestion': 'We support YouTube, TikTok, Instagram, Twitter/X, Vimeo, Facebook, Reddit, Twitch, and Dailymotion'
            }
    except:
        return {'valid': False, 'error': 'Invalid URL format'}
    
    youtube_pattern = r'(youtube\.com|youtu\.be)'
    tiktok_pattern = r'tiktok\.com'
    instagram_pattern = r'instagram\.com'
    twitter_pattern = r'(twitter\.com|x\.com)'
    vimeo_pattern = r'vimeo\.com'
    
    platform = 'unknown'
    if re.search(youtube_pattern, url):
        platform = 'YouTube'
    elif re.search(tiktok_pattern, url):
        platform = 'TikTok'
    elif re.search(instagram_pattern, url):
        platform = 'Instagram'
    elif re.search(twitter_pattern, url):
        platform = 'Twitter/X'
    elif re.search(vimeo_pattern, url):
        platform = 'Vimeo'
    
    try:
        result = subprocess.run(
            ['yt-dlp', '--simulate', '--no-warnings', '-j', url],
            capture_output=True,
            text=True,
            timeout=15
        )
        
        if result.returncode == 0:
            try:
                info = json.loads(result.stdout)
                return {
                    'valid': True,
                    'platform': platform,
                    'title': info.get('title', 'Unknown'),
                    'duration': info.get('duration'),
                    'uploader': info.get('uploader', 'Unknown'),
                    'is_private': False,
                    'message': f"URL is valid and accessible. Video: {info.get('title', 'Unknown')[:50]}"
                }
            except:
                return {'valid': True, 'platform': platform, 'message': 'URL appears valid'}
        else:
            error = result.stderr or result.stdout
            if 'Private video' in error or 'private' in error.lower():
                return {'valid': False, 'platform': platform, 'error': 'This video is private', 'suggestion': 'Make the video public or use a different URL'}
            elif 'age' in error.lower():
                return {'valid': False, 'platform': platform, 'error': 'Age-restricted content', 'suggestion': 'Age-restricted videos may not be accessible'}
            elif 'not available' in error.lower():
                return {'valid': False, 'platform': platform, 'error': 'Video not available', 'suggestion': 'The video may have been deleted or is not accessible in your region'}
            elif 'login' in error.lower():
                return {'valid': False, 'platform': platform, 'error': 'Login required', 'suggestion': 'This video requires login. Try a public video instead.'}
            else:
                return {'valid': False, 'platform': platform, 'error': 'Could not access video', 'suggestion': 'Please check the URL is correct and the video is publicly accessible'}
    except subprocess.TimeoutExpired:
        return {'valid': False, 'error': 'URL check timed out', 'suggestion': 'The video might be very large or the server is slow. Try again later.'}
    except Exception as e:
        logger.error(f"Error validating URL: {e}")
        return {'valid': False, 'error': 'Could not validate URL'}


def get_system_status() -> Dict[str, Any]:
    """Get current system status and any known issues."""
    try:
        from app import db
        db.session.execute(db.text('SELECT 1'))
        db_status = 'healthy'
    except:
        db_status = 'error'
    
    try:
        import redis
        redis_url = os.environ.get('REDIS_URL')
        if redis_url:
            r = redis.from_url(redis_url)
            r.ping()
            queue_status = 'healthy'
        else:
            queue_status = 'not configured'
    except:
        queue_status = 'error'
    
    return {
        'database': db_status,
        'job_queue': queue_status,
        'status': 'operational' if db_status == 'healthy' else 'degraded',
        'message': 'All systems operational' if db_status == 'healthy' else 'Some services may be experiencing issues'
    }


SUPPORT_TOOLS = [
    {
        "name": "get_user_account",
        "description": "Get the user's account information including subscription tier, credit balance, and usage statistics. Use this to answer questions about credits, subscription, or account status.",
        "input_schema": {
            "type": "object",
            "properties": {}
        }
    },
    {
        "name": "get_recent_activity",
        "description": "Get the user's recent activity including videos, clips, and processing jobs. Use this to see what the user has been working on.",
        "input_schema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "description": "Number of recent items to fetch (max 10)"}
            }
        }
    },
    {
        "name": "check_video_status",
        "description": "Check the status of a specific video or the user's most recent video. Shows download status, processing status, and any errors.",
        "input_schema": {
            "type": "object",
            "properties": {
                "video_id": {"type": "string", "description": "Optional video ID to check. If not provided, checks the most recent video."}
            }
        }
    },
    {
        "name": "validate_url",
        "description": "Validate if a video URL is accessible and supported. Use this when the user is having trouble downloading a video.",
        "input_schema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "The video URL to validate"}
            },
            "required": ["url"]
        }
    },
    {
        "name": "check_system_status",
        "description": "Check if Frenzy systems are operational. Use this if the user is experiencing widespread issues.",
        "input_schema": {
            "type": "object",
            "properties": {}
        }
    }
]


def execute_tool(tool_name: str, user_id: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Execute a support tool and return the result."""
    try:
        if tool_name == "get_user_account":
            return get_user_overview(user_id)
        elif tool_name == "get_recent_activity":
            limit = min(arguments.get('limit', 5), 10)
            return get_recent_activity(user_id, limit)
        elif tool_name == "check_video_status":
            return check_video_status(user_id, arguments.get('video_id'))
        elif tool_name == "validate_url":
            url = arguments.get('url', '')
            return validate_url(url)
        elif tool_name == "check_system_status":
            return get_system_status()
        else:
            return {'error': f'Unknown tool: {tool_name}'}
    except Exception as e:
        logger.error(f"Error executing tool {tool_name}: {e}")
        return {'error': str(e)}
