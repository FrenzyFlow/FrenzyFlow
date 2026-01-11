import os
import re
import json
import threading
import logging
import time
from functools import wraps
from datetime import datetime, timedelta
from collections import defaultdict
from flask import render_template, request, jsonify, send_from_directory, session, redirect, url_for, make_response, Response, flash
from yt_dlp import YoutubeDL
from flask_login import current_user, login_required

from app import app, db, socketio, csrf, DOWNLOADS_DIR, FRAMES_DIR, ANALYSIS_DIR, CLIPS_DIR
from kill_switches import (
    require_generation, require_billing, require_downloads,
    is_generation_enabled, is_billing_enabled, is_notifications_enabled,
    is_downloads_enabled, is_maintenance_mode, get_system_banner,
    get_kill_switch_status, check_maintenance_mode
)
from services.security_utils import safe_subprocess_run, run_ffmpeg

logging.basicConfig(level=logging.DEBUG)


# ============================================
# RATE LIMITER (Backend Gate 8 - Security)
# ============================================
class RateLimiter:
    """Simple in-memory rate limiter for sensitive endpoints"""
    
    def __init__(self):
        self.requests = defaultdict(list)
        self.lock = threading.Lock()
    
    def is_allowed(self, key, limit, window_seconds):
        """Check if request is allowed within rate limit"""
        now = time.time()
        with self.lock:
            # Clean old requests
            self.requests[key] = [t for t in self.requests[key] if now - t < window_seconds]
            
            if len(self.requests[key]) >= limit:
                return False
            
            self.requests[key].append(now)
            return True
    
    def get_retry_after(self, key, window_seconds):
        """Get seconds until rate limit resets"""
        if not self.requests[key]:
            return 0
        oldest = min(self.requests[key])
        return max(0, int(window_seconds - (time.time() - oldest)))


rate_limiter = RateLimiter()


# ============================================
# HEALTH CHECK & STATIC ASSET BYPASS (Must run first)
# ============================================
from kill_switches import is_health_check_path, is_static_asset_path

@app.before_request
def bypass_health_and_static():
    """Immediately serve health checks and static assets without guards.
    This is critical for:
    - Replit's Stallwart deployment probe (health checks)
    - Static assets which should never hit the database
    """
    if is_health_check_path() or is_static_asset_path():
        # Skip all other before_request handlers
        return None


# ============================================
# CORRELATION ID MIDDLEWARE (Backend Gate 9 - Observability)
# ============================================
import uuid

@app.before_request
def add_correlation_id():
    """Add correlation ID to each request for tracing"""
    from flask import g
    correlation_id = request.headers.get('X-Correlation-ID') or str(uuid.uuid4())[:8]
    g.correlation_id = correlation_id
    g.request_start_time = time.time()


@app.before_request
def check_maintenance():
    """Block all requests if in maintenance mode (except health/admin endpoints)"""
    result = check_maintenance_mode()
    if result:
        return result


@app.after_request
def add_correlation_id_header(response):
    """Add correlation ID and timing to response headers"""
    from flask import g
    if hasattr(g, 'correlation_id'):
        response.headers['X-Correlation-ID'] = g.correlation_id
    if hasattr(g, 'request_start_time'):
        elapsed_ms = (time.time() - g.request_start_time) * 1000
        response.headers['X-Response-Time'] = f'{elapsed_ms:.2f}ms'
        if elapsed_ms > 500:
            logging.warning(f"Slow request: {request.path} took {elapsed_ms:.2f}ms")
        try:
            from metrics_service import record_request_metric
            record_request_metric(request.path, request.method, response.status_code, elapsed_ms)
        except Exception:
            pass
    return response


# ============================================
# ELITE CACHE SERVICE (Redis-backed with fallback)
# ============================================
from cache_service import cache as api_cache


def get_correlation_id():
    """Get current request's correlation ID"""
    from flask import g
    return getattr(g, 'correlation_id', 'no-correlation-id')


def classify_content_category(transcript: str, theme: str = '', footage_type: str = '') -> str:
    """
    AI-based content category classification for showcase.
    Uses transcript and video analysis to determine: podcasts, gaming, music, vfx, viral, general
    """
    import openai
    
    # Quick heuristic checks first
    transcript_lower = transcript.lower() if transcript else ''
    theme_lower = theme.lower() if theme else ''
    
    # Gaming detection
    gaming_keywords = ['gameplay', 'game', 'stream', 'twitch', 'xbox', 'playstation', 'nintendo', 'fps', 'rpg', 'fortnite', 'minecraft', 'valorant', 'league', 'apex', 'cod', 'warzone']
    if footage_type == 'gaming' or any(kw in transcript_lower or kw in theme_lower for kw in gaming_keywords):
        return 'gaming'
    
    # Music detection
    music_keywords = ['song', 'music', 'beat', 'melody', 'lyrics', 'album', 'track', 'remix', 'producer', 'rapper', 'singer', 'concert', 'spotify', 'soundcloud']
    if any(kw in transcript_lower or kw in theme_lower for kw in music_keywords):
        return 'music'
    
    # Podcast detection
    podcast_keywords = ['podcast', 'interview', 'conversation', 'discussion', 'guest', 'episode', 'host', 'talking', 'listener']
    if footage_type in ['single_cam', 'multi_cam_edited'] or any(kw in transcript_lower or kw in theme_lower for kw in podcast_keywords):
        # Check if it's a talking-head style video
        if len(transcript) > 200:  # Substantial talking content
            return 'podcasts'
    
    # If transcript is short or unclear, use GPT-4o for classification
    if transcript and len(transcript) > 50:
        try:
            client = openai.OpenAI()
            response = client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[{
                    "role": "system",
                    "content": "You classify video content into exactly ONE category. Return ONLY the category name, nothing else."
                }, {
                    "role": "user",
                    "content": f"""Classify this video transcript into one category:
- podcasts: Interview, discussion, talking-head content
- gaming: Video game content, gameplay, streaming
- music: Music videos, performances, song content
- viral: Funny, shocking, trend content (memes, challenges)
- general: Other content that doesn't fit above

Transcript: {transcript[:500]}

Category:"""
                }],
                max_tokens=20,
                temperature=0
            )
            category = response.choices[0].message.content.strip().lower()
            if category in ['podcasts', 'gaming', 'music', 'viral', 'general']:
                return category
        except Exception as e:
            logging.warning(f"Category classification error: {e}")
    
    return 'general'


def rate_limit(limit=10, window=60, key_func=None):
    """Rate limiting decorator for Flask routes
    
    Args:
        limit: Max requests allowed in window
        window: Time window in seconds
        key_func: Function to generate rate limit key (default: IP + user_id)
    """
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            # Generate rate limit key
            if key_func:
                key = key_func()
            else:
                ip = request.remote_addr or 'unknown'
                user_id = current_user.id if current_user.is_authenticated else 'anon'
                key = f"{f.__name__}:{ip}:{user_id}"
            
            if not rate_limiter.is_allowed(key, limit, window):
                retry_after = rate_limiter.get_retry_after(key, window)
                logging.warning(f"Rate limit exceeded for {key}")
                response = jsonify({
                    'error': 'Too many requests. Please try again later.',
                    'retry_after': retry_after
                })
                response.status_code = 429
                response.headers['Retry-After'] = str(retry_after)
                return response
            
            return f(*args, **kwargs)
        return decorated_function
    return decorator

with app.app_context():
    import models
    db.create_all()
    logging.info("Database tables created (schema managed by Alembic migrations)")

from auth_service import auth_bp, require_login
from tier_service import (
    get_tier_info_for_user, check_credits, use_credits, 
    check_upload_size, check_aspect_ratio, check_clips_limit,
    require_credits, require_tier, get_user_credits_remaining
)
app.register_blueprint(auth_bp, url_prefix="/auth")

download_progress = {}
clip_generation_progress = {}
progress_lock = threading.Lock()

def prune_old_job_events():
    """Prune job events older than 24 hours for completed/failed jobs."""
    from models import JobEvent, DownloadJob
    try:
        cutoff = datetime.now() - timedelta(hours=24)
        
        completed_jobs = DownloadJob.query.filter(
            DownloadJob.status.in_(['completed', 'failed']),
            DownloadJob.completed_at < cutoff
        ).all()
        
        pruned_count = 0
        for job in completed_jobs:
            deleted = JobEvent.query.filter(JobEvent.job_id == job.id).delete()
            pruned_count += deleted
        
        if pruned_count > 0:
            db.session.commit()
            logging.info(f"Pruned {pruned_count} old job events from {len(completed_jobs)} completed jobs")
    except Exception as e:
        db.session.rollback()
        logging.error(f"Failed to prune job events: {e}")

with app.app_context():
    prune_old_job_events()


@app.before_request
def make_session_permanent():
    session.permanent = True


_emit_lock = threading.Lock()

def emit_job_event(job_id, event_type, data):
    """Emit a job event to the database for SSE streaming. Thread-safe."""
    from models import JobEvent, DownloadJob
    
    with _emit_lock:
        try:
            with app.app_context():
                event = JobEvent(job_id=job_id, event_type=event_type, data=data)
                db.session.add(event)
                
                job = DownloadJob.query.get(job_id)
                if job:
                    if 'progress' in data:
                        job.progress = data['progress']
                    if 'stage' in data:
                        job.stage = data['stage']
                    if 'speed' in data:
                        job.speed = data['speed']
                    if 'eta' in data:
                        job.eta = data['eta']
                    if 'downloaded_bytes' in data:
                        job.downloaded_bytes = data['downloaded_bytes']
                    if 'total_bytes' in data:
                        job.total_bytes = data['total_bytes']
                    if event_type == 'job.done':
                        job.status = 'completed'
                        job.completed_at = datetime.now()
                    elif event_type == 'job.error':
                        job.status = 'failed'
                        job.error_message = data.get('error')
                        job.completed_at = datetime.now()
                
                db.session.commit()
                db.session.remove()
        except Exception as e:
            try:
                db.session.rollback()
                db.session.remove()
            except:
                pass
            logging.error(f"Failed to emit job event: {e}")


def download_video_task(video_id, url, user_id=None, job_id=None):
    from models import Video, DownloadJob
    from asset_cache_service import asset_cache
    
    def update_video_progress(percent, speed='', eta='', downloaded=0, total=None):
        """Update video progress in database."""
        try:
            with app.app_context():
                video = Video.query.get(video_id)
                if video:
                    video.download_progress = int(percent)
                    video.download_speed = speed
                    video.download_eta = eta
                    video.downloaded_bytes = downloaded
                    if total:
                        video.total_bytes = total
                    db.session.commit()
        except Exception as e:
            logging.error(f"Failed to update video progress: {e}")
    
    with app.app_context():
        cache_entry = asset_cache.lookup(url)
    if cache_entry:
        with app.app_context():
            video = Video.query.get(video_id)
            if video:
                reused_path = asset_cache.reuse_for_video(cache_entry, video_id)
                video.status = 'ready'
                video.title = cache_entry.get('title', 'Untitled')
                video.filename = os.path.basename(reused_path)
                video.file_path = reused_path
                video.file_size_bytes = cache_entry.get('size', 0)
                video.duration = cache_entry.get('duration', 0)
                video.download_progress = 100
                
                try:
                    from video_utils import generate_video_thumbnail
                    thumb_path = generate_video_thumbnail(reused_path, video_id)
                    if thumb_path:
                        video.thumbnail = thumb_path
                        logging.info(f"Generated thumbnail for cached video {video_id}")
                except Exception as thumb_error:
                    logging.warning(f"Failed to generate thumbnail for cached video {video_id}: {thumb_error}")
                
                db.session.commit()
                
                # Invalidate the user's video cache so loadVideos gets fresh data
                cache_key = f"user_videos:{video.user_id}"
                api_cache.delete(cache_key)
                
                with progress_lock:
                    download_progress[video_id] = {
                        'percent': 100,
                        'speed': 'cached',
                        'eta': '',
                        'status': 'complete'
                    }
                
                if job_id:
                    emit_job_event(job_id, 'job.done', {
                        'video_id': video_id,
                        'progress': 100,
                        'status': 'cached'
                    })
                
                logging.info(f"Video {video_id} loaded from cache (URL: {url[:50]}...)")
        return
    
    if job_id:
        emit_job_event(job_id, 'job.stage', {
            'video_id': video_id,
            'stage': 'downloading',
            'progress': 0
        })
    
    last_known_percent = {'value': 0}
    
    def progress_hook(d):
        with progress_lock:
            if d['status'] == 'downloading':
                total = d.get('total_bytes') or d.get('total_bytes_estimate') or 0
                downloaded = d.get('downloaded_bytes', 0)
                
                if total > 0:
                    percent = (downloaded / total) * 100
                else:
                    percent_str = d.get('_percent_str', '0%').replace('%', '').strip()
                    try:
                        percent = float(percent_str)
                    except:
                        percent = last_known_percent['value']
                
                percent = max(last_known_percent['value'], min(percent, 99.9))
                last_known_percent['value'] = percent
                
                speed = d.get('_speed_str', '')
                eta = d.get('_eta_str', '')
                
                ansi_pattern = re.compile(r'\x1b\[[0-9;]*m|\x1b\[[0-9;]*[A-Za-z]|\x1B[@-Z\\-_]|\[\d+[;,]\d*m|\[0m')
                speed = ansi_pattern.sub('', speed).strip() if speed else ''
                eta = ansi_pattern.sub('', eta).strip() if eta else ''
                
                download_progress[video_id] = {
                    'percent': percent,
                    'speed': speed,
                    'eta': eta,
                    'status': 'downloading'
                }
                
                update_video_progress(percent, speed, eta, downloaded, total if total > 0 else None)
                
                if job_id:
                    emit_job_event(job_id, 'job.progress', {
                        'video_id': video_id,
                        'progress': int(percent),
                        'speed': speed,
                        'eta': eta,
                        'downloaded_bytes': downloaded,
                        'total_bytes': total if total > 0 else None,
                        'stage': 'downloading'
                    })
                    
            elif d['status'] == 'finished':
                download_progress[video_id] = {
                    'percent': 100,
                    'speed': '',
                    'eta': '',
                    'status': 'processing'
                }
                update_video_progress(100, '', '', 0, None)
                
                if job_id:
                    emit_job_event(job_id, 'job.stage', {
                        'video_id': video_id,
                        'stage': 'processing',
                        'progress': 100
                    })
    
    ffmpeg_path = shutil.which('ffmpeg')
    
    base_opts = {
        'outtmpl': f'{DOWNLOADS_DIR}/%(title)s.%(ext)s',
        'quiet': True,
        'noplaylist': True,
        'merge_output_format': 'mp4',
        'progress_hooks': [progress_hook],
        'http_headers': {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'en-us,en;q=0.5',
            'Sec-Fetch-Mode': 'navigate',
        },
        'sleep_interval': 0,
        'max_sleep_interval': 0,
        'retries': 2,
        'fragment_retries': 2,
        'extractor_retries': 1,
        'file_access_retries': 2,
        'socket_timeout': 15,
        'concurrent_fragment_downloads': 10,
        'buffersize': 1024 * 128,
        'noprogress': False,
        'overwrites': True,
        'js_runtimes': {'node': {}},
        'remote_components': {'ejs': 'github'},
    }
    
    if ffmpeg_path:
        base_opts['ffmpeg_location'] = ffmpeg_path
        logging.info(f"Using FFmpeg at: {ffmpeg_path}")
    
    web_unlocker_url = os.environ.get('WEB_UNLOCKER_URL')
    proxy_url = os.environ.get('PROXY_URL')
    social_media_domains = ['tiktok.com', 'instagram.com', 'facebook.com', 'reddit.com']
    needs_unlocker = any(domain in url.lower() for domain in social_media_domains)
    
    if web_unlocker_url and needs_unlocker:
        base_opts['proxy'] = web_unlocker_url
        logging.info(f"Using Web Unlocker for {url[:50]}...")
    elif proxy_url and needs_unlocker:
        base_opts['proxy'] = proxy_url
        logging.info(f"Using proxy for {url[:50]}...")
    
    is_youtube = 'youtube.com' in url or 'youtu.be' in url
    
    download_strategies = []
    if is_youtube:
        download_strategies = [
            # Strategy 1: iOS client (most reliable for bypassing restrictions)
            {
                'extractor_args': {'youtube': {'player_client': ['ios']}},
                'format': 'best[height<=1080][ext=mp4]/best[height<=1080]/bestvideo[height<=1080]+bestaudio/best'
            },
            # Strategy 2: Android client
            {
                'extractor_args': {'youtube': {'player_client': ['android']}},
                'format': 'best[height<=1080][ext=mp4]/best[height<=1080]/best'
            },
            # Strategy 3: TV embedded client (good for age-restricted)
            {
                'extractor_args': {'youtube': {'player_client': ['tv_embedded']}},
                'format': 'best[height<=1080]/best'
            },
            # Strategy 4: Web client with mobile fallback
            {
                'extractor_args': {'youtube': {'player_client': ['mweb', 'web']}},
                'format': 'best[height<=1080][ext=mp4]/best[height<=1080]/best'
            },
            # Strategy 5: MediaConnect client
            {
                'extractor_args': {'youtube': {'player_client': ['mediaconnect']}},
            },
            # Strategy 6: Default with age gate bypass
            {
                'age_limit': None,
                'format': 'best[height<=1080][ext=mp4]/best[height<=1080]/best'
            },
            # Strategy 7: Bare minimum
            {},
        ]
    else:
        download_strategies = [{}]
    
    with progress_lock:
        download_progress[video_id] = {'percent': 0, 'speed': '', 'eta': '', 'status': 'starting'}
    
    last_error = None
    for strategy in download_strategies:
        try:
            ydl_opts = {**base_opts, **strategy}
            with YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                filename = ydl.prepare_filename(info)
                
                if filename.endswith('.webm'):
                    mp4_filename = filename.rsplit('.', 1)[0] + '.mp4'
                    if os.path.exists(mp4_filename):
                        filename = mp4_filename
                
                file_size = os.path.getsize(filename) if os.path.exists(filename) else 0
                
                from ingest_manager import IngestManager
                safe_filename = IngestManager.sanitize_filename(info.get('title', 'video'), video_id)
                safe_path = os.path.join(DOWNLOADS_DIR, safe_filename)
                
                if filename != safe_path:
                    try:
                        os.rename(filename, safe_path)
                        filename = safe_path
                        logging.info(f"Sanitized filename for video {video_id}: {safe_filename}")
                    except Exception as rename_err:
                        logging.warning(f"Could not rename to safe path: {rename_err}, using original")
                
                valid, error_msg, metadata = IngestManager.validate_video_file(filename)
                if not valid:
                    logging.error(f"Downloaded video validation failed for {video_id}: {error_msg}")
                    try:
                        os.remove(filename)
                    except:
                        pass
                    raise Exception(f"Video validation failed: {error_msg}")
                
                platform = 'youtube' if is_youtube else info.get('extractor', 'unknown')
                with app.app_context():
                    asset_cache.register(
                        url=url,
                        file_path=filename,
                        platform=platform,
                        title=info.get('title', 'Untitled')
                    )
                
                with app.app_context():
                    video = Video.query.get(video_id)
                    if video:
                        video.status = 'ready'
                        video.title = info.get('title', 'Untitled')
                        video.filename = os.path.basename(filename)
                        video.file_path = filename
                        video.file_size_bytes = file_size
                        video.duration = metadata.get('duration') or info.get('duration', 0)
                        video.download_progress = 100
                        
                        try:
                            from video_utils import generate_video_thumbnail
                            thumb_path = generate_video_thumbnail(filename, video_id)
                            if thumb_path:
                                video.thumbnail = thumb_path
                        except Exception as thumb_error:
                            logging.warning(f"Failed to generate thumbnail for video {video_id}: {thumb_error}")
                        
                        db.session.commit()
                        
                        # Invalidate the user's video cache so loadVideos gets fresh data
                        cache_key = f"user_videos:{video.user_id}"
                        api_cache.delete(cache_key)
                
                if job_id:
                    emit_job_event(job_id, 'job.done', {
                        'video_id': video_id,
                        'progress': 100,
                        'title': info.get('title', 'Untitled'),
                        'duration': info.get('duration', 0),
                        'file_size': file_size
                    })
                
                with progress_lock:
                    if video_id in download_progress:
                        del download_progress[video_id]
                return
        except Exception as e:
            last_error = e
            logging.warning(f"Download strategy failed for {url}: {e}")
            continue
    
    error_str = str(last_error) if last_error else 'Download failed'
    if is_youtube and ('Sign in' in error_str or 'bot' in error_str.lower() or 'PO Token' in error_str):
        error_str = 'YouTube requires authentication. Please use the Upload feature to upload your video directly, or try a different platform (TikTok, Vimeo, Twitter, etc.)'
    
    with app.app_context():
        video = Video.query.get(video_id)
        if video:
            video.status = 'failed'
            video.error_message = error_str
            db.session.commit()
            
            # Invalidate the user's video cache so loadVideos gets fresh data
            cache_key = f"user_videos:{video.user_id}"
            api_cache.delete(cache_key)
    
    if job_id:
        emit_job_event(job_id, 'job.error', {
            'video_id': video_id,
            'error': error_str
        })
    
    with progress_lock:
        if video_id in download_progress:
            del download_progress[video_id]


def analyze_video_task(video_id, video_path):
    from models import Video, Analysis
    from video_analyzer import analyze_video
    
    try:
        report = analyze_video(video_path, extract_frames=True, num_frames=10)
        with app.app_context():
            video = Video.query.get(video_id)
            if video and report:
                analysis = Analysis(video_id=video_id, analysis_data=report)
                db.session.add(analysis)
                video.status = 'analyzed'
                db.session.commit()
            elif video:
                video.status = 'ready'
                video.error_message = 'Analysis failed'
                db.session.commit()
    except Exception as e:
        with app.app_context():
            video = Video.query.get(video_id)
            if video:
                video.status = 'ready'
                video.error_message = f'Analysis error: {str(e)}'
                db.session.commit()


def update_job_progress(video_id, status, current_step, progress_percent, message, 
                        total_clips=0, clips_completed=0, error_message=None):
    """Update both in-memory and database progress for clip generation."""
    from models import ClipGenerationJob
    
    with progress_lock:
        clip_generation_progress[video_id] = {
            'status': status,
            'message': message,
            'progress': progress_percent,
            'total_clips': total_clips,
            'clips_completed': clips_completed
        }
    
    with app.app_context():
        job = ClipGenerationJob.query.filter_by(video_id=video_id).order_by(ClipGenerationJob.id.desc()).first()
        if job:
            job.status = status
            job.current_step = current_step
            job.progress_percent = progress_percent
            job.message = message
            job.total_clips_estimate = total_clips
            job.clips_completed = clips_completed
            if error_message:
                job.error_message = error_message
            if status == 'completed' or status == 'error':
                job.completed_at = datetime.now()
            db.session.commit()


def generate_clips_task(video_id, video_path, num_clips=3, add_captions=True,
                        aspect_ratio="original", caption_style="modern", animated_captions=True,
                        search_topic=None, remove_fillers=False, language="auto", user_id=None,
                        add_watermark=True):
    from models import Clip, User, ClipGenerationJob
    from clip_generator import ClipGenerator
    
    lang_names = {
        'auto': 'auto-detecting language',
        'en': 'English', 'es': 'Spanish', 'fr': 'French', 'de': 'German',
        'it': 'Italian', 'pt': 'Portuguese', 'nl': 'Dutch', 'pl': 'Polish',
        'ru': 'Russian', 'ja': 'Japanese', 'ko': 'Korean', 'zh': 'Chinese',
        'ar': 'Arabic', 'hi': 'Hindi', 'tr': 'Turkish', 'vi': 'Vietnamese',
        'th': 'Thai', 'id': 'Indonesian', 'sv': 'Swedish', 'da': 'Danish',
        'no': 'Norwegian', 'fi': 'Finnish'
    }
    lang_display = lang_names.get(language, language)
    
    update_job_progress(video_id, 'transcribing', 'audio_extraction', 10, 
                       'Extracting audio and transcribing...')
    
    try:
        generator = ClipGenerator()
        
        update_job_progress(video_id, 'transcribing', 'whisper', 20,
                           f'Transcribing audio ({lang_display}) with AI...')
        
        transcript = generator.transcribe_video(video_path, language=language)
        
        if remove_fillers:
            update_job_progress(video_id, 'cleaning', 'filler_removal', 35,
                               'Removing filler words (ums, ahs)...')
            transcript = generator.remove_filler_words(transcript)
        
        if search_topic:
            update_job_progress(video_id, 'analyzing', 'topic_search', 50,
                               f'Searching for moments about "{search_topic}"...')
            viral_moments = generator.search_moments_by_topic(
                transcript, topic=search_topic, num_clips=num_clips,
                min_duration=30, max_duration=60
            )
        else:
            update_job_progress(video_id, 'analyzing', 'viral_detection', 50,
                               'AI analyzing for viral moments...')
            viral_moments = generator.identify_viral_moments(
                transcript, num_clips=num_clips, min_duration=30, max_duration=60
            )
        
        total_clips = len(viral_moments)
        update_job_progress(video_id, 'analyzing', 'moments_found', 55,
                           f'Found {total_clips} viral moments!', total_clips=total_clips)
        
        with app.app_context():
            Clip.query.filter_by(video_id=video_id).delete()
            db.session.commit()
        
        format_names = {
            'original': 'original', '16:9': 'landscape',
            '9:16': 'vertical', '1:1': 'square', '4:5': 'portrait'
        }
        format_name = format_names.get(aspect_ratio, 'original')
        
        for i, clip in enumerate(viral_moments):
            if aspect_ratio != 'original':
                status_msg = f'Creating {format_name} clip {i+1} of {total_clips} (face tracking)...'
            else:
                status_msg = f'Creating clip {i+1} of {total_clips}...'
            
            progress = 60 + (i * 35 // total_clips)
            update_job_progress(video_id, 'clipping', f'clip_{i+1}', progress,
                               status_msg, total_clips=total_clips, clips_completed=i)
            
            # Phase 2: Visual analysis with GPT-4 Vision
            frames = generator.extract_frames_for_clip(video_path, clip.start_time, clip.end_time)
            visual_scores = generator.analyze_visual_engagement(frames, clip.text)
            
            # Calculate combined visual score
            visual_score = (
                visual_scores['visual_engagement'] * 0.4 +
                visual_scores['visual_quality'] * 0.3 +
                visual_scores['visual_dynamics'] * 0.3
            )
            
            # Phase 3: Trend analysis
            from trend_service import trend_service
            trend_analysis = trend_service.analyze_trend_alignment(clip.text)
            trend_enhanced = trend_analysis.get('trend_score', clip.trend)
            best_platform = trend_analysis.get('platform_fit', {}).get('best_platform', 'all')
            trend_matches = json.dumps(trend_analysis.get('topic_matches', [])[:3])
            trend_opportunities = json.dumps(trend_analysis.get('trend_opportunities', [])[:3])
            
            # Calculate transcript score using enhanced trend score
            transcript_score = (
                clip.hook * 0.35 +
                clip.flow * 0.25 +
                clip.value * 0.25 +
                trend_enhanced * 0.15  # Use trend-aware score
            )
            
            # Fuse transcript and visual scores (70/30 weighting)
            fused_viral_score = generator.calculate_fused_viral_score(transcript_score, visual_score)
            
            clip_path = generator.extract_clip(
                video_path, clip, f"clip_{i+1}",
                add_captions=add_captions, transcript=transcript,
                aspect_ratio=aspect_ratio, caption_style=caption_style,
                animated_captions=animated_captions,
                add_watermark=add_watermark
            )
            
            with app.app_context():
                # Classify content category using AI
                clip_category = classify_content_category(clip.text, clip.theme or '', '')
                
                new_clip = Clip(
                    video_id=video_id,
                    clip_number=i + 1,
                    title=clip.title,
                    theme=clip.theme,
                    hook_line=clip.hook_line,
                    reasons=clip.reasons,
                    platform_fit=clip.platform_fit,
                    file_path=clip_path,
                    start_time=clip.start_time,
                    end_time=clip.end_time,
                    duration=clip.end_time - clip.start_time,
                    transcript_text=clip.text,
                    hook_score=fused_viral_score,
                    reason=clip.reason,
                    status='created',
                    hook=clip.hook,
                    flow=clip.flow,
                    value=clip.value,
                    trend=clip.trend,
                    visual_engagement=visual_scores['visual_engagement'],
                    visual_quality=visual_scores['visual_quality'],
                    visual_dynamics=visual_scores['visual_dynamics'],
                    visual_score=visual_score,
                    visual_notes=visual_scores.get('visual_notes', ''),
                    trend_enhanced=trend_enhanced,
                    best_platform=best_platform,
                    trend_matches=trend_matches,
                    trend_opportunities=trend_opportunities,
                    category=clip_category
                )
                db.session.add(new_clip)
                db.session.commit()
                
                try:
                    import video_utils
                    if clip_path and os.path.exists(clip_path):
                        thumb_path = video_utils.generate_clip_thumbnail(clip_path, new_clip.id)
                        if thumb_path:
                            new_clip.thumbnail_path = thumb_path
                            db.session.commit()
                except Exception as thumb_err:
                    logging.warning(f"Thumbnail generation failed for clip {new_clip.id}: {thumb_err}")
        
        import math
        total_duration = sum(clip.end_time - clip.start_time for clip in viral_moments)
        credits_used = max(1, math.ceil(total_duration / 60))
        
        if user_id:
            with app.app_context():
                user = User.query.get(user_id)
                if user:
                    credits_remaining = (user.credits_limit or 30) - (user.credits_used or 0)
                    if credits_remaining >= credits_used:
                        user.credits_used = (user.credits_used or 0) + credits_used
                        db.session.commit()
                    else:
                        user.credits_used = user.credits_limit
                        db.session.commit()
        
        update_job_progress(video_id, 'completed', 'done', 100,
                           f'Generated {total_clips} clips! ({credits_used} credits used)',
                           total_clips=total_clips, clips_completed=total_clips)
        
    except Exception as e:
        update_job_progress(video_id, 'error', 'failed', 0, str(e), error_message=str(e))


def generate_clips_pipeline(video_id, video_path, num_clips=10, add_captions=True,
                            aspect_ratio="original", caption_style="modern", caption_size=48, animated_captions=True,
                            search_topic=None, remove_fillers=False, language="auto", user_id=None,
                            add_watermark=True, job_id=None):
    """
    New multi-signal pipeline for clip generation.
    Uses 3-layer architecture: Perception -> Understanding -> Decision
    With pre-auth credit reservation and checkpoint-based billing.
    """
    from models import Clip, User, ClipGenerationJob
    from pipeline_workers.orchestrator import ClipPipelineOrchestrator, PipelineStage
    from budget_service import PipelineBudgetManager, StageCostEstimator
    from progress_events import progress_emitter
    from pipeline_recovery import PipelineRecoveryService
    import shutil
    import math
    
    video_slug = str(video_id)
    budget_manager = None
    job_progress = None
    
    try:
        update_job_progress(video_id, 'pipeline_init', 'initializing', 5,
                           'Initializing AI clip pipeline...')
        
        artifacts_base = 'artifacts'
        artifacts_dir = os.path.join(artifacts_base, video_slug)
        output_base = CLIPS_DIR
        output_dir = os.path.join(output_base, video_slug)
        os.makedirs(artifacts_dir, exist_ok=True)
        os.makedirs(output_dir, exist_ok=True)
        
        if user_id and job_id:
            budget_manager = PipelineBudgetManager(
                user_id=user_id,
                video_id=video_id,
                job_id=job_id
            )
            
            # Wrap budget initialization in app context for background thread
            with app.app_context():
                success, message = budget_manager.initialize(video_path, num_clips)
            if not success:
                update_job_progress(video_id, 'error', 'budget_failed', 0,
                                   f'Insufficient credits: {message}',
                                   error_message=message)
                return
            
            logging.info(f"Budget initialized: {message}")
        
        if job_id:
            reserved = budget_manager.budget_service.estimator.estimate_from_video_path(video_path, num_clips)[0] if budget_manager else 0
            job_progress = progress_emitter.create_job(job_id, video_id, credits_reserved=reserved)
            
            progress_emitter.start_stage(job_id, 'ingest', message='Ingesting video file...')
            progress_emitter.update_stage(job_id, 'ingest', current=100, total=100, 
                                          metric_label='File size', metric_value=f'{os.path.getsize(video_path) / (1024*1024):.1f} MB')
            progress_emitter.complete_stage(job_id, 'ingest', message='Video ingested')
        
        # Determine watermark and logo settings based on user tier
        apply_watermark = add_watermark  # Default from parameter
        custom_logo_path = None
        
        if user_id:
            with app.app_context():
                user = User.query.get(user_id)
                if user:
                    # Free tier gets watermark, paid tiers don't
                    user_tier = getattr(user, 'subscription_tier', 'free') or 'free'
                    if user_tier.lower() in ['creator', 'pro', 'agency', 'business']:
                        apply_watermark = False
                    else:
                        apply_watermark = True
                    
                    # Check for custom logo
                    if hasattr(user, 'custom_logo_path') and user.custom_logo_path:
                        logo_path = user.custom_logo_path
                        if os.path.exists(logo_path):
                            custom_logo_path = logo_path
        
        orchestrator = ClipPipelineOrchestrator(
            video_path=video_path,
            artifacts_dir=artifacts_base,
            output_dir=output_base,
            budget_manager=budget_manager,
            apply_watermark=apply_watermark,
            custom_logo_path=custom_logo_path
        )
        orchestrator.video_id = video_slug
        orchestrator.artifacts_dir = artifacts_dir
        
        stage_to_sse = {
            'timeline': 'transcript',
            'concepts': 'scene_detect',
            'candidates': 'candidates',
            'classification': 'scoring',
            'ranking': 'scoring',
            'rendering': 'rendering',
            'packaging': 'subtitles'
        }
        
        last_stage = {'value': None, 'diarization_done': False, 'early_wins_sent': False}
        
        def pipeline_progress_callback(progress):
            stage = progress.current_stage.value
            stage_names = {
                'timeline': ('perception', 'Transcribing audio with AI...'),
                'concepts': ('understanding', 'Detecting scenes & speakers...'),
                'candidates': ('candidates', 'Building clip candidates...'),
                'classification': ('classification', 'Scoring viral potential...'),
                'ranking': ('ranking', 'Ranking and selecting best clips...'),
                'rendering': ('rendering', 'Rendering final clips...'),
                'packaging': ('packaging', 'Generating subtitles & metadata...'),
                'completed': ('completed', 'Pipeline complete!'),
                'failed': ('error', progress.error_message or 'Pipeline failed')
            }
            
            step_info = stage_names.get(stage, ('processing', f'Stage: {stage}'))
            
            stage_weights = {
                'timeline': (10, 35),
                'concepts': (35, 45),
                'candidates': (45, 60),
                'classification': (60, 65),
                'ranking': (65, 70),
                'rendering': (70, 95),
                'packaging': (95, 99),
                'completed': (100, 100)
            }
            
            weights = stage_weights.get(stage, (50, 60))
            stage_progress = getattr(progress, f'{stage}_progress', 0) if hasattr(progress, f'{stage}_progress') else 50
            overall_progress = weights[0] + int((weights[1] - weights[0]) * stage_progress / 100)
            
            update_job_progress(video_id, step_info[0], stage, min(overall_progress, 99), step_info[1])
            
            if job_id:
                sse_stage = stage_to_sse.get(stage, 'ingest')
                
                if last_stage['value'] != stage:
                    if last_stage['value']:
                        prev_sse = stage_to_sse.get(last_stage['value'], 'ingest')
                        progress_emitter.complete_stage(job_id, prev_sse)
                    
                    if stage == 'concepts' and not last_stage['diarization_done']:
                        progress_emitter.start_stage(job_id, 'diarization', message='Detecting speakers...')
                        progress_emitter.update_stage(job_id, 'diarization', current=100, total=100,
                                                      metric_label='Speakers', metric_value='Analyzing')
                        progress_emitter.complete_stage(job_id, 'diarization', message='Speaker detection complete')
                        last_stage['diarization_done'] = True
                    
                    progress_emitter.start_stage(job_id, sse_stage, message=step_info[1])
                    last_stage['value'] = stage
                    
                    if stage == 'timeline':
                        timeline_path = os.path.join(artifacts_dir, 'timeline.json')
                        if os.path.exists(timeline_path):
                            try:
                                with open(timeline_path) as f:
                                    tl = json.load(f)
                                    words = tl.get('words', [])[:20]
                                    preview_text = ' '.join(w.get('word', '') for w in words)
                                    if preview_text and not last_stage['early_wins_sent']:
                                        progress_emitter.add_early_win(job_id, 'transcript_preview',
                                                                      'Live Transcript Preview',
                                                                      {'text': preview_text[:200]})
                            except:
                                pass
                    
                    if stage == 'candidates' and not last_stage['early_wins_sent']:
                        last_stage['early_wins_sent'] = True
                        progress_emitter.add_early_win(job_id, 'early_picks', 
                                                      'Top clips identified!',
                                                      {'count': num_clips})
                
                credits_burned = 0
                if budget_manager and budget_manager.reservation_id:
                    job_state = progress_emitter.get_job(job_id)
                    if job_state and budget_manager.budget_service:
                        try:
                            from models import CreditReservation
                            with app.app_context():
                                res = CreditReservation.query.get(budget_manager.reservation_id)
                                if res:
                                    delta = res.consumed - job_state.credits_burned
                                    if delta > 0:
                                        credits_burned = delta
                        except:
                            pass
                
                metric_label = None
                metric_value = None
                if stage == 'timeline':
                    metric_label = 'Audio processed'
                    metric_value = f'{stage_progress}%'
                elif stage == 'concepts':
                    metric_label = 'Scenes detected'
                    metric_value = f'{max(1, stage_progress // 10)} scenes'
                elif stage == 'candidates':
                    metric_label = 'Candidates'
                    metric_value = f'{num_clips * 3} found'
                elif stage == 'classification':
                    metric_label = 'Scoring'
                    metric_value = f'{stage_progress}% complete'
                elif stage == 'ranking':
                    metric_label = 'Ranking'
                    metric_value = f'Top {num_clips} selected'
                elif stage == 'rendering':
                    clips_done = max(1, int(num_clips * stage_progress / 100))
                    metric_label = 'Clips rendered'
                    metric_value = f'{clips_done}/{num_clips}'
                elif stage == 'packaging':
                    metric_label = 'Metadata'
                    metric_value = 'Generating titles & hashtags'
                
                progress_emitter.update_stage(
                    job_id, sse_stage, 
                    current=stage_progress, total=100,
                    message=step_info[1],
                    credits_burned_delta=credits_burned,
                    metric_label=metric_label,
                    metric_value=metric_value
                )
        
        target_platforms = ['tiktok', 'reels', 'shorts']
        
        recovery_service = PipelineRecoveryService(app, db)
        candidates_cache = {'data': None}
        
        def atomic_save_callback(clip_info: dict, clip_number: int):
            """Save clip to database immediately after rendering for crash recovery."""
            try:
                with app.app_context():
                    if candidates_cache['data'] is None:
                        candidates_path = os.path.join(artifacts_dir, "candidates_scored.json")
                        if os.path.exists(candidates_path):
                            with open(candidates_path, 'r') as f:
                                candidates_cache['data'] = json.load(f).get('candidates', [])
                        else:
                            candidates_cache['data'] = []
                    
                    candidate = {}
                    candidate_id = clip_info.get('candidate_id')
                    if candidate_id and candidates_cache['data']:
                        for c in candidates_cache['data']:
                            if c.get('candidate_id') == candidate_id:
                                candidate = c
                                break
                    
                    if not candidate:
                        candidate = {
                            'start': clip_info.get('start', 0),
                            'end': clip_info.get('end', 0),
                            'duration': clip_info.get('duration', 0),
                            'transcript': clip_info.get('transcript', ''),
                            'title': clip_info.get('title', f'Viral Moment #{clip_number}'),
                            'scores': {},
                            'final_score': 0.5
                        }
                    
                    recovery_service.save_clip_atomically(
                        video_id=video_id,
                        clip_info=clip_info,
                        candidate=candidate,
                        package=None,
                        clip_number=clip_number
                    )
                    logging.info(f"Atomically saved clip {clip_number} for video {video_id}")
            except Exception as e:
                logging.warning(f"Atomic save failed for clip {clip_number}: {e}")
        
        # Run orchestrator with app context for budget manager database operations
        with app.app_context():
            result = orchestrator.run(
                progress_callback=pipeline_progress_callback,
                max_clips=num_clips,
                min_duration=15.0,
                max_duration=60.0,
                target_platforms=target_platforms,
                video_id=video_id,
                caption_size=caption_size,
                atomic_save_callback=atomic_save_callback
            )
        
        if result.get('status') == 'budget_exceeded':
            update_job_progress(video_id, 'budget_exceeded', 'needs_top_up', 
                               result.get('progress', 50),
                               'Budget exhausted - add more credits to continue',
                               error_message='Insufficient credits to complete')
            return
        
        if result.get('status') == 'failed':
            raise Exception(result.get('error', 'Pipeline failed'))
        
        packages_path = result.get('packages_path')
        render_dir = result.get('render_dir')
        candidates_path = result.get('candidates_path')
        
        if not render_dir or not os.path.exists(render_dir):
            render_dir = output_dir
        
        clips_created = []
        
        if packages_path and os.path.exists(packages_path):
            with open(packages_path, 'r') as f:
                packages_data = json.load(f)
                packages = packages_data.get('packages', [])
        else:
            packages = []
        
        if candidates_path and os.path.exists(candidates_path):
            with open(candidates_path, 'r') as f:
                candidates_data = json.load(f)
                scored_candidates = candidates_data.get('candidates', [])
        else:
            scored_candidates = []
        
        candidate_lookup = {c.get('candidate_id'): c for c in scored_candidates}
        
        if not packages and scored_candidates:
            logging.info(f"No packages found, using candidates for clip recovery (video {video_id})")
            packages = [{'candidate_id': c.get('candidate_id'), 'rank': c.get('rank', i+1)} 
                       for i, c in enumerate(scored_candidates)]
        
        for i, pkg in enumerate(packages):
            candidate_id = pkg.get('candidate_id')
            candidate = candidate_lookup.get(candidate_id, {})
            
            video_filename = f"{candidate_id}.mp4" if candidate_id else f"clip_{i+1}.mp4"
            
            source_path = os.path.join(render_dir, video_filename)
            if not os.path.exists(source_path):
                clip_num_filename = f"clip_{i+1:02d}.mp4"
                alt_paths = [
                    os.path.join(render_dir, clip_num_filename),
                    os.path.join(output_dir, video_filename),
                    os.path.join(output_dir, clip_num_filename),
                    os.path.join('renders', video_slug, video_filename),
                    os.path.join('renders', os.path.basename(video_path).split('.')[0], video_filename)
                ]
                for alt_path in alt_paths:
                    if os.path.exists(alt_path):
                        source_path = alt_path
                        break
                else:
                    logging.warning(f"Clip file not found: {video_filename} or {clip_num_filename}")
                    continue
            
            final_path = os.path.join(output_dir, f"clip_{i+1}_{video_slug}.mp4")
            if source_path != final_path:
                shutil.copy2(source_path, final_path)
            
            scores = candidate.get('scores', {})
            classifications = candidate.get('classifications', {})
            
            final_score = candidate.get('final_score', scores.get('final_score', 0.5))
            hook_score = int(final_score * 100)
            clip_duration = candidate.get('duration', 0)
            clip_start = candidate.get('start', candidate.get('start_time', 0))
            clip_end = candidate.get('end', candidate.get('end_time', 0))
            if not clip_duration:
                clip_duration = clip_end - clip_start
            
            with app.app_context():
                clip_title = pkg.get('title', '') or candidate.get('title', '') or f"Viral Moment #{i + 1}"
                clip_theme = pkg.get('theme', '') or candidate.get('theme', '') or 'general'
                hook_line = candidate.get('hook_line', '') or ''
                reasons_list = pkg.get('reasons', [])
                if not reasons_list:
                    if hook_score >= 70:
                        reasons_list = ["Strong performance signals", "Good engagement potential"]
                    elif hook_score >= 50:
                        reasons_list = ["Moderate engagement potential"]
                    else:
                        reasons_list = ["Low confidence - manual review recommended"]
                platform_fit_obj = candidate.get('platform_fit', {'shorts': 0.8, 'reels': 0.8, 'tiktok': 0.8})
                
                existing_clip = Clip.query.filter_by(video_id=video_id, clip_number=i + 1).first()
                
                if existing_clip:
                    existing_clip.title = clip_title
                    existing_clip.theme = clip_theme
                    existing_clip.hook_line = hook_line
                    existing_clip.reasons = json.dumps(reasons_list)
                    existing_clip.platform_fit = json.dumps(platform_fit_obj)
                    existing_clip.file_path = final_path
                    existing_clip.reason = pkg.get('description', '')
                    existing_clip.visual_notes = json.dumps(classifications)
                    existing_clip.best_platform = pkg.get('best_platform', 'all')
                    existing_clip.trend_matches = json.dumps(pkg.get('hashtags', []))
                    existing_clip.trend_opportunities = json.dumps(pkg.get('trend_hooks', []))
                    db.session.commit()
                    new_clip = existing_clip
                    logging.info(f"Updated existing clip {i+1} for video {video_id} with package data")
                else:
                    # Classify content category using AI
                    clip_category = classify_content_category(
                        candidate.get('transcript', ''), 
                        clip_theme, 
                        candidate.get('footage_type', '')
                    )
                    
                    new_clip = Clip(
                        video_id=video_id,
                        clip_number=i + 1,
                        title=clip_title,
                        theme=clip_theme,
                        hook_line=hook_line,
                        reasons=json.dumps(reasons_list),
                        platform_fit=json.dumps(platform_fit_obj),
                        file_path=final_path,
                        start_time=clip_start,
                        end_time=clip_end,
                        duration=clip_duration,
                        transcript_text=candidate.get('transcript', ''),
                        hook_score=hook_score,
                        reason=pkg.get('description', ''),
                        status='created',
                        hook=scores.get('hook', 0),
                        flow=scores.get('payoff', 0),
                        value=scores.get('clarity', 0),
                        trend=scores.get('emotion', 0),
                        visual_engagement=scores.get('visual_change', 0),
                        visual_quality=scores.get('subtitle_readability', 0),
                        visual_dynamics=0.0,
                        visual_score=final_score,
                        visual_notes=json.dumps(classifications),
                        trend_enhanced=final_score,
                        best_platform=pkg.get('best_platform', 'all'),
                        trend_matches=json.dumps(pkg.get('hashtags', [])),
                        trend_opportunities=json.dumps(pkg.get('trend_hooks', [])),
                        category=clip_category
                    )
                    db.session.add(new_clip)
                    db.session.commit()
                
                try:
                    import video_utils
                    if final_path and os.path.exists(final_path):
                        thumb_path = video_utils.generate_clip_thumbnail(final_path, new_clip.id)
                        if thumb_path:
                            new_clip.thumbnail_path = thumb_path
                            db.session.commit()
                except Exception as thumb_err:
                    logging.warning(f"Thumbnail generation failed for clip {new_clip.id}: {thumb_err}")
                
                clips_created.append({
                    'id': new_clip.id,
                    'duration': clip_duration
                })
        
        total_clips = len(clips_created)
        credits_used = 0
        
        if total_clips > 0:
            total_duration = sum(c['duration'] for c in clips_created if c.get('duration'))
            credits_used = max(1, math.ceil(total_duration / 60))
            
            if user_id and not budget_manager:
                with app.app_context():
                    user = User.query.get(user_id)
                    if user:
                        credits_remaining = (user.credits_limit or 30) - (user.credits_used or 0)
                        if credits_remaining >= credits_used:
                            user.credits_used = (user.credits_used or 0) + credits_used
                        else:
                            user.credits_used = user.credits_limit
                        db.session.commit()
                        logging.info(f"Deducted {credits_used} credits for user {user_id}")
        
        if budget_manager and budget_manager.reservation_id:
            from models import CreditReservation
            with app.app_context():
                reservation = CreditReservation.query.get(budget_manager.reservation_id)
                if reservation:
                    if reservation.consumed > 0:
                        credits_used = round(reservation.consumed, 1)
                    else:
                        reservation.consumed = float(credits_used)
                        db.session.commit()
                
                budget_manager.finalize(success=True)
        
        if user_id and credits_used > 0 and budget_manager:
            with app.app_context():
                user = User.query.get(user_id)
                if user:
                    user.credits_used = (user.credits_used or 0) + credits_used
                    db.session.commit()
                    logging.info(f"Added {credits_used} credits to user {user_id}, total: {user.credits_used}")
        
        update_job_progress(video_id, 'completed', 'done', 100,
                           f'Generated {total_clips} AI-ranked clips! ({credits_used} credits used)',
                           total_clips=total_clips, clips_completed=total_clips)
        
        if job_id:
            progress_emitter.complete_job(job_id, clips_total=total_clips, credits_total=credits_used)
        
    except Exception as e:
        import traceback
        error_msg = f"{str(e)}\n{traceback.format_exc()}"
        logging.error(f"Pipeline error for video {video_id}: {error_msg}")
        
        recovered_count = 0
        try:
            from pipeline_recovery import PipelineRecoveryService
            with app.app_context():
                recovery_service = PipelineRecoveryService(app, db)
                recovery_result = recovery_service.recover_orphaned_clips(video_id)
                recovered_count = recovery_result.get('clips_recovered', 0)
                if recovered_count > 0:
                    logging.info(f"Recovered {recovered_count} clips after pipeline error for video {video_id}")
        except Exception as recovery_err:
            logging.error(f"Recovery attempt failed for video {video_id}: {recovery_err}")
        
        if budget_manager:
            with app.app_context():
                budget_manager.finalize(success=False)
        
        if job_id:
            progress_emitter.fail_job(job_id, str(e))
        
        if recovered_count > 0:
            update_job_progress(video_id, 'partial', 'recovered', 80,
                               f'Pipeline failed but recovered {recovered_count} clips. Some metadata may be missing.',
                               total_clips=recovered_count, clips_completed=recovered_count,
                               error_message=str(e))
        else:
            update_job_progress(video_id, 'error', 'failed', 0, str(e), error_message=str(e))


@app.route('/')
def index():
    user = current_user if current_user.is_authenticated else None
    return render_template('index.html', user=user, show_app=False)


@app.route('/dashboard')
@require_login
def dashboard():
    user = current_user
    return render_template('index.html', user=user, show_app=True)


@app.route('/showcase')
def showcase():
    """Public showcase gallery with SEO optimization"""
    from models import CommunityShowcase, User
    from seo_service import SEOService
    
    seo = SEOService()
    user = current_user if current_user.is_authenticated else None
    
    page = request.args.get('page', 1, type=int)
    per_page = 12
    category = request.args.get('category', 'all')
    
    query = CommunityShowcase.query.filter_by(is_featured=True)
    if category != 'all':
        query = query.filter_by(category=category)
    
    pagination = query.order_by(CommunityShowcase.view_count.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    
    items_with_creators = []
    for item in pagination.items:
        creator = User.query.get(item.user_id) if item.user_id else None
        if creator:
            name = f"{creator.first_name or ''} {creator.last_name or ''}".strip()
            item.creator_name = name if name else creator.email.split('@')[0]
        else:
            item.creator_name = 'Anonymous'
        items_with_creators.append(item)
    
    schema = {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": "Frenzy Showcase - Viral AI Video Clips",
        "description": "Browse viral clips created with Frenzy AI. Get inspired by the best content from our community.",
        "url": "https://frenzyflow.app/showcase"
    }
    
    return render_template('seo/showcase.html',
                          items=items_with_creators,
                          pagination=pagination,
                          category=category,
                          schema=json.dumps(schema),
                          user=user)


@app.route('/showcase/<showcase_id>')
def showcase_item(showcase_id):
    """Individual showcase item page with VideoObject schema"""
    from models import CommunityShowcase, User
    from seo_service import SEOService, EmbedWidgetService
    
    seo = SEOService()
    embed_svc = EmbedWidgetService()
    
    item = CommunityShowcase.query.get(showcase_id)
    if not item:
        return render_template('404.html'), 404
    
    if not item.is_featured:
        return render_template('404.html'), 404
    
    item.view_count = (item.view_count or 0) + 1
    db.session.commit()
    
    creator = User.query.get(item.user_id) if item.user_id else None
    
    if creator:
        creator_name = f"{creator.first_name or ''} {creator.last_name or ''}".strip()
        creator_name = creator_name if creator_name else creator.email.split('@')[0]
    else:
        creator_name = 'Frenzy User'
    
    video_schema = seo.generate_schema_markup('video', {
        'title': item.title,
        'description': item.description or 'Created with Frenzy AI',
        'thumbnail_url': f"https://frenzyflow.app{item.thumbnail_url}" if item.thumbnail_url else '',
        'created_at': item.created_at.isoformat() if item.created_at else datetime.utcnow().isoformat(),
        'duration': item.duration or 60,
        'video_url': f"https://frenzyflow.app{item.video_url}",
        'embed_url': f"https://frenzyflow.app/embed/{showcase_id}",
        'creator_name': creator_name
    })
    
    embed_codes = embed_svc.generate_embed_code(showcase_id, verified_public=True)
    
    return render_template('seo/showcase_item.html',
                          item=item,
                          creator=creator,
                          embed_codes=embed_codes,
                          video_schema=json.dumps(video_schema),
                          user=current_user if current_user.is_authenticated else None)


@app.route('/offline.html')
def offline():
    return render_template('offline.html')


@app.route('/privacy')
def privacy():
    user = current_user if current_user.is_authenticated else None
    return render_template('privacy.html', user=user)


@app.route('/terms')
def terms():
    user = current_user if current_user.is_authenticated else None
    return render_template('terms.html', user=user)


@app.route('/robots.txt')
def robots_txt():
    from seo_service import SEOService
    seo = SEOService()
    content = seo.generate_robots_txt()
    response = make_response(content)
    response.headers['Content-Type'] = 'text/plain'
    return response


@app.route('/sitemap.xml')
def sitemap_xml():
    from seo_service import SEOService
    from models import CommunityShowcase
    
    seo = SEOService()
    base_url = "https://frenzyflow.app"
    entries = seo.generate_sitemap_entries(base_url)
    
    try:
        showcase_items = CommunityShowcase.query.filter_by(is_featured=True).limit(100).all()
        for item in showcase_items:
            entries.append({
                "loc": f"{base_url}/showcase/{item.id}",
                "lastmod": item.created_at.strftime("%Y-%m-%d") if item.created_at else datetime.utcnow().strftime("%Y-%m-%d"),
                "changefreq": "weekly",
                "priority": "0.6"
            })
    except Exception:
        pass
    
    xml_content = '''<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
'''
    for entry in entries:
        xml_content += f'''  <url>
    <loc>{entry['loc']}</loc>
    <lastmod>{entry['lastmod']}</lastmod>
    <changefreq>{entry['changefreq']}</changefreq>
    <priority>{entry['priority']}</priority>
  </url>
'''
    xml_content += '</urlset>'
    
    response = make_response(xml_content)
    response.headers['Content-Type'] = 'application/xml'
    return response


@app.route('/llms.txt')
def llms_txt():
    return send_from_directory('static', 'llms.txt', mimetype='text/plain')


@app.route('/renders/<path:filepath>')
def serve_renders(filepath):
    """Serve rendered video clips and thumbnails"""
    return send_from_directory('renders', filepath)


@app.route('/token')
def token_page():
    user = current_user if current_user.is_authenticated else None
    return render_template('token.html', user=user)


@app.route('/api/waitlist', methods=['POST'])
def api_join_waitlist():
    """Add email to waitlist"""
    from models import Waitlist
    from email_service import email_service
    
    data = request.get_json() or {}
    email = data.get('email', '').strip().lower()
    source = data.get('source', 'landing_page')
    
    if not email:
        return jsonify({'error': 'Email is required'}), 400
    
    import re
    if not re.match(r'^[^\s@]+@[^\s@]+\.[^\s@]+$', email):
        return jsonify({'error': 'Invalid email format'}), 400
    
    existing = Waitlist.query.filter_by(email=email).first()
    if existing:
        return jsonify({'message': 'You\'re already on the waitlist!', 'already_registered': True})
    
    try:
        waitlist_entry = Waitlist(
            email=email,
            source=source,
            ip_address=request.headers.get('X-Forwarded-For', request.remote_addr),
            user_agent=request.headers.get('User-Agent', '')[:500],
            referrer=request.headers.get('Referer', '')[:500]
        )
        db.session.add(waitlist_entry)
        db.session.commit()
        
        try:
            email_service.send_email(
                email,
                "You're on the Frenzy Waitlist!",
                email_service._get_base_template(f'''
                    <h1>You're on the list!</h1>
                    <p>Thanks for joining the Frenzy waitlist.</p>
                    <p>We'll notify you as soon as our <span class="highlight">Auto-Pilot</span> and 
                    <span class="highlight">X Targeting</span> features are ready.</p>
                    <p>In the meantime, you can already use Frenzy to create viral clips from your videos!</p>
                    <a href="https://frenzyflow.app" class="btn">Try Frenzy Now</a>
                ''')
            )
        except Exception as e:
            logging.warning(f"Failed to send waitlist confirmation email: {e}")
        
        total_waitlist = Waitlist.query.count()
        logging.info(f"New waitlist signup: {email} (total: {total_waitlist})")
        
        return jsonify({
            'message': 'You\'re on the list! We\'ll notify you when new features launch.',
            'success': True,
            'position': total_waitlist
        })
        
    except Exception as e:
        db.session.rollback()
        logging.error(f"Waitlist signup error: {e}")
        return jsonify({'error': 'Failed to join waitlist. Please try again.'}), 500


@app.route('/api/waitlist/count', methods=['GET'])
def api_waitlist_count():
    """Get waitlist count (public)"""
    from models import Waitlist
    count = Waitlist.query.count()
    return jsonify({'count': count})


@app.route('/api/user')
def api_get_user():
    if current_user.is_authenticated:
        # Check cache first (5 second TTL for user data)
        cache_key = f"user_data:{current_user.id}"
        cached = api_cache.get(cache_key)
        if cached:
            return jsonify(cached)
        
        from tier_service import get_restriction_info
        tier_info = get_tier_info_for_user(current_user)
        restriction_info = get_restriction_info(current_user)
        
        result = {
            'id': current_user.id,
            'email': current_user.email,
            'first_name': current_user.first_name,
            'last_name': current_user.last_name,
            'profile_image_url': current_user.profile_image_url,
            'subscription_tier': current_user.subscription_tier,
            'credits_used': current_user.credits_used,
            'credits_limit': current_user.credits_limit,
            'credits_remaining': tier_info['credits_remaining'],
            'referral_code': current_user.referral_code,
            'two_factor_enabled': getattr(current_user, 'two_factor_enabled', False),
            'tier': tier_info,
            'restriction': restriction_info
        }
        # Cache for 5 seconds
        api_cache.set(cache_key, result, ttl=5)
        return jsonify(result)
    return jsonify({'authenticated': False})


@app.route('/api/user/tier')
def api_get_user_tier():
    if current_user.is_authenticated:
        return jsonify(get_tier_info_for_user(current_user))
    return jsonify({'error': 'Not authenticated'}), 401


@app.route('/api/user/notifications')
def api_get_user_notifications():
    """Get in-app notifications for the current user based on their state"""
    from datetime import datetime, timedelta
    notifications = []
    
    # Check for system-wide emergency banner (applies to all users)
    system_banner = get_system_banner()
    if system_banner:
        notifications.append(system_banner)
    
    if not current_user.is_authenticated:
        return jsonify({'notifications': notifications})
    
    from models import User
    
    credits_remaining = current_user.credits_limit - current_user.credits_used
    credits_percentage = (credits_remaining / current_user.credits_limit * 100) if current_user.credits_limit > 0 else 0
    
    if current_user.payment_failed_at:
        notifications.append({
            'type': 'payment_failed',
            'severity': 'error',
            'title': 'Payment Failed',
            'message': 'Your last payment failed. Please update your payment method to avoid service interruption.',
            'cta': {'text': 'Update Payment', 'url': '/billing'},
            'dismissible': False
        })
    
    if credits_remaining <= 0:
        notifications.append({
            'type': 'credits_exhausted',
            'severity': 'warning',
            'title': 'Credits Exhausted',
            'message': 'You\'ve used all your credits for this billing period.',
            'cta': {'text': 'Upgrade Plan', 'url': '/pricing'},
            'dismissible': False
        })
    elif credits_percentage <= 20 and current_user.subscription_tier != 'business':
        notifications.append({
            'type': 'low_credits',
            'severity': 'warning',
            'title': 'Low Credits',
            'message': f'You have {credits_remaining} credits remaining ({int(credits_percentage)}% of your monthly limit).',
            'cta': {'text': 'Upgrade Plan', 'url': '/pricing'},
            'dismissible': False
        })
    
    if current_user.grace_period_ends_at:
        days_left = (current_user.grace_period_ends_at - datetime.now()).days
        if days_left > 0:
            notifications.append({
                'type': 'subscription_expiring',
                'severity': 'warning',
                'title': 'Subscription Ending',
                'message': f'Your subscription ends in {days_left} days. Reactivate to keep creating clips.',
                'cta': {'text': 'Reactivate', 'url': '/pricing'},
                'dismissible': False
            })
    
    return jsonify({'notifications': notifications})


@app.route('/api/lifecycle')
def api_get_lifecycle():
    """Get the complete lifecycle state for the current user (cached for 30s)"""
    from lifecycle_service import compute_lifecycle_state
    
    if not current_user.is_authenticated:
        return jsonify(compute_lifecycle_state(None))
    
    cache_key = f"lifecycle:{current_user.id}"
    cached = api_cache.get(cache_key)
    if cached:
        return jsonify(cached)
    
    result = compute_lifecycle_state(current_user)
    api_cache.set(cache_key, result, ttl=30)
    return jsonify(result)


@app.route('/api/credits/refill', methods=['POST'])
@require_login
@rate_limit(limit=5, window=60)
def api_refill_credits():
    """Create a one-time credit purchase checkout session"""
    import stripe
    
    data = request.get_json() or {}
    credits_amount = data.get('credits', 100)
    
    if not isinstance(credits_amount, (int, float)) or credits_amount <= 0:
        return jsonify({'error': 'Credits amount must be a positive number'}), 400
    
    credits_amount = int(credits_amount)
    
    price_per_credit = 0.10
    amount_cents = int(credits_amount * price_per_credit * 100)
    
    if amount_cents < 500:
        return jsonify({'error': 'Minimum purchase is $5 (50 credits)'}), 400
    
    try:
        stripe.api_key = os.environ.get('STRIPE_SECRET_KEY') or os.environ.get('STRIPE_SECRET_KEYS')
        
        if not stripe.api_key:
            return jsonify({'error': 'Stripe is not configured. Please contact support.'}), 500
        
        session = stripe.checkout.Session.create(
            customer=current_user.stripe_customer_id if current_user.stripe_customer_id else None,
            customer_email=current_user.email if not current_user.stripe_customer_id else None,
            payment_method_types=['card'],
            line_items=[{
                'price_data': {
                    'currency': 'usd',
                    'unit_amount': amount_cents,
                    'product_data': {
                        'name': f'{credits_amount} Frenzy Credits',
                        'description': f'One-time purchase of {credits_amount} video processing credits'
                    }
                },
                'quantity': 1
            }],
            mode='payment',
            success_url=os.environ.get('APP_BASE_URL', request.host_url.rstrip('/')) + '/billing?refill=success',
            cancel_url=os.environ.get('APP_BASE_URL', request.host_url.rstrip('/')) + '/billing?refill=canceled',
            metadata={
                'type': 'credit_refill',
                'user_id': current_user.id,
                'credits': str(credits_amount)
            }
        )
        
        from lifecycle_service import log_lifecycle_event
        log_lifecycle_event(
            current_user.id,
            'credits_refill_started',
            'monetization',
            {'credits': credits_amount, 'amount_cents': amount_cents}
        )
        
        return jsonify({
            'checkout_url': session.url,
            'session_id': session.id
        })
        
    except stripe.StripeError as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/subscription/cancel', methods=['POST'])
@require_login
def api_cancel_subscription():
    """Cancel subscription with reason capture"""
    from lifecycle_service import (
        process_cancellation, 
        get_cancellation_offers,
        CANCELLATION_REASONS,
        log_lifecycle_event
    )
    
    data = request.get_json() or {}
    reason = data.get('reason')
    reason_details = data.get('reason_details')
    offer_accepted = data.get('offer_accepted')
    get_offers = data.get('get_offers', False)
    
    if get_offers:
        log_lifecycle_event(current_user.id, 'cancel_started', 'monetization')
        return jsonify({
            'reasons': CANCELLATION_REASONS,
            'offers': get_cancellation_offers(current_user)
        })
    
    if not reason:
        return jsonify({'error': 'Please select a cancellation reason'}), 400
    
    result = process_cancellation(current_user, reason, reason_details, offer_accepted)
    
    if result.get('status') == 'canceled':
        from email_service import email_service
        email_service.send_subscription_canceled(
            current_user.email,
            current_user.first_name or 'there',
            result.get('ends_at', '')
        )
    
    return jsonify(result)


@app.route('/api/subscription/reactivate', methods=['POST'])
@require_login
def api_reactivate_subscription():
    """Reactivate a canceled subscription"""
    from lifecycle_service import reactivate_subscription
    
    result = reactivate_subscription(current_user)
    
    if result.get('status') == 'reactivated':
        from email_service import email_service
        email_service.send_subscription_reactivated(
            current_user.email,
            current_user.first_name or 'there',
            current_user.subscription_tier or 'starter'
        )
    
    return jsonify(result)


@app.route('/api/support/tickets', methods=['GET', 'POST'])
@require_login
def api_support_tickets():
    """Get user's tickets or create a new support ticket"""
    from models import SupportTicket
    from lifecycle_service import create_support_ticket
    
    if request.method == 'GET':
        tickets = SupportTicket.query.filter_by(user_id=current_user.id).order_by(SupportTicket.created_at.desc()).all()
        return jsonify({
            'tickets': [t.to_dict() for t in tickets]
        })
    
    data = request.get_json() or {}
    subject = data.get('subject', '').strip()
    message = data.get('message', '').strip()
    category = data.get('category')
    context = data.get('context', {})
    
    if not subject or not message:
        return jsonify({'error': 'Subject and message are required'}), 400
    
    if len(subject) > 200:
        return jsonify({'error': 'Subject too long (max 200 characters)'}), 400
    
    ticket = create_support_ticket(current_user, subject, message, category, context)
    
    return jsonify({
        'success': True,
        'ticket': ticket.to_dict()
    }), 201


@app.route('/api/support/tickets/<ticket_id>')
@require_login
def api_get_support_ticket(ticket_id):
    """Get a specific support ticket"""
    from models import SupportTicket
    
    ticket = SupportTicket.query.filter_by(id=ticket_id, user_id=current_user.id).first()
    
    if not ticket:
        return jsonify({'error': 'Ticket not found'}), 404
    
    return jsonify({'ticket': ticket.to_dict()})


@app.route('/api/user/profile-picture', methods=['POST'])
@require_login
def api_upload_profile_picture():
    from models import User
    import base64
    
    if 'file' not in request.files:
        return jsonify({'error': 'No file provided'}), 400
    
    file = request.files['file']
    if file.filename == '':
        return jsonify({'error': 'No file selected'}), 400
    
    allowed_extensions = {'png', 'jpg', 'jpeg', 'gif', 'webp'}
    ext = file.filename.rsplit('.', 1)[1].lower() if '.' in file.filename else ''
    if ext not in allowed_extensions:
        return jsonify({'error': 'Invalid file type'}), 400
    
    if file.content_length and file.content_length > 2 * 1024 * 1024:
        return jsonify({'error': 'File too large. Max 2MB.'}), 400
    
    os.makedirs('static/profile-pictures', exist_ok=True)
    filename = f"{current_user.id}.{ext}"
    filepath = os.path.join('static/profile-pictures', filename)
    file.save(filepath)
    
    current_user.profile_image_url = f'/static/profile-pictures/{filename}?t={int(datetime.now().timestamp())}'
    db.session.commit()
    
    return jsonify({
        'success': True,
        'profile_image_url': current_user.profile_image_url
    })


@app.route('/api/user/custom-logo', methods=['POST'])
@require_login
def api_upload_custom_logo():
    """Upload a custom logo for clip branding (Pro/Agency tiers only)"""
    from models import User
    
    # Check if user has a paid tier that supports custom logos
    user_tier = getattr(current_user, 'subscription_tier', 'free') or 'free'
    if user_tier.lower() not in ['pro', 'agency', 'business']:
        return jsonify({'error': 'Custom logo is only available for Pro and Agency tiers'}), 403
    
    if 'file' not in request.files:
        return jsonify({'error': 'No file provided'}), 400
    
    file = request.files['file']
    if file.filename == '':
        return jsonify({'error': 'No file selected'}), 400
    
    allowed_extensions = {'png', 'webp'}  # Only PNG and WebP for transparency support
    ext = file.filename.rsplit('.', 1)[1].lower() if '.' in file.filename else ''
    if ext not in allowed_extensions:
        return jsonify({'error': 'Invalid file type. Only PNG and WebP allowed for transparency support.'}), 400
    
    if file.content_length and file.content_length > 1 * 1024 * 1024:
        return jsonify({'error': 'File too large. Max 1MB.'}), 400
    
    os.makedirs('static/images/user_logos', exist_ok=True)
    filename = f"logo_{current_user.id}.{ext}"
    filepath = os.path.join('static/images/user_logos', filename)
    file.save(filepath)
    
    current_user.custom_logo_path = filepath
    db.session.commit()
    
    return jsonify({
        'success': True,
        'custom_logo_path': filepath,
        'message': 'Custom logo uploaded successfully. It will be added to all future clips.'
    })


@app.route('/api/user/custom-logo', methods=['DELETE'])
@require_login
def api_delete_custom_logo():
    """Remove custom logo"""
    from models import User
    
    if current_user.custom_logo_path:
        if os.path.exists(current_user.custom_logo_path):
            try:
                os.remove(current_user.custom_logo_path)
            except Exception:
                pass
        
        current_user.custom_logo_path = None
        db.session.commit()
    
    return jsonify({
        'success': True,
        'message': 'Custom logo removed'
    })


@app.route('/api/user/custom-logo', methods=['GET'])
@require_login
def api_get_custom_logo():
    """Get current custom logo info"""
    logo_path = current_user.custom_logo_path
    has_logo = logo_path and os.path.exists(logo_path)
    
    return jsonify({
        'has_logo': has_logo,
        'logo_path': logo_path if has_logo else None,
        'logo_url': f'/{logo_path}' if has_logo else None
    })


@app.route('/api/user/name', methods=['POST'])
@require_login
def api_update_name():
    from models import User
    
    data = request.get_json()
    first_name = data.get('first_name', '').strip()
    last_name = data.get('last_name', '').strip()
    
    current_user.first_name = first_name
    current_user.last_name = last_name
    db.session.commit()
    
    return jsonify({
        'success': True,
        'first_name': current_user.first_name,
        'last_name': current_user.last_name
    })


@app.route('/api/user/email', methods=['POST'])
@require_login
def api_update_email():
    from models import User
    
    data = request.get_json()
    new_email = data.get('email', '').strip().lower()
    
    if not new_email:
        return jsonify({'error': 'Email is required'}), 400
    
    import re
    if not re.match(r'^[^\s@]+@[^\s@]+\.[^\s@]+$', new_email):
        return jsonify({'error': 'Invalid email format'}), 400
    
    existing = User.query.filter_by(email=new_email).first()
    if existing and existing.id != current_user.id:
        return jsonify({'error': 'Email already in use'}), 400
    
    current_user.email = new_email
    db.session.commit()
    
    return jsonify({
        'success': True,
        'email': current_user.email,
        'message': 'Email updated successfully'
    })


twofa_settings_attempt_tracker = {}

@app.route('/api/user/2fa', methods=['POST'])
@require_login
def api_toggle_2fa():
    import pyotp
    import qrcode
    import io
    import base64
    import time
    from models import User
    
    data = request.get_json()
    action = data.get('action', 'setup')
    
    if action in ('verify', 'disable'):
        current_time = time.time()
        rate_key = f"2fa_settings_{current_user.id}"
        attempts = twofa_settings_attempt_tracker.get(rate_key, [])
        attempts = [t for t in attempts if current_time - t < 60]
        
        if len(attempts) >= 5:
            return jsonify({'error': 'Too many attempts. Please wait a minute before trying again.'}), 429
    
    two_factor_enabled = getattr(current_user, 'two_factor_enabled', False)
    
    if action == 'setup':
        secret = pyotp.random_base32()
        current_user.two_factor_secret = secret
        db.session.commit()
        
        totp = pyotp.TOTP(secret)
        provisioning_uri = totp.provisioning_uri(
            name=current_user.email or current_user.username or f"user_{current_user.id}",
            issuer_name="Frenzy"
        )
        
        qr = qrcode.QRCode(version=1, box_size=10, border=5)
        qr.add_data(provisioning_uri)
        qr.make(fit=True)
        img = qr.make_image(fill_color="black", back_color="white")
        
        buffer = io.BytesIO()
        img.save(buffer, format='PNG')
        buffer.seek(0)
        qr_base64 = base64.b64encode(buffer.getvalue()).decode('utf-8')
        
        return jsonify({
            'success': True,
            'action': 'setup',
            'qr_code': f'data:image/png;base64,{qr_base64}',
            'secret': secret,
            'message': 'Scan the QR code with your authenticator app, then enter the 6-digit code to verify'
        })
    
    elif action == 'verify':
        code = data.get('code', '').strip()
        if not code:
            return jsonify({'error': 'Verification code is required'}), 400
        
        secret = current_user.two_factor_secret
        if not secret:
            return jsonify({'error': 'Please set up 2FA first'}), 400
        
        totp = pyotp.TOTP(secret)
        if totp.verify(code, valid_window=1):
            twofa_settings_attempt_tracker.pop(f"2fa_settings_{current_user.id}", None)
            current_user.two_factor_enabled = True
            db.session.commit()
            return jsonify({
                'success': True,
                'two_factor_enabled': True,
                'message': '2FA has been enabled! Your account is now more secure.'
            })
        else:
            rate_key = f"2fa_settings_{current_user.id}"
            attempts = twofa_settings_attempt_tracker.get(rate_key, [])
            attempts.append(time.time())
            twofa_settings_attempt_tracker[rate_key] = attempts
            return jsonify({'error': 'Invalid verification code. Please try again.'}), 400
    
    elif action == 'disable':
        code = data.get('code', '').strip()
        if not code:
            return jsonify({'error': 'Verification code is required to disable 2FA'}), 400
        
        secret = current_user.two_factor_secret
        if not secret:
            return jsonify({'error': '2FA is not enabled'}), 400
        
        totp = pyotp.TOTP(secret)
        if totp.verify(code, valid_window=1):
            twofa_settings_attempt_tracker.pop(f"2fa_settings_{current_user.id}", None)
            current_user.two_factor_enabled = False
            current_user.two_factor_secret = None
            db.session.commit()
            return jsonify({
                'success': True,
                'two_factor_enabled': False,
                'message': '2FA has been disabled for your account'
            })
        else:
            rate_key = f"2fa_settings_{current_user.id}"
            attempts = twofa_settings_attempt_tracker.get(rate_key, [])
            attempts.append(time.time())
            twofa_settings_attempt_tracker[rate_key] = attempts
            return jsonify({'error': 'Invalid verification code'}), 400
    
    else:
        return jsonify({'error': 'Invalid action'}), 400


@app.route('/api/user/password', methods=['POST'])
@require_login
def api_change_password():
    from models import User
    
    data = request.get_json()
    current_password = data.get('current_password', '')
    new_password = data.get('new_password', '')
    
    if not current_password or not new_password:
        return jsonify({'error': 'Both current and new password are required'}), 400
    
    if len(new_password) < 8:
        return jsonify({'error': 'New password must be at least 8 characters'}), 400
    
    if not current_user.check_password(current_password):
        return jsonify({'error': 'Current password is incorrect'}), 400
    
    current_user.set_password(new_password)
    db.session.commit()
    
    return jsonify({
        'success': True,
        'message': 'Password changed successfully'
    })


@app.route('/api/user/delete', methods=['POST'])
@require_login
def api_delete_account():
    """Permanently delete user account and all associated data"""
    from models import User, Video, Clip, ClipGenerationJob
    from flask_login import logout_user
    import shutil
    
    data = request.get_json() or {}
    confirmation = data.get('confirmation', '')
    
    if confirmation != 'DELETE':
        return jsonify({'error': 'Please type DELETE to confirm account deletion'}), 400
    
    user_id = current_user.id
    user = User.query.get(user_id)
    
    if not user:
        return jsonify({'error': 'User not found'}), 404
    
    try:
        if user.stripe_subscription_id:
            try:
                from stripe_service import stripe_service
                stripe_service.cancel_subscription(user.stripe_subscription_id)
            except Exception as e:
                logging.warning(f"Failed to cancel Stripe subscription: {e}")
        
        videos = Video.query.filter_by(user_id=user_id).all()
        for video in videos:
            clips = Clip.query.filter_by(video_id=video.id).all()
            for clip in clips:
                if clip.file_path and os.path.exists(clip.file_path):
                    try:
                        os.remove(clip.file_path)
                    except:
                        pass
                if clip.voiceover_path and os.path.exists(clip.voiceover_path):
                    try:
                        os.remove(clip.voiceover_path)
                    except:
                        pass
                db.session.delete(clip)
            
            ClipGenerationJob.query.filter_by(video_id=video.id).delete()
            
            if video.file_path and os.path.exists(video.file_path):
                try:
                    os.remove(video.file_path)
                except:
                    pass
            if video.thumbnail and os.path.exists(video.thumbnail.lstrip('/')):
                try:
                    os.remove(video.thumbnail.lstrip('/'))
                except:
                    pass
            
            db.session.delete(video)
        
        # Clean up any OAuth tokens (Flask-Dance stores these in flask_dance_oauth)
        try:
            from sqlalchemy import text
            db.session.execute(text("DELETE FROM flask_dance_oauth WHERE user_id = :uid"), {"uid": user_id})
        except Exception:
            pass  # OAuth table may not exist or no tokens to delete
        
        logout_user()
        
        db.session.delete(user)
        db.session.commit()
        
        logging.info(f"User {user_id} account deleted successfully")
        
        return jsonify({
            'success': True,
            'message': 'Account deleted successfully',
            'redirect': '/'
        })
        
    except Exception as e:
        db.session.rollback()
        logging.error(f"Failed to delete account: {e}")
        return jsonify({'error': 'Failed to delete account. Please try again or contact support.'}), 500


@app.route('/api/videos', methods=['GET'])
@login_required
def api_get_videos():
    from models import Video, DownloadJob
    from sqlalchemy.orm import joinedload
    
    # Eager load download_jobs to avoid N+1 queries
    videos = Video.query.options(
        joinedload(Video.download_jobs)
    ).filter_by(user_id=current_user.id).order_by(Video.created_at.desc()).all()
    
    # Check if any video is actively downloading
    has_active_downloads = any(v.status in ('downloading', 'pending') for v in videos)
    
    # Use cache only if no active downloads (2s TTL for faster updates)
    cache_key = f"user_videos:{current_user.id}"
    if not has_active_downloads:
        cached = api_cache.get(cache_key)
        if cached:
            return jsonify(cached)
    
    result = []
    for v in videos:
        # Skip filesystem check for thumbnails - just trust the path if set
        thumbnail_url = None
        if v.thumbnail:
            thumbnail_url = v.thumbnail if v.thumbnail.startswith('/') else '/' + v.thumbnail
        
        job_id = None
        if v.download_jobs:
            latest_job = max(v.download_jobs, key=lambda j: j.created_at) if v.download_jobs else None
            if latest_job:
                job_id = latest_job.id
        
        # For active downloads, get real-time progress from in-memory dict
        progress = v.download_progress or 0
        speed = v.download_speed or ''
        eta = v.download_eta or ''
        
        if v.status in ('downloading', 'pending'):
            with progress_lock:
                live_progress = download_progress.get(v.id)
                if live_progress:
                    progress = live_progress.get('percent', progress)
                    speed = live_progress.get('speed', speed)
                    eta = live_progress.get('eta', eta)
        
        result.append({
            'id': v.id,
            'url': v.url,
            'title': v.title or v.filename or 'Untitled',
            'filename': v.filename,
            'file_path': v.file_path,
            'thumbnail': thumbnail_url,
            'duration': v.duration,
            'file_size_bytes': v.file_size_bytes,
            'status': v.status,
            'error_message': v.error_message,
            'created_at': v.created_at.isoformat() if v.created_at else None,
            'download_progress': progress,
            'download_speed': speed,
            'download_eta': eta,
            'job_id': job_id
        })
    
    # Only cache if no active downloads
    if not has_active_downloads:
        api_cache.set(cache_key, result, ttl=5)
    
    return jsonify(result)


@app.route('/api/videos/<int:video_id>', methods=['GET'])
@login_required
def api_get_video(video_id):
    from models import Video
    video = Video.query.get(video_id)
    if not video:
        return jsonify({'error': 'Video not found'}), 404
    
    if video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    return jsonify({
        'id': video.id,
        'url': video.url,
        'filename': video.filename,
        'file_path': video.file_path,
        'file_size_bytes': video.file_size_bytes,
        'status': video.status,
        'error_message': video.error_message,
        'created_at': video.created_at.isoformat() if video.created_at else None
    })


@app.route('/api/videos/<int:video_id>/detection', methods=['GET'])
@login_required
def api_get_video_detection(video_id):
    """Get footage type detection results for a video."""
    from models import Video
    import json as json_module
    
    video = Video.query.get(video_id)
    if not video:
        return jsonify({'error': 'Video not found'}), 404
    
    if video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    signals = {}
    if video.footage_signals:
        try:
            signals = json_module.loads(video.footage_signals)
        except:
            signals = {}
    
    effective_type = video.footage_override or video.detected_footage_type or 'unknown'
    
    return jsonify({
        'videoId': video.id,
        'detectedType': video.detected_footage_type,
        'confidence': video.footage_confidence or 0.0,
        'signals': signals,
        'override': video.footage_override,
        'effectiveType': effective_type,
        'needsConfirmation': (video.footage_confidence or 0) < 0.8 and not video.footage_override
    })


@app.route('/api/videos/<int:video_id>/override', methods=['POST'])
@login_required
def api_set_video_override(video_id):
    """Set footage type override for a video."""
    from models import Video
    
    video = Video.query.get(video_id)
    if not video:
        return jsonify({'error': 'Video not found'}), 404
    
    if video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    data = request.get_json() or {}
    footage_type = data.get('footageType')
    
    valid_types = ['single_cam', 'multi_cam_edited', 'split_screen', 'screen_share_dominant', 
                   'gaming', 'slides', 'vertical_social', 'mixed', 'auto']
    
    if footage_type not in valid_types:
        return jsonify({'error': f'Invalid footage type. Must be one of: {valid_types}'}), 400
    
    if footage_type == 'auto':
        video.footage_override = None
    else:
        video.footage_override = footage_type
    
    db.session.commit()
    
    return jsonify({
        'success': True,
        'videoId': video.id,
        'override': video.footage_override,
        'effectiveType': video.footage_override or video.detected_footage_type or 'unknown'
    })


@app.route('/api/videos/<int:video_id>/reprocess', methods=['POST'])
@login_required
def api_reprocess_video(video_id):
    """Reprocess video with new configuration (without re-upload)."""
    from models import Video
    
    video = Video.query.get(video_id)
    if not video:
        return jsonify({'error': 'Video not found'}), 404
    
    if video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    if not video.file_path or not os.path.exists(video.file_path):
        return jsonify({'error': 'Video file not found'}), 400
    
    data = request.get_json() or {}
    
    return jsonify({
        'success': True,
        'videoId': video.id,
        'message': 'Reprocessing queued. Use the Generate Clips button to start.',
        'config': {
            'footageType': video.footage_override or video.detected_footage_type,
            'preserveArtifacts': data.get('preserveArtifacts', False),
            'maxClips': data.get('maxClips', 10)
        }
    })


@app.route('/api/download', methods=['POST'])
@rate_limit(limit=10, window=60)  # 10 downloads per minute
@require_downloads
def api_download():
    from models import Video, User
    from stripe_service import TIER_LIMITS
    
    data = request.get_json()
    url = data.get('url')
    
    if not url:
        return jsonify({'error': 'URL is required'}), 400
    
    user_id = current_user.id if current_user.is_authenticated else None
    
    # Abuse prevention for free accounts
    if current_user.is_authenticated:
        user = User.query.get(current_user.id)
        tier = user.subscription_tier or 'free'
        limits = TIER_LIMITS.get(tier, TIER_LIMITS['free'])
        
        # Check if user has exceeded their monthly credits
        if user.credits_used >= user.credits_limit:
            return jsonify({
                'error': f'You have used all your {user.credits_limit} credits this month. Please upgrade to continue.',
                'upgrade_required': True
            }), 403
        
        # Check daily download limit for free accounts (max 5 videos/day)
        if tier == 'free':
            from datetime import datetime, timedelta
            today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
            daily_downloads = Video.query.filter(
                Video.user_id == user.id,
                Video.created_at >= today_start
            ).count()
            
            if daily_downloads >= 5:
                return jsonify({
                    'error': 'Free accounts can download up to 5 videos per day. Please upgrade for unlimited downloads.',
                    'upgrade_required': True
                }), 403
    
    from models import DownloadJob
    
    video = Video(url=url, user_id=user_id, status='downloading', title='Fetching video...')
    db.session.add(video)
    db.session.flush()
    
    job = DownloadJob(
        video_id=video.id,
        user_id=user_id,
        status='running',
        stage='starting'
    )
    db.session.add(job)
    db.session.commit()
    
    thread = threading.Thread(target=download_video_task, args=(video.id, url, user_id, job.id))
    thread.start()
    
    return jsonify({
        'message': 'Download started',
        'video': {
            'id': video.id,
            'url': video.url,
            'status': video.status,
            'title': video.title,
            'created_at': video.created_at.isoformat() if video.created_at else None
        },
        'job_id': job.id
    })


@app.route('/api/video/<int:video_id>/retry-download', methods=['POST'])
@login_required
def api_retry_download(video_id):
    """Retry a failed or stuck download."""
    from models import Video, DownloadJob
    
    video = Video.query.get(video_id)
    if not video:
        return jsonify({'error': 'Video not found'}), 404
    
    if video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    if not video.url:
        return jsonify({'error': 'No URL to retry'}), 400
    
    existing_jobs = DownloadJob.query.filter_by(video_id=video.id).filter(
        DownloadJob.status.in_(['running', 'pending'])
    ).all()
    for old_job in existing_jobs:
        old_job.status = 'cancelled'
    
    video.status = 'downloading'
    video.download_progress = 0
    video.error_message = None
    db.session.commit()
    
    job = DownloadJob(
        video_id=video.id,
        user_id=current_user.id,
        status='running',
        stage='starting'
    )
    db.session.add(job)
    db.session.commit()
    
    thread = threading.Thread(target=download_video_task, args=(video.id, video.url, current_user.id, job.id))
    thread.start()
    
    return jsonify({
        'success': True,
        'message': 'Download restarted',
        'video_id': video.id,
        'job_id': job.id
    })


@app.route('/api/jobs/<job_id>/events')
def api_job_events_stream(job_id):
    """SSE endpoint for streaming job events to the frontend.
    
    IMPORTANT: This endpoint streams ONLY the latest progress from the Video model,
    NOT historical events from JobEvent. This prevents progress bar glitching
    when SSE connections reconnect (which would otherwise replay all old values).
    """
    from models import DownloadJob, Video
    import eventlet
    
    job = DownloadJob.query.get(job_id)
    if not job:
        return jsonify({'error': 'Job not found'}), 404
    
    event_counter = [0]
    
    def generate():
        max_iterations = 600
        last_sent_progress = -1
        
        for iteration in range(max_iterations):
            with app.app_context():
                job = DownloadJob.query.get(job_id)
                if not job:
                    event_counter[0] += 1
                    yield f"id: {event_counter[0]}\ndata: {json.dumps({'type': 'job.error', 'data': {'error': 'Job not found'}})}\n\n"
                    break
                
                video = Video.query.get(job.video_id)
                if video:
                    current_progress = video.download_progress or 0
                    
                    if current_progress != last_sent_progress:
                        last_sent_progress = current_progress
                        event_counter[0] += 1
                        progress_data = {
                            'type': 'job.progress',
                            'job_id': job_id,
                            'data': {
                                'progress': current_progress,
                                'speed': video.download_speed or '',
                                'eta': video.download_eta or ''
                            }
                        }
                        yield f"id: {event_counter[0]}\ndata: {json.dumps(progress_data)}\n\n"
                    
                    if video.title and video.title != 'Fetching video...':
                        event_counter[0] += 1
                        title_data = {
                            'type': 'video.status',
                            'video_id': video.id,
                            'status': video.status,
                            'title': video.title,
                            'progress': current_progress
                        }
                        yield f"id: {event_counter[0]}\ndata: {json.dumps(title_data)}\n\n"
                
                if job.status == 'completed':
                    event_counter[0] += 1
                    yield f"id: {event_counter[0]}\ndata: {json.dumps({'type': 'job.done', 'job_id': job_id})}\n\n"
                    break
                
                if job.status == 'failed':
                    event_counter[0] += 1
                    yield f"id: {event_counter[0]}\ndata: {json.dumps({'type': 'job.error', 'data': {'error': job.error_message or 'Download failed'}})}\n\n"
                    break
                
                db.session.remove()
            
            eventlet.sleep(0.5)
    
    response = Response(generate(), mimetype='text/event-stream')
    response.headers['Cache-Control'] = 'no-cache'
    response.headers['Connection'] = 'keep-alive'
    response.headers['X-Accel-Buffering'] = 'no'
    return response


@app.route('/api/jobs/<job_id>/status')
def api_job_status(job_id):
    """Get current job status (polling alternative to SSE)."""
    from models import DownloadJob, Video
    
    job = DownloadJob.query.get(job_id)
    if not job:
        return jsonify({'error': 'Job not found'}), 404
    
    video = Video.query.get(job.video_id)
    
    return jsonify({
        'job': {
            'id': job.id,
            'status': job.status,
            'stage': job.stage,
            'progress': job.progress,
            'speed': job.speed,
            'eta': job.eta,
            'error_message': job.error_message
        },
        'video': {
            'id': video.id,
            'status': video.status,
            'title': video.title,
            'progress': video.download_progress or 0,
            'speed': video.download_speed or '',
            'eta': video.download_eta or '',
            'thumbnail': video.thumbnail,
            'duration': video.duration,
            'file_size_bytes': video.file_size_bytes
        } if video else None
    })


@app.route('/api/analyze/<int:video_id>', methods=['POST'])
@require_generation
def api_analyze(video_id):
    from models import Video
    video = Video.query.get(video_id)
    if not video:
        return jsonify({'error': 'Video not found'}), 404
    
    if video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    if video.status != 'ready' and video.status != 'analyzed':
        return jsonify({'error': 'Video not ready for analysis'}), 400
    
    if not video.file_path or not os.path.exists(video.file_path):
        return jsonify({'error': 'Video file not found'}), 404
    
    video.status = 'analyzing'
    db.session.commit()
    
    thread = threading.Thread(target=analyze_video_task, args=(video_id, video.file_path))
    thread.start()
    
    return jsonify({'message': 'Analysis started'})


@app.route('/api/analysis/<int:video_id>', methods=['GET'])
@login_required
def api_get_analysis(video_id):
    from models import Analysis, Video
    
    video = Video.query.get(video_id)
    if video and video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    analysis = Analysis.query.filter_by(video_id=video_id).first()
    if not analysis:
        return jsonify({'error': 'Analysis not found'}), 404
    
    return jsonify({
        'id': analysis.id,
        'video_id': analysis.video_id,
        'analysis_data': analysis.analysis_data,
        'created_at': analysis.created_at.isoformat() if analysis.created_at else None
    })


@app.route('/api/videos/<int:video_id>', methods=['DELETE'])
@login_required
def api_delete_video(video_id):
    from models import Video, Clip, Analysis, ClipGenerationJob
    video = Video.query.get(video_id)
    if not video:
        return jsonify({'error': 'Video not found'}), 404
    
    if video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    if video.file_path and os.path.exists(video.file_path):
        try:
            os.remove(video.file_path)
        except Exception:
            pass
    
    if video.thumbnail and os.path.exists(video.thumbnail):
        try:
            os.remove(video.thumbnail)
        except Exception:
            pass
    
    ClipGenerationJob.query.filter_by(video_id=video_id).delete()
    
    clips = Clip.query.filter_by(video_id=video_id).all()
    for clip in clips:
        if clip.file_path and os.path.exists(clip.file_path):
            try:
                os.remove(clip.file_path)
            except Exception:
                pass
    Clip.query.filter_by(video_id=video_id).delete()
    
    Analysis.query.filter_by(video_id=video_id).delete()
    
    db.session.delete(video)
    db.session.commit()
    return jsonify({'message': 'Video deleted'})


@app.route('/api/sync', methods=['POST'])
@login_required
def api_sync():
    from models import Video
    synced = []
    
    if os.path.exists(DOWNLOADS_DIR):
        for filename in os.listdir(DOWNLOADS_DIR):
            if filename.endswith(('.mp4', '.mkv', '.webm', '.avi', '.mov')):
                file_path = os.path.join(DOWNLOADS_DIR, filename)
                existing = Video.query.filter_by(filename=filename, user_id=current_user.id).first()
                if not existing:
                    file_size = os.path.getsize(file_path) if os.path.exists(file_path) else 0
                    video = Video(
                        url=f'local://{filename}',
                        filename=filename,
                        file_path=file_path,
                        file_size_bytes=file_size,
                        status='ready',
                        user_id=current_user.id
                    )
                    db.session.add(video)
                    synced.append(filename)
        db.session.commit()
    
    return jsonify({'message': f'Synced {len(synced)} videos', 'count': len(synced)})


@app.route('/api/progress/<int:video_id>', methods=['GET'])
@login_required
def api_get_progress(video_id):
    from models import Video
    video = Video.query.get(video_id)
    if video and video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    with progress_lock:
        progress = download_progress.get(video_id)
    if progress:
        return jsonify(progress)
    return jsonify({'percent': 0, 'speed': '', 'eta': '', 'status': 'unknown'})


@app.route('/video/<path:filename>')
@login_required
def serve_video(filename):
    from models import Video
    full_path = os.path.join(DOWNLOADS_DIR, filename)
    video = Video.query.filter_by(file_path=full_path, user_id=current_user.id).first()
    if not video:
        video = Video.query.filter(Video.filename == filename, Video.user_id == current_user.id).first()
    if not video:
        return jsonify({'error': 'Not found'}), 404
    return send_from_directory(DOWNLOADS_DIR, filename)


@app.route('/frames/<path:filepath>')
@login_required
def serve_frames(filepath):
    from models import Video
    folder_name = filepath.split('/')[0] if '/' in filepath else filepath
    video = Video.query.filter(
        Video.title == folder_name,
        Video.user_id == current_user.id
    ).first()
    if not video:
        video = Video.query.filter(
            Video.filename.like(f'%{folder_name}%'),
            Video.user_id == current_user.id
        ).first()
    if not video:
        return jsonify({'error': 'Not found'}), 404
    return send_from_directory(FRAMES_DIR, filepath)


@app.route('/thumbnails/<path:filepath>')
@login_required
def serve_thumbnails(filepath):
    from models import Video
    import re
    match = re.search(r'thumb_(\d+)\.jpg', filepath)
    if not match:
        return jsonify({'error': 'Not found'}), 404
    video_id = int(match.group(1))
    video = Video.query.filter_by(id=video_id, user_id=current_user.id).first()
    if not video:
        return jsonify({'error': 'Not found'}), 404
    return send_from_directory('thumbnails', filepath)


@app.route('/clip_thumbnails/<path:filepath>')
@login_required
def serve_clip_thumbnails(filepath):
    from models import Clip, Video
    import re
    match = re.search(r'clip_thumb_(\d+)\.jpg', filepath)
    if not match:
        return jsonify({'error': 'Not found'}), 404
    clip_id = int(match.group(1))
    clip = Clip.query.get(clip_id)
    if not clip:
        return jsonify({'error': 'Not found'}), 404
    video = Video.query.filter_by(id=clip.video_id, user_id=current_user.id).first()
    if not video:
        return jsonify({'error': 'Not found'}), 404
    return send_from_directory('clip_thumbnails', filepath)


@app.route('/uploads/<path:filename>')
@login_required
def serve_uploads(filename):
    from models import Video, UserAudio
    full_path = os.path.join('uploads', filename)
    video = Video.query.filter_by(file_path=full_path, user_id=current_user.id).first()
    if video:
        return send_from_directory('uploads', filename)
    audio = UserAudio.query.filter(UserAudio.file_path.like(f'%{filename}'), UserAudio.user_id == current_user.id).first()
    if audio:
        return send_from_directory('uploads', filename)
    return jsonify({'error': 'Not found'}), 404


@app.route('/api/videos/<int:video_id>/rename', methods=['POST'])
@require_login
def api_rename_video(video_id):
    from models import Video
    
    video = Video.query.get(video_id)
    if not video:
        return jsonify({'error': 'Video not found'}), 404
    
    if video.user_id != current_user.id:
        return jsonify({'error': 'Not authorized'}), 403
    
    data = request.get_json()
    new_title = data.get('title', '').strip()
    
    if not new_title:
        return jsonify({'error': 'Title is required'}), 400
    
    if len(new_title) > 200:
        return jsonify({'error': 'Title too long (max 200 characters)'}), 400
    
    video.title = new_title
    db.session.commit()
    
    return jsonify({
        'success': True,
        'video_id': video.id,
        'title': video.title
    })


@app.route('/clips/<path:filepath>')
@login_required
def serve_clips(filepath):
    from models import Clip, Video
    
    is_thumbnail = filepath.endswith('_thumb.jpg')
    
    if is_thumbnail:
        video_file = filepath.replace('_thumb.jpg', '.mp4')
        clip = Clip.query.join(Video).filter(
            Clip.file_path.like(f'%{video_file}'),
            Video.user_id == current_user.id
        ).first()
    else:
        clip = Clip.query.join(Video).filter(
            Clip.file_path.like(f'%{filepath}'),
            Video.user_id == current_user.id
        ).first()
    
    if not clip:
        return jsonify({'error': 'Not found'}), 404
    
    # Check multiple possible locations for the file
    possible_paths = [
        os.path.join(CLIPS_DIR, filepath),  # clips/renders/...
        filepath,  # renders/... (direct path from DB)
        os.path.join('.', filepath),  # ./renders/...
    ]
    
    actual_path = None
    serve_dir = None
    serve_file = None
    
    for path in possible_paths:
        if os.path.exists(path):
            # Determine directory and filename for send_from_directory
            serve_dir = os.path.dirname(path)
            serve_file = os.path.basename(path)
            actual_path = path
            break
    
    if not actual_path:
        logging.warning(f"Clip file not found. Tried: {possible_paths}")
        return jsonify({'error': 'File not found'}), 404
    
    return send_from_directory(serve_dir, serve_file)


_caption_styles_cache = None

@app.route('/api/caption-styles', methods=['GET'])
def api_get_caption_styles():
    global _caption_styles_cache
    try:
        if _caption_styles_cache is None:
            from pipeline_workers.caption_styles import CaptionStyleManager
            manager = CaptionStyleManager()
            _caption_styles_cache = manager.list_styles()
        return jsonify({
            'success': True,
            'styles': _caption_styles_cache,
            'count': len(_caption_styles_cache)
        })
    except Exception as e:
        logging.error(f"Failed to get caption styles: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/caption-styles/<style_name>', methods=['GET'])
def api_get_caption_style(style_name):
    try:
        from pipeline_workers.caption_styles import CaptionStyleManager
        manager = CaptionStyleManager()
        style = manager.get_style(style_name)
        if not style:
            return jsonify({'error': 'Style not found'}), 404
        return jsonify({
            'success': True,
            'style': manager.to_dict(style)
        })
    except Exception as e:
        logging.error(f"Failed to get caption style {style_name}: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/caption-styles/<style_name>/preview', methods=['GET'])
def api_get_caption_style_preview(style_name):
    try:
        from pipeline_workers.caption_styles import CaptionStyleManager, get_style_preview_css
        manager = CaptionStyleManager()
        style = manager.get_style(style_name)
        if not style:
            return jsonify({'error': 'Style not found'}), 404
        
        css = get_style_preview_css(style)
        return jsonify({
            'success': True,
            'style_name': style_name,
            'css': css,
            'sample_text': 'This is how your captions will look!'
        })
    except Exception as e:
        logging.error(f"Failed to get caption style preview {style_name}: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/clips/<int:clip_id>/feedback', methods=['POST'])
@require_login
def api_submit_clip_feedback(clip_id):
    from models import Clip, ClipFeedback, Video
    
    clip = Clip.query.get(clip_id)
    if not clip:
        return jsonify({'error': 'Clip not found'}), 404
    
    video = clip.video
    is_owner = video.user_id == current_user.id
    
    if not is_owner:
        return jsonify({'error': 'Not authorized'}), 403
    
    data = request.get_json()
    rating = data.get('rating')
    
    if rating is None or not isinstance(rating, int) or rating < 1 or rating > 5:
        return jsonify({'error': 'Rating must be an integer between 1 and 5'}), 400
    
    perception_snapshot = json.dumps({
        'hook': clip.hook,
        'flow': clip.flow,
        'value': clip.value,
        'trend': clip.trend,
        'visual_engagement': clip.visual_engagement,
        'visual_quality': clip.visual_quality,
        'visual_dynamics': clip.visual_dynamics,
        'visual_score': clip.visual_score,
        'hook_score': clip.hook_score,
        'trend_enhanced': clip.trend_enhanced,
        'best_platform': clip.best_platform
    })
    
    existing = ClipFeedback.query.filter_by(clip_id=clip_id, user_id=current_user.id).first()
    if existing:
        existing.rating = rating
        existing.feedback_type = data.get('feedback_type', 'rating')
        existing.hook_rating = data.get('hook_rating')
        existing.punchline_rating = data.get('punchline_rating')
        existing.flow_rating = data.get('flow_rating')
        existing.visual_rating = data.get('visual_rating')
        existing.would_post = data.get('would_post')
        existing.target_platform = data.get('target_platform')
        existing.notes = data.get('notes')
        existing.hook_score_at_feedback = clip.hook_score
        existing.visual_score_at_feedback = clip.visual_score
        existing.perception_data_at_feedback = perception_snapshot
        feedback = existing
    else:
        feedback = ClipFeedback(
            clip_id=clip_id,
            user_id=current_user.id,
            rating=rating,
            feedback_type=data.get('feedback_type', 'rating'),
            hook_rating=data.get('hook_rating'),
            punchline_rating=data.get('punchline_rating'),
            flow_rating=data.get('flow_rating'),
            visual_rating=data.get('visual_rating'),
            would_post=data.get('would_post'),
            target_platform=data.get('target_platform'),
            notes=data.get('notes'),
            hook_score_at_feedback=clip.hook_score,
            visual_score_at_feedback=clip.visual_score,
            perception_data_at_feedback=perception_snapshot
        )
        db.session.add(feedback)
    
    db.session.commit()
    
    return jsonify({
        'success': True,
        'feedback_id': feedback.id,
        'clip_id': clip_id,
        'rating': rating
    })


@app.route('/api/clips/<int:clip_id>/feedback', methods=['GET'])
@require_login
def api_get_clip_feedback(clip_id):
    from models import Clip, ClipFeedback
    
    clip = Clip.query.get(clip_id)
    if not clip:
        return jsonify({'error': 'Clip not found'}), 404
    
    if clip.video.user_id != current_user.id:
        return jsonify({'error': 'Not authorized'}), 403
    
    feedback = ClipFeedback.query.filter_by(clip_id=clip_id, user_id=current_user.id).first()
    
    if not feedback:
        return jsonify({'has_feedback': False})
    
    return jsonify({
        'has_feedback': True,
        'feedback': {
            'id': feedback.id,
            'rating': feedback.rating,
            'feedback_type': feedback.feedback_type,
            'hook_rating': feedback.hook_rating,
            'punchline_rating': feedback.punchline_rating,
            'flow_rating': feedback.flow_rating,
            'visual_rating': feedback.visual_rating,
            'would_post': feedback.would_post,
            'target_platform': feedback.target_platform,
            'notes': feedback.notes,
            'created_at': feedback.created_at.isoformat() if feedback.created_at else None
        }
    })


@app.route('/api/clips/<int:clip_id>/hook-analysis', methods=['GET'])
@login_required
def api_get_clip_hook_analysis(clip_id):
    from models import Clip, Video
    from pipeline_workers.hook_detector import analyze_clip_hook_punchline
    
    clip = Clip.query.get(clip_id)
    if not clip:
        return jsonify({'error': 'Clip not found'}), 404
    
    video = Video.query.get(clip.video_id)
    if video and video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    transcript = clip.transcript_text or ''
    duration = clip.duration or 0
    
    analysis = analyze_clip_hook_punchline(transcript, duration)
    
    return jsonify({
        'success': True,
        'clip_id': clip_id,
        'analysis': analysis
    })


@app.route('/api/clips/<int:clip_id>/virality-explanation', methods=['GET'])
@login_required
def api_get_clip_virality_explanation(clip_id):
    from models import Clip, Video
    from pipeline_workers.hook_detector import analyze_clip_hook_punchline
    from pipeline_workers.virality_explainer import explain_clip_virality
    
    clip = Clip.query.get(clip_id)
    if not clip:
        return jsonify({'error': 'Clip not found'}), 404
    
    video = Video.query.get(clip.video_id)
    if video and video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    clip_data = {
        'id': clip.id,
        'duration': clip.duration,
        'transcript_text': clip.transcript_text,
        'hook': clip.hook,
        'flow': clip.flow,
        'value': clip.value,
        'trend': clip.trend,
        'visual_engagement': clip.visual_engagement,
        'visual_quality': clip.visual_quality,
        'visual_dynamics': clip.visual_dynamics,
        'visual_score': clip.visual_score,
        'hook_score': clip.hook_score,
        'trend_enhanced': clip.trend_enhanced,
        'best_platform': clip.best_platform
    }
    
    hook_analysis = analyze_clip_hook_punchline(
        clip.transcript_text or '',
        clip.duration or 0
    )
    
    explanation = explain_clip_virality(clip_data, hook_analysis, None)
    
    return jsonify({
        'success': True,
        'clip_id': clip_id,
        'explanation': explanation
    })


@app.route('/api/feedback/stats', methods=['GET'])
@require_login
def api_get_feedback_stats():
    from models import ClipFeedback
    from sqlalchemy import func
    
    total = ClipFeedback.query.filter_by(user_id=current_user.id).count()
    
    avg_rating = db.session.query(func.avg(ClipFeedback.rating)).filter(
        ClipFeedback.user_id == current_user.id
    ).scalar()
    
    avg_hook = db.session.query(func.avg(ClipFeedback.hook_rating)).filter(
        ClipFeedback.user_id == current_user.id,
        ClipFeedback.hook_rating.isnot(None)
    ).scalar()
    
    avg_punchline = db.session.query(func.avg(ClipFeedback.punchline_rating)).filter(
        ClipFeedback.user_id == current_user.id,
        ClipFeedback.punchline_rating.isnot(None)
    ).scalar()
    
    avg_flow = db.session.query(func.avg(ClipFeedback.flow_rating)).filter(
        ClipFeedback.user_id == current_user.id,
        ClipFeedback.flow_rating.isnot(None)
    ).scalar()
    
    avg_visual = db.session.query(func.avg(ClipFeedback.visual_rating)).filter(
        ClipFeedback.user_id == current_user.id,
        ClipFeedback.visual_rating.isnot(None)
    ).scalar()
    
    would_post_count = ClipFeedback.query.filter_by(
        user_id=current_user.id, would_post=True
    ).count()
    
    would_not_post_count = ClipFeedback.query.filter_by(
        user_id=current_user.id, would_post=False
    ).count()
    
    platform_counts = db.session.query(
        ClipFeedback.target_platform, func.count(ClipFeedback.id)
    ).filter(
        ClipFeedback.user_id == current_user.id,
        ClipFeedback.target_platform.isnot(None)
    ).group_by(ClipFeedback.target_platform).all()
    
    rating_distribution = db.session.query(
        ClipFeedback.rating, func.count(ClipFeedback.id)
    ).filter(
        ClipFeedback.user_id == current_user.id
    ).group_by(ClipFeedback.rating).all()
    
    return jsonify({
        'success': True,
        'stats': {
            'total_feedback': total,
            'average_rating': round(avg_rating, 2) if avg_rating else None,
            'dimension_averages': {
                'hook': round(avg_hook, 2) if avg_hook else None,
                'punchline': round(avg_punchline, 2) if avg_punchline else None,
                'flow': round(avg_flow, 2) if avg_flow else None,
                'visual': round(avg_visual, 2) if avg_visual else None
            },
            'would_post_count': would_post_count,
            'would_not_post_count': would_not_post_count,
            'would_post_rate': round(would_post_count / total, 2) if total > 0 else 0,
            'platform_preferences': {p: c for p, c in platform_counts if p},
            'rating_distribution': {str(r): c for r, c in rating_distribution}
        }
    })


@app.route('/api/generate-clips/<int:video_id>', methods=['POST'])
@login_required
@require_generation
def api_generate_clips(video_id):
    from models import Video, User, Clip
    from stripe_service import TIER_LIMITS
    from lifecycle_service import compute_lifecycle_state
    
    if current_user.is_authenticated:
        lifecycle = compute_lifecycle_state(current_user)
        if 'generation_blocked' in lifecycle.get('blocking_flags', []):
            state = lifecycle.get('lifecycle_state', 'unknown')
            if state == 'credits_exhausted':
                return jsonify({'error': 'Credits exhausted. Please purchase more credits or upgrade your plan.'}), 403
            elif state == 'payment_failed':
                return jsonify({'error': 'Payment failed. Please update your payment method to continue.'}), 403
            elif state == 'expired':
                return jsonify({'error': 'Subscription expired. Please reactivate to generate clips.'}), 403
            else:
                return jsonify({'error': 'Generation is currently blocked. Please check your account status.'}), 403
    
    video = Video.query.get(video_id)
    if not video:
        logging.error(f"Video {video_id} not found")
        return jsonify({'error': 'Video not found'}), 404
    
    if video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    logging.info(f"Video {video_id}: status={video.status}, file_path={video.file_path}")
    
    file_exists = video.file_path and os.path.exists(video.file_path)
    logging.info(f"Video {video_id}: file_exists={file_exists}, status_valid={video.status in ['ready', 'analyzed']}")
    
    if video.status not in ['ready', 'analyzed']:
        logging.error(f"Video {video_id} status not ready: {video.status}")
        return jsonify({'error': f'Video not ready for clip generation. Current status: {video.status}'}), 400
    
    if not video.file_path or not os.path.exists(video.file_path):
        logging.error(f"Video {video_id} file not found: {video.file_path}, exists={os.path.exists(video.file_path) if video.file_path else 'no path'}")
        return jsonify({'error': 'Video file not found'}), 404
    
    logging.info(f"Video {video_id}: Passed all validation checks, parsing request data...")
    
    try:
        data = request.get_json(silent=True) or {}
    except Exception as e:
        logging.error(f"Video {video_id}: JSON parse error: {e}")
        data = {}
    
    logging.info(f"Video {video_id}: Request data parsed: {data}, user authenticated: {current_user.is_authenticated}")
    
    # Get video duration for auto clip count calculation
    video_duration = video.duration or 0
    if not video_duration and video.file_path and os.path.exists(video.file_path):
        try:
            result = run_ffmpeg(
                ['ffprobe', '-v', 'error', '-show_entries', 'format=duration', 
                 '-of', 'default=noprint_wrappers=1:nokey=1', video.file_path],
                timeout=10, context="get video duration for clip generation"
            )
            video_duration = float(result.stdout.strip()) if result.stdout.strip() else 0
        except Exception as e:
            logging.warning(f"Could not get video duration: {e}")
            video_duration = 1800  # Default to 30 min if unknown
    
    # Get tier limits
    tier = 'free'
    clips_per_video_limit = 3
    if current_user.is_authenticated:
        user = User.query.get(current_user.id)
        tier = user.subscription_tier or 'free'
        limits = TIER_LIMITS.get(tier, TIER_LIMITS['free'])
        clips_per_video_limit = limits.get('clips_per_video', 3)
    
    # AUTO-CALCULATE optimal clip count based on video duration (like Opus.pro)
    # User can override with fewer clips, but not more than tier allows
    from clip_generator import ClipGenerator
    generator = ClipGenerator()
    auto_clip_count = generator.calculate_optimal_clip_count(video_duration, clips_per_video_limit)
    
    # User can request specific number, but cap at auto-calculated optimal
    requested_clips = data.get('num_clips')
    if requested_clips and requested_clips > 0:
        num_clips = min(requested_clips, auto_clip_count)
    else:
        num_clips = auto_clip_count  # Auto mode - find as many as quality allows
    
    logging.info(f"Video {video_id}: duration={video_duration}s, auto_clips={auto_clip_count}, tier_limit={clips_per_video_limit}, final={num_clips}")
    
    add_captions = data.get('add_captions', True)
    aspect_ratio = data.get('aspect_ratio', 'original')
    caption_style = data.get('caption_style', 'modern')
    caption_size = data.get('caption_size', 48)
    animated_captions = data.get('animated_captions', True)
    search_topic = data.get('search_topic', None)
    remove_fillers = data.get('remove_fillers', False)
    language = data.get('language', 'auto')
    
    # Abuse prevention - enforce tier limits
    if current_user.is_authenticated:
        user = User.query.get(current_user.id)
        
        # Check if user has exceeded their monthly credits (null-safe)
        credits_used = user.credits_used or 0
        credits_limit = user.credits_limit or 60
        if credits_used >= credits_limit:
            return jsonify({
                'error': f'You have used all your {credits_limit} credits this month. Please upgrade to continue.',
                'upgrade_required': True
            }), 403
        
        # Check existing clips for this video
        existing_clips = Clip.query.filter_by(video_id=video_id).count()
        
        # -1 means unlimited for Pro/Agency tiers
        if clips_per_video_limit != -1:
            if existing_clips >= clips_per_video_limit:
                return jsonify({
                    'error': f'{tier.capitalize()} accounts are limited to {clips_per_video_limit} clips per video. Upgrade for more clips.',
                    'upgrade_required': True,
                    'clips_limit': clips_per_video_limit,
                    'existing_clips': existing_clips
                }), 403
            # Reduce num_clips by existing clips if any
            num_clips = min(num_clips, clips_per_video_limit - existing_clips)
    
    user_id = current_user.id if current_user.is_authenticated else None
    
    add_watermark = True
    if user_id:
        user = User.query.get(user_id)
        if user:
            tier = user.subscription_tier or 'free'
            add_watermark = (tier == 'free')
    
    from models import ClipGenerationJob
    job = ClipGenerationJob(
        video_id=video_id,
        status='starting',
        current_step='initializing',
        progress_percent=0,
        message='Starting clip generation...',
        started_at=datetime.now()
    )
    db.session.add(job)
    db.session.commit()
    
    use_new_pipeline = data.get('use_pipeline', True)
    
    from job_queue import get_job_queue
    job_queue = get_job_queue()
    
    rq_job_id = None
    if job_queue.enabled and use_new_pipeline:
        try:
            rq_job_id = job_queue.enqueue_clip_generation(
                video_id=video_id,
                video_path=video.file_path,
                num_clips=num_clips,
                add_captions=add_captions,
                caption_style=caption_style,
                aspect_ratio=aspect_ratio,
                user_id=user_id,
                job_id=job.id,
                apply_watermark=add_watermark
            )
        except Exception as e:
            logging.error(f"Failed to enqueue job, falling back to thread: {e}")
            rq_job_id = None
    
    if rq_job_id:
        job.rq_job_id = rq_job_id
        db.session.commit()
        return jsonify({
            'message': 'AI clip pipeline queued for background processing',
            'video_id': video_id,
            'job_id': job.id,
            'rq_job_id': rq_job_id,
            'pipeline_version': 'v2-queued'
        })
    
    if use_new_pipeline:
        thread = threading.Thread(
            target=generate_clips_pipeline, 
            args=(video_id, video.file_path, num_clips, add_captions,
                  aspect_ratio, caption_style, caption_size, animated_captions, search_topic, 
                  remove_fillers, language, user_id, add_watermark, job.id)
        )
    else:
        thread = threading.Thread(
            target=generate_clips_task, 
            args=(video_id, video.file_path, num_clips, add_captions,
                  aspect_ratio, caption_style, animated_captions, search_topic, 
                  remove_fillers, language, user_id, add_watermark)
        )
    thread.start()
    
    return jsonify({
        'message': 'AI clip pipeline started' if use_new_pipeline else 'Clip generation started', 
        'video_id': video_id,
        'job_id': job.id,
        'pipeline_version': 'v2' if use_new_pipeline else 'v1'
    })


@app.route('/api/clips/<int:video_id>', methods=['GET'])
@login_required
def api_get_clips(video_id):
    from models import Clip, Video
    
    video = Video.query.get(video_id)
    if video and video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    clips = Clip.query.filter_by(video_id=video_id).order_by(Clip.hook_score.desc().nullslast(), Clip.clip_number).all()
    result = []
    for rank, c in enumerate(clips, 1):
        result.append({
            'id': c.id,
            'video_id': c.video_id,
            'clip_number': c.clip_number,
            'rank': rank,
            'title': getattr(c, 'title', None) or f"Clip {c.clip_number}",
            'theme': getattr(c, 'theme', None) or 'general',
            'hook_line': getattr(c, 'hook_line', None) or '',
            'reasons': json.loads(getattr(c, 'reasons', '[]') or '[]') if getattr(c, 'reasons', None) else [],
            'platform_fit': json.loads(getattr(c, 'platform_fit', '{}') or '{}') if getattr(c, 'platform_fit', None) else {},
            'file_path': c.file_path,
            'start_time': c.start_time,
            'end_time': c.end_time,
            'duration': c.duration,
            'transcript_text': c.transcript_text,
            'hook_score': c.hook_score,
            'viral_score': c.hook_score,
            'reason': c.reason,
            'status': c.status,
            'hook': getattr(c, 'hook', None),
            'flow': getattr(c, 'flow', None),
            'value': getattr(c, 'value', None),
            'trend': getattr(c, 'trend', None),
            'visual_engagement': getattr(c, 'visual_engagement', None),
            'visual_quality': getattr(c, 'visual_quality', None),
            'visual_dynamics': getattr(c, 'visual_dynamics', None),
            'visual_score': getattr(c, 'visual_score', None),
            'visual_notes': getattr(c, 'visual_notes', None),
            'trend_enhanced': getattr(c, 'trend_enhanced', None),
            'best_platform': getattr(c, 'best_platform', None),
            'trend_matches': getattr(c, 'trend_matches', None),
            'trend_opportunities': getattr(c, 'trend_opportunities', None),
            'created_at': c.created_at.isoformat() if c.created_at else None
        })
    return jsonify(result)


@app.route('/api/clips', methods=['GET'])
@login_required
def api_get_all_clips():
    from models import Clip, Video
    
    user_video_ids = [v.id for v in Video.query.filter_by(user_id=current_user.id).all()]
    clips = Clip.query.filter(Clip.video_id.in_(user_video_ids)).order_by(Clip.hook_score.desc().nullslast(), Clip.created_at.desc()).all()
    result = []
    for rank, c in enumerate(clips, 1):
        file_exists = c.file_path and os.path.exists(c.file_path)
        
        thumbnail_url = None
        thumbnail_path = getattr(c, 'thumbnail_path', None)
        if thumbnail_path and os.path.exists(thumbnail_path):
            if thumbnail_path.startswith('renders/'):
                thumbnail_url = f'/clips/{thumbnail_path}'
            elif thumbnail_path.startswith('clips/'):
                thumbnail_url = f'/{thumbnail_path}'
            else:
                thumbnail_url = f'/clip_thumbnails/{os.path.basename(thumbnail_path)}'
        
        clip_title = getattr(c, 'title', None)
        if not clip_title or clip_title.lower().startswith('clip '):
            hook_line = getattr(c, 'hook_line', None)
            if hook_line and len(hook_line) > 10:
                clip_title = hook_line[:60].rstrip('.,!? ') + ('...' if len(hook_line) > 60 else '')
            else:
                clip_title = f"Clip {c.clip_number}"
        
        result.append({
            'id': c.id,
            'video_id': c.video_id,
            'clip_number': c.clip_number,
            'rank': rank,
            'title': clip_title,
            'theme': getattr(c, 'theme', None) or 'general',
            'hook_line': getattr(c, 'hook_line', None) or '',
            'reasons': json.loads(getattr(c, 'reasons', '[]') or '[]') if getattr(c, 'reasons', None) else [],
            'platform_fit': json.loads(getattr(c, 'platform_fit', '{}') or '{}') if getattr(c, 'platform_fit', None) else {},
            'file_path': c.file_path,
            'file_exists': file_exists,
            'thumbnail_url': thumbnail_url,
            'start_time': c.start_time,
            'end_time': c.end_time,
            'duration': c.duration,
            'transcript_text': c.transcript_text,
            'hook_score': c.hook_score,
            'viral_score': c.hook_score,
            'reason': c.reason,
            'status': c.status,
            'aspect_ratio': c.aspect_ratio if hasattr(c, 'aspect_ratio') else 'original',
            'caption_style': c.caption_style if hasattr(c, 'caption_style') else 'modern',
            'hook': getattr(c, 'hook', None),
            'flow': getattr(c, 'flow', None),
            'value': getattr(c, 'value', None),
            'trend': getattr(c, 'trend', None),
            'visual_engagement': getattr(c, 'visual_engagement', None),
            'visual_quality': getattr(c, 'visual_quality', None),
            'visual_dynamics': getattr(c, 'visual_dynamics', None),
            'visual_score': getattr(c, 'visual_score', None),
            'visual_notes': getattr(c, 'visual_notes', None),
            'trend_enhanced': getattr(c, 'trend_enhanced', None),
            'best_platform': getattr(c, 'best_platform', None),
            'trend_matches': getattr(c, 'trend_matches', None),
            'trend_opportunities': getattr(c, 'trend_opportunities', None),
            'created_at': c.created_at.isoformat() if c.created_at else None
        })
    return jsonify(result)


@app.route('/api/clips/<int:clip_id>/thumbnail', methods=['POST'])
@login_required
def api_generate_clip_thumbnail(clip_id):
    """Generate thumbnail for a specific clip on-demand"""
    from models import Clip, Video
    import video_utils
    
    clip = Clip.query.get_or_404(clip_id)
    
    video = Video.query.get(clip.video_id)
    if video and video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    if clip.thumbnail_path and os.path.exists(clip.thumbnail_path):
        return jsonify({
            'success': True,
            'thumbnail_url': f'/clip_thumbnails/{os.path.basename(clip.thumbnail_path)}'
        })
    
    if not clip.file_path or not os.path.exists(clip.file_path):
        return jsonify({'error': 'Clip file not found'}), 404
    
    thumb_path = video_utils.generate_clip_thumbnail(clip.file_path, clip.id)
    if thumb_path:
        clip.thumbnail_path = thumb_path
        db.session.commit()
        return jsonify({
            'success': True,
            'thumbnail_url': f'/clip_thumbnails/{os.path.basename(thumb_path)}'
        })
    
    return jsonify({'error': 'Failed to generate thumbnail'}), 500


@app.route('/api/clip-progress/<int:video_id>', methods=['GET'])
def api_get_clip_progress(video_id):
    from models import ClipGenerationJob, Clip
    
    # Check cache first (2 second TTL for polling endpoint)
    cache_key = f"clip_progress:{video_id}"
    cached = api_cache.get(cache_key)
    if cached:
        return jsonify(cached)
    
    with progress_lock:
        progress = clip_generation_progress.get(video_id)
    
    job = ClipGenerationJob.query.filter_by(video_id=video_id).order_by(ClipGenerationJob.id.desc()).first()
    
    if job:
        job_status = job.status
        clips_count = Clip.query.filter_by(video_id=video_id).count()
        
        # Auto-close stale jobs: if clips exist and job seems stuck in early stages
        stale_statuses = ['starting', 'queued', 'pipeline_init', 'classification']
        if clips_count > 0 and job_status in stale_statuses:
            from datetime import datetime, timedelta
            # Auto-close if stale (more than 5 minutes old with no activity)
            if job.started_at and datetime.utcnow() - job.started_at > timedelta(minutes=5):
                job.status = 'completed'
                job.progress_percent = 100
                job.message = 'Clips ready'
                job.completed_at = datetime.utcnow()
                job.clips_completed = clips_count
                try:
                    db.session.commit()
                    api_cache.delete(cache_key)  # Invalidate cache
                except:
                    db.session.rollback()
                job_status = 'completed'
        
        error_msg = None
        if job_status in ('error', 'failed'):
            error_msg = job.error_message or job.message
            if error_msg and 'Cannot open video' in error_msg:
                error_msg = 'Video file not found. Please re-upload your video and try again.'
        
        result = {
            'status': job_status,
            'message': job.message or '',
            'error': error_msg,
            'progress': 100 if job_status == 'completed' else (job.progress_percent or 0),
            'current_step': job.current_step,
            'current_stage': job.current_step,
            'total_clips': clips_count or job.total_clips_estimate or 0,
            'clips_completed': clips_count or job.clips_completed or 0,
            'credits_burned': job.consumed_credits or 0.0,
            'candidates_found': 0,
            'candidates_selected': job.clips_completed or 0,
            'started_at': job.started_at.isoformat() if job.started_at else None,
            'completed_at': job.completed_at.isoformat() if job.completed_at else None
        }
        # Cache for 2 seconds (polling interval is 2-3s)
        api_cache.set(cache_key, result, ttl=2)
        return jsonify(result)
    
    if progress:
        api_cache.set(cache_key, progress, ttl=2)
        return jsonify(progress)
    
    idle_result = {'status': 'idle', 'message': '', 'progress': 0, 'total_clips': 0, 'clips_completed': 0, 'credits_burned': 0.0}
    api_cache.set(cache_key, idle_result, ttl=2)
    return jsonify(idle_result)


@app.route('/api/clip-progress-stream/<int:job_id>')
def api_clip_progress_stream(job_id):
    """SSE endpoint for real-time clip generation progress"""
    from progress_events import progress_emitter
    from flask import Response
    
    def generate():
        state = progress_emitter.get_full_state(job_id)
        if state:
            yield f"data: {json.dumps({'event_type': 'initial_state', 'data': state})}\n\n"
        
        q = progress_emitter.subscribe(job_id)
        try:
            while True:
                try:
                    event = q.get(timeout=30)
                    yield f"data: {json.dumps(event)}\n\n"
                    
                    if event.get('event_type') in ('job_completed', 'job_failed'):
                        break
                except:
                    yield f"data: {json.dumps({'event_type': 'heartbeat'})}\n\n"
        finally:
            progress_emitter.unsubscribe(job_id, q)
    
    return Response(generate(), mimetype='text/event-stream',
                    headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})


@app.route('/api/clip-progress-staged/<int:video_id>', methods=['GET'])
def api_get_clip_progress_staged(video_id):
    """Get detailed staged progress for clip generation"""
    from models import ClipGenerationJob
    from progress_events import progress_emitter, STAGE_WEIGHTS, STAGE_LABELS, STAGE_ORDER
    
    job = ClipGenerationJob.query.filter_by(video_id=video_id).order_by(ClipGenerationJob.id.desc()).first()
    
    if not job:
        return jsonify({'status': 'idle', 'stages': {}})
    
    state = progress_emitter.get_full_state(job.id)
    
    if state:
        return jsonify(state)
    
    stages = {}
    for stage in STAGE_ORDER:
        stages[stage] = {
            'stage': stage,
            'label': STAGE_LABELS.get(stage, stage),
            'status': 'queued',
            'progress_percent': 0,
            'message': ''
        }
    
    current_step = job.current_step or ''
    progress = job.progress_percent or 0
    
    step_to_stage = {
        'audio_extraction': 'ingest',
        'whisper': 'transcript',
        'filler_removal': 'transcript',
        'transcribing': 'transcript',
        'timeline': 'transcript',
        'concepts': 'scene_detect',
        'candidates': 'candidates',
        'classification': 'scoring',
        'ranking': 'scoring',
        'rendering': 'rendering',
        'packaging': 'subtitles'
    }
    
    current_stage = step_to_stage.get(current_step, 'ingest')
    stage_index = STAGE_ORDER.index(current_stage) if current_stage in STAGE_ORDER else 0
    
    for i, stage in enumerate(STAGE_ORDER):
        if i < stage_index:
            stages[stage]['status'] = 'done'
            stages[stage]['progress_percent'] = 100
        elif i == stage_index:
            stages[stage]['status'] = 'running'
            stages[stage]['progress_percent'] = min(99, (progress - sum(STAGE_WEIGHTS[s] for s in STAGE_ORDER[:i])) * 100 / STAGE_WEIGHTS[stage]) if STAGE_WEIGHTS[stage] > 0 else 0
            stages[stage]['message'] = job.message or ''
    
    return jsonify({
        'job_id': job.id,
        'video_id': video_id,
        'status': job.status,
        'overall_percent': progress,
        'stages': stages,
        'credits': {
            'reserved': round(job.reserved_credits or 0, 2),
            'burned': round(job.consumed_credits or 0, 2),
            'remaining': round((job.reserved_credits or 0) - (job.consumed_credits or 0), 2)
        },
        'clips_found': job.total_clips_estimate or 0,
        'clips_rendered': job.clips_completed or 0,
        'message': job.message,
        'error_message': job.error_message if hasattr(job, 'error_message') else None,
        'started_at': job.started_at.isoformat() if job.started_at else None
    })


@app.route('/api/pipeline/recover/<int:video_id>', methods=['POST'])
@login_required
def api_recover_orphaned_clips(video_id):
    """
    Recover orphaned clips for a video.
    Finds rendered clips on disk that aren't in the database and saves them.
    """
    from models import Video
    from pipeline_recovery import PipelineRecoveryService
    
    video = Video.query.get_or_404(video_id)
    
    if video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    recovery_service = PipelineRecoveryService(app, db)
    result = recovery_service.recover_orphaned_clips(video_id)
    
    return jsonify(result)


@app.route('/api/pipeline/resume/<int:video_id>', methods=['POST'])
@login_required
def api_resume_pipeline(video_id):
    """
    Resume an interrupted pipeline from its last checkpoint.
    """
    from models import Video, ClipGenerationJob
    from pipeline_recovery import PipelineRecoveryService
    
    video = Video.query.get_or_404(video_id)
    
    if video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    recovery_service = PipelineRecoveryService(app, db)
    can_resume, resume_stage = recovery_service.can_resume(video_id)
    
    if not can_resume:
        return jsonify({
            'success': False,
            'message': resume_stage,
            'can_resume': False
        })
    
    last_job = ClipGenerationJob.query.filter_by(video_id=video_id).order_by(
        ClipGenerationJob.id.desc()
    ).first()
    
    num_clips = last_job.total_clips_estimate if last_job else 10
    
    from threading import Thread
    
    job = ClipGenerationJob(
        video_id=video_id,
        user_id=current_user.id,
        status='resuming',
        current_step=resume_stage,
        message=f'Resuming from {resume_stage}...',
        total_clips_estimate=num_clips
    )
    db.session.add(job)
    db.session.commit()
    
    thread = Thread(target=generate_clips_pipeline, args=(
        video_id,
        video.file_path,
        num_clips,
        True,
        'original',
        'modern',
        48,
        True,
        None,
        False,
        'auto',
        current_user.id,
        False,
        job.id
    ))
    thread.daemon = True
    thread.start()
    
    return jsonify({
        'success': True,
        'job_id': job.id,
        'resume_from': resume_stage,
        'message': f'Pipeline resuming from {resume_stage}'
    })


@app.route('/api/pipeline/checkpoint/<int:video_id>', methods=['GET'])
def api_get_pipeline_checkpoint(video_id):
    """
    Get the current checkpoint status for a video's pipeline.
    """
    from pipeline_recovery import PipelineRecoveryService
    
    recovery_service = PipelineRecoveryService(app, db)
    checkpoint = recovery_service.get_checkpoint(video_id)
    can_resume, resume_info = recovery_service.can_resume(video_id)
    
    return jsonify({
        'video_id': video_id,
        'checkpoint': checkpoint,
        'can_resume': can_resume,
        'resume_info': resume_info
    })


@app.route('/api/pipeline/scan-orphans', methods=['POST'])
@login_required
def api_scan_all_orphans():
    """
    Admin endpoint to scan all videos for orphaned clips.
    Only available to admin users.
    """
    if not getattr(current_user, 'is_admin', False):
        return jsonify({'error': 'Admin access required'}), 403
    
    from pipeline_recovery import PipelineRecoveryService
    
    recovery_service = PipelineRecoveryService(app, db)
    result = recovery_service.run_recovery_scan()
    
    return jsonify(result)


@app.route('/api/clip/<int:clip_id>/reasons', methods=['GET'])
def api_get_clip_reasons(clip_id):
    """Get human-readable reasons why a clip was chosen"""
    from models import Clip
    from progress_events import generate_clip_reasons
    
    clip = Clip.query.get_or_404(clip_id)
    
    clip_data = {
        'score': clip.score,
        'hook_score': getattr(clip, 'hook', 0) or 0,
        'payoff_score': getattr(clip, 'value', 0) or 0,
        'clarity_score': getattr(clip, 'flow', 0) or 0,
        'visual_score': getattr(clip, 'visual_score', 0) or 0,
        'emotion_score': getattr(clip, 'trend', 0) or 0,
        'duration': clip.duration or 0,
        'total_score': clip.score or 0
    }
    
    reasons = generate_clip_reasons(clip_data)
    
    return jsonify({
        'clip_id': clip_id,
        'reasons': reasons,
        'total_score': round(clip.score or 0, 2)
    })


@app.route('/api/estimate-cost/<int:video_id>', methods=['GET'])
def api_estimate_cost(video_id):
    """Estimate credit cost for clip generation before running"""
    from models import Video
    from budget_service import StageCostEstimator
    
    video = Video.query.get_or_404(video_id)
    
    num_clips = request.args.get('clips', 10, type=int)
    diarization = request.args.get('diarization', 'true') == 'true'
    ocr = request.args.get('ocr', 'false') == 'true'
    
    estimator = StageCostEstimator()
    
    duration_minutes = (video.duration or 600) / 60.0
    
    total, breakdown = estimator.estimate_total(duration_minutes, num_clips)
    
    modifiers = []
    if diarization:
        modifiers.append({'name': 'Speaker Detection', 'cost': round(duration_minutes * 0.05, 2)})
        total += duration_minutes * 0.05
    if ocr:
        modifiers.append({'name': 'Text Recognition (OCR)', 'cost': round(duration_minutes * 0.03, 2)})
        total += duration_minutes * 0.03
    
    return jsonify({
        'estimated_credits': round(total, 2),
        'breakdown': breakdown,
        'modifiers': modifiers,
        'factors': {
            'video_length': f"{duration_minutes:.1f} minutes",
            'num_clips': num_clips,
            'diarization': diarization,
            'ocr': ocr
        },
        'note': 'Actual usage may be slightly lower if processing completes early'
    })


@app.route('/api/trends', methods=['GET'])
def api_get_trends():
    """Get current viral content trends for the dashboard."""
    try:
        from trend_service import trend_service
        trends = trend_service.get_current_trends()
        return jsonify({
            'status': 'success',
            'trends': trends
        })
    except Exception as e:
        return jsonify({
            'status': 'error',
            'message': str(e)
        }), 500


@app.route('/api/clips/<int:clip_id>', methods=['DELETE'])
@login_required
def api_delete_clip(clip_id):
    from models import Clip, Video
    clip = Clip.query.get(clip_id)
    if not clip:
        return jsonify({'error': 'Clip not found'}), 404
    
    video = Video.query.get(clip.video_id)
    if video and video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    if clip.file_path and os.path.exists(clip.file_path):
        try:
            os.remove(clip.file_path)
        except Exception:
            pass
    db.session.delete(clip)
    db.session.commit()
    return jsonify({'message': 'Clip deleted'})


@app.route('/editor/<int:clip_id>')
@login_required
def clip_editor(clip_id):
    from models import Clip, Video, User
    from stripe_service import get_tier_features, normalize_tier
    
    clip = Clip.query.get_or_404(clip_id)
    video = Video.query.get(clip.video_id)
    
    if video and video.user_id != current_user.id:
        return redirect(url_for('dashboard'))
    
    clip_file_exists = clip.file_path and os.path.exists(clip.file_path)
    video_file_exists = video and video.file_path and os.path.exists(video.file_path)
    
    user = User.query.get(current_user.id)
    user_tier = normalize_tier(user.subscription_tier) if user else 'free'
    tier_features = get_tier_features(user_tier)
    
    return render_template('editor.html', clip=clip, video=video, 
                          clip_file_exists=clip_file_exists,
                          video_file_exists=video_file_exists,
                          user_tier=user_tier,
                          tier_features=tier_features)


@app.route('/api/clips/<int:clip_id>', methods=['PUT'])
@login_required
def api_update_clip(clip_id):
    from models import Clip, Video
    clip = Clip.query.get_or_404(clip_id)
    video = Video.query.get(clip.video_id)
    
    if video and video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    data = request.get_json()
    
    if 'transcript_text' in data:
        clip.transcript_text = data['transcript_text']
    if 'start_time' in data:
        clip.start_time = float(data['start_time'])
    if 'end_time' in data:
        clip.end_time = float(data['end_time'])
    
    # Recalculate duration whenever start or end time changes
    if 'start_time' in data or 'end_time' in data:
        if clip.start_time is not None and clip.end_time is not None:
            clip.duration = clip.end_time - clip.start_time
    
    if 'caption_style' in data:
        clip.caption_style = data['caption_style']
    if 'aspect_ratio' in data:
        clip.aspect_ratio = data['aspect_ratio']
    if 'animated_captions' in data:
        clip.animated_captions = bool(data['animated_captions'])
    
    db.session.commit()
    
    return jsonify({
        'success': True,
        'clip': {
            'id': clip.id,
            'transcript_text': clip.transcript_text,
            'start_time': clip.start_time,
            'end_time': clip.end_time,
            'duration': clip.duration,
            'caption_style': clip.caption_style,
            'aspect_ratio': clip.aspect_ratio,
            'animated_captions': clip.animated_captions
        }
    })


@app.route('/api/clips/<int:clip_id>/regenerate', methods=['POST'])
@login_required
def api_regenerate_clip(clip_id):
    from models import Clip, Video
    from clip_generator import ClipGenerator
    from tier_service import TIER_LIMITS
    
    clip = Clip.query.get_or_404(clip_id)
    video = Video.query.get(clip.video_id)
    
    if video and video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    data = request.get_json() or {}
    caption_style = data.get('caption_style', clip.caption_style or 'modern')
    animated_captions = data.get('animated_captions', clip.animated_captions if clip.animated_captions is not None else True)
    aspect_ratio = data.get('aspect_ratio', clip.aspect_ratio or 'original')
    logo_position = data.get('logo_position', clip.logo_position or 'bottom-right')
    voice_id = data.get('voice_id')
    
    video_path = video.file_path if video else None
    if not video_path or not os.path.exists(video_path):
        return jsonify({'error': 'Source video not found'}), 404
    
    user_tier = current_user.subscription_tier or 'free'
    tier_config = TIER_LIMITS.get(user_tier, TIER_LIMITS['free'])
    add_watermark = tier_config.get('watermark', True)
    
    custom_logo_path = None
    if hasattr(current_user, 'custom_logo_path') and current_user.custom_logo_path:
        if os.path.exists(current_user.custom_logo_path):
            custom_logo_path = current_user.custom_logo_path
    
    try:
        generator = ClipGenerator()
        
        transcript = None
        if clip.transcript_text:
            words_list = clip.transcript_text.split()
            clip_duration = clip.end_time - clip.start_time
            word_duration = clip_duration / max(len(words_list), 1)
            
            timed_words = []
            current_time = clip.start_time
            for word in words_list:
                word_end = current_time + word_duration
                timed_words.append({
                    'word': word,
                    'start': current_time,
                    'end': word_end
                })
                current_time = word_end
            
            transcript = {
                'text': clip.transcript_text,
                'words': timed_words
            }
        
        class ClipData:
            def __init__(self, start, end, text):
                self.start_time = start
                self.end_time = end
                self.transcript = text
        
        clip_data = ClipData(clip.start_time, clip.end_time, clip.transcript_text)
        
        old_file_path = clip.file_path
        
        add_captions = data.get('add_captions', True) if 'add_captions' in data else bool(transcript)
        
        import uuid
        unique_id = uuid.uuid4().hex[:8]
        new_path = generator.extract_clip(
            video_path=video_path,
            clip=clip_data,
            output_name=f"clip_{clip.id}_{int(clip.start_time)}_{int(clip.end_time)}_{unique_id}",
            add_captions=add_captions,
            transcript=transcript,
            aspect_ratio=aspect_ratio,
            caption_style=caption_style,
            animated_captions=animated_captions,
            add_watermark=add_watermark,
            custom_logo_path=custom_logo_path,
            logo_position=logo_position
        )
        
        if not new_path or not os.path.exists(new_path):
            return jsonify({'error': 'Failed to generate clip file'}), 500
        
        file_size = os.path.getsize(new_path)
        if file_size < 1000:
            if os.path.exists(new_path):
                os.remove(new_path)
            return jsonify({'error': 'Generated clip file is too small, regeneration may have failed'}), 500
        
        if old_file_path and os.path.exists(old_file_path) and old_file_path != new_path:
            try:
                os.remove(old_file_path)
            except Exception:
                pass
        
        clip.file_path = new_path
        clip.caption_style = caption_style
        clip.aspect_ratio = aspect_ratio
        clip.animated_captions = animated_captions
        clip.logo_position = logo_position
        clip.status = 'completed'
        
        voiceover_url = None
        if voice_id and clip.transcript_text:
            import elevenlabs_service
            os.makedirs('voiceovers', exist_ok=True)
            voiceover_filename = f"voiceover_clip_{clip.id}.mp3"
            voiceover_path = os.path.join('voiceovers', voiceover_filename)
            
            result = elevenlabs_service.text_to_speech(
                clip.transcript_text, 
                voice_id=voice_id, 
                output_path=voiceover_path
            )
            
            if result.get('success'):
                clip.voiceover_path = voiceover_path
                voiceover_url = f'/voiceovers/{voiceover_filename}'
        
        db.session.commit()
        
        return jsonify({
            'success': True,
            'clip': {
                'id': clip.id,
                'file_path': new_path,
                'filepath': os.path.basename(new_path) if new_path else None,
                'voiceover_url': voiceover_url
            }
        })
        
    except Exception as e:
        import traceback
        error_msg = str(e)
        print(f"ERROR regenerating clip {clip_id}: {error_msg}")
        print(traceback.format_exc())
        db.session.rollback()
        return jsonify({'error': error_msg or 'Unknown error during clip regeneration'}), 500


@app.route('/api/clips/<int:clip_id>/apply-logo', methods=['POST'])
@login_required
def api_apply_logo(clip_id):
    """Quick logo overlay - doesn't regenerate captions or clip content."""
    from models import Clip, Video
    import subprocess
    import tempfile
    
    clip = Clip.query.get_or_404(clip_id)
    video = Video.query.get(clip.video_id)
    
    if video and video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    if not clip.file_path or not os.path.exists(clip.file_path):
        return jsonify({'error': 'Clip file not found'}), 404
    
    custom_logo_path = None
    if hasattr(current_user, 'custom_logo_path') and current_user.custom_logo_path:
        if os.path.exists(current_user.custom_logo_path):
            custom_logo_path = current_user.custom_logo_path
    
    if not custom_logo_path:
        return jsonify({'error': 'No custom logo uploaded'}), 400
    
    data = request.get_json() or {}
    logo_position = data.get('logo_position', 'bottom-right')
    logo_size = data.get('logo_size', 'medium')
    use_edit_stack = data.get('use_edit_stack', False)
    
    if use_edit_stack:
        from services.edit_stack_service import edit_stack_service
        
        params = {
            'logo_path': custom_logo_path,
            'position': logo_position,
            'size': logo_size
        }
        success, message, edit_id = edit_stack_service.add_edit(clip_id, 'logo', params)
        
        if success:
            return jsonify({
                'success': True,
                'message': message,
                'edit_id': edit_id,
                'edits': edit_stack_service.get_edit_stack(clip_id),
                'non_destructive': True
            })
        else:
            return jsonify({'error': message}), 400
    
    size_multipliers = {
        'small': 0.08,
        'medium': 0.15,
        'large': 0.25
    }
    size_mult = size_multipliers.get(logo_size, 0.15)
    
    if logo_position == 'top-left':
        overlay_coords = "20:20"
    elif logo_position == 'top-right':
        overlay_coords = "W-w-20:20"
    elif logo_position == 'bottom-left':
        overlay_coords = "20:H-h-20"
    else:
        overlay_coords = "W-w-20:H-h-20"
    
    try:
        import uuid
        
        probe_cmd = ["ffprobe", "-v", "error", "-select_streams", "v:0",
                     "-show_entries", "stream=width,height", "-of", "csv=p=0", clip.file_path]
        probe_result = run_ffmpeg(probe_cmd, timeout=30, context="get clip dimensions for logo")
        
        frame_width, frame_height = 1920, 1080
        if probe_result.returncode == 0 and probe_result.stdout.strip():
            try:
                dims = probe_result.stdout.strip().split(',')
                frame_width = int(dims[0])
                frame_height = int(dims[1])
            except:
                pass
        
        logo_scale = max(60, int(min(frame_width, frame_height) * size_mult))
        
        os.makedirs("/tmp/frenzy_output", exist_ok=True)
        temp_output = f"/tmp/frenzy_output/logo_{uuid.uuid4().hex}.mp4"
        
        filter_complex = f"[1:v]scale={logo_scale}:-1,format=rgba,colorchannelmixer=aa=0.8[logo];[0:v][logo]overlay={overlay_coords}[out]"
        
        cmd = [
            "ffmpeg", "-y",
            "-i", clip.file_path,
            "-i", custom_logo_path,
            "-filter_complex", filter_complex,
            "-map", "[out]", "-map", "0:a?",
            "-c:v", "libx264", "-preset", "fast", "-crf", "22",
            "-c:a", "copy",
            "-movflags", "+faststart",
            temp_output
        ]
        
        result = run_ffmpeg(cmd, timeout=120, context="apply logo to clip in routes")
        
        if result.returncode != 0:
            if os.path.exists(temp_output):
                os.remove(temp_output)
            print(f"FFmpeg error: {result.stderr[-500:]}")
            return jsonify({'error': 'Failed to apply logo'}), 500
        
        if not os.path.exists(temp_output) or os.path.getsize(temp_output) < 1000:
            if os.path.exists(temp_output):
                os.remove(temp_output)
            return jsonify({'error': 'Output file is invalid'}), 500
        
        unique_id = uuid.uuid4().hex[:8]
        base_name = os.path.splitext(os.path.basename(clip.file_path))[0]
        new_filename = f"{base_name}_logo_{unique_id}.mp4"
        new_path = os.path.join(os.path.dirname(clip.file_path), new_filename)
        
        import shutil
        shutil.move(temp_output, new_path)
        
        old_path = clip.file_path
        clip.file_path = new_path
        clip.logo_position = logo_position
        db.session.commit()
        
        if old_path and os.path.exists(old_path) and old_path != new_path:
            try:
                os.remove(old_path)
            except Exception:
                pass
        
        return jsonify({
            'success': True,
            'clip': {
                'id': clip.id,
                'file_path': new_path,
                'filepath': os.path.basename(new_path),
                'logo_position': logo_position
            }
        })
        
    except Exception as e:
        import traceback
        print(f"ERROR applying logo to clip {clip_id}: {e}")
        print(traceback.format_exc())
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@app.route('/api/clips/<int:clip_id>/edits', methods=['GET'])
@login_required
def api_get_clip_edits(clip_id):
    """Get all edits for a clip."""
    from models import Clip, Video
    from services.edit_stack_service import edit_stack_service
    
    clip = Clip.query.get_or_404(clip_id)
    video = Video.query.get(clip.video_id)
    
    if video and video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    edits = edit_stack_service.get_edit_stack(clip_id)
    
    return jsonify({
        'success': True,
        'edits': edits,
        'original_file': clip.original_file_path or clip.file_path,
        'has_original': bool(clip.original_file_path)
    })


@app.route('/api/clips/<int:clip_id>/edits', methods=['POST'])
@login_required
def api_add_clip_edit(clip_id):
    """Add an edit to the clip's edit stack (non-destructive)."""
    from models import Clip, Video
    from services.edit_stack_service import edit_stack_service
    
    clip = Clip.query.get_or_404(clip_id)
    video = Video.query.get(clip.video_id)
    
    if video and video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    data = request.get_json() or {}
    edit_type = data.get('edit_type')
    params = data.get('params', {})
    
    if not edit_type:
        return jsonify({'error': 'edit_type is required'}), 400
    
    if edit_type not in ['vfx', 'audio', 'logo', 'speed', 'frenzy']:
        return jsonify({'error': 'Invalid edit_type'}), 400
    
    if edit_type == 'logo' and not params.get('logo_path'):
        if hasattr(current_user, 'custom_logo_path') and current_user.custom_logo_path:
            params['logo_path'] = current_user.custom_logo_path
    
    success, message, edit_id = edit_stack_service.add_edit(clip_id, edit_type, params)
    
    if success:
        return jsonify({
            'success': True,
            'message': message,
            'edit_id': edit_id,
            'edits': edit_stack_service.get_edit_stack(clip_id)
        })
    else:
        return jsonify({'error': message}), 400


@app.route('/api/clips/<int:clip_id>/edits/<int:edit_id>', methods=['DELETE'])
@login_required
def api_remove_clip_edit(clip_id, edit_id):
    """Remove an edit from the clip's edit stack."""
    from models import Clip, Video
    from services.edit_stack_service import edit_stack_service
    
    clip = Clip.query.get_or_404(clip_id)
    video = Video.query.get(clip.video_id)
    
    if video and video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    success, message = edit_stack_service.remove_edit(edit_id)
    
    if success:
        return jsonify({
            'success': True,
            'message': message,
            'edits': edit_stack_service.get_edit_stack(clip_id)
        })
    else:
        return jsonify({'error': message}), 400


@app.route('/api/clips/<int:clip_id>/edits/<int:edit_id>/toggle', methods=['POST'])
@login_required
def api_toggle_clip_edit(clip_id, edit_id):
    """Toggle an edit on/off."""
    from models import Clip, Video
    from services.edit_stack_service import edit_stack_service
    
    clip = Clip.query.get_or_404(clip_id)
    video = Video.query.get(clip.video_id)
    
    if video and video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    success, message, enabled = edit_stack_service.toggle_edit(edit_id)
    
    if success:
        return jsonify({
            'success': True,
            'enabled': enabled,
            'edits': edit_stack_service.get_edit_stack(clip_id)
        })
    else:
        return jsonify({'error': message}), 400


@app.route('/api/clips/<int:clip_id>/edits/<int:edit_id>/reorder', methods=['POST'])
@login_required
def api_reorder_clip_edit(clip_id, edit_id):
    """Move an edit to a new position."""
    from models import Clip, Video
    from services.edit_stack_service import edit_stack_service
    
    clip = Clip.query.get_or_404(clip_id)
    video = Video.query.get(clip.video_id)
    
    if video and video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    data = request.get_json() or {}
    new_order = data.get('order')
    
    if new_order is None:
        return jsonify({'error': 'order is required'}), 400
    
    success, message = edit_stack_service.reorder_edit(edit_id, int(new_order))
    
    if success:
        return jsonify({
            'success': True,
            'message': message,
            'edits': edit_stack_service.get_edit_stack(clip_id)
        })
    else:
        return jsonify({'error': message}), 400


@app.route('/api/clips/<int:clip_id>/render', methods=['POST'])
@login_required
def api_render_clip(clip_id):
    """Render the clip with all enabled edits applied."""
    from models import Clip, Video
    from services.edit_stack_service import edit_stack_service
    
    clip = Clip.query.get_or_404(clip_id)
    video = Video.query.get(clip.video_id)
    
    if video and video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    data = request.get_json(silent=True) or {}
    force = data.get('force', False)
    
    try:
        result = edit_stack_service.render_clip(clip_id, force=force)
        
        if result.success:
            clip = Clip.query.get(clip_id)
            return jsonify({
                'success': True,
                'clip': {
                    'id': clip.id,
                    'file_path': clip.file_path,
                    'filepath': os.path.basename(clip.file_path) if clip.file_path else None
                }
            })
        else:
            print(f"[Render] Clip {clip_id} render failed: {result.error}")
            return jsonify({'error': result.error}), 500
    except Exception as e:
        import traceback
        print(f"[Render] Clip {clip_id} exception: {e}")
        print(traceback.format_exc())
        return jsonify({'error': str(e)}), 500


@app.route('/api/clips/<int:clip_id>/revert', methods=['POST'])
@login_required
def api_revert_clip(clip_id):
    """Revert clip to original by removing all edits."""
    from models import Clip, Video
    from services.edit_stack_service import edit_stack_service
    
    clip = Clip.query.get_or_404(clip_id)
    video = Video.query.get(clip.video_id)
    
    if video and video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    success, message = edit_stack_service.revert_to_original(clip_id)
    
    if success:
        clip = Clip.query.get(clip_id)
        return jsonify({
            'success': True,
            'message': message,
            'clip': {
                'id': clip.id,
                'file_path': clip.file_path,
                'filepath': os.path.basename(clip.file_path) if clip.file_path else None
            }
        })
    else:
        return jsonify({'error': message}), 400


@app.route('/api/clips/<int:clip_id>/analyze-audio', methods=['POST'])
@login_required
def api_analyze_clip_audio(clip_id):
    """Analyze clip audio for beat detection - used for Frenzy Mode."""
    from models import Clip, Video
    
    clip = Clip.query.get_or_404(clip_id)
    video = Video.query.get(clip.video_id)
    
    if video and video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    if not clip.file_path or not os.path.exists(clip.file_path):
        return jsonify({'error': 'Clip file not found'}), 404
    
    try:
        from services.beat_detector import BeatDetector
        
        detector = BeatDetector()
        analysis = detector.analyze_video(clip.file_path)
        
        if analysis is None:
            return jsonify({'error': 'Audio analysis failed'}), 500
        
        suggestions = detector.get_effect_suggestions(analysis)
        
        return jsonify({
            'success': True,
            'analysis': analysis.to_dict(),
            'suggestions': suggestions
        })
        
    except Exception as e:
        import traceback
        print(f"ERROR analyzing clip audio {clip_id}: {e}")
        print(traceback.format_exc())
        return jsonify({'error': str(e)}), 500


@app.route('/api/clips/<int:clip_id>/frenzy-mode', methods=['POST'])
@login_required
def api_apply_frenzy_mode(clip_id):
    """Apply Frenzy Mode effects to a clip - beat-synced zoom, flash, color boost."""
    from models import Clip, Video
    from tier_service import TIER_LIMITS
    
    clip = Clip.query.get_or_404(clip_id)
    video = Video.query.get(clip.video_id)
    
    if video and video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    user_tier = current_user.subscription_tier or 'free'
    if user_tier == 'free':
        return jsonify({'error': 'Frenzy Mode requires a paid subscription'}), 403
    
    if not clip.file_path or not os.path.exists(clip.file_path):
        return jsonify({'error': 'Clip file not found'}), 404
    
    data = request.get_json() or {}
    zoom_on_beats = data.get('zoom_on_beats', True)
    flash_on_drops = data.get('flash_on_drops', True)
    color_boost = data.get('color_boost', True)
    use_edit_stack = data.get('use_edit_stack', False)
    
    if use_edit_stack:
        from services.edit_stack_service import edit_stack_service
        
        params = {
            'zoom_on_beats': zoom_on_beats,
            'flash_on_drops': flash_on_drops,
            'color_boost': color_boost,
            'intensity': 0.7
        }
        success, message, edit_id = edit_stack_service.add_edit(clip_id, 'frenzy', params)
        
        if success:
            return jsonify({
                'success': True,
                'message': message,
                'edit_id': edit_id,
                'edits': edit_stack_service.get_edit_stack(clip_id),
                'non_destructive': True
            })
        else:
            return jsonify({'error': message}), 400
    
    try:
        from services.beat_detector import BeatDetector
        from services.frenzy_effects import FrenzyEffectsRenderer, FrenzyEffectConfig
        import uuid
        
        print(f"[FrenzyMode] Analyzing clip {clip_id}...")
        detector = BeatDetector()
        analysis = detector.analyze_video(clip.file_path)
        
        if analysis is None:
            return jsonify({'error': 'Audio analysis failed - clip may not have audio'}), 400
        
        config = FrenzyEffectConfig(
            zoom_on_beats=zoom_on_beats,
            flash_on_drops=flash_on_drops,
            color_boost=color_boost
        )
        
        os.makedirs("/tmp/frenzy_output", exist_ok=True)
        temp_output = f"/tmp/frenzy_output/frenzy_{uuid.uuid4().hex}.mp4"
        
        renderer = FrenzyEffectsRenderer(config)
        success = renderer.apply_quick_frenzy(
            clip.file_path,
            temp_output,
            analysis.to_dict()
        )
        
        if not success:
            if os.path.exists(temp_output):
                os.remove(temp_output)
            return jsonify({'error': 'Effect rendering failed'}), 500
        
        unique_id = uuid.uuid4().hex[:8]
        base_name = os.path.splitext(os.path.basename(clip.file_path))[0]
        new_filename = f"{base_name}_frenzy_{unique_id}.mp4"
        new_path = os.path.join(os.path.dirname(clip.file_path), new_filename)
        
        import shutil
        shutil.move(temp_output, new_path)
        
        old_path = clip.file_path
        clip.file_path = new_path
        db.session.commit()
        
        if old_path and os.path.exists(old_path) and old_path != new_path:
            try:
                os.remove(old_path)
            except Exception:
                pass
        
        return jsonify({
            'success': True,
            'clip': {
                'id': clip.id,
                'file_path': new_path,
                'filepath': os.path.basename(new_path)
            },
            'effects': {
                'tempo': analysis.tempo,
                'mood': analysis.mood,
                'beats_synced': len(analysis.beats),
                'drops_detected': len(analysis.drops)
            }
        })
        
    except Exception as e:
        import traceback
        print(f"ERROR applying Frenzy Mode to clip {clip_id}: {e}")
        print(traceback.format_exc())
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@app.route('/api/clips/<int:clip_id>/smart-vfx/analyze', methods=['POST'])
@login_required
def api_analyze_smart_vfx(clip_id):
    """Analyze a clip for Smart VFX - detect moments and suggest effects."""
    from models import Clip, Video
    
    clip = Clip.query.get_or_404(clip_id)
    video = Video.query.get(clip.video_id)
    
    if video and video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    if not clip.file_path or not os.path.exists(clip.file_path):
        return jsonify({'error': 'Clip file not found'}), 404
    
    try:
        from services.smart_vfx_service import SmartVFXService
        
        service = SmartVFXService()
        result = service.analyze_clip(clip.file_path, clip_id)
        
        return jsonify(result)
        
    except Exception as e:
        import traceback
        print(f"ERROR analyzing Smart VFX for clip {clip_id}: {e}")
        print(traceback.format_exc())
        return jsonify({'error': str(e)}), 500


@app.route('/api/clips/<int:clip_id>/smart-vfx/apply', methods=['POST'])
@login_required
def api_apply_smart_vfx(clip_id):
    """Apply Smart VFX effects to a clip based on analysis."""
    from models import Clip, Video
    from services.edit_stack_service import edit_stack_service
    
    clip = Clip.query.get_or_404(clip_id)
    video = Video.query.get(clip.video_id)
    
    if video and video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    user_tier = current_user.subscription_tier or 'free'
    if user_tier not in ('pro', 'business'):
        return jsonify({'error': 'Smart VFX requires Pro or Business plan'}), 403
    
    if not clip.file_path or not os.path.exists(clip.file_path):
        return jsonify({'error': 'Clip file not found'}), 404
    
    data = request.get_json() or {}
    effect_type = data.get('effect_type', 'auto')
    intensity = data.get('intensity', 0.7)
    categories = data.get('categories', ['focus', 'energy', 'motion', 'atmosphere'])
    
    try:
        from services.smart_vfx_service import SmartVFXService, EffectCategory
        
        service = SmartVFXService()
        analysis = service.analyze_clip(clip.file_path, clip_id)
        
        if not analysis.get('success'):
            return jsonify({'error': 'Analysis failed'}), 500
        
        params = {
            'effect_type': effect_type,
            'intensity': intensity,
            'categories': categories,
            'event_graph': analysis.get('event_graph'),
            'suggested_effects': analysis.get('suggested_effects', [])[:10]
        }
        
        success, message, edit_id = edit_stack_service.add_edit(clip_id, 'smart_vfx', params)
        
        if success:
            return jsonify({
                'success': True,
                'message': message,
                'edit_id': edit_id,
                'edits': edit_stack_service.get_edit_stack(clip_id),
                'analysis': {
                    'content_type': analysis.get('content_type'),
                    'tempo': analysis.get('tempo'),
                    'mood': analysis.get('mood'),
                    'effects_count': len(analysis.get('suggested_effects', []))
                }
            })
        else:
            return jsonify({'error': message}), 400
        
    except Exception as e:
        import traceback
        print(f"ERROR applying Smart VFX to clip {clip_id}: {e}")
        print(traceback.format_exc())
        return jsonify({'error': str(e)}), 500


@app.route('/api/smart-vfx/effects', methods=['GET'])
@login_required
def api_list_smart_vfx_effects():
    """List available Smart VFX effect templates."""
    effects = {
        'focus': [
            {'name': 'zoom_pulse', 'description': 'Quick zoom in/out on beats'},
            {'name': 'spotlight', 'description': 'Highlight focus area'},
            {'name': 'epic_zoom', 'description': 'Dramatic slow zoom'},
        ],
        'energy': [
            {'name': 'flash', 'description': 'Quick flash on peaks'},
            {'name': 'impact_flash', 'description': 'Strong flash on drops'},
            {'name': 'glow', 'description': 'Soft energy glow'},
        ],
        'motion': [
            {'name': 'shake', 'description': 'Camera shake on impacts'},
            {'name': 'speed_lines', 'description': 'Anime-style speed lines'},
            {'name': 'motion_blur', 'description': 'Motion blur on fast moments'},
            {'name': 'trail', 'description': 'Ghost trail effect'},
        ],
        'atmosphere': [
            {'name': 'color_surge', 'description': 'Saturation boost on energy'},
            {'name': 'saturation_boost', 'description': 'Enhanced colors'},
            {'name': 'light_leak', 'description': 'Film light leak overlay'},
        ],
        'overlay': [
            {'name': 'face_glow', 'description': 'Glow around detected faces'},
            {'name': 'energy_aura', 'description': 'Energy aura effect'},
            {'name': 'particles', 'description': 'Particle overlay effect'},
        ]
    }
    
    return jsonify({
        'success': True,
        'effects': effects,
        'categories': list(effects.keys())
    })


@app.route('/api/smart-vfx/overlay-library', methods=['GET'])
@login_required
def api_list_overlay_library():
    """List available VFX overlay assets."""
    from services.render_orchestrator import OverlayLibrary
    
    library = OverlayLibrary()
    category = request.args.get('category')
    
    assets = library.list_assets(category)
    categories = library.get_categories()
    
    return jsonify({
        'success': True,
        'assets': assets,
        'categories': categories
    })


@app.route('/api/clips/<int:clip_id>/speed', methods=['POST'])
@login_required
def api_change_clip_speed(clip_id):
    """
    Change clip playback speed (slow-motion or fast-forward).
    
    Request JSON:
        speed: float (0.25 to 4.0) - 0.5 = half speed, 2.0 = double speed
        
    Response:
        Updated clip info with new file path
    """
    from models import Clip, Video
    
    clip = Clip.query.get_or_404(clip_id)
    video = Video.query.get(clip.video_id)
    
    if video and video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    user_tier = current_user.subscription_tier or 'free'
    if user_tier == 'free':
        return jsonify({'error': 'Speed Control requires Starter plan or higher'}), 403
    
    if not clip.file_path or not os.path.exists(clip.file_path):
        return jsonify({'error': 'Clip file not found'}), 404
    
    data = request.get_json() or {}
    speed = data.get('speed', 1.0)
    use_edit_stack = data.get('use_edit_stack', False)
    
    try:
        speed = float(speed)
    except (TypeError, ValueError):
        return jsonify({'error': 'Invalid speed value'}), 400
    
    if speed < 0.25 or speed > 4.0:
        return jsonify({'error': 'Speed must be between 0.25 (4x slower) and 4.0 (4x faster)'}), 400
    
    if speed == 1.0:
        return jsonify({'error': 'Speed is already 1.0 (normal)'}), 400
    
    if use_edit_stack:
        from services.edit_stack_service import edit_stack_service
        
        params = {'speed': speed}
        success, message, edit_id = edit_stack_service.add_edit(clip_id, 'speed', params)
        
        if success:
            return jsonify({
                'success': True,
                'message': message,
                'edit_id': edit_id,
                'edits': edit_stack_service.get_edit_stack(clip_id),
                'non_destructive': True
            })
        else:
            return jsonify({'error': message}), 400
    
    try:
        from services.frenzy_effects import SpeedController
        import uuid
        import shutil
        
        os.makedirs("/tmp/frenzy_output", exist_ok=True)
        temp_output = f"/tmp/frenzy_output/speed_{uuid.uuid4().hex}.mp4"
        
        print(f"[SpeedChange] Applying {speed}x speed to clip {clip_id}...")
        
        success = SpeedController.change_speed(
            clip.file_path,
            temp_output,
            speed=speed
        )
        
        if not success:
            if os.path.exists(temp_output):
                os.remove(temp_output)
            return jsonify({'error': 'Speed change failed'}), 500
        
        unique_id = uuid.uuid4().hex[:8]
        base_name = os.path.splitext(os.path.basename(clip.file_path))[0]
        speed_label = f"slow{int(1/speed)}x" if speed < 1 else f"fast{speed}x"
        new_filename = f"{base_name}_{speed_label}_{unique_id}.mp4"
        new_path = os.path.join(os.path.dirname(clip.file_path), new_filename)
        
        shutil.move(temp_output, new_path)
        
        old_path = clip.file_path
        clip.file_path = new_path
        db.session.commit()
        
        if old_path and os.path.exists(old_path) and old_path != new_path:
            try:
                os.remove(old_path)
            except Exception:
                pass
        
        return jsonify({
            'success': True,
            'clip': {
                'id': clip.id,
                'file_path': new_path,
                'filepath': os.path.basename(new_path)
            },
            'speed': speed,
            'effect': 'slow_motion' if speed < 1 else 'fast_forward'
        })
        
    except Exception as e:
        import traceback
        print(f"ERROR changing speed for clip {clip_id}: {e}")
        print(traceback.format_exc())
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@app.route('/api/audio/download', methods=['POST'])
@login_required
def api_download_audio():
    """
    Download audio from a URL (YouTube, SoundCloud, etc.) using yt-dlp.
    Saves to user's music library for reuse.
    FREE - No API credits required.
    
    Request JSON:
        url: str - URL to download audio from
        max_duration: float - max duration in seconds (default 180)
        
    Response:
        Audio file info with path
    """
    from services.audio_downloader import AudioDownloader
    from models import UserAudio
    
    data = request.get_json() or {}
    url = data.get('url')
    max_duration = float(data.get('max_duration', 180))
    
    if not url:
        return jsonify({'error': 'URL is required'}), 400
    
    try:
        downloader = AudioDownloader()
        result = downloader.download_audio(
            url=url,
            max_duration=max_duration,
            output_format="mp3"
        )
        
        if result.success:
            user_audio = UserAudio(
                user_id=current_user.id,
                title=result.title or 'Untitled',
                file_path=result.audio_path,
                source_url=url,
                duration=result.duration or 0
            )
            db.session.add(user_audio)
            db.session.commit()
            
            return jsonify({
                'success': True,
                'audio': {
                    'id': user_audio.id,
                    'path': result.audio_path,
                    'title': result.title,
                    'duration': result.duration,
                    'filename': os.path.basename(result.audio_path) if result.audio_path else None
                }
            })
        else:
            return jsonify({'error': result.error or 'Download failed'}), 400
            
    except Exception as e:
        import traceback
        print(f"ERROR downloading audio: {e}")
        print(traceback.format_exc())
        return jsonify({'error': str(e)}), 500


@app.route('/api/audio/library', methods=['GET'])
@login_required
def api_get_audio_library():
    """Get user's saved audio library."""
    from models import UserAudio
    
    audio_list = UserAudio.query.filter_by(user_id=current_user.id).order_by(UserAudio.created_at.desc()).all()
    
    valid_audio = []
    for audio in audio_list:
        if audio.file_path and os.path.exists(audio.file_path):
            valid_audio.append(audio.to_dict())
        else:
            db.session.delete(audio)
    
    db.session.commit()
    
    return jsonify({'success': True, 'audio': valid_audio})


@app.route('/api/audio/library/<int:audio_id>', methods=['DELETE'])
@login_required
def api_delete_audio(audio_id):
    """Delete audio from user's library."""
    from models import UserAudio
    
    audio = UserAudio.query.get_or_404(audio_id)
    
    if audio.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    if audio.file_path and os.path.exists(audio.file_path):
        try:
            os.remove(audio.file_path)
        except Exception:
            pass
    
    db.session.delete(audio)
    db.session.commit()
    
    return jsonify({'success': True})


@app.route('/api/audio/info', methods=['POST'])
@login_required
def api_get_audio_info():
    """
    Get info about audio from a URL without downloading.
    
    Request JSON:
        url: str - URL to check
        
    Response:
        Audio info (title, duration, thumbnail)
    """
    from services.audio_downloader import AudioDownloader
    
    data = request.get_json() or {}
    url = data.get('url')
    
    if not url:
        return jsonify({'error': 'URL is required'}), 400
    
    try:
        downloader = AudioDownloader()
        info = downloader.get_audio_info(url)
        return jsonify(info)
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/clips/<int:clip_id>/add-audio', methods=['POST'])
@login_required
def api_add_audio_to_clip(clip_id):
    """
    Add background audio to a clip from a downloaded audio file or URL.
    Requires Starter plan or higher.
    
    Request JSON:
        audio_url: str - URL to download audio from (optional)
        audio_path: str - path to existing audio file (optional)
        volume: float - background audio volume 0.1-0.8 (default 0.3)
        original_volume: float - original audio volume 0.0-1.0 (default 1.0)
        
    Response:
        Updated clip with background audio
    """
    from models import Clip, Video
    from services.audio_downloader import AudioDownloader, AudioMixer
    
    clip = Clip.query.get_or_404(clip_id)
    video = Video.query.get(clip.video_id)
    
    if video and video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    user_tier = current_user.subscription_tier or 'free'
    if user_tier == 'free':
        return jsonify({'error': 'AI Background Music requires Starter plan or higher'}), 403
    
    if not clip.file_path or not os.path.exists(clip.file_path):
        return jsonify({'error': 'Clip file not found'}), 404
    
    data = request.get_json() or {}
    audio_url = data.get('audio_url')
    audio_path = data.get('audio_path')
    volume = float(data.get('volume', 0.3))
    original_volume = float(data.get('original_volume', 1.0))
    use_edit_stack = data.get('use_edit_stack', False)
    
    volume = max(0.1, min(0.8, volume))
    original_volume = max(0.0, min(1.0, original_volume))
    
    if not audio_url and not audio_path:
        return jsonify({'error': 'Provide audio_url or audio_path'}), 400
    
    try:
        import uuid
        import shutil
        
        audio_title = None
        if audio_url:
            downloader = AudioDownloader()
            result = downloader.download_audio(audio_url, max_duration=300)
            if not result.success:
                return jsonify({'error': result.error or 'Audio download failed. Try a different song or source.'}), 400
            audio_path = result.audio_path
            audio_title = result.title
            
            from models import UserAudio
            existing = UserAudio.query.filter_by(user_id=current_user.id, source_url=audio_url).first()
            if not existing and audio_path and os.path.exists(audio_path):
                user_audio = UserAudio(
                    user_id=current_user.id,
                    title=result.title or 'Untitled',
                    file_path=audio_path,
                    source_url=audio_url,
                    duration=result.duration or 0
                )
                db.session.add(user_audio)
                db.session.commit()
        
        if use_edit_stack:
            from services.edit_stack_service import edit_stack_service
            
            clip_dir = os.path.dirname(clip.file_path)
            audio_filename = f"audio_{clip_id}_{uuid.uuid4().hex[:8]}{os.path.splitext(audio_path)[1]}"
            persistent_audio_path = os.path.join(clip_dir, audio_filename)
            shutil.copy2(audio_path, persistent_audio_path)
            
            params = {
                'audio_path': persistent_audio_path,
                'volume': volume,
                'original_volume': original_volume
            }
            success, message, edit_id = edit_stack_service.add_edit(clip_id, 'audio', params)
            
            if success:
                return jsonify({
                    'success': True,
                    'message': message,
                    'edit_id': edit_id,
                    'edits': edit_stack_service.get_edit_stack(clip_id),
                    'non_destructive': True
                })
            else:
                return jsonify({'error': message}), 400
        
        if not audio_path or not os.path.exists(audio_path):
            return jsonify({'error': 'Audio file not found'}), 404
        
        os.makedirs("/tmp/frenzy_output", exist_ok=True)
        temp_output = f"/tmp/frenzy_output/audio_mix_{uuid.uuid4().hex}.mp4"
        
        mix_result = AudioMixer.add_background_audio(
            video_path=clip.file_path,
            audio_path=audio_path,
            output_path=temp_output,
            audio_volume=volume,
            original_volume=original_volume
        )
        
        if not mix_result.get('success'):
            return jsonify({'error': mix_result.get('error', 'Audio mix failed')}), 500
        
        unique_id = uuid.uuid4().hex[:8]
        base_name = os.path.splitext(os.path.basename(clip.file_path))[0]
        new_filename = f"{base_name}_audio_{unique_id}.mp4"
        new_path = os.path.join(os.path.dirname(clip.file_path), new_filename)
        
        shutil.move(temp_output, new_path)
        
        old_path = clip.file_path
        clip.file_path = new_path
        db.session.commit()
        
        if old_path and os.path.exists(old_path) and old_path != new_path:
            try:
                os.remove(old_path)
            except:
                pass
        
        return jsonify({
            'success': True,
            'clip': {
                'id': clip.id,
                'file_path': new_path,
                'filepath': os.path.basename(new_path)
            },
            'audio': {
                'volume': volume,
                'original_volume': original_volume,
                'source': 'url' if audio_url else 'file'
            }
        })
        
    except Exception as e:
        import traceback
        print(f"ERROR adding audio to clip {clip_id}: {e}")
        print(traceback.format_exc())
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@app.route('/api/vfx/effects', methods=['GET'])
@login_required
def api_get_vfx_effects():
    """
    Get all available VFX effects.
    
    Response:
        Dictionary of VFX effects grouped by category
    """
    from services.vfx_effects_service import VFXEffectsService, VFX_PRESETS
    
    service = VFXEffectsService()
    effects_by_category = service.get_available_effects()
    
    return jsonify({
        'success': True,
        'effects': effects_by_category,
        'all_presets': VFX_PRESETS
    })


@app.route('/api/clips/<int:clip_id>/vfx', methods=['POST'])
@login_required
def api_apply_vfx(clip_id):
    """
    Apply Hollywood/Anime style VFX effects to a clip. No external API required.
    
    Request JSON:
        effect: str - effect name (bloom, teal_orange, anime_shake, cyberpunk, etc.)
        effects: list - chain of effects [{"effect": "bloom", "intensity": 0.7}, ...]
        intensity: float - effect intensity 0.0-1.0 (default 0.7)
        beat_sync: bool - sync effect to audio beats (flash, shake, punch_zoom)
        start_time: float - for timed effects, when to start
        end_time: float - for timed effects, when to end
        
    Available effects:
        Lighting: bloom, light_leak, flash_impact
        Motion: camera_shake, ground_pound, punch_zoom, motion_blur, speed_ramp
        Cinematic: teal_orange, cyberpunk, film_noir, vignette, film_grain, anamorphic_bars
        Anime: anime_cel, anime_pastel, anime_dark, anime_impact_flash, anime_shake, anime_punch_zoom, edge_pop
        Energy: energy_aura, chromatic_aberration, radial_blur
        
    Response:
        Updated clip with VFX applied
    """
    from models import Clip, Video
    from services.vfx_effects_service import VFXEffectsService, VFXConfig
    
    clip = Clip.query.get_or_404(clip_id)
    video = Video.query.get(clip.video_id)
    
    if video and video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    user_tier = current_user.subscription_tier or 'free'
    if user_tier == 'free':
        return jsonify({'error': 'VFX Effects require a paid subscription'}), 403
    
    if not clip.file_path or not os.path.exists(clip.file_path):
        return jsonify({'error': 'Clip file not found'}), 404
    
    data = request.get_json() or {}
    single_effect = data.get('effect')
    effects_chain = data.get('effects', [])
    intensity = float(data.get('intensity', 0.7))
    beat_sync = data.get('beat_sync', False)
    start_time = data.get('start_time')
    end_time = data.get('end_time')
    use_edit_stack = data.get('use_edit_stack', False)
    
    if not single_effect and not effects_chain:
        return jsonify({'error': 'No effect specified. Provide "effect" or "effects" list.'}), 400
    
    if use_edit_stack:
        from services.edit_stack_service import edit_stack_service
        
        if effects_chain:
            params = {
                'effects_chain': effects_chain,
                'intensity': intensity,
                'beat_sync': beat_sync
            }
        else:
            params = {
                'effect': single_effect,
                'intensity': intensity,
                'beat_sync': beat_sync
            }
        if start_time is not None:
            params['start_time'] = start_time
        if end_time is not None:
            params['end_time'] = end_time
        
        success, message, edit_id = edit_stack_service.add_edit(clip_id, 'vfx', params)
        
        if success:
            return jsonify({
                'success': True,
                'message': message,
                'edit_id': edit_id,
                'edits': edit_stack_service.get_edit_stack(clip_id),
                'non_destructive': True
            })
        else:
            return jsonify({'error': message}), 400
    
    try:
        import uuid
        import shutil
        
        os.makedirs("/tmp/frenzy_output", exist_ok=True)
        temp_output = f"/tmp/frenzy_output/vfx_{uuid.uuid4().hex}.mp4"
        
        service = VFXEffectsService()
        config = VFXConfig(intensity=intensity)
        
        if single_effect:
            impact_effects = ['flash_impact', 'anime_impact_flash', 'camera_shake', 
                            'anime_shake', 'punch_zoom', 'anime_punch_zoom', 'ground_pound']
            
            if start_time is not None and end_time is not None:
                print(f"[VFX] Applying timed {single_effect} to clip {clip_id} ({start_time:.2f}s-{end_time:.2f}s)")
                result = service.apply_timed_effect(
                    input_path=clip.file_path,
                    output_path=temp_output,
                    effect=single_effect,
                    start_time=float(start_time),
                    end_time=float(end_time),
                    config=config
                )
            elif beat_sync and single_effect in impact_effects:
                from services.beat_detector import BeatDetector
                detector = BeatDetector()
                analysis = detector.analyze(clip.file_path)
                beat_times = [b['time'] for b in analysis.get('beats', [])]
                
                print(f"[VFX] Applying beat-synced {single_effect} to clip {clip_id} ({len(beat_times)} beats)")
                result = service.apply_beat_synced_effect(
                    input_path=clip.file_path,
                    output_path=temp_output,
                    effect=single_effect,
                    beat_times=beat_times,
                    effect_duration=0.15,
                    config=config
                )
            else:
                print(f"[VFX] Applying {single_effect} to clip {clip_id}")
                result = service.apply_effect(
                    input_path=clip.file_path,
                    output_path=temp_output,
                    effect=single_effect,
                    config=config
                )
        else:
            print(f"[VFX] Applying {len(effects_chain)} effects to clip {clip_id}")
            result = service.apply_effects_chain(
                input_path=clip.file_path,
                output_path=temp_output,
                effects=effects_chain
            )
        
        if not result.get('success') or not os.path.exists(temp_output):
            if os.path.exists(temp_output):
                os.remove(temp_output)
            return jsonify({'error': result.get('error', 'VFX processing failed')}), 500
        
        unique_id = uuid.uuid4().hex[:8]
        base_name = os.path.splitext(os.path.basename(clip.file_path))[0]
        new_filename = f"{base_name}_vfx_{unique_id}.mp4"
        new_path = os.path.join(os.path.dirname(clip.file_path), new_filename)
        
        shutil.move(temp_output, new_path)
        
        old_path = clip.file_path
        clip.file_path = new_path
        db.session.commit()
        
        if old_path and os.path.exists(old_path) and old_path != new_path:
            try:
                os.remove(old_path)
            except:
                pass
        
        return jsonify({
            'success': True,
            'clip': {
                'id': clip.id,
                'file_path': new_path,
                'filepath': os.path.basename(new_path)
            },
            'vfx': result
        })
        
    except Exception as e:
        import traceback
        print(f"ERROR applying VFX to clip {clip_id}: {e}")
        print(traceback.format_exc())
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@app.route('/api/clips/<int:clip_id>/captions', methods=['POST'])
@login_required
def api_generate_captions(clip_id):
    from models import Clip, Video
    from clip_generator import ClipGenerator
    from tier_service import TIER_LIMITS
    
    clip = Clip.query.get_or_404(clip_id)
    video = Video.query.get(clip.video_id)
    
    if video and video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    data = request.get_json() or {}
    transcript_text = data.get('transcript', clip.transcript_text)
    style = data.get('style', 'modern')
    animated = data.get('animated', True)
    
    if not transcript_text:
        return jsonify({'error': 'No transcript text provided'}), 400
    
    video_path = video.file_path if video else None
    if not video_path or not os.path.exists(video_path):
        return jsonify({'error': 'Source video not found'}), 404
    
    user_tier = current_user.subscription_tier or 'free'
    tier_config = TIER_LIMITS.get(user_tier, TIER_LIMITS['free'])
    add_watermark = tier_config.get('watermark', True)
    
    custom_logo_path = None
    if hasattr(current_user, 'custom_logo_path') and current_user.custom_logo_path:
        if os.path.exists(current_user.custom_logo_path):
            custom_logo_path = current_user.custom_logo_path
    
    try:
        clip.transcript_text = transcript_text
        clip.caption_style = style
        clip.animated_captions = animated
        db.session.commit()
        
        generator = ClipGenerator()
        
        words_list = transcript_text.split()
        clip_duration = clip.end_time - clip.start_time
        if len(words_list) > 0:
            words_per_second = len(words_list) / max(clip_duration, 0.1)
            word_duration = clip_duration / len(words_list)
        else:
            words_per_second = 3
            word_duration = 0.3
        
        timed_words = []
        current_time = clip.start_time
        for word in words_list:
            word_end = current_time + word_duration
            timed_words.append({
                'word': word,
                'start': current_time,
                'end': word_end
            })
            current_time = word_end
        
        transcript = {
            'text': transcript_text,
            'words': timed_words
        }
        
        class ClipData:
            def __init__(self, start, end, text):
                self.start_time = start
                self.end_time = end
                self.transcript = text
        
        clip_data = ClipData(clip.start_time, clip.end_time, transcript_text)
        
        if clip.file_path and os.path.exists(clip.file_path):
            os.remove(clip.file_path)
        
        new_path = generator.extract_clip(
            video_path=video_path,
            clip=clip_data,
            output_name=f"clip_{clip.id}_{int(clip.start_time)}_{int(clip.end_time)}",
            add_captions=True,
            transcript=transcript,
            aspect_ratio=clip.aspect_ratio or 'original',
            caption_style=style,
            animated_captions=animated,
            add_watermark=add_watermark,
            custom_logo_path=custom_logo_path
        )
        
        clip.file_path = new_path
        clip.status = 'completed'
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': 'Clip regenerated with captions',
            'clip': {
                'id': clip.id,
                'file_path': new_path,
                'filepath': os.path.basename(new_path) if new_path else None
            }
        })
    except Exception as e:
        import traceback
        error_msg = str(e)
        print(f"ERROR generating captions for clip {clip_id}: {error_msg}")
        print(traceback.format_exc())
        db.session.rollback()
        return jsonify({'error': error_msg or 'Unknown error during caption generation'}), 500


UPLOAD_DIR = 'uploads'
os.makedirs(UPLOAD_DIR, exist_ok=True)

TIER_UPLOAD_LIMITS = {
    'free': 100 * 1024 * 1024,
    'creator': 500 * 1024 * 1024,
    'pro': 2 * 1024 * 1024 * 1024,
    'agency': 10 * 1024 * 1024 * 1024
}


@app.route('/api/upload/presigned', methods=['POST'])
@login_required
def api_get_presigned_upload_url():
    """Get a presigned URL for direct browser-to-R2 upload (faster for large files)."""
    data = request.get_json() or {}
    filename = data.get('filename', 'video.mp4')
    file_size = data.get('file_size', 0)
    content_type = data.get('content_type', 'video/mp4')
    
    user_tier = current_user.subscription_tier or 'free'
    max_size = TIER_UPLOAD_LIMITS.get(user_tier, TIER_UPLOAD_LIMITS['free'])
    
    if file_size > max_size:
        return jsonify({
            'error': f'File too large for {user_tier} tier. Max: {max_size // (1024*1024)}MB'
        }), 413
    
    allowed_extensions = {'.mp4', '.mov', '.avi', '.mkv', '.webm', '.m4v'}
    ext = os.path.splitext(filename)[1].lower()
    if ext not in allowed_extensions:
        return jsonify({'error': 'Invalid file type'}), 400
    
    try:
        from services.cloud_storage_helpers import get_presigned_upload_url
        upload_url, storage_key = get_presigned_upload_url(
            filename=filename,
            asset_type='video',
            user_id=current_user.id,
            content_type=content_type
        )
        
        if not upload_url:
            return jsonify({'error': 'Cloud storage not available'}), 503
        
        return jsonify({
            'upload_url': upload_url,
            'storage_key': storage_key,
            'expires_in': 3600
        })
    except Exception as e:
        logging.error(f"Presigned URL error: {e}")
        return jsonify({'error': 'Failed to generate upload URL'}), 500


@app.route('/api/upload/finalize', methods=['POST'])
@login_required
def api_finalize_presigned_upload():
    """Finalize a presigned upload - verify file exists and create Video record."""
    from models import Video, MediaAsset
    
    data = request.get_json() or {}
    storage_key = data.get('storage_key')
    filename = data.get('filename', 'video.mp4')
    title = data.get('title') or os.path.splitext(filename)[0]
    
    if not storage_key:
        return jsonify({'error': 'storage_key is required'}), 400
    
    try:
        from services.replit_storage_service import get_r2_storage
        r2 = get_r2_storage()
        
        if not r2.is_enabled():
            return jsonify({'error': 'Cloud storage not available'}), 503
        
        file_info = r2.get_file_info(storage_key)
        if not file_info:
            return jsonify({'error': 'File not found in storage. Upload may have failed.'}), 404
        
        file_size = file_info.get('size', 0)
        content_type = file_info.get('content_type', 'video/mp4')
        
        user_tier = current_user.subscription_tier or 'free'
        max_size = TIER_UPLOAD_LIMITS.get(user_tier, TIER_UPLOAD_LIMITS['free'])
        if file_size > max_size:
            r2.delete_file(storage_key)
            return jsonify({'error': f'File too large for {user_tier} tier'}), 413
        
        download_url = r2.get_presigned_download_url(storage_key, expires_in=86400)
        
        video = Video(
            url=f"r2://{storage_key}",
            title=title,
            filename=filename,
            file_path=None,
            cloud_storage_key=storage_key,
            cloud_storage_url=download_url,
            file_size_bytes=file_size,
            status='ready',
            user_id=current_user.id
        )
        db.session.add(video)
        db.session.flush()
        
        asset = MediaAsset(
            user_id=current_user.id,
            asset_type='video',
            storage_key=storage_key,
            storage_url=download_url,
            original_filename=filename,
            content_type=content_type,
            size_bytes=file_size,
            video_id=video.id,
            status='active'
        )
        db.session.add(asset)
        db.session.commit()
        
        logging.info(f"Finalized presigned upload: video {video.id}, storage_key {storage_key}")
        
        return jsonify({
            'success': True,
            'video_id': video.id,
            'title': video.title,
            'file_size': file_size,
            'cloud_url': download_url,
            'message': 'Video uploaded successfully via direct upload'
        })
        
    except Exception as e:
        logging.error(f"Finalize upload error: {e}")
        db.session.rollback()
        return jsonify({'error': 'Failed to finalize upload'}), 500


@app.route('/api/upload', methods=['POST'])
def api_upload_video():
    from models import Video, User
    from werkzeug.utils import secure_filename
    
    if 'video' not in request.files:
        return jsonify({'error': 'No video file provided'}), 400
    
    file = request.files['video']
    if file.filename == '':
        return jsonify({'error': 'No file selected'}), 400
    
    user_tier = 'free'
    user_id = None
    if current_user.is_authenticated:
        user_id = current_user.id
        user_tier = current_user.subscription_tier or 'free'
    
    max_size = TIER_UPLOAD_LIMITS.get(user_tier, TIER_UPLOAD_LIMITS['free'])
    
    file.seek(0, 2)
    file_size = file.tell()
    file.seek(0)
    
    if file_size > max_size:
        tier_names = {'free': 'Free (100MB)', 'creator': 'Creator (500MB)', 'pro': 'Pro (2GB)', 'agency': 'Agency (10GB)'}
        return jsonify({
            'error': f'File too large for {user_tier} tier. Max: {max_size // (1024*1024)}MB',
            'upgrade_message': f'Upgrade to unlock larger uploads!',
            'current_tier': user_tier
        }), 413
    
    allowed_extensions = {'.mp4', '.mov', '.avi', '.mkv', '.webm', '.m4v', '.flv', '.wmv', '.3gp', '.mpeg', '.mpg', '.ts', '.mts', '.vob', '.ogv', '.divx'}
    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in allowed_extensions:
        return jsonify({'error': f'Invalid file type. We support 15+ formats including MP4, MOV, AVI, MKV, WebM, and more.'}), 400
    
    filename = secure_filename(file.filename)
    if not filename or filename == '':
        filename = 'video.mp4'
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    safe_filename = f"{timestamp}_{filename}"
    file_path = os.path.join(UPLOAD_DIR, safe_filename)
    
    try:
        file.save(file_path)
        
        if not os.path.exists(file_path):
            logging.error(f"Upload failed: file not saved to {file_path}")
            return jsonify({'error': 'Upload failed - file not saved. Please try again.'}), 500
        
        saved_size = os.path.getsize(file_path)
        if saved_size == 0:
            try:
                os.remove(file_path)
            except:
                pass
            logging.error(f"Upload failed: saved file is empty (0 bytes)")
            return jsonify({'error': 'Upload incomplete - file is empty. Please try again.'}), 400
        
        if saved_size < file_size * 0.9:
            try:
                os.remove(file_path)
            except:
                pass
            logging.error(f"Upload incomplete: expected {file_size} bytes, got {saved_size} bytes")
            return jsonify({'error': f'Upload incomplete ({saved_size}/{file_size} bytes). Check your connection and try again.'}), 400
        
        file_size = saved_size
        
        from ingest_manager import IngestManager
        valid, error_msg, video_metadata = IngestManager.validate_video_file(file_path)
        if not valid:
            logging.error(f"Upload validation failed: {error_msg}")
            try:
                os.remove(file_path)
            except:
                pass
            return jsonify({'error': f'Video validation failed: {error_msg}'}), 400
        
    except Exception as save_error:
        logging.error(f"Upload save error: {save_error}")
        try:
            if os.path.exists(file_path):
                os.remove(file_path)
        except:
            pass
        return jsonify({'error': 'Upload failed - server error. Please try again.'}), 500
    
    import content_moderation
    moderation_result = content_moderation.quick_moderate(file_path)
    
    if not moderation_result.get('approved', False):
        try:
            os.remove(file_path)
        except Exception:
            pass
        
        status_msg = content_moderation.get_moderation_status_message(moderation_result)
        return jsonify({
            'error': 'Content policy violation',
            'message': status_msg['message'],
            'status': status_msg['status'],
            'flags': moderation_result.get('flags', []),
            'severity': moderation_result.get('severity', 'unknown')
        }), 403
    
    original_name = os.path.splitext(file.filename)[0]
    
    video = Video(
        url=f"upload://{safe_filename}",
        title=original_name,
        filename=safe_filename,
        file_path=file_path,
        file_size_bytes=file_size,
        status='ready',
        user_id=user_id
    )
    db.session.add(video)
    db.session.commit()
    
    try:
        from video_utils import generate_video_thumbnail, get_video_duration
        thumb_path = generate_video_thumbnail(file_path, video.id)
        if thumb_path:
            video.thumbnail = thumb_path
        duration = get_video_duration(file_path)
        if duration:
            video.duration = duration
        db.session.commit()
        logging.info(f"Generated thumbnail for uploaded video {video.id}")
    except Exception as e:
        logging.error(f"Thumbnail generation failed for upload: {e}")
    
    cloud_url = None
    try:
        from services.cloud_storage_helpers import persist_asset
        asset = persist_asset(
            local_path=file_path,
            asset_type='video',
            user_id=user_id,
            video_id=video.id,
            delete_local=False
        )
        if asset:
            cloud_url = asset.get('storage_url')
            video.cloud_storage_key = asset.get('storage_key')
            video.cloud_storage_url = cloud_url
            db.session.commit()
            logging.info(f"Video {video.id} uploaded to cloud storage: {asset.get('storage_key')}")
    except Exception as e:
        logging.warning(f"Cloud storage upload skipped: {e}")
    
    return jsonify({
        'success': True,
        'video_id': video.id,
        'filename': safe_filename,
        'title': video.title,
        'thumbnail': video.thumbnail,
        'duration': video.duration,
        'file_size': file_size,
        'cloud_url': cloud_url,
        'message': 'Video uploaded and passed content moderation',
        'moderation': {
            'approved': True,
            'frames_analyzed': moderation_result.get('frames_analyzed', 0)
        }
    })


@app.route('/api/elevenlabs/voices', methods=['GET'])
@login_required
def api_get_voices():
    """Get available voices filtered by user's subscription tier"""
    import elevenlabs_service
    import tier_service
    
    result = elevenlabs_service.get_voices()
    if 'error' in result:
        return jsonify(result), 500
    
    voices = result.get('voices', [])
    
    limits = tier_service.get_tier_limits()
    voice_limit = limits.get('voiceover_voices', 5)
    
    if voice_limit == -1:
        return jsonify({'voices': voices, 'voice_limit': -1, 'tier': tier_service.get_user_tier()})
    
    premade_voices = [v for v in voices if v.get('category') == 'premade']
    cloned_voices = [v for v in voices if v.get('category') == 'cloned']
    
    limited_premade = premade_voices[:voice_limit]
    
    return jsonify({
        'voices': limited_premade + cloned_voices,
        'voice_limit': voice_limit,
        'total_available': len(premade_voices),
        'tier': tier_service.get_user_tier()
    })


@app.route('/api/elevenlabs/tts', methods=['POST'])
@login_required
@require_generation
def api_text_to_speech():
    """Text to speech with tier-based voice access validation"""
    import elevenlabs_service
    import tier_service
    
    data = request.json
    text = data.get('text', '')
    voice_id = data.get('voice_id', 'EXAVITQu4vr4xnSDxMaL')
    
    if not text:
        return jsonify({'error': 'No text provided'}), 400
    
    limits = tier_service.get_tier_limits()
    voice_limit = limits.get('voiceover_voices', 5)
    
    if voice_limit != -1:
        all_voices = elevenlabs_service.get_voices()
        if 'voices' in all_voices:
            premade = [v for v in all_voices['voices'] if v.get('category') == 'premade']
            cloned = [v for v in all_voices['voices'] if v.get('category') == 'cloned']
            allowed_premade = premade[:voice_limit]
            allowed_ids = [v['voice_id'] for v in allowed_premade + cloned]
            
            if voice_id not in allowed_ids:
                tier = tier_service.get_user_tier()
                return jsonify({
                    'error': f'This voice requires a higher subscription tier. Your {tier} plan includes {voice_limit} voices.',
                    'upgrade_required': True,
                    'current_tier': tier,
                    'voice_limit': voice_limit
                }), 403
    
    result = elevenlabs_service.text_to_speech(text, voice_id=voice_id)
    
    if 'error' in result:
        return jsonify(result), 500
    
    if 'audio_data' in result:
        from flask import Response
        return Response(result['audio_data'], mimetype='audio/mpeg')
    
    return jsonify(result)


@app.route('/api/elevenlabs/clone-voice', methods=['POST'])
@login_required
@require_generation
def api_clone_voice():
    """Clone a voice from audio samples - Pro/Business tier only"""
    import elevenlabs_service
    import tier_service
    
    # Check tier access
    limits = tier_service.get_tier_limits()
    if not limits.get('voice_cloning', False):
        return jsonify({
            'error': 'Voice cloning is only available on Pro and Business plans',
            'upgrade_required': True,
            'feature': 'voice_cloning',
            'required_tier': 'pro'
        }), 403
    
    if 'audio' not in request.files:
        return jsonify({'error': 'No audio file provided'}), 400
    
    audio_file = request.files['audio']
    voice_name = request.form.get('name', 'My Cloned Voice')
    description = request.form.get('description', 'Custom cloned voice')
    
    if not audio_file.filename:
        return jsonify({'error': 'No audio file selected'}), 400
    
    # Save temp file
    import tempfile
    import os as temp_os
    temp_dir = tempfile.mkdtemp()
    temp_path = temp_os.path.join(temp_dir, audio_file.filename)
    audio_file.save(temp_path)
    
    try:
        # Clone voice with file path
        with open(temp_path, 'rb') as f:
            result = elevenlabs_service.clone_voice(voice_name, [f], description)
        
        # Clean up
        temp_os.remove(temp_path)
        temp_os.rmdir(temp_dir)
        
        if 'error' in result:
            return jsonify(result), 500
        
        return jsonify(result)
    except Exception as e:
        # Clean up on error
        if temp_os.path.exists(temp_path):
            temp_os.remove(temp_path)
        if temp_os.path.exists(temp_dir):
            temp_os.rmdir(temp_dir)
        return jsonify({'error': str(e)}), 500


@app.route('/api/elevenlabs/my-voices', methods=['GET'])
@login_required
def api_get_my_voices():
    """Get user's cloned voices"""
    import elevenlabs_service
    result = elevenlabs_service.get_voices()
    if 'error' in result:
        return jsonify(result), 500
    
    # Filter to only show cloned voices (category = 'cloned')
    cloned_voices = [v for v in result.get('voices', []) if v.get('category') == 'cloned']
    return jsonify({'voices': cloned_voices})


@app.route('/api/elevenlabs/speech-to-speech', methods=['POST'])
@login_required
@require_generation
def api_speech_to_speech():
    """Transform audio from one voice to another - Pro/Business tier only"""
    import elevenlabs_service
    import tier_service
    
    # Check tier access (same as voice cloning)
    limits = tier_service.get_tier_limits()
    if not limits.get('voice_cloning', False):
        return jsonify({
            'error': 'Voice transformation is only available on Pro and Business plans',
            'upgrade_required': True,
            'feature': 'voice_transformation',
            'required_tier': 'pro'
        }), 403
    
    if 'audio' not in request.files:
        return jsonify({'error': 'No audio file provided'}), 400
    
    audio_file = request.files['audio']
    voice_id = request.form.get('voice_id')
    
    if not voice_id:
        return jsonify({'error': 'No target voice selected'}), 400
    
    if not audio_file.filename:
        return jsonify({'error': 'No audio file selected'}), 400
    
    # Save temp file
    import tempfile
    import os as temp_os
    import hashlib
    temp_dir = tempfile.mkdtemp()
    temp_path = temp_os.path.join(temp_dir, audio_file.filename)
    audio_file.save(temp_path)
    
    try:
        # Generate output path
        output_dir = 'voiceovers'
        temp_os.makedirs(output_dir, exist_ok=True)
        filename = f"sts_{hashlib.md5(open(temp_path, 'rb').read()[:1024]).hexdigest()[:8]}_{voice_id[:8]}.mp3"
        output_path = temp_os.path.join(output_dir, filename)
        
        result = elevenlabs_service.speech_to_speech(temp_path, voice_id, output_path=output_path)
        
        # Clean up input file
        temp_os.remove(temp_path)
        temp_os.rmdir(temp_dir)
        
        if 'error' in result:
            return jsonify(result), 500
        
        return jsonify({
            'success': True,
            'download_url': f'/voiceovers/{filename}'
        })
    except Exception as e:
        # Clean up on error
        if temp_os.path.exists(temp_path):
            temp_os.remove(temp_path)
        if temp_os.path.exists(temp_dir):
            temp_os.rmdir(temp_dir)
        return jsonify({'error': str(e)}), 500


@app.route('/api/elevenlabs/demo-script', methods=['GET'])
def api_get_demo_script():
    import elevenlabs_service
    script = elevenlabs_service.get_demo_script()
    return jsonify({'script': script})


@app.route('/api/elevenlabs/generate-demo', methods=['POST'])
@login_required
def api_generate_demo_audio():
    import elevenlabs_service
    result = elevenlabs_service.generate_demo_audio()
    return jsonify(result)


@app.route('/api/elevenlabs/voiceover', methods=['POST'])
@login_required
def api_generate_voiceover():
    """Generate voiceover with tier-based voice access validation"""
    import elevenlabs_service
    import tier_service
    
    data = request.json
    text = data.get('text', '')
    voice_id = data.get('voice_id', 'EXAVITQu4vr4xnSDxMaL')
    clip_id = data.get('clip_id')
    
    if not text:
        return jsonify({'error': 'No text provided'}), 400
    
    limits = tier_service.get_tier_limits()
    voice_limit = limits.get('voiceover_voices', 5)
    
    if voice_limit != -1:
        all_voices = elevenlabs_service.get_voices()
        if 'voices' in all_voices:
            premade = [v for v in all_voices['voices'] if v.get('category') == 'premade']
            cloned = [v for v in all_voices['voices'] if v.get('category') == 'cloned']
            allowed_premade = premade[:voice_limit]
            allowed_ids = [v['voice_id'] for v in allowed_premade + cloned]
            
            if voice_id not in allowed_ids:
                tier = tier_service.get_user_tier()
                return jsonify({
                    'error': f'This voice requires a higher subscription tier. Your {tier} plan includes {voice_limit} voices.',
                    'upgrade_required': True,
                    'current_tier': tier,
                    'voice_limit': voice_limit
                }), 403
    
    output_dir = 'voiceovers'
    os.makedirs(output_dir, exist_ok=True)
    
    import hashlib
    filename = f"voiceover_{clip_id or hashlib.md5(text.encode()).hexdigest()[:8]}.mp3"
    output_path = os.path.join(output_dir, filename)
    
    result = elevenlabs_service.text_to_speech(text, voice_id=voice_id, output_path=output_path)
    
    if 'error' in result:
        return jsonify(result), 500
    
    return jsonify({
        'success': True,
        'file_path': output_path,
        'download_url': f'/voiceovers/{filename}'
    })


@app.route('/voiceovers/<path:filename>')
def serve_voiceover(filename):
    return send_from_directory('voiceovers', filename)


@app.route('/static/demo/<path:filename>')
def serve_demo_audio(filename):
    return send_from_directory('static/demo', filename)


@app.route('/api/targeting/user/<username>', methods=['GET'])
def api_get_twitter_user(username):
    import twitter_service
    result = twitter_service.get_user_info(username)
    return jsonify(result)


@app.route('/api/targeting/tweets/<username>', methods=['GET'])
def api_get_user_tweets(username):
    import twitter_service
    limit = request.args.get('limit', 20, type=int)
    result = twitter_service.get_user_tweets(username, limit=limit)
    return jsonify(result)


@app.route('/api/targeting/search', methods=['GET'])
def api_search_tweets():
    import twitter_service
    query = request.args.get('q', '')
    query_type = request.args.get('type', 'Latest')
    limit = request.args.get('limit', 20, type=int)
    
    if not query:
        return jsonify({'error': 'No query provided'}), 400
    
    result = twitter_service.search_tweets(query, query_type=query_type, limit=limit)
    return jsonify(result)


@app.route('/api/targeting/viral/<username>', methods=['GET'])
def api_get_viral_tweets(username):
    import twitter_service
    min_likes = request.args.get('min_likes', 1000, type=int)
    result = twitter_service.get_viral_tweets(username, min_likes=min_likes)
    return jsonify(result)


@app.route('/api/targeting/videos/<username>', methods=['GET'])
def api_get_video_tweets(username):
    import twitter_service
    result = twitter_service.get_video_tweets(username)
    return jsonify(result)


@app.route('/api/targeting/capture', methods=['POST'])
def api_capture_content():
    """Capture X content and add to Frenzy for processing"""
    import twitter_service
    from models import Video
    
    data = request.json
    username = data.get('username', '').replace('@', '')
    tweet_url = data.get('tweet_url')
    
    if tweet_url:
        video = Video(
            url=tweet_url,
            status='pending',
            user_id=current_user.id if current_user.is_authenticated else None
        )
        db.session.add(video)
        db.session.commit()
        
        thread = threading.Thread(
            target=download_video_task,
            args=(video.id, tweet_url, current_user.id if current_user.is_authenticated else None)
        )
        thread.start()
        
        return jsonify({
            'success': True,
            'video_id': video.id,
            'message': 'Content captured and downloading'
        })
    
    if username:
        result = twitter_service.get_video_tweets(username)
        if 'error' in result:
            return jsonify(result), 500
        
        return jsonify({
            'success': True,
            'videos_found': result.get('count', 0),
            'tweets': result.get('tweets', [])
        })
    
    return jsonify({'error': 'Provide username or tweet_url'}), 400


from datetime import datetime


# ============== STRIPE PAYMENT ROUTES ==============

@app.route('/api/stripe/config', methods=['GET'])
def get_stripe_config():
    """Get Stripe publishable key for frontend"""
    try:
        from stripe_service import stripe_service
        publishable_key = stripe_service.get_publishable_key()
        return jsonify({'publishableKey': publishable_key})
    except Exception as e:
        logging.error(f"Stripe config error: {e}")
        return jsonify({'error': 'Stripe not configured'}), 500


@app.route('/api/stripe/products', methods=['GET'])
def get_stripe_products():
    """Get all active products with prices - cached for 10 minutes"""
    # Check cache first (Stripe data rarely changes)
    cache_key = "stripe_products"
    cached = api_cache.get(cache_key)
    if cached:
        return jsonify(cached)
    
    try:
        from stripe_service import stripe_service
        prices = stripe_service.list_prices(active=True)
        
        products_map = {}
        for price in prices:
            product = price.product
            if isinstance(product, str):
                continue
            
            product_id = product.id
            if product_id not in products_map:
                products_map[product_id] = {
                    'id': product_id,
                    'name': product.name,
                    'description': product.description,
                    'metadata': dict(product.metadata) if product.metadata else {},
                    'prices': []
                }
            
            products_map[product_id]['prices'].append({
                'id': price.id,
                'unit_amount': price.unit_amount,
                'currency': price.currency,
                'interval': price.recurring.interval if price.recurring else None,
                'metadata': dict(price.metadata) if price.metadata else {}
            })
        
        result = {'products': list(products_map.values())}
        # Cache for 10 minutes (600 seconds) - prices rarely change
        api_cache.set(cache_key, result, ttl=600)
        return jsonify(result)
    except Exception as e:
        logging.error(f"Stripe products error: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/stripe/checkout', methods=['POST'])
@require_login
@rate_limit(limit=5, window=60)  # 5 checkout attempts per minute
@require_billing
def create_checkout_session():
    """Create a Stripe checkout session for subscription"""
    from stripe_service import stripe_service, get_credits_limit
    from models import User
    
    data = request.get_json()
    price_id = data.get('priceId')
    
    if not price_id:
        return jsonify({'error': 'Price ID is required'}), 400
    
    user = current_user
    
    try:
        if not user.stripe_customer_id:
            customer = stripe_service.create_customer(
                email=user.email or f"{user.id}@frenzy.user",
                user_id=user.id,
                name=f"{user.first_name or ''} {user.last_name or ''}".strip() or None
            )
            user.stripe_customer_id = customer.id
            db.session.commit()
        
        base_url = os.environ.get('APP_BASE_URL', f"https://{request.host}")
        success_url = f"{base_url}/dashboard?checkout=success"
        cancel_url = f"{base_url}/dashboard?checkout=cancelled"
        
        session = stripe_service.create_checkout_session(
            customer_id=user.stripe_customer_id,
            price_id=price_id,
            success_url=success_url,
            cancel_url=cancel_url
        )
        
        return jsonify({'url': session.url})
    except Exception as e:
        logging.error(f"Checkout session error: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/stripe/portal', methods=['POST'])
@require_login
def create_customer_portal():
    """Create a customer portal session for managing subscription"""
    from stripe_service import stripe_service
    
    user = current_user
    
    if not user.stripe_customer_id:
        return jsonify({'error': 'No subscription found'}), 400
    
    try:
        base_url = os.environ.get('APP_BASE_URL', f"https://{request.host}")
        return_url = f"{base_url}/dashboard"
        
        session = stripe_service.create_customer_portal_session(
            customer_id=user.stripe_customer_id,
            return_url=return_url
        )
        
        return jsonify({'url': session.url})
    except Exception as e:
        logging.error(f"Portal session error: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/stripe/subscription', methods=['GET'])
@require_login
def get_subscription_status():
    """Get current user's subscription status"""
    from stripe_service import stripe_service
    
    user = current_user
    
    if not user.stripe_subscription_id:
        return jsonify({
            'subscription': None,
            'tier': user.subscription_tier or 'free',
            'credits_used': user.credits_used or 0,
            'credits_limit': user.credits_limit or 30
        })
    
    try:
        subscription = stripe_service.get_subscription(user.stripe_subscription_id)
        
        if subscription:
            return jsonify({
                'subscription': {
                    'id': subscription.id,
                    'status': subscription.status,
                    'current_period_end': subscription.current_period_end,
                    'cancel_at_period_end': subscription.cancel_at_period_end
                },
                'tier': user.subscription_tier or 'free',
                'credits_used': user.credits_used or 0,
                'credits_limit': user.credits_limit or 30
            })
        else:
            return jsonify({
                'subscription': None,
                'tier': 'free',
                'credits_used': user.credits_used or 0,
                'credits_limit': 30
            })
    except Exception as e:
        logging.error(f"Subscription status error: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/wallet', methods=['GET'])
@require_login
def api_get_wallet():
    """Get user's token wallet info - cached for 15 seconds"""
    # Check cache first
    cache_key = f"user_wallet:{current_user.id}"
    cached = api_cache.get(cache_key)
    if cached:
        return jsonify(cached)
    
    from wallet_service import wallet_service
    
    result = wallet_service.get_or_create_wallet(current_user.id, current_user.wallet_address)
    if 'error' in result:
        return jsonify(result), 400
    
    response = {'success': True, 'wallet': result}
    # Cache for 15 seconds
    api_cache.set(cache_key, response, ttl=15)
    return jsonify(response)


@app.route('/api/wallet/deposit', methods=['GET'])
@require_login
def api_get_deposit_info():
    """Get deposit address and instructions"""
    from wallet_service import wallet_service
    
    chain = request.args.get('chain', 'solana')
    result = wallet_service.get_deposit_info(current_user.id, chain)
    if 'error' in result:
        return jsonify(result), 400
    return jsonify({'success': True, **result})


@app.route('/api/wallet/withdraw', methods=['POST'])
@require_login
@rate_limit(limit=3, window=300)  # 3 withdrawals per 5 minutes
def api_request_withdrawal():
    """Request a withdrawal from wallet"""
    from wallet_service import wallet_service
    
    data = request.get_json()
    amount = data.get('amount')
    to_address = data.get('to_address')
    token_symbol = data.get('token_symbol', 'FRENZY')
    
    if not amount or not to_address:
        return jsonify({'error': 'Amount and to_address required'}), 400
    
    try:
        amount = float(amount)
    except ValueError:
        return jsonify({'error': 'Invalid amount'}), 400
    
    result = wallet_service.request_withdrawal(
        current_user.id, amount, to_address, token_symbol
    )
    if 'error' in result:
        return jsonify(result), 400
    return jsonify(result)


@app.route('/api/wallet/subscribe', methods=['POST'])
@require_login
@rate_limit(limit=5, window=60)  # 5 subscription attempts per minute
def api_pay_subscription_with_tokens():
    """Pay for subscription using token balance"""
    from wallet_service import wallet_service
    
    data = request.get_json()
    tier = data.get('tier')
    
    if not tier:
        return jsonify({'error': 'Tier required'}), 400
    
    result = wallet_service.pay_subscription(current_user.id, tier)
    if 'error' in result:
        return jsonify(result), 400
    return jsonify(result)


@app.route('/api/wallet/prices', methods=['GET'])
def api_get_token_prices():
    """Get subscription prices with token discount"""
    from wallet_service import wallet_service
    
    prices = wallet_service.get_subscription_prices()
    return jsonify({'success': True, 'prices': prices})


@app.route('/api/wallet/transactions', methods=['GET'])
@require_login
def api_get_wallet_transactions():
    """Get transaction history"""
    from wallet_service import wallet_service
    
    limit = request.args.get('limit', 50, type=int)
    transactions = wallet_service.get_transaction_history(current_user.id, limit)
    return jsonify({'success': True, 'transactions': transactions})


@app.route('/api/wallet/auto-renew', methods=['POST'])
@require_login
def api_set_auto_renew():
    """Enable/disable auto-renewal from token balance"""
    from models import TokenWallet
    
    data = request.get_json()
    enabled = data.get('enabled', True)
    
    wallet = TokenWallet.query.filter_by(user_id=current_user.id).first()
    if not wallet:
        return jsonify({'error': 'Wallet not found'}), 404
    
    wallet.auto_renew_enabled = enabled
    db.session.commit()
    
    return jsonify({
        'success': True,
        'auto_renew_enabled': wallet.auto_renew_enabled
    })


@app.route('/api/wallet/verify-deposit', methods=['POST'])
@require_login
@rate_limit(limit=10, window=60)  # 10 deposit verifications per minute
def api_verify_deposit():
    """Submit a transaction hash for automatic on-chain verification
    
    Uses Helius RPC to verify the transaction reached the treasury with correct memo.
    If valid, credits the balance immediately. Otherwise, creates pending record for manual review.
    """
    from models import TokenTransaction, TokenWallet
    from helius_client import deposit_verifier
    from wallet_service import wallet_service
    
    data = request.get_json()
    tx_hash = data.get('tx_hash')
    
    if not tx_hash:
        return jsonify({'error': 'Transaction hash required'}), 400
    
    if len(tx_hash) < 20:
        return jsonify({'error': 'Invalid transaction hash'}), 400
    
    existing = TokenTransaction.query.filter_by(tx_hash=tx_hash).first()
    if existing:
        return jsonify({'error': 'This transaction has already been submitted', 'status': existing.status}), 400
    
    wallet = TokenWallet.query.filter_by(user_id=current_user.id).first()
    if not wallet:
        return jsonify({'error': 'Wallet not found'}), 404
    
    expected_memo = wallet.deposit_memo or f"frenzy-{current_user.id[:8]}"
    verification = deposit_verifier.verify_deposit(tx_hash, expected_memo)
    
    if verification.get('valid'):
        result = wallet_service.record_deposit(
            user_id=current_user.id,
            amount=verification['amount'],
            tx_hash=tx_hash,
            chain='solana',
            token_symbol=verification.get('token_symbol', 'FRENZY'),
            from_address=verification.get('from_address'),
            admin_user_id='helius_auto_verify'
        )
        
        if 'error' in result:
            return jsonify({'error': result['error']}), 400
        
        return jsonify({
            'success': True,
            'verified': True,
            'amount': verification['amount'],
            'new_balance': result['new_balance'],
            'message': f"Deposit verified! {verification['amount']} tokens credited to your balance."
        })
    else:
        pending_tx = TokenTransaction(
            wallet_id=wallet.id,
            user_id=current_user.id,
            tx_type='deposit',
            amount=0,
            token_symbol='FRENZY',
            chain='solana',
            tx_hash=tx_hash,
            to_address=os.environ.get('FRENZY_TREASURY_ADDRESS', ''),
            status='pending_verification',
            notes=f"Auto-verify failed: {verification.get('error', 'Unknown error')} - awaiting manual review"
        )
        db.session.add(pending_tx)
        db.session.commit()
        
        return jsonify({
            'success': True,
            'verified': False,
            'tx_id': pending_tx.id,
            'reason': verification.get('error', 'Verification failed'),
            'message': 'Transaction submitted for manual review. If valid, your balance will be credited within 24 hours.'
        })


@app.route('/api/admin/wallet/approve-deposit', methods=['POST'])
@require_login
def api_admin_approve_deposit():
    """Admin: Approve a pending deposit after verifying on-chain"""
    from wallet_service import wallet_service
    from models import TokenTransaction
    
    if current_user.subscription_tier != 'admin':
        return jsonify({'error': 'Admin access required'}), 403
    
    data = request.get_json()
    tx_id = data.get('tx_id')
    amount = data.get('amount')
    from_address = data.get('from_address')
    
    if not tx_id or not amount:
        return jsonify({'error': 'tx_id and amount required'}), 400
    
    tx = TokenTransaction.query.get(tx_id)
    if not tx:
        return jsonify({'error': 'Transaction not found'}), 404
    
    if tx.status != 'pending_verification':
        return jsonify({'error': f'Transaction is not pending (status: {tx.status})'}), 400
    
    result = wallet_service.record_deposit(
        user_id=tx.user_id,
        amount=float(amount),
        tx_hash=tx.tx_hash,
        chain=tx.chain,
        token_symbol=tx.token_symbol,
        from_address=from_address,
        admin_user_id=current_user.id
    )
    
    return jsonify(result)


@app.route('/api/admin/wallet/approve-withdrawal', methods=['POST'])
@require_login
def api_admin_approve_withdrawal():
    """Admin: Approve and process a pending withdrawal"""
    from wallet_service import wallet_service
    
    if current_user.subscription_tier != 'admin':
        return jsonify({'error': 'Admin access required'}), 403
    
    data = request.get_json()
    tx_id = data.get('tx_id')
    on_chain_tx_hash = data.get('tx_hash')
    
    if not tx_id:
        return jsonify({'error': 'tx_id required'}), 400
    
    result = wallet_service.approve_withdrawal(
        tx_id=int(tx_id),
        admin_user_id=current_user.id,
        on_chain_tx_hash=on_chain_tx_hash
    )
    
    if 'error' in result:
        return jsonify(result), 400
    return jsonify(result)


@app.route('/api/admin/wallet/reject-withdrawal', methods=['POST'])
@require_login
def api_admin_reject_withdrawal():
    """Admin: Reject a pending withdrawal and release reserved funds"""
    from wallet_service import wallet_service
    
    if current_user.subscription_tier != 'admin':
        return jsonify({'error': 'Admin access required'}), 403
    
    data = request.get_json()
    tx_id = data.get('tx_id')
    reason = data.get('reason')
    
    if not tx_id:
        return jsonify({'error': 'tx_id required'}), 400
    
    result = wallet_service.reject_withdrawal(
        tx_id=int(tx_id),
        admin_user_id=current_user.id,
        reason=reason
    )
    
    if 'error' in result:
        return jsonify(result), 400
    return jsonify(result)


@app.route('/api/admin/wallet/pending', methods=['GET'])
@require_login
def api_admin_pending_transactions():
    """Admin: Get all pending deposit and withdrawal requests"""
    from models import TokenTransaction
    
    if current_user.subscription_tier != 'admin':
        return jsonify({'error': 'Admin access required'}), 403
    
    pending_deposits = TokenTransaction.query.filter_by(
        tx_type='deposit', status='pending_verification'
    ).order_by(TokenTransaction.created_at.desc()).all()
    
    pending_withdrawals = TokenTransaction.query.filter(
        TokenTransaction.tx_type == 'withdrawal',
        TokenTransaction.status.in_(['pending', 'pending_approval'])
    ).order_by(TokenTransaction.created_at.desc()).all()
    
    return jsonify({
        'pending_deposits': [{
            'id': tx.id,
            'user_id': tx.user_id,
            'tx_hash': tx.tx_hash,
            'chain': tx.chain,
            'created_at': tx.created_at.isoformat() if tx.created_at else None
        } for tx in pending_deposits],
        'pending_withdrawals': [{
            'id': tx.id,
            'user_id': tx.user_id,
            'amount': abs(tx.amount),
            'to_address': tx.to_address,
            'status': tx.status,
            'created_at': tx.created_at.isoformat() if tx.created_at else None
        } for tx in pending_withdrawals]
    })


@app.route('/api/stripe/webhook', methods=['POST'])
@csrf.exempt
def stripe_webhook():
    """Handle Stripe webhook events - CSRF exempt as Stripe signs requests"""
    from stripe_service import stripe_service, get_tier_from_price_id, get_credits_limit, handle_avatar_pack_purchase
    from tier_service import add_avatar_minutes, refresh_avatar_balance
    from models import User
    import stripe
    
    payload = request.get_data()
    sig_header = request.headers.get('Stripe-Signature')
    
    try:
        event = stripe_service.construct_webhook_event(payload, sig_header)
        
        if not event:
            event = stripe.Event.construct_from(
                request.get_json(), stripe.api_key
            )
        
        event_type = event.get('type', '')
        event_data = event.get('data', {}).get('object', {})
        
        if event_type == 'checkout.session.completed':
            avatar_result = handle_avatar_pack_purchase(event_data)
            if avatar_result.get('handled'):
                user_id = avatar_result.get('user_id')
                minutes = avatar_result.get('minutes', 0)
                user = User.query.get(user_id)
                if user and minutes > 0:
                    add_avatar_minutes(
                        user=user,
                        minutes=minutes,
                        source='addon_purchase',
                        reference_type='checkout',
                        reference_id=avatar_result.get('session_id'),
                        notes=f"Purchased {avatar_result.get('pack_key')} pack ({minutes} minutes)"
                    )
                    logging.info(f"User {user_id} purchased {minutes} avatar minutes")
                return jsonify({'received': True})
        
        result = stripe_service.handle_webhook_event(event)
        
        if result.get('handled'):
            action = result.get('action')
            customer_id = result.get('customer_id')
            
            if customer_id:
                user = User.query.filter_by(stripe_customer_id=customer_id).first()
                
                if user:
                    if action == 'subscription_created':
                        from datetime import timedelta
                        from email_service import email_service
                        
                        user.stripe_subscription_id = result.get('subscription_id')
                        
                        subscription = stripe_service.get_subscription(result.get('subscription_id'))
                        if subscription and subscription.get('items'):
                            price_id = subscription['items']['data'][0]['price']['id']
                            tier = get_tier_from_price_id(price_id)
                            user.subscription_tier = tier
                            user.credits_limit = get_credits_limit(tier)
                        
                        was_restricted = user.is_restricted
                        if user.is_restricted:
                            user.subscription_canceled_at = None
                            user.grace_period_ends_at = None
                            user.is_restricted = False
                            user.restriction_reason = None
                            user.last_notification_sent = None
                            logging.info(f"User {user.id} subscription reactivated - restrictions cleared")
                        
                        db.session.commit()
                        logging.info(f"User {user.id} subscribed: {user.subscription_tier}")
                        
                        if was_restricted:
                            try:
                                email_service.send_subscription_reactivated(
                                    user.email,
                                    user.first_name,
                                    user.subscription_tier
                                )
                            except Exception as email_err:
                                logging.error(f"Failed to send reactivation email: {email_err}")
                    
                    elif action == 'subscription_updated':
                        from email_service import email_service
                        
                        user.stripe_subscription_id = result.get('subscription_id')
                        price_id = result.get('price_id')
                        if price_id:
                            tier = get_tier_from_price_id(price_id)
                            user.subscription_tier = tier
                            user.credits_limit = get_credits_limit(tier)
                        
                        status = result.get('status')
                        if status in ['past_due', 'unpaid', 'canceled']:
                            user.subscription_tier = 'free'
                            user.credits_limit = 60
                        elif status == 'active' and user.is_restricted:
                            was_restricted = True
                            user.subscription_canceled_at = None
                            user.grace_period_ends_at = None
                            user.is_restricted = False
                            user.restriction_reason = None
                            user.last_notification_sent = None
                            logging.info(f"User {user.id} subscription reactivated via update - restrictions cleared")
                            
                            try:
                                email_service.send_subscription_reactivated(
                                    user.email,
                                    user.first_name,
                                    user.subscription_tier
                                )
                            except Exception as email_err:
                                logging.error(f"Failed to send reactivation email: {email_err}")
                        
                        db.session.commit()
                        logging.info(f"User {user.id} subscription updated: {user.subscription_tier}")
                    
                    elif action == 'subscription_cancelled':
                        from datetime import datetime as dt, timedelta
                        from email_service import email_service
                        
                        user.stripe_subscription_id = None
                        user.subscription_tier = 'free'
                        user.credits_limit = 60
                        
                        user.subscription_canceled_at = dt.now()
                        user.grace_period_ends_at = dt.now() + timedelta(days=30)
                        user.is_restricted = True
                        user.restriction_reason = 'subscription_canceled'
                        user.last_notification_sent = 'cancellation'
                        
                        db.session.commit()
                        logging.info(f"User {user.id} subscription cancelled, grace period ends {user.grace_period_ends_at}")
                        
                        try:
                            email_service.send_subscription_canceled(
                                user.email,
                                user.first_name,
                                user.grace_period_ends_at
                            )
                        except Exception as email_err:
                            logging.error(f"Failed to send cancellation email: {email_err}")
                    
                    elif action == 'payment_failed':
                        from email_service import email_service
                        from datetime import datetime
                        
                        logging.warning(f"Payment failed for user {user.id}")
                        
                        user.payment_failed_at = datetime.now()
                        db.session.commit()
                        
                        next_attempt = result.get('next_payment_attempt')
                        if next_attempt:
                            retry_date = datetime.fromtimestamp(next_attempt).strftime('%B %d, %Y')
                        else:
                            retry_date = 'within 3-5 days'
                        
                        try:
                            email_service.send_payment_failed(
                                user.email,
                                user.first_name,
                                user.subscription_tier,
                                retry_date
                            )
                            logging.info(f"Sent payment failed email to {user.email}")
                        except Exception as email_err:
                            logging.error(f"Failed to send payment failed email: {email_err}")
                    
                    elif action == 'payment_succeeded':
                        from email_service import email_service
                        from datetime import datetime
                        
                        amount_paid = result.get('amount_paid', 0)
                        amount_str = f"${amount_paid / 100:.2f}" if amount_paid else "your subscription"
                        
                        period_end = result.get('period_end')
                        if period_end:
                            next_billing = datetime.fromtimestamp(period_end).strftime('%B %d, %Y')
                            user.billing_cycle_end = datetime.fromtimestamp(period_end)
                        else:
                            next_billing = 'next month'
                        
                        user.credits_used = 0
                        user.payment_failed_at = None
                        user.low_credits_notified_at = None
                        db.session.commit()
                        
                        try:
                            email_service.send_payment_success(
                                user.email,
                                user.first_name,
                                user.subscription_tier,
                                amount_str,
                                next_billing
                            )
                            logging.info(f"Sent payment success email to {user.email}")
                        except Exception as email_err:
                            logging.error(f"Failed to send payment success email: {email_err}")
                    
                    elif action == 'credit_refill':
                        from lifecycle_service import log_lifecycle_event
                        
                        credits_to_add = result.get('credits', 0)
                        if credits_to_add > 0:
                            user.credits_limit = (user.credits_limit or 0) + credits_to_add
                            db.session.commit()
                            
                            log_lifecycle_event(
                                user.id,
                                'credits_refill_completed',
                                'monetization',
                                {'credits_added': credits_to_add, 'new_limit': user.credits_limit}
                            )
                            
                            logging.info(f"User {user.id} received {credits_to_add} credits refill, new limit: {user.credits_limit}")
            
            elif action == 'credit_refill' and result.get('user_id'):
                refill_user = User.query.get(result.get('user_id'))
                if refill_user:
                    from lifecycle_service import log_lifecycle_event
                    
                    credits_to_add = result.get('credits', 0)
                    if credits_to_add > 0:
                        refill_user.credits_limit = (refill_user.credits_limit or 0) + credits_to_add
                        db.session.commit()
                        
                        log_lifecycle_event(
                            refill_user.id,
                            'credits_refill_completed',
                            'monetization',
                            {'credits_added': credits_to_add, 'new_limit': refill_user.credits_limit}
                        )
                        
                        logging.info(f"User {refill_user.id} received {credits_to_add} credits refill via user_id, new limit: {refill_user.credits_limit}")
        
        return jsonify({'received': True})
    except Exception as e:
        logging.error(f"Webhook error: {e}")
        return jsonify({'error': str(e)}), 400


AVATARS_DIR = os.path.join(os.getcwd(), 'avatars')
MOTION_CAPTURES_DIR = os.path.join(os.getcwd(), 'motion_captures')
os.makedirs(AVATARS_DIR, exist_ok=True)
os.makedirs(MOTION_CAPTURES_DIR, exist_ok=True)


@app.route('/avatar-studio')
@require_login
def avatar_studio():
    """Live Avatar Studio page"""
    return render_template('avatar_studio.html')


@app.route('/live-studio')
@require_login
def live_studio():
    """Live Studio - streaming and recording"""
    response = make_response(render_template('live_studio.html'))
    response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Expires'] = '0'
    return response


RECORDINGS_DIR = os.path.join(os.getcwd(), 'recordings')
os.makedirs(RECORDINGS_DIR, exist_ok=True)


@app.route('/api/live-recordings', methods=['POST'])
@require_login
def upload_live_recording():
    """Upload a live studio recording"""
    import uuid
    
    if 'recording' not in request.files:
        return jsonify({'error': 'No recording file provided'}), 400
    
    file = request.files['recording']
    if file.filename == '':
        return jsonify({'error': 'No file selected'}), 400
    
    # Validate file size (max 500MB for recordings)
    file.seek(0, 2)
    size = file.tell()
    file.seek(0)
    
    max_size = 500 * 1024 * 1024  # 500MB
    if size > max_size:
        return jsonify({'error': 'Recording too large (max 500MB)'}), 400
    
    # Generate unique filename
    filename = f"{current_user.id}_{uuid.uuid4()}.webm"
    filepath = os.path.join(RECORDINGS_DIR, filename)
    
    try:
        file.save(filepath)
        
        return jsonify({
            'success': True,
            'recording': {
                'filename': filename,
                'size': size,
                'path': f'/recordings/{filename}'
            }
        })
    except Exception as e:
        logging.error(f"Failed to save recording: {e}")
        return jsonify({'error': 'Failed to save recording'}), 500


@app.route('/api/live-recordings', methods=['GET'])
@require_login
def get_live_recordings():
    """Get user's live recordings"""
    import glob
    
    user_recordings = glob.glob(os.path.join(RECORDINGS_DIR, f"{current_user.id}_*.webm"))
    
    recordings = []
    for filepath in sorted(user_recordings, key=os.path.getmtime, reverse=True):
        filename = os.path.basename(filepath)
        recordings.append({
            'filename': filename,
            'path': f'/recordings/{filename}',
            'size': os.path.getsize(filepath),
            'created_at': datetime.fromtimestamp(os.path.getmtime(filepath)).isoformat()
        })
    
    return jsonify({'recordings': recordings})


@app.route('/recordings/<filename>')
@require_login
def serve_recording(filename):
    """Serve recording files"""
    # Security check: only serve user's own recordings
    if not filename.startswith(current_user.id + '_'):
        return jsonify({'error': 'Access denied'}), 403
    
    return send_from_directory(RECORDINGS_DIR, filename)


# Stream key encryption using Fernet
_cached_encryption_key = None

def get_encryption_key():
    """Get encryption key for stream keys - requires secure secret, no fallback"""
    global _cached_encryption_key
    if _cached_encryption_key:
        return _cached_encryption_key
    
    from cryptography.fernet import Fernet
    import base64
    import hashlib
    import secrets
    
    secret = os.environ.get('ENCRYPTION_KEY') or os.environ.get('SESSION_SECRET_KEY')
    
    if not secret:
        secret = secrets.token_hex(32)
        os.environ['ENCRYPTION_KEY'] = secret
        logging.warning("ENCRYPTION_KEY not set - generated ephemeral key. Set ENCRYPTION_KEY for persistent encryption.")
    
    key = hashlib.sha256(secret.encode()).digest()
    _cached_encryption_key = Fernet(base64.urlsafe_b64encode(key))
    return _cached_encryption_key


def encrypt_stream_key(plain_key):
    """Encrypt a stream key"""
    fernet = get_encryption_key()
    return fernet.encrypt(plain_key.encode()).decode()


def decrypt_stream_key(encrypted_key):
    """Decrypt a stream key"""
    fernet = get_encryption_key()
    return fernet.decrypt(encrypted_key.encode()).decode()


@app.route('/api/stream-destinations', methods=['GET'])
@require_login
def get_stream_destinations():
    """Get user's stream destinations"""
    from models import StreamDestination
    
    destinations = StreamDestination.query.filter_by(
        user_id=current_user.id,
        is_active=True
    ).order_by(StreamDestination.created_at.desc()).all()
    
    return jsonify({
        'destinations': [{
            'id': d.id,
            'name': d.name,
            'platform': d.platform,
            'rtmp_url': d.rtmp_url,
            'last_used_at': d.last_used_at.isoformat() if d.last_used_at else None,
            'created_at': d.created_at.isoformat()
        } for d in destinations]
    })


@app.route('/api/stream-destinations', methods=['POST'])
@require_login
def create_stream_destination():
    """Create a new stream destination with encrypted stream key"""
    from models import StreamDestination
    
    data = request.get_json() or {}
    
    name = data.get('name', '').strip()
    platform = data.get('platform', '').strip()
    stream_key = data.get('stream_key', '').strip()
    rtmp_url = data.get('rtmp_url', '').strip() if platform == 'custom' else None
    
    if not name:
        return jsonify({'error': 'Name is required'}), 400
    if not platform or platform not in ['youtube', 'twitch', 'custom']:
        return jsonify({'error': 'Valid platform is required (youtube, twitch, custom)'}), 400
    if not stream_key:
        return jsonify({'error': 'Stream key is required'}), 400
    if platform == 'custom' and not rtmp_url:
        return jsonify({'error': 'RTMP URL is required for custom destinations'}), 400
    
    # Encrypt the stream key
    encrypted_key = encrypt_stream_key(stream_key)
    
    destination = StreamDestination(
        user_id=current_user.id,
        name=name,
        platform=platform,
        stream_key_encrypted=encrypted_key,
        rtmp_url=rtmp_url
    )
    
    db.session.add(destination)
    db.session.commit()
    
    return jsonify({
        'success': True,
        'destination': {
            'id': destination.id,
            'name': destination.name,
            'platform': destination.platform,
            'rtmp_url': destination.rtmp_url
        }
    })


@app.route('/api/stream-destinations/<int:destination_id>', methods=['PUT'])
@require_login
def update_stream_destination(destination_id):
    """Update a stream destination"""
    from models import StreamDestination
    
    destination = StreamDestination.query.filter_by(
        id=destination_id,
        user_id=current_user.id
    ).first()
    
    if not destination:
        return jsonify({'error': 'Destination not found'}), 404
    
    data = request.get_json() or {}
    
    if 'name' in data:
        destination.name = data['name'].strip()
    if 'stream_key' in data and data['stream_key']:
        destination.stream_key_encrypted = encrypt_stream_key(data['stream_key'].strip())
    if 'rtmp_url' in data and destination.platform == 'custom':
        destination.rtmp_url = data['rtmp_url'].strip()
    
    db.session.commit()
    
    return jsonify({
        'success': True,
        'destination': {
            'id': destination.id,
            'name': destination.name,
            'platform': destination.platform,
            'rtmp_url': destination.rtmp_url
        }
    })


@app.route('/api/stream-destinations/<int:destination_id>', methods=['DELETE'])
@require_login
def delete_stream_destination(destination_id):
    """Delete (soft-delete) a stream destination"""
    from models import StreamDestination
    
    destination = StreamDestination.query.filter_by(
        id=destination_id,
        user_id=current_user.id
    ).first()
    
    if not destination:
        return jsonify({'error': 'Destination not found'}), 404
    
    # Soft delete - just mark as inactive
    destination.is_active = False
    db.session.commit()
    
    return jsonify({'success': True})


@app.route('/api/avatars', methods=['GET'])
@require_login
def get_avatars():
    """Get all available avatars for the current user"""
    from models import Avatar
    
    user_avatars = Avatar.query.filter(
        (Avatar.user_id == current_user.id) | 
        (Avatar.is_public == True) |
        (Avatar.avatar_type == 'system')
    ).order_by(Avatar.created_at.desc()).all()
    
    return jsonify({
        'avatars': [{
            'id': a.id,
            'name': a.name,
            'description': a.description,
            'image_url': f'/avatars/{os.path.basename(a.image_path)}' if a.image_path else None,
            'thumbnail_url': f'/avatars/{os.path.basename(a.thumbnail_path)}' if a.thumbnail_path else None,
            'category': a.category,
            'type': a.avatar_type,
            'is_mine': a.user_id == current_user.id if current_user.is_authenticated else False,
            'times_used': a.times_used
        } for a in user_avatars]
    })


@app.route('/api/avatars', methods=['POST'])
@require_login
def upload_avatar():
    """Upload a custom avatar image"""
    from models import Avatar
    import cv2
    import numpy as np
    
    if 'avatar' not in request.files:
        return jsonify({'error': 'No avatar file provided'}), 400
    
    file = request.files['avatar']
    if file.filename == '':
        return jsonify({'error': 'No file selected'}), 400
    
    allowed_extensions = {'.png', '.jpg', '.jpeg', '.webp'}
    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in allowed_extensions:
        return jsonify({'error': f'Invalid file type. Allowed: {", ".join(allowed_extensions)}'}), 400
    
    name = request.form.get('name', 'My Avatar')
    description = request.form.get('description', '')
    category = request.form.get('category', 'custom')
    
    import uuid
    filename = f"{uuid.uuid4()}{ext}"
    filepath = os.path.join(AVATARS_DIR, filename)
    
    file.save(filepath)
    
    thumb_filename = f"thumb_{filename}"
    thumb_path = os.path.join(AVATARS_DIR, thumb_filename)
    try:
        img = cv2.imread(filepath)
        if img is not None:
            h, w = img.shape[:2]
            size = min(h, w, 256)
            scale = size / max(h, w)
            new_w, new_h = int(w * scale), int(h * scale)
            thumb = cv2.resize(img, (new_w, new_h))
            cv2.imwrite(thumb_path, thumb)
    except Exception as e:
        logging.error(f"Failed to create thumbnail: {e}")
        thumb_path = filepath
    
    avatar = Avatar(
        user_id=current_user.id,
        name=name,
        description=description,
        image_path=filepath,
        thumbnail_path=thumb_path,
        avatar_type='custom',
        category=category,
        is_public=False
    )
    
    db.session.add(avatar)
    db.session.commit()
    
    return jsonify({
        'success': True,
        'avatar': {
            'id': avatar.id,
            'name': avatar.name,
            'image_url': f'/avatars/{filename}',
            'thumbnail_url': f'/avatars/{thumb_filename}'
        }
    })


@app.route('/api/avatars/<int:avatar_id>', methods=['DELETE'])
@require_login
def delete_avatar(avatar_id):
    """Delete a custom avatar"""
    from models import Avatar
    
    avatar = Avatar.query.filter_by(id=avatar_id, user_id=current_user.id).first()
    if not avatar:
        return jsonify({'error': 'Avatar not found or not yours'}), 404
    
    if avatar.avatar_type == 'system':
        return jsonify({'error': 'Cannot delete system avatars'}), 403
    
    try:
        if avatar.image_path and os.path.exists(avatar.image_path):
            os.remove(avatar.image_path)
        if avatar.thumbnail_path and os.path.exists(avatar.thumbnail_path):
            os.remove(avatar.thumbnail_path)
    except Exception as e:
        logging.error(f"Failed to delete avatar files: {e}")
    
    db.session.delete(avatar)
    db.session.commit()
    
    return jsonify({'success': True})


@app.route('/avatars/<path:filename>')
def serve_avatar(filename):
    """Serve avatar images"""
    return send_from_directory(AVATARS_DIR, filename)


@app.route('/api/avatar-sessions', methods=['POST'])
@require_login
def start_avatar_session():
    """Start a new live avatar animation session"""
    from models import Avatar, AvatarSession
    from tier_service import check_avatar_access, get_avatar_credits_info
    import uuid
    
    data = request.get_json()
    avatar_id = data.get('avatar_id')
    resolution = data.get('resolution', '480p')
    mode = data.get('mode', 'animation')
    
    if not avatar_id:
        return jsonify({'error': 'avatar_id is required'}), 400
    
    has_access, error = check_avatar_access(current_user)
    if not has_access:
        return jsonify({
            'error': error,
            'upgrade_url': '/pricing'
        }), 403
    
    avatar = Avatar.query.get(avatar_id)
    if not avatar:
        return jsonify({'error': 'Avatar not found'}), 404
    
    if not avatar.is_public and avatar.avatar_type != 'system' and avatar.user_id != current_user.id:
        return jsonify({'error': 'Avatar not accessible'}), 403
    
    from replicate_service import replicate_service
    if not replicate_service.is_configured():
        return jsonify({
            'error': 'Live Avatar feature requires Replicate API configuration',
            'needs_api_key': True
        }), 400
    
    session_id = f"avatar_{current_user.id}_{uuid.uuid4().hex[:8]}"
    
    session = AvatarSession(
        session_id=session_id,
        user_id=current_user.id,
        avatar_id=avatar_id,
        status='active',
        resolution=resolution,
        mode=mode
    )
    
    db.session.add(session)
    avatar.times_used += 1
    db.session.commit()
    
    credits_info = get_avatar_credits_info(current_user)
    
    return jsonify({
        'success': True,
        'session_id': session_id,
        'avatar': {
            'id': avatar.id,
            'name': avatar.name,
            'image_url': f'/avatars/{os.path.basename(avatar.image_path)}'
        },
        'resolution': resolution,
        'mode': mode,
        'credits': credits_info
    })


@app.route('/api/avatar-sessions/<session_id>/segment', methods=['POST'])
@require_login
def add_avatar_segment(session_id):
    """Add a motion segment to an avatar session"""
    from models import AvatarSession, AvatarSegment, Avatar
    from replicate_service import replicate_service
    import uuid
    
    session = AvatarSession.query.filter_by(session_id=session_id, user_id=current_user.id).first()
    if not session:
        return jsonify({'error': 'Session not found'}), 404
    
    if session.status != 'active':
        return jsonify({'error': f'Session is {session.status}, not active'}), 400
    
    if 'motion_video' not in request.files:
        return jsonify({'error': 'motion_video file is required'}), 400
    
    motion_file = request.files['motion_video']
    
    motion_filename = f"motion_{session_id}_{uuid.uuid4().hex[:8]}.webm"
    motion_path = os.path.join(MOTION_CAPTURES_DIR, motion_filename)
    motion_file.save(motion_path)
    
    avatar = Avatar.query.get(session.avatar_id)
    
    try:
        result = replicate_service.animate_avatar(
            avatar_image=avatar.image_path,
            motion_video=motion_path,
            resolution=session.resolution,
            mode=session.mode
        )
        
        segment_number = session.segments.count() + 1
        segment = AvatarSegment(
            session_id=session.id,
            segment_number=segment_number,
            prediction_id=result['prediction_id'],
            status='processing',
            motion_video_path=motion_path
        )
        
        db.session.add(segment)
        session.segments_count = segment_number
        db.session.commit()
        
        return jsonify({
            'success': True,
            'segment_id': segment.id,
            'segment_number': segment_number,
            'prediction_id': result['prediction_id'],
            'status': 'processing'
        })
        
    except Exception as e:
        logging.error(f"Failed to start avatar animation: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/avatar-sessions/<session_id>/segments', methods=['GET'])
@require_login
def get_avatar_segments(session_id):
    """Get all segments for an avatar session with their status"""
    from models import AvatarSession, AvatarSegment, User
    from replicate_service import replicate_service
    from tier_service import deduct_avatar_minutes, get_avatar_credits_info
    
    session = AvatarSession.query.filter_by(session_id=session_id, user_id=current_user.id).first()
    if not session:
        return jsonify({'error': 'Session not found'}), 404
    
    user = User.query.get(current_user.id)
    
    segments = []
    for segment in session.segments.order_by(AvatarSegment.segment_number).all():
        if segment.status == 'processing' and segment.prediction_id:
            try:
                result = replicate_service.get_prediction(segment.prediction_id)
                segment.status = result.get('status', segment.status)
                
                if segment.status == 'succeeded':
                    output = result.get('output')
                    if isinstance(output, list) and len(output) > 0:
                        segment.output_video_url = output[0]
                    elif isinstance(output, str):
                        segment.output_video_url = output
                    segment.completed_at = datetime.now()
                    
                    duration = segment.duration_seconds or 5.0
                    deduct_result = deduct_avatar_minutes(
                        user=user,
                        duration_seconds=duration,
                        resolution=session.resolution,
                        source='usage',
                        reference_type='segment',
                        reference_id=str(segment.id)
                    )
                    if deduct_result[0]:
                        session.minutes_consumed = (session.minutes_consumed or 0) + deduct_result[1].get('minutes_used', 0)
                        logging.info(f"Deducted {deduct_result[1].get('minutes_used', 0):.2f} avatar minutes for segment {segment.id}")
                    
                elif segment.status == 'failed':
                    segment.error_message = result.get('error', 'Unknown error')
                
                db.session.commit()
            except Exception as e:
                logging.error(f"Error checking segment status: {e}")
        
        segments.append({
            'id': segment.id,
            'segment_number': segment.segment_number,
            'status': segment.status,
            'output_url': segment.output_video_url,
            'error': segment.error_message
        })
    
    credits_info = get_avatar_credits_info(user)
    
    return jsonify({
        'session_id': session_id,
        'status': session.status,
        'segments': segments,
        'credits': credits_info,
        'minutes_consumed': session.minutes_consumed or 0
    })


@app.route('/api/avatar-sessions/<session_id>/stop', methods=['POST'])
@require_login
def stop_avatar_session(session_id):
    """Stop an avatar session"""
    from models import AvatarSession
    
    session = AvatarSession.query.filter_by(session_id=session_id, user_id=current_user.id).first()
    if not session:
        return jsonify({'error': 'Session not found'}), 404
    
    session.status = 'completed'
    session.completed_at = datetime.now()
    db.session.commit()
    
    return jsonify({
        'success': True,
        'session_id': session_id,
        'total_segments': session.segments_count,
        'status': 'completed'
    })


@app.route('/api/avatar-sessions', methods=['GET'])
@require_login
def get_avatar_sessions():
    """Get all avatar sessions for the current user"""
    from models import AvatarSession, Avatar
    
    sessions = AvatarSession.query.filter_by(user_id=current_user.id).order_by(AvatarSession.created_at.desc()).limit(20).all()
    
    return jsonify({
        'sessions': [{
            'session_id': s.session_id,
            'avatar_id': s.avatar_id,
            'avatar_name': s.avatar.name if s.avatar else 'Unknown',
            'status': s.status,
            'segments_count': s.segments_count,
            'resolution': s.resolution,
            'created_at': s.created_at.isoformat() if s.created_at else None,
            'completed_at': s.completed_at.isoformat() if s.completed_at else None
        } for s in sessions]
    })


@app.route('/api/replicate/status', methods=['GET'])
@require_login
def check_replicate_status():
    """Check if Replicate API is configured"""
    from replicate_service import replicate_service
    
    return jsonify({
        'configured': replicate_service.is_configured(),
        'model_info': replicate_service.get_model_info() if replicate_service.is_configured() else None
    })


# ============================================
# Avatar Credits API
# ============================================

@app.route('/api/avatar/credits', methods=['GET'])
@require_login
def get_avatar_credits():
    """Get current avatar credits balance and usage info"""
    from tier_service import get_avatar_credits_info, get_avatar_credit_history
    
    credits_info = get_avatar_credits_info(current_user)
    history = get_avatar_credit_history(current_user, limit=10)
    
    return jsonify({
        'credits': credits_info,
        'history': history
    })


@app.route('/api/avatar/credits/packs', methods=['GET'])
def get_avatar_credit_packs():
    """Get available avatar credit packs for purchase"""
    from stripe_service import AVATAR_CREDIT_PACKS
    from tier_service import AVATAR_OVERAGE_RATE, AVATAR_720P_MULTIPLIER
    
    packs = []
    for key, pack in AVATAR_CREDIT_PACKS.items():
        packs.append({
            'id': key,
            'name': pack['name'],
            'minutes': pack['minutes'],
            'price': pack['price_cents'] / 100,
            'price_per_minute': (pack['price_cents'] / 100) / pack['minutes']
        })
    
    return jsonify({
        'packs': packs,
        'overage_rate': AVATAR_OVERAGE_RATE,
        'resolution_720p_multiplier': AVATAR_720P_MULTIPLIER
    })


@app.route('/api/avatar/credits/checkout', methods=['POST'])
@require_login
def create_avatar_pack_checkout_session():
    """Create Stripe checkout session for avatar credit pack purchase"""
    from stripe_service import stripe_service, create_avatar_pack_checkout, AVATAR_CREDIT_PACKS
    from tier_service import check_avatar_access
    import os
    
    has_access, error = check_avatar_access(current_user)
    if not has_access:
        return jsonify({
            'error': error,
            'upgrade_url': '/pricing'
        }), 403
    
    data = request.get_json()
    pack_key = data.get('pack')
    
    if pack_key not in AVATAR_CREDIT_PACKS:
        return jsonify({'error': 'Invalid pack selected'}), 400
    
    if not current_user.stripe_customer_id:
        customer = stripe_service.create_customer(
            email=current_user.email,
            user_id=current_user.id,
            name=f"{current_user.first_name or ''} {current_user.last_name or ''}".strip()
        )
        current_user.stripe_customer_id = customer.id
        db.session.commit()
    
    base_url = os.environ.get('APP_BASE_URL', request.host_url.rstrip('/'))
    
    try:
        checkout_session = create_avatar_pack_checkout(
            customer_id=current_user.stripe_customer_id,
            pack_key=pack_key,
            success_url=f"{base_url}/avatar-studio?purchase=success",
            cancel_url=f"{base_url}/avatar-studio?purchase=canceled",
            user_id=current_user.id
        )
        
        return jsonify({
            'checkout_url': checkout_session.url,
            'session_id': checkout_session.id
        })
        
    except Exception as e:
        logging.error(f"Failed to create avatar pack checkout: {e}")
        return jsonify({'error': 'Failed to create checkout session'}), 500


@app.route('/api/avatar/credits/add', methods=['POST'])
@require_login
def add_avatar_credits_manual():
    """Manually add avatar credits (admin only or after webhook)"""
    from tier_service import add_avatar_minutes
    
    if not current_user.email.endswith('@frenzyflow.app'):
        return jsonify({'error': 'Unauthorized'}), 403
    
    data = request.get_json()
    user_id = data.get('user_id', current_user.id)
    minutes = data.get('minutes', 0)
    source = data.get('source', 'bonus')
    notes = data.get('notes', '')
    
    from models import User
    user = User.query.get(user_id)
    if not user:
        return jsonify({'error': 'User not found'}), 404
    
    success = add_avatar_minutes(
        user=user,
        minutes=minutes,
        source=source,
        notes=notes
    )
    
    if success:
        return jsonify({
            'success': True,
            'new_balance': user.avatar_minutes_balance
        })
    
    return jsonify({'error': 'Failed to add credits'}), 500


@app.route('/api/log-error', methods=['POST'])
@csrf.exempt  # Exempt frontend error logging - no sensitive data
@rate_limit(limit=20, window=60)  # 20 error reports per minute
def log_frontend_error():
    """Frontend error logging endpoint for observability (Gate 14)"""
    import logging
    
    data = request.get_json() or {}
    
    error_info = {
        'type': data.get('type', 'unknown'),
        'message': data.get('message', 'No message'),
        'source': data.get('source', 'unknown'),
        'line': data.get('line'),
        'column': data.get('column'),
        'url': data.get('url'),
        'timestamp': data.get('timestamp'),
        'user_id': current_user.id if current_user.is_authenticated else None
    }
    
    logging.error(f"Frontend error: {error_info}")
    
    return jsonify({'logged': True}), 200


@app.route('/_health', methods=['GET'])
@app.route('/health', methods=['GET'])
@app.route('/api/health', methods=['GET'])
@csrf.exempt
def health_check():
    """System health check endpoint for QA and monitoring.
    CSRF-exempt and bypasses authentication for Replit's deployment probe (Stallwart).
    """
    from datetime import datetime
    import os
    
    checks = {
        'status': 'healthy',
        'timestamp': datetime.utcnow().isoformat(),
        'version': '1.0.0',
        'checks': {}
    }
    
    try:
        db.session.execute(db.text('SELECT 1'))
        checks['checks']['database'] = {'status': 'ok', 'message': 'Connected'}
    except Exception as e:
        checks['checks']['database'] = {'status': 'error', 'message': str(e)}
        checks['status'] = 'unhealthy'
    
    required_env_vars = ['DATABASE_URL', 'SESSION_SECRET']
    optional_env_vars = ['OpenAI_API_Key', 'ELEVENS_LAB_API_KEY', 'STRIPE_SECRET_KEYS']
    
    env_status = {'required': {}, 'optional': {}}
    for var in required_env_vars:
        env_status['required'][var] = 'set' if os.environ.get(var) else 'missing'
        if not os.environ.get(var):
            checks['status'] = 'unhealthy'
    
    for var in optional_env_vars:
        env_status['optional'][var] = 'set' if os.environ.get(var) else 'not set'
    
    checks['checks']['environment'] = env_status
    
    storage_dirs = ['downloads', 'uploads', 'clips', 'frames', 'analysis', 'voiceovers']
    storage_status = {}
    for dir_name in storage_dirs:
        dir_path = os.path.join(os.getcwd(), dir_name)
        if os.path.exists(dir_path) and os.access(dir_path, os.W_OK):
            storage_status[dir_name] = 'accessible'
        else:
            storage_status[dir_name] = 'not accessible'
    
    checks['checks']['storage'] = storage_status
    
    import shutil
    ffmpeg_path = shutil.which('ffmpeg')
    if ffmpeg_path:
        checks['checks']['ffmpeg'] = {'status': 'ok', 'path': ffmpeg_path}
    else:
        checks['checks']['ffmpeg'] = {'status': 'error', 'message': 'FFmpeg not installed - clip generation will fail'}
        checks['status'] = 'unhealthy'
    
    openai_key = os.environ.get('OpenAI_API_Key')
    if openai_key:
        checks['checks']['openai'] = {'status': 'ok', 'message': 'API key configured'}
    else:
        checks['checks']['openai'] = {'status': 'error', 'message': 'OpenAI API key missing - transcription will fail'}
        checks['status'] = 'unhealthy'
    
    status_code = 200 if checks['status'] == 'healthy' else 503
    return jsonify(checks), status_code


@app.route('/api/metrics', methods=['GET'])
def api_metrics():
    """Get real-time metrics dashboard data"""
    from metrics_service import metrics
    from cache_service import cache
    from parallel_renderer import renderer
    
    data = metrics.get_dashboard_data()
    data['cache'] = cache.stats()
    data['renderer'] = renderer.capabilities
    
    return jsonify(data)


@app.route('/api/kill-switches', methods=['GET'])
def api_kill_switch_status():
    """Get status of all kill switches (admin endpoint)
    
    This endpoint is always accessible even during maintenance mode.
    Use environment variables to control kill switches:
    - KILL_GENERATION: Disable AI generation (clips, voices, avatars)
    - KILL_BILLING: Disable payment/subscription actions
    - KILL_NOTIFICATIONS: Disable email/notification sending
    - KILL_DOWNLOADS: Disable video downloads
    - MAINTENANCE_MODE: Put entire app in maintenance mode
    - SYSTEM_BANNER: Show emergency banner to all users
    """
    return jsonify({
        'kill_switches': get_kill_switch_status(),
        'instructions': {
            'to_disable_generation': 'Set KILL_GENERATION=true',
            'to_disable_billing': 'Set KILL_BILLING=true',
            'to_disable_notifications': 'Set KILL_NOTIFICATIONS=true',
            'to_disable_downloads': 'Set KILL_DOWNLOADS=true',
            'to_enable_maintenance': 'Set MAINTENANCE_MODE=true',
            'to_show_banner': 'Set SYSTEM_BANNER="Your message here"'
        }
    })


# ============= Admin API: Actions Registry =============

@app.route('/api/admin/actions')
@login_required
def get_actions_registry():
    """Get all registered actions and their implementation status"""
    try:
        from actions import actions_registry
        return jsonify({
            'actions': actions_registry.to_dict(),
            'validation': actions_registry.validate_all_implemented()
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ============= Admin API: Feature Flags =============

@app.route('/api/feature-flags')
def get_feature_flags():
    """Get feature flags for current user"""
    try:
        from feature_flags import feature_flags
        
        user_tier = 'free'
        user_id = None
        
        if current_user.is_authenticated:
            user_tier = getattr(current_user, 'tier', 'free') or 'free'
            user_id = getattr(current_user, 'id', None)
        
        enabled_flags = feature_flags.get_enabled_for_user(user_tier, user_id)
        
        return jsonify({
            'flags': enabled_flags,
            'user_tier': user_tier
        })
    except Exception as e:
        return jsonify({'error': str(e), 'flags': {}}), 500


@app.route('/api/admin/feature-flags')
@login_required
def get_all_feature_flags():
    """Admin view of all feature flags"""
    try:
        from feature_flags import feature_flags
        return jsonify({
            'flags': feature_flags.to_dict()
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ============= Admin API: Job Inspector =============

@app.route('/api/admin/jobs')
@login_required
def get_jobs_list():
    """Get list of recent jobs"""
    try:
        from job_inspector import job_inspector
        
        status = request.args.get('status')
        job_type = request.args.get('type')
        limit = int(request.args.get('limit', 50))
        
        jobs = job_inspector.get_recent_jobs(limit=limit, status=status, job_type=job_type)
        
        return jsonify({
            'jobs': [j.to_dict() for j in jobs],
            'health': job_inspector.get_health_metrics()
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/admin/jobs/<job_id>')
@login_required
def get_job_details(job_id):
    """Get detailed job inspector data"""
    try:
        from job_inspector import job_inspector
        
        data = job_inspector.get_inspector_data(job_id)
        return jsonify(data)
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/admin/jobs/stale')
@login_required
def get_stale_jobs():
    """Get jobs that haven't had a heartbeat"""
    try:
        from job_inspector import job_inspector
        
        threshold = int(request.args.get('threshold_minutes', 10))
        stale = job_inspector.get_stale_jobs(threshold)
        
        return jsonify({
            'stale_jobs': [j.to_dict() for j in stale],
            'count': len(stale)
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ============= Admin API: Pre-Publish Checklist =============

@app.route('/api/admin/checklist')
@login_required
def run_publish_checklist():
    """Run pre-publish checklist"""
    try:
        from pre_publish_checklist import pre_publish_checklist
        
        environment = request.args.get('environment', 'development')
        report = pre_publish_checklist.run_all_checks(environment)
        
        return jsonify(report.to_dict())
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ============= Demo Mode API =============

@app.route('/api/demo/jobs')
def get_demo_jobs():
    """Get available demo jobs with real preprocessed artifacts"""
    demo_dir = 'demo_dataset'
    jobs = []
    
    if os.path.exists(demo_dir):
        for job_dir in os.listdir(demo_dir):
            job_path = os.path.join(demo_dir, job_dir)
            if os.path.isdir(job_path):
                artifacts = {}
                for artifact in ['timeline.json', 'concepts.json', 'candidates_scored.json']:
                    artifact_path = os.path.join(job_path, artifact)
                    if os.path.exists(artifact_path):
                        artifacts[artifact.replace('.json', '')] = True
                
                jobs.append({
                    'job_id': job_dir,
                    'artifacts': artifacts,
                    'complete': len(artifacts) == 3
                })
    
    return jsonify({
        'demo_jobs': jobs,
        'demo_mode': True
    })


@app.route('/api/demo/jobs/<job_id>/artifacts/<artifact>')
def get_demo_artifact(job_id, artifact):
    """Get a specific demo artifact"""
    demo_path = os.path.join('demo_dataset', job_id, f'{artifact}.json')
    
    if not os.path.exists(demo_path):
        return jsonify({'error': 'Artifact not found'}), 404
    
    try:
        with open(demo_path) as f:
            data = json.load(f)
        return jsonify(data)
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# =============================================================================
# LIVE STUDIO - SESSION LIFECYCLE APIs
# =============================================================================

from session_service import (
    SessionService, SessionServiceError, InvalidTransitionError,
    InsufficientCreditsError, SessionNotFoundError
)

@app.route('/api/sessions', methods=['POST'])
@login_required
def create_session():
    """Create a new live/VOD session"""
    data = request.get_json() or {}
    
    try:
        session = SessionService.create_session(
            user_id=current_user.id,
            name=data.get('name'),
            mode=data.get('mode', 'live'),
            graph_id=data.get('graph_id'),
            latency_mode=data.get('latency_mode', 'balanced')
        )
        
        return jsonify({
            'success': True,
            'session': {
                'id': session.id,
                'name': session.name,
                'mode': session.mode,
                'status': session.status,
                'latency_mode': session.latency_mode,
                'created_at': session.created_at.isoformat() if session.created_at else None
            }
        })
    except SessionServiceError as e:
        return jsonify({'error': e.message, 'code': e.code}), 400


@app.route('/api/sessions/<session_id>', methods=['GET'])
@login_required
def get_session(session_id):
    """Get session details"""
    from models import Session
    session = Session.query.get(session_id)
    
    if not session:
        return jsonify({'error': 'Session not found'}), 404
    
    if session.user_id != current_user.id:
        return jsonify({'error': 'Not authorized'}), 403
    
    return jsonify({
        'session': {
            'id': session.id,
            'name': session.name,
            'mode': session.mode,
            'status': session.status,
            'latency_mode': session.latency_mode,
            'started_at': session.started_at.isoformat() if session.started_at else None,
            'ended_at': session.ended_at.isoformat() if session.ended_at else None,
            'credits_burned': session.credits_burned,
            'created_at': session.created_at.isoformat() if session.created_at else None
        }
    })


@app.route('/api/sessions/<session_id>/start', methods=['POST'])
@login_required
def start_session(session_id):
    """Start a live session - transition from draft to running"""
    try:
        session, burn_rate = SessionService.start_session(session_id, current_user.id)
        
        return jsonify({
            'success': True,
            'session': {
                'id': session.id,
                'status': session.status,
                'started_at': session.started_at.isoformat() if session.started_at else None,
                'burn_rate_per_minute': burn_rate
            },
            'credits_remaining': current_user.remaining_minutes
        })
    except SessionNotFoundError:
        return jsonify({'error': 'Session not found'}), 404
    except InvalidTransitionError as e:
        return jsonify({'error': e.message, 'code': e.code}), 409
    except InsufficientCreditsError as e:
        return jsonify({'error': e.message, 'code': e.code}), 402
    except SessionServiceError as e:
        return jsonify({'error': e.message, 'code': e.code}), 400


@app.route('/api/sessions/<session_id>/end', methods=['POST'])
@login_required
def end_session(session_id):
    """End a running session"""
    data = request.get_json() or {}
    
    try:
        session = SessionService.end_session(
            session_id, 
            current_user.id,
            trigger_vod=data.get('trigger_vod', True)
        )
        
        return jsonify({
            'success': True,
            'session': {
                'id': session.id,
                'status': session.status,
                'ended_at': session.ended_at.isoformat() if session.ended_at else None,
                'total_credits_burned': session.total_credits_burned
            }
        })
    except SessionNotFoundError:
        return jsonify({'error': 'Session not found'}), 404
    except InvalidTransitionError as e:
        return jsonify({'error': e.message, 'code': e.code}), 409
    except SessionServiceError as e:
        return jsonify({'error': e.message, 'code': e.code}), 400


@app.route('/api/sessions/<session_id>/heartbeat', methods=['POST'])
@login_required
def session_heartbeat(session_id):
    """Process heartbeat from running session"""
    health_data = request.get_json()
    
    try:
        result = SessionService.heartbeat(session_id, current_user.id, health_data)
        return jsonify({'success': True, **result})
    except SessionNotFoundError:
        return jsonify({'error': 'Session not found'}), 404
    except SessionServiceError as e:
        return jsonify({'error': e.message, 'code': e.code}), 400


@app.route('/api/sessions/<session_id>/markers', methods=['POST'])
@login_required
def create_session_marker(session_id):
    """Create a marker in the session timeline"""
    data = request.get_json() or {}
    
    try:
        marker = SessionService.create_marker(
            session_id=session_id,
            user_id=current_user.id,
            marker_type=data.get('marker_type', 'user'),
            label=data.get('label'),
            score=data.get('score'),
            reason=data.get('reason'),
            timestamp_offset=data.get('timestamp_offset')
        )
        
        return jsonify({
            'success': True,
            'marker': {
                'id': marker.id,
                'marker_type': marker.marker_type,
                'timestamp_offset': marker.timestamp_offset,
                'label': marker.label,
                'score': marker.score,
                'created_at': marker.created_at.isoformat() if marker.created_at else None
            }
        })
    except SessionNotFoundError:
        return jsonify({'error': 'Session not found'}), 404
    except SessionServiceError as e:
        return jsonify({'error': e.message, 'code': e.code}), 400


@app.route('/api/sessions/<session_id>/markers', methods=['GET'])
@login_required
def get_session_markers(session_id):
    """Get all markers for a session"""
    from models import Session, SessionMarker
    
    session = Session.query.get(session_id)
    if not session:
        return jsonify({'error': 'Session not found'}), 404
    
    if session.user_id != current_user.id:
        return jsonify({'error': 'Not authorized'}), 403
    
    markers = SessionMarker.query.filter_by(session_id=session_id).order_by(
        SessionMarker.timestamp_offset.asc()
    ).all()
    
    return jsonify({
        'markers': [{
            'id': m.id,
            'marker_type': m.marker_type,
            'timestamp_offset': m.timestamp_offset,
            'label': m.label,
            'score': m.score,
            'reason': m.reason,
            'created_at': m.created_at.isoformat() if m.created_at else None
        } for m in markers]
    })


@app.route('/api/sessions/<session_id>/events/stream')
@login_required
def stream_session_events(session_id):
    """SSE endpoint for real-time session events"""
    from flask import Response
    from models import Session
    import time
    
    session = Session.query.get(session_id)
    if not session:
        return jsonify({'error': 'Session not found'}), 404
    
    if session.user_id != current_user.id:
        return jsonify({'error': 'Not authorized'}), 403
    
    last_event_id = request.args.get('last_event_id')
    
    def generate_events():
        cursor = last_event_id
        while True:
            try:
                events = SessionService.get_session_events(
                    session_id, current_user.id, since_id=cursor, limit=50
                )
                
                for event in events:
                    cursor = event.id
                    yield f"id: {event.id}\nevent: {event.kind}\ndata: {json.dumps(event.payload or {})}\n\n"
                
                # Check if session ended
                session_check = Session.query.get(session_id)
                if session_check and session_check.status in ['ended', 'ready', 'failed']:
                    yield f"event: session_ended\ndata: {json.dumps({'status': session_check.status})}\n\n"
                    break
                
                time.sleep(1)  # Poll interval
                
            except Exception as e:
                yield f"event: error\ndata: {json.dumps({'error': str(e)})}\n\n"
                break
    
    return Response(
        generate_events(),
        mimetype='text/event-stream',
        headers={
            'Cache-Control': 'no-cache',
            'Connection': 'keep-alive',
            'X-Accel-Buffering': 'no'
        }
    )


@app.route('/api/sessions', methods=['GET'])
@login_required
def list_sessions():
    """List user's sessions"""
    from models import Session
    
    status_filter = request.args.get('status')
    mode_filter = request.args.get('mode')
    limit = min(int(request.args.get('limit', 20)), 100)
    
    query = Session.query.filter_by(user_id=current_user.id)
    
    if status_filter:
        query = query.filter_by(status=status_filter)
    if mode_filter:
        query = query.filter_by(mode=mode_filter)
    
    sessions = query.order_by(Session.created_at.desc()).limit(limit).all()
    
    return jsonify({
        'sessions': [{
            'id': s.id,
            'name': s.name,
            'mode': s.mode,
            'status': s.status,
            'started_at': s.started_at.isoformat() if s.started_at else None,
            'ended_at': s.ended_at.isoformat() if s.ended_at else None,
            'total_credits_burned': s.total_credits_burned,
            'created_at': s.created_at.isoformat() if s.created_at else None
        } for s in sessions]
    })


@app.route('/api/sessions/<session_id>/participants', methods=['GET'])
@login_required
def get_session_participants(session_id):
    """Get all participants in a session (backstage and onstage)"""
    from participant_service import ParticipantService
    
    try:
        state = ParticipantService.get_session_state(session_id)
        return jsonify(state)
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/sessions/<session_id>/invites', methods=['GET'])
@login_required
def list_invites(session_id):
    """List all invites for a session"""
    from models import Session, SessionInvite
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    invites = SessionInvite.query.filter_by(session_id=session_id).order_by(SessionInvite.created_at.desc()).all()
    
    base_url = request.host_url.rstrip('/')
    return jsonify({
        'invites': [{
            **invite.to_dict(),
            'inviteUrl': f"{base_url}/join/{session_id}?t={invite.token}",
            'canBeUsed': invite.can_be_used()
        } for invite in invites]
    })


@app.route('/api/sessions/<session_id>/invites', methods=['POST'])
@login_required
def create_invite(session_id):
    """Generate an invite link for a guest"""
    from participant_service import ParticipantService
    from models import Session
    
    session = Session.query.get(session_id)
    if not session:
        return jsonify({'error': 'Session not found'}), 404
    
    if session.user_id != current_user.id:
        return jsonify({'error': 'Not authorized'}), 403
    
    data = request.get_json() or {}
    role_hint = data.get('roleHint', 'guest')
    expires_hours = data.get('expiresHours', 24)
    max_uses = data.get('maxUses', 1)
    label = data.get('label')
    
    try:
        token, invite = ParticipantService.generate_invite_link(
            session_id=session_id,
            role_hint=role_hint,
            expires_hours=expires_hours,
            max_uses=max_uses,
            label=label,
            created_by_user_id=current_user.id
        )
        
        base_url = request.host_url.rstrip('/')
        invite_url = f"{base_url}/join/{session_id}?t={token}"
        
        return jsonify({
            'success': True,
            'invite': invite.to_dict(),
            'inviteUrl': invite_url,
            'token': token
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/sessions/<session_id>/invites/<int:invite_id>/revoke', methods=['POST'])
@login_required
def revoke_invite_route(session_id, invite_id):
    """Revoke an invite"""
    from participant_service import ParticipantService
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    try:
        invite = ParticipantService.revoke_invite(invite_id, current_user.id)
        return jsonify({'success': True, 'invite': invite.to_dict()})
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/sessions/<session_id>/invites/<int:invite_id>/regenerate', methods=['POST'])
@login_required
def regenerate_invite_route(session_id, invite_id):
    """Regenerate an invite (revoke old, create new)"""
    from participant_service import ParticipantService
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    try:
        token, invite = ParticipantService.regenerate_invite(invite_id, current_user.id)
        base_url = request.host_url.rstrip('/')
        invite_url = f"{base_url}/join/{session_id}?t={token}"
        
        return jsonify({
            'success': True,
            'invite': invite.to_dict(),
            'inviteUrl': invite_url,
            'token': token
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/join/<session_id>')
def guest_join_page(session_id):
    """Guest green room page for joining via invite"""
    from models import Session
    from participant_service import ParticipantService
    from rate_limiter import rate_limiter, audit_log
    
    allowed, rate_error = rate_limiter.check_rate_limit(session_id)
    if not allowed:
        return render_template('join_error.html', error=rate_error), 429
    
    token = request.args.get('t') or request.args.get('token')
    if not token:
        rate_limiter.record_failed_attempt(session_id)
        return render_template('join_error.html', error="Invalid invite link"), 400
    
    valid, payload, error, invite = ParticipantService.validate_invite(token)
    if not valid:
        rate_limiter.record_failed_attempt(session_id)
        audit_log.log_join_attempt(session_id, False, error=error)
        return render_template('join_error.html', error=error), 400
    
    session = Session.query.get(session_id)
    if not session:
        return render_template('join_error.html', error="Session not found"), 404
    
    require_captcha = rate_limiter.is_suspicious()
    
    return render_template('green_room.html', 
                          session=session, 
                          token=token,
                          invite=invite,
                          session_name=session.name or "Live Session",
                          require_captcha=require_captcha)


@app.route('/live/<session_id>/join')
def join_session_page(session_id):
    """Legacy join page - redirect to new green room"""
    token = request.args.get('token')
    if token:
        return redirect(f'/join/{session_id}?t={token}')
    return render_template('join_error.html', error="Invalid invite link"), 400


@app.route('/api/join/validate', methods=['POST'])
def validate_invite_token():
    """Validate an invite token without redeeming it"""
    from participant_service import ParticipantService
    from models import Session
    
    data = request.get_json() or {}
    token = data.get('token')
    
    if not token:
        return jsonify({'error': 'Token required'}), 400
    
    valid, payload, error, invite = ParticipantService.validate_invite(token)
    
    if not valid:
        return jsonify({'valid': False, 'error': error})
    
    session = Session.query.get(invite.session_id)
    
    return jsonify({
        'valid': True,
        'session': {
            'id': session.id,
            'name': session.name,
            'status': session.status,
            'waitingRoomEnabled': getattr(session, 'waiting_room_enabled', False)
        },
        'roleHint': invite.role_hint
    })


@app.route('/api/sessions/<session_id>/join', methods=['POST'])
def redeem_invite(session_id):
    """Redeem an invite and join as participant"""
    from participant_service import ParticipantService
    from models import Session
    from rate_limiter import rate_limiter, audit_log
    
    allowed, rate_error = rate_limiter.check_rate_limit(session_id)
    if not allowed:
        return jsonify({'error': rate_error}), 429
    
    data = request.get_json() or {}
    token = data.get('token')
    display_name = data.get('displayName', 'Guest')
    
    if not token:
        rate_limiter.record_failed_attempt(session_id)
        return jsonify({'error': 'Token required'}), 400
    
    session = Session.query.get(session_id)
    use_waiting_room = getattr(session, 'waiting_room_enabled', False) if session else False
    
    user_id = current_user.id if current_user.is_authenticated else None
    
    try:
        participant = ParticipantService.redeem_invite(token, user_id, display_name, use_waiting_room)
        audit_log.log_join_attempt(session_id, True, participant.id)
        return jsonify({
            'success': True,
            'participant': participant.to_dict(),
            'inWaitingRoom': participant.state == 'waiting_room'
        })
    except Exception as e:
        rate_limiter.record_failed_attempt(session_id)
        audit_log.log_join_attempt(session_id, False, error=str(e))
        return jsonify({'error': str(e)}), 400


@app.route('/api/sessions/<session_id>/waiting-room', methods=['GET'])
@login_required
def get_waiting_room(session_id):
    """Get participants in the waiting room"""
    from models import SessionParticipant
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    participants = SessionParticipant.query.filter_by(
        session_id=session_id,
        state='waiting_room'
    ).order_by(SessionParticipant.joined_at).all()
    
    return jsonify({
        'participants': [p.to_dict() for p in participants]
    })


@app.route('/api/sessions/<session_id>/waiting-room/<participant_id>/approve', methods=['POST'])
@login_required
def approve_waiting_room_participant(session_id, participant_id):
    """Approve a participant from waiting room to backstage"""
    from participant_service import ParticipantService
    from rate_limiter import audit_log
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    try:
        participant = ParticipantService.approve_from_waiting_room(
            session_id, participant_id, current_user.id
        )
        audit_log.log_approval(session_id, participant_id, current_user.id)
        return jsonify({'success': True, 'participant': participant.to_dict()})
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/sessions/<session_id>/waiting-room/<participant_id>/deny', methods=['POST'])
@login_required
def deny_waiting_room_participant(session_id, participant_id):
    """Deny/remove a participant from waiting room"""
    from participant_service import ParticipantService
    from rate_limiter import audit_log
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    try:
        participant = ParticipantService.deny_from_waiting_room(
            session_id, participant_id, current_user.id
        )
        audit_log.log_denial(session_id, participant_id, current_user.id)
        return jsonify({'success': True, 'participant': participant.to_dict()})
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/sessions/<session_id>/audit-log', methods=['GET'])
@login_required
def get_session_audit_log(session_id):
    """Get audit log for a session (host/producer only)"""
    from rate_limiter import audit_log
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    limit = request.args.get('limit', 100, type=int)
    logs = audit_log.get_recent_logs(session_id, limit)
    
    return jsonify({'logs': logs})


@app.route('/api/sessions/<session_id>/waiting-room/toggle', methods=['POST'])
@login_required
def toggle_waiting_room(session_id):
    """Toggle waiting room on/off for a session"""
    from models import Session
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    data = request.get_json() or {}
    enabled = data.get('enabled', True)
    
    session.waiting_room_enabled = enabled
    db.session.commit()
    
    return jsonify({
        'success': True,
        'waitingRoomEnabled': session.waiting_room_enabled
    })


@app.route('/api/sessions/<session_id>/producer-chat', methods=['GET'])
@login_required
def get_producer_chat(session_id):
    """Get producer chat messages for a session"""
    from models import ProducerChat
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    messages = ProducerChat.query.filter_by(session_id=session_id).order_by(ProducerChat.created_at.asc()).all()
    
    return jsonify({
        'messages': [{
            'id': m.id,
            'sender_id': m.sender_id,
            'sender_name': m.sender_name,
            'sender_role': m.sender_role,
            'message': m.message,
            'message_type': m.message_type,
            'is_pinned': m.is_pinned,
            'created_at': m.created_at.isoformat() if m.created_at else None
        } for m in messages]
    })


@app.route('/api/sessions/<session_id>/producer-chat', methods=['POST'])
@login_required
def send_producer_chat(session_id):
    """Send a producer chat message"""
    from models import ProducerChat
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    data = request.get_json() or {}
    message = data.get('message', '').strip()
    
    if not message:
        return jsonify({'error': 'Message is required'}), 400
    
    sender_name = getattr(current_user, 'name', None) or getattr(current_user, 'username', None) or 'Producer'
    
    chat = ProducerChat(
        session_id=session_id,
        sender_id=current_user.id,
        sender_name=sender_name,
        sender_role='producer',
        message=message,
        message_type=data.get('message_type', 'text')
    )
    
    db.session.add(chat)
    db.session.commit()
    
    socketio.emit('producer_chat_message', {
        'id': chat.id,
        'sender_id': chat.sender_id,
        'sender_name': chat.sender_name,
        'sender_role': chat.sender_role,
        'message': chat.message,
        'message_type': chat.message_type,
        'created_at': chat.created_at.isoformat()
    }, room=f'session_{session_id}')
    
    return jsonify({
        'success': True,
        'message': {
            'id': chat.id,
            'sender_id': chat.sender_id,
            'sender_name': chat.sender_name,
            'message': chat.message,
            'created_at': chat.created_at.isoformat()
        }
    })


@app.route('/api/sessions/<session_id>/producer-chat/<int:message_id>/pin', methods=['POST'])
@login_required
def pin_producer_chat(session_id, message_id):
    """Pin/unpin a producer chat message"""
    from models import ProducerChat
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    chat = ProducerChat.query.filter_by(id=message_id, session_id=session_id).first()
    if not chat:
        return jsonify({'error': 'Message not found'}), 404
    
    chat.is_pinned = not chat.is_pinned
    db.session.commit()
    
    socketio.emit('producer_chat_pin', {
        'message_id': message_id,
        'is_pinned': chat.is_pinned
    }, room=f'session_{session_id}')
    
    return jsonify({'success': True, 'is_pinned': chat.is_pinned})


def check_participant_authorization(participant_id):
    """Check if current user is authorized to manage a participant."""
    from models import SessionParticipant, Session
    
    participant = SessionParticipant.query.get(participant_id)
    if not participant:
        return None, "Participant not found"
    
    session = Session.query.get(participant.session_id)
    if not session:
        return None, "Session not found"
    
    if session.user_id != current_user.id:
        host_participant = SessionParticipant.query.filter_by(
            session_id=session.id,
            user_id=current_user.id,
            role='producer'
        ).first()
        if not host_participant:
            return None, "Not authorized to manage participants in this session"
    
    return participant, None


def check_session_authorization(session_id):
    """Check if current user is authorized to manage a session."""
    from models import Session, SessionParticipant
    
    session = Session.query.get(session_id)
    if not session:
        return None, "Session not found"
    
    if session.user_id != current_user.id:
        producer = SessionParticipant.query.filter_by(
            session_id=session.id,
            user_id=current_user.id,
            role='producer'
        ).first()
        if not producer:
            return None, "Not authorized to manage this session"
    
    return session, None


@app.route('/api/participants/<participant_id>/stage', methods=['POST'])
@login_required
def move_participant_to_stage(participant_id):
    """Move participant from backstage to onstage"""
    from participant_service import ParticipantService
    
    participant, error = check_participant_authorization(participant_id)
    if error:
        return jsonify({'error': error}), 403
    
    try:
        participant = ParticipantService.move_to_stage(participant_id)
        return jsonify({'success': True, 'participant': participant.to_dict()})
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/participants/<participant_id>/backstage', methods=['POST'])
@login_required
def move_participant_to_backstage(participant_id):
    """Move participant from onstage to backstage"""
    from participant_service import ParticipantService
    
    participant, error = check_participant_authorization(participant_id)
    if error:
        return jsonify({'error': error}), 403
    
    try:
        participant = ParticipantService.move_to_backstage(participant_id)
        return jsonify({'success': True, 'participant': participant.to_dict()})
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/participants/<participant_id>/status', methods=['GET'])
def get_participant_status(participant_id):
    """Get participant status (for guests polling their state)"""
    from models import SessionParticipant
    
    participant = SessionParticipant.query.get(participant_id)
    if not participant:
        return jsonify({'error': 'Participant not found'}), 404
    
    return jsonify({
        'id': participant.id,
        'state': participant.state,
        'displayName': participant.display_name,
        'role': participant.role
    })


@app.route('/api/participants/<participant_id>/kick', methods=['POST'])
@login_required
def kick_participant(participant_id):
    """Kick a participant from the session"""
    from participant_service import ParticipantService
    
    participant, error = check_participant_authorization(participant_id)
    if error:
        return jsonify({'error': error}), 403
    
    try:
        participant = ParticipantService.kick_participant(participant_id)
        return jsonify({'success': True, 'participant': participant.to_dict()})
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/participants/<participant_id>/rename', methods=['POST'])
@login_required
def rename_participant(participant_id):
    """Rename a participant"""
    from participant_service import ParticipantService
    
    participant, error = check_participant_authorization(participant_id)
    if error:
        return jsonify({'error': error}), 403
    
    data = request.get_json() or {}
    new_name = data.get('displayName')
    
    if not new_name:
        return jsonify({'error': 'Display name required'}), 400
    
    try:
        participant = ParticipantService.rename_participant(participant_id, new_name)
        return jsonify({'success': True, 'participant': participant.to_dict()})
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/participants/<participant_id>/role', methods=['POST'])
@login_required
def set_participant_role(participant_id):
    """Set a participant's role"""
    from participant_service import ParticipantService
    
    participant, error = check_participant_authorization(participant_id)
    if error:
        return jsonify({'error': error}), 403
    
    data = request.get_json() or {}
    role = data.get('role')
    
    if not role:
        return jsonify({'error': 'Role required'}), 400
    
    try:
        participant = ParticipantService.set_role(participant_id, role)
        return jsonify({'success': True, 'participant': participant.to_dict()})
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/participants/<participant_id>/mute', methods=['POST'])
@login_required
def mute_participant(participant_id):
    """Mute a participant"""
    from participant_service import ParticipantService
    
    participant, error = check_participant_authorization(participant_id)
    if error:
        return jsonify({'error': error}), 403
    
    try:
        participant = ParticipantService.mute_participant(participant_id)
        return jsonify({'success': True, 'participant': participant.to_dict()})
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/participants/<participant_id>/unmute', methods=['POST'])
@login_required
def unmute_participant(participant_id):
    """Unmute a participant"""
    from participant_service import ParticipantService
    
    participant, error = check_participant_authorization(participant_id)
    if error:
        return jsonify({'error': error}), 403
    
    try:
        participant = ParticipantService.unmute_participant(participant_id)
        return jsonify({'success': True, 'participant': participant.to_dict()})
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/participants/<participant_id>/video/disable', methods=['POST'])
@login_required
def disable_participant_video(participant_id):
    """Disable a participant's video"""
    from participant_service import ParticipantService
    
    participant, error = check_participant_authorization(participant_id)
    if error:
        return jsonify({'error': error}), 403
    
    try:
        participant = ParticipantService.disable_video(participant_id)
        return jsonify({'success': True, 'participant': participant.to_dict()})
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/participants/<participant_id>/video/enable', methods=['POST'])
@login_required
def enable_participant_video(participant_id):
    """Enable a participant's video"""
    from participant_service import ParticipantService
    
    participant, error = check_participant_authorization(participant_id)
    if error:
        return jsonify({'error': error}), 403
    
    try:
        participant = ParticipantService.enable_video(participant_id)
        return jsonify({'success': True, 'participant': participant.to_dict()})
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/participants/<participant_id>/health', methods=['POST'])
def update_participant_health(participant_id):
    """Update participant connection health (called by participant client)"""
    from participant_service import ParticipantService
    from models import SessionParticipant
    
    participant = SessionParticipant.query.get(participant_id)
    if not participant:
        return jsonify({'error': 'Participant not found'}), 404
    
    data = request.get_json() or {}
    health_score = data.get('healthScore', 1.0)
    
    try:
        participant = ParticipantService.update_health(participant_id, health_score)
        return jsonify({'success': True, 'healthScore': participant.health_score})
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/sessions/<session_id>/layout/pin', methods=['POST'])
@login_required
def pin_speaker(session_id):
    """Pin a speaker in the layout"""
    from participant_service import ParticipantService
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    data = request.get_json() or {}
    participant_id = data.get('participantId')
    
    if not participant_id:
        return jsonify({'error': 'Participant ID required'}), 400
    
    try:
        layout = ParticipantService.pin_speaker(session_id, participant_id)
        return jsonify({'success': True, 'layout': layout.to_dict()})
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/sessions/<session_id>/layout/unpin', methods=['POST'])
@login_required
def unpin_speaker(session_id):
    """Unpin the pinned speaker"""
    from participant_service import ParticipantService
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    try:
        layout = ParticipantService.unpin_speaker(session_id)
        return jsonify({'success': True, 'layout': layout.to_dict()})
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/sessions/<session_id>/layout/spotlight', methods=['POST'])
@login_required
def spotlight_speaker(session_id):
    """Spotlight a speaker"""
    from participant_service import ParticipantService
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    data = request.get_json() or {}
    participant_id = data.get('participantId')
    
    if not participant_id:
        return jsonify({'error': 'Participant ID required'}), 400
    
    try:
        layout = ParticipantService.spotlight_speaker(session_id, participant_id)
        return jsonify({'success': True, 'layout': layout.to_dict()})
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/sessions/<session_id>/layout/spotlight', methods=['DELETE'])
@login_required
def remove_spotlight(session_id):
    """Remove spotlight"""
    from participant_service import ParticipantService
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    try:
        layout = ParticipantService.remove_spotlight(session_id)
        return jsonify({'success': True, 'layout': layout.to_dict()})
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/sessions/<session_id>/layout/swap', methods=['POST'])
@login_required
def swap_positions(session_id):
    """Swap positions of two participants"""
    from participant_service import ParticipantService
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    data = request.get_json() or {}
    participant1 = data.get('participant1')
    participant2 = data.get('participant2')
    
    if not participant1 or not participant2:
        return jsonify({'error': 'Two participant IDs required'}), 400
    
    try:
        layout = ParticipantService.swap_positions(session_id, participant1, participant2)
        return jsonify({'success': True, 'layout': layout.to_dict()})
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/sessions/<session_id>/layout/type', methods=['POST'])
@login_required
def set_layout_type(session_id):
    """Set the stage layout type"""
    from participant_service import ParticipantService
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    data = request.get_json() or {}
    layout_type = data.get('layoutType')
    
    if not layout_type:
        return jsonify({'error': 'Layout type required'}), 400
    
    try:
        layout = ParticipantService.set_layout_type(session_id, layout_type)
        return jsonify({'success': True, 'layout': layout.to_dict()})
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/layout/presets', methods=['GET'])
@login_required
def get_layout_presets():
    """Get all available layout presets"""
    from layout_engine import LayoutEngine
    return jsonify({'presets': LayoutEngine.get_all_presets()})


@app.route('/api/sessions/<session_id>/layout/preset', methods=['POST'])
@login_required
def set_layout_preset(session_id):
    """Set the layout preset for a session"""
    from layout_engine import LayoutEngine
    from models import StageLayout, db
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    data = request.get_json() or {}
    preset = data.get('preset')
    
    if not preset:
        return jsonify({'error': 'Preset required'}), 400
    
    layout = StageLayout.query.filter_by(session_id=session_id).first()
    if not layout:
        return jsonify({'error': 'Layout not found'}), 404
    
    layout.layout_preset = preset
    layout.auto_layout_enabled = (preset == 'auto')
    db.session.commit()
    
    result = LayoutEngine.compute_layout(session_id, layout=layout)
    
    return jsonify({'success': True, 'layout': layout.to_dict(), 'computed': result})


@app.route('/api/sessions/<session_id>/layout/auto', methods=['POST'])
@login_required
def toggle_auto_layout(session_id):
    """Toggle auto-layout mode"""
    from layout_engine import LayoutEngine
    from models import StageLayout, db
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    data = request.get_json() or {}
    enabled = data.get('enabled', True)
    
    layout = StageLayout.query.filter_by(session_id=session_id).first()
    if not layout:
        return jsonify({'error': 'Layout not found'}), 404
    
    layout.auto_layout_enabled = enabled
    if enabled:
        layout.layout_preset = 'auto'
    db.session.commit()
    
    result = LayoutEngine.compute_layout(session_id, layout=layout)
    
    return jsonify({'success': True, 'layout': layout.to_dict(), 'computed': result})


@app.route('/api/sessions/<session_id>/layout/aspect-ratio', methods=['POST'])
@login_required
def set_aspect_ratio(session_id):
    """Set the output aspect ratio"""
    from layout_engine import LayoutEngine
    from models import StageLayout, db
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    data = request.get_json() or {}
    aspect_ratio = data.get('aspectRatio')
    
    if aspect_ratio not in ['16:9', '9:16', '1:1']:
        return jsonify({'error': 'Invalid aspect ratio'}), 400
    
    layout = StageLayout.query.filter_by(session_id=session_id).first()
    if not layout:
        return jsonify({'error': 'Layout not found'}), 404
    
    layout.active_aspect_ratio = aspect_ratio
    db.session.commit()
    
    result = LayoutEngine.compute_layout(session_id, layout=layout)
    
    return jsonify({'success': True, 'layout': layout.to_dict(), 'computed': result})


@app.route('/api/sessions/<session_id>/layout/screen-share', methods=['POST'])
@login_required
def toggle_screen_share(session_id):
    """Toggle screen share for a session"""
    from layout_engine import LayoutEngine
    from models import StageLayout, db
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    data = request.get_json() or {}
    active = data.get('active', False)
    participant_id = data.get('participantId')
    
    layout = StageLayout.query.filter_by(session_id=session_id).first()
    if not layout:
        return jsonify({'error': 'Layout not found'}), 404
    
    layout.screen_share_active = active
    layout.screen_share_participant_id = participant_id if active else None
    db.session.commit()
    
    result = LayoutEngine.compute_layout(session_id, layout=layout)
    
    return jsonify({'success': True, 'layout': layout.to_dict(), 'computed': result})


@app.route('/api/sessions/<session_id>/layout/compute', methods=['GET'])
@login_required
def compute_session_layout(session_id):
    """Compute and return the current layout"""
    from layout_engine import LayoutEngine
    
    result = LayoutEngine.compute_layout(session_id)
    if not result:
        return jsonify({'error': 'Layout not found'}), 404
    
    return jsonify({'success': True, 'layout': result})


@app.route('/api/destinations', methods=['GET'])
@login_required
def get_destinations():
    """Get all destinations for the current user"""
    from destination_service import DestinationService, PLATFORM_CONFIG
    
    include_inactive = request.args.get('includeInactive', 'false').lower() == 'true'
    destinations = DestinationService.get_user_destinations(current_user.id, include_inactive)
    
    return jsonify({
        'destinations': [d.to_dict() for d in destinations],
        'platforms': {k: {'name': v['name'], 'authType': v['auth_type']} for k, v in PLATFORM_CONFIG.items()}
    })


@app.route('/api/destinations', methods=['POST'])
@login_required
def create_destination():
    """Create a new streaming destination (stream key or manual entry)"""
    from destination_service import DestinationService, PLATFORM_CONFIG
    
    data = request.get_json() or {}
    
    platform = data.get('platform')
    name = data.get('displayName') or data.get('name')
    
    if not platform or not name:
        return jsonify({'error': 'Platform and name required'}), 400
    
    valid_platforms = list(PLATFORM_CONFIG.keys())
    if platform not in valid_platforms:
        return jsonify({'error': f'Invalid platform. Must be one of: {", ".join(valid_platforms)}'}), 400
    
    rtmp_url = data.get('rtmpUrl') or PLATFORM_CONFIG.get(platform, {}).get('rtmp_url', '')
    stream_key = data.get('streamKey', '')
    account_name = data.get('accountName')
    
    try:
        destination = DestinationService.create_stream_key_destination(
            user_id=current_user.id,
            platform=platform,
            name=name,
            rtmp_url=rtmp_url,
            stream_key=stream_key,
            account_name=account_name
        )
        return jsonify({'success': True, 'destination': destination.to_dict()}), 201
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/destinations/<destination_id>', methods=['GET'])
@login_required
def get_destination(destination_id):
    """Get a specific destination"""
    from destination_service import DestinationService
    
    try:
        dest_id = int(destination_id)
    except ValueError:
        return jsonify({'error': 'Invalid destination ID'}), 400
    
    destination = DestinationService.get_destination(dest_id, current_user.id)
    
    if not destination:
        return jsonify({'error': 'Destination not found'}), 404
    
    return jsonify({'destination': destination.to_dict(include_sensitive=True)})


@app.route('/api/destinations/<destination_id>', methods=['PUT'])
@login_required
def update_destination(destination_id):
    """Update a streaming destination"""
    from destination_service import DestinationService
    
    try:
        dest_id = int(destination_id)
    except ValueError:
        return jsonify({'error': 'Invalid destination ID'}), 400
    
    data = request.get_json() or {}
    
    destination = DestinationService.update_destination(
        destination_id=dest_id,
        user_id=current_user.id,
        name=data.get('displayName') or data.get('name'),
        rtmp_url=data.get('rtmpUrl'),
        stream_key=data.get('streamKey')
    )
    
    if not destination:
        return jsonify({'error': 'Destination not found'}), 404
    
    return jsonify({'success': True, 'destination': destination.to_dict()})


@app.route('/api/destinations/<destination_id>', methods=['DELETE'])
@login_required
def delete_destination(destination_id):
    """Disconnect (soft delete) a streaming destination"""
    from destination_service import DestinationService
    
    try:
        dest_id = int(destination_id)
    except ValueError:
        return jsonify({'error': 'Invalid destination ID'}), 400
    
    permanent = request.args.get('permanent', 'false').lower() == 'true'
    
    if permanent:
        success = DestinationService.delete_destination(dest_id, current_user.id)
    else:
        success = DestinationService.disconnect_destination(dest_id, current_user.id)
    
    if not success:
        return jsonify({'error': 'Destination not found'}), 404
    
    return jsonify({'success': True})


@app.route('/api/sessions/<session_id>/destinations', methods=['GET'])
@login_required
def get_session_destinations(session_id):
    """Get all destinations linked to a session"""
    from destination_service import DestinationService
    
    session_dests = DestinationService.get_session_destinations(session_id)
    return jsonify({
        'destinations': [sd.to_dict() for sd in session_dests]
    })


@app.route('/api/sessions/<session_id>/destinations', methods=['POST'])
@login_required
def add_session_destination(session_id):
    """Add a destination to a session for multistreaming"""
    from destination_service import DestinationService
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    data = request.get_json() or {}
    destination_id = data.get('destinationId')
    
    if not destination_id:
        return jsonify({'error': 'Destination ID required'}), 400
    
    try:
        dest_id = int(destination_id)
    except ValueError:
        return jsonify({'error': 'Invalid destination ID'}), 400
    
    session_dest = DestinationService.attach_destination_to_session(
        session_id=session_id,
        destination_id=dest_id,
        user_id=current_user.id
    )
    
    if not session_dest:
        return jsonify({'error': 'Destination not found or requires reconnection'}), 400
    
    return jsonify({'success': True, 'sessionDestination': session_dest.to_dict()}), 201


@app.route('/api/sessions/<session_id>/destinations/<destination_id>', methods=['DELETE'])
@login_required
def remove_session_destination(session_id, destination_id):
    """Remove a destination from a session"""
    from destination_service import DestinationService
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    try:
        dest_id = int(destination_id)
    except ValueError:
        return jsonify({'error': 'Invalid destination ID'}), 400
    
    success = DestinationService.detach_destination_from_session(session_id, dest_id)
    
    if not success:
        return jsonify({'error': 'Session destination not found'}), 404
    
    return jsonify({'success': True})


@app.route('/api/sessions/<session_id>/destinations/<destination_id>/status', methods=['POST'])
@login_required
def update_session_destination_status(session_id, destination_id):
    """Update streaming status for a session destination"""
    from destination_service import DestinationService
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    data = request.get_json() or {}
    status = data.get('status', 'pending')
    metrics = data.get('metrics')
    error_msg = data.get('error')
    
    try:
        dest_id = int(destination_id)
    except ValueError:
        return jsonify({'error': 'Invalid destination ID'}), 400
    
    success = DestinationService.update_stream_status(
        session_id=session_id,
        destination_id=dest_id,
        status=status,
        metrics=metrics,
        error=error_msg
    )
    
    if not success:
        return jsonify({'error': 'Session destination not found'}), 404
    
    return jsonify({'success': True})


# =============================================================================
# AI AVATAR AGENT API ENDPOINTS
# =============================================================================

@app.route('/api/agent-presets', methods=['GET'])
@login_required
def list_agent_presets():
    """List available agent presets for the current user"""
    from models import AgentPreset
    
    presets = AgentPreset.query.filter(
        db.or_(
            AgentPreset.user_id == current_user.id,
            AgentPreset.is_public == True,
            AgentPreset.is_system == True
        )
    ).all()
    
    return jsonify({'presets': [p.to_dict() for p in presets]})


@app.route('/api/agent-presets', methods=['POST'])
@login_required
def create_agent_preset():
    """Create a new agent preset"""
    from models import AgentPreset
    
    data = request.get_json() or {}
    
    preset = AgentPreset(
        user_id=current_user.id,
        name=data.get('name', 'New Agent'),
        description=data.get('description'),
        avatar_asset_url=data.get('avatarAssetUrl'),
        avatar_idle_video_url=data.get('avatarIdleVideoUrl'),
        background_asset_url=data.get('backgroundAssetUrl'),
        render_mode=data.get('renderMode', 'realtime_30fps'),
        default_expression=data.get('defaultExpression', 'neutral'),
        voice_provider=data.get('voiceProvider', 'elevenlabs'),
        voice_id=data.get('voiceId'),
        voice_name=data.get('voiceName'),
        voice_style=data.get('voiceStyle'),
        behavior=data.get('behavior'),
        emotion_policy=data.get('emotionPolicy'),
        conversation=data.get('conversation')
    )
    
    db.session.add(preset)
    db.session.commit()
    
    return jsonify({'preset': preset.to_dict()}), 201


@app.route('/api/agent-presets/<preset_id>', methods=['GET'])
@login_required
def get_agent_preset(preset_id):
    """Get a specific agent preset"""
    from models import AgentPreset
    
    preset = AgentPreset.query.get(preset_id)
    if not preset:
        return jsonify({'error': 'Preset not found'}), 404
    
    if preset.user_id != current_user.id and not preset.is_public and not preset.is_system:
        return jsonify({'error': 'Unauthorized'}), 403
    
    return jsonify({'preset': preset.to_dict()})


@app.route('/api/agent-presets/<preset_id>', methods=['PUT'])
@login_required
def update_agent_preset(preset_id):
    """Update an agent preset"""
    from models import AgentPreset
    
    preset = AgentPreset.query.get(preset_id)
    if not preset:
        return jsonify({'error': 'Preset not found'}), 404
    
    if preset.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    data = request.get_json() or {}
    
    if 'name' in data:
        preset.name = data['name']
    if 'description' in data:
        preset.description = data['description']
    if 'avatarAssetUrl' in data:
        preset.avatar_asset_url = data['avatarAssetUrl']
    if 'voiceId' in data:
        preset.voice_id = data['voiceId']
    if 'voiceName' in data:
        preset.voice_name = data['voiceName']
    if 'voiceStyle' in data:
        preset.voice_style = data['voiceStyle']
    if 'behavior' in data:
        preset.behavior = data['behavior']
    if 'emotionPolicy' in data:
        preset.emotion_policy = data['emotionPolicy']
    if 'conversation' in data:
        preset.conversation = data['conversation']
    
    db.session.commit()
    
    return jsonify({'preset': preset.to_dict()})


@app.route('/api/agent-presets/<preset_id>', methods=['DELETE'])
@login_required
def delete_agent_preset(preset_id):
    """Delete an agent preset"""
    from models import AgentPreset
    
    preset = AgentPreset.query.get(preset_id)
    if not preset:
        return jsonify({'error': 'Preset not found'}), 404
    
    if preset.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    db.session.delete(preset)
    db.session.commit()
    
    return jsonify({'success': True})


@app.route('/api/sessions/<session_id>/agents', methods=['GET'])
@login_required
def list_session_agents(session_id):
    """List all agents in a session"""
    from models import SessionAgent
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    agents = SessionAgent.query.filter_by(session_id=session_id).all()
    
    return jsonify({'agents': [a.to_dict() for a in agents]})


@app.route('/api/sessions/<session_id>/agents', methods=['POST'])
@login_required
def spawn_session_agent(session_id):
    """Spawn a new AI agent in a session"""
    from models import SessionAgent, SessionParticipant, AgentPreset
    from agent_credit_service import check_agent_credits
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    if not check_agent_credits(current_user.id, min_credits=1.0):
        return jsonify({'error': 'Insufficient agent credits'}), 402
    
    data = request.get_json() or {}
    preset_id = data.get('presetId')
    display_name = data.get('displayName', 'AI Agent')
    language = data.get('language', 'en')
    response_mode = data.get('responseMode', 'push_to_talk')
    
    preset = None
    if preset_id:
        preset = AgentPreset.query.get(preset_id)
        if preset and preset.name:
            display_name = preset.name
    
    participant = SessionParticipant(
        session_id=session_id,
        participant_type='agent_avatar',
        display_name=display_name,
        role='guest',
        state='backstage',
        audio_state='muted',
        video_state='off'
    )
    db.session.add(participant)
    db.session.commit()
    
    agent = SessionAgent(
        session_id=session_id,
        participant_id=participant.id,
        preset_id=preset_id,
        display_name=display_name,
        status='idle',
        response_mode=response_mode,
        language_code=language
    )
    db.session.add(agent)
    
    participant.agent_id = agent.id
    db.session.commit()
    
    return jsonify({
        'agent': agent.to_dict(),
        'participant': participant.to_dict()
    }), 201


@app.route('/api/sessions/<session_id>/agents/<agent_id>', methods=['GET'])
@login_required
def get_session_agent(session_id, agent_id):
    """Get a specific agent in a session"""
    from models import SessionAgent
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    agent = SessionAgent.query.filter_by(id=agent_id, session_id=session_id).first()
    if not agent:
        return jsonify({'error': 'Agent not found'}), 404
    
    return jsonify({'agent': agent.to_dict()})


@app.route('/api/sessions/<session_id>/agents/<agent_id>', methods=['DELETE'])
@login_required
def remove_session_agent(session_id, agent_id):
    """Remove an agent from a session"""
    from models import SessionAgent, SessionParticipant
    from datetime import datetime
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    agent = SessionAgent.query.filter_by(id=agent_id, session_id=session_id).first()
    if not agent:
        return jsonify({'error': 'Agent not found'}), 404
    
    agent.status = 'removed'
    agent.removed_at = datetime.now()
    
    if agent.participant_id:
        participant = SessionParticipant.query.get(agent.participant_id)
        if participant:
            participant.state = 'left'
            participant.left_at = datetime.now()
    
    db.session.commit()
    
    return jsonify({'success': True})


@app.route('/api/sessions/<session_id>/agents/<agent_id>/speak', methods=['POST'])
@login_required
def agent_speak(session_id, agent_id):
    """Make an agent speak (generate response and TTS)"""
    from models import SessionAgent
    from agent_brain_service import AgentBrainService
    from live_agent_speaker import LiveAgentSpeaker
    from agent_credit_service import get_agent_credit_service
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    agent = SessionAgent.query.filter_by(id=agent_id, session_id=session_id).first()
    if not agent:
        return jsonify({'error': 'Agent not found'}), 404
    
    data = request.get_json() or {}
    trigger_type = data.get('triggerType', 'push_to_talk')
    trigger_content = data.get('content', '')
    chat_messages = data.get('chatMessages', [])
    host_transcript = data.get('hostTranscript')
    
    credit_service = get_agent_credit_service(current_user.id, session_id)
    if not credit_service or credit_service.get_available_credits() < 0.1:
        return jsonify({'error': 'Insufficient credits'}), 402
    
    brain = AgentBrainService(agent)
    response = brain.generate_response(
        trigger_type=trigger_type,
        trigger_content=trigger_content,
        chat_messages=chat_messages,
        host_transcript=host_transcript
    )
    
    credit_service.charge_rag(agent, 1)
    
    speaker = LiveAgentSpeaker(agent)
    tts_result = speaker.speak(
        text=response.text,
        emotion=response.emotion.emotion,
        intensity=response.emotion.intensity,
        language=agent.language_code
    )
    
    if tts_result.get('success'):
        estimated_duration = tts_result.get('duration_seconds', 5)
        credit_service.charge_tts(agent, estimated_duration)
    
    turn = brain.log_conversation_turn(
        turn_index=agent.rag_calls_used,
        trigger_type=trigger_type,
        trigger_content=trigger_content,
        response=response,
        tts_duration_ms=int(tts_result.get('duration_seconds', 0) * 1000)
    )
    
    socketio.emit('agent_speaking', {
        'agentId': agent_id,
        'speaker': agent.display_name,
        'text': response.text,
        'emotion': response.emotion.to_dict(),
        'sessionId': session_id
    }, room=f'session_{session_id}')
    
    try:
        from avatar_renderer import get_emotion_face_params
        avatar_params = get_emotion_face_params(response.emotion.emotion, response.emotion.intensity)
        avatar_params['mouthOpen'] = 0.5
        socketio.emit('avatar_render', {
            'agentId': agent_id,
            'renderData': {
                'params': avatar_params,
                'isSpeaking': True,
                'emotion': response.emotion.emotion,
                'intensity': response.emotion.intensity
            }
        }, room=f'session_{session_id}')
    except Exception as e:
        logging.debug(f"Avatar render emit skipped: {e}")
    
    return jsonify({
        'response': response.to_dict(),
        'tts': {
            'success': tts_result.get('success', False),
            'audioBase64': tts_result.get('audio_base64'),
            'durationSeconds': tts_result.get('duration_seconds', 0)
        },
        'turnId': turn.id
    })


@app.route('/api/sessions/<session_id>/agents/<agent_id>/interrupt', methods=['POST'])
@login_required
def agent_interrupt(session_id, agent_id):
    """Interrupt an agent's current speech"""
    from models import SessionAgent
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    agent = SessionAgent.query.filter_by(id=agent_id, session_id=session_id).first()
    if not agent:
        return jsonify({'error': 'Agent not found'}), 404
    
    agent.speaking_state = 'interrupted'
    db.session.commit()
    
    return jsonify({'success': True, 'interrupted': True})


@app.route('/api/sessions/<session_id>/agents/<agent_id>/emotion', methods=['POST'])
@login_required
def set_agent_emotion(session_id, agent_id):
    """Set an agent's current emotion"""
    from models import SessionAgent, EMOTION_PRESETS
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    agent = SessionAgent.query.filter_by(id=agent_id, session_id=session_id).first()
    if not agent:
        return jsonify({'error': 'Agent not found'}), 404
    
    data = request.get_json() or {}
    emotion = data.get('emotion', 'neutral')
    intensity = data.get('intensity', 0.5)
    
    if emotion not in EMOTION_PRESETS:
        return jsonify({'error': f'Invalid emotion. Valid: {list(EMOTION_PRESETS.keys())}'}), 400
    
    agent.current_emotion = emotion
    agent.emotion_intensity = min(1.0, max(0.0, intensity))
    db.session.commit()
    
    return jsonify({
        'success': True,
        'emotion': agent.current_emotion,
        'intensity': agent.emotion_intensity
    })


@app.route('/api/sessions/<session_id>/agents/<agent_id>/language', methods=['POST'])
@login_required
def set_agent_language(session_id, agent_id):
    """Set an agent's speaking language"""
    from models import SessionAgent, SUPPORTED_LANGUAGES
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    agent = SessionAgent.query.filter_by(id=agent_id, session_id=session_id).first()
    if not agent:
        return jsonify({'error': 'Agent not found'}), 404
    
    data = request.get_json() or {}
    language = data.get('language', 'en')
    
    if language not in SUPPORTED_LANGUAGES:
        return jsonify({'error': f'Unsupported language. Valid: {list(SUPPORTED_LANGUAGES.keys())}'}), 400
    
    agent.language_code = language
    db.session.commit()
    
    return jsonify({
        'success': True,
        'language': agent.language_code,
        'languageName': SUPPORTED_LANGUAGES[language]['name']
    })


@app.route('/api/sessions/<session_id>/agents/<agent_id>/mode', methods=['POST'])
@login_required
def set_agent_response_mode(session_id, agent_id):
    """Set an agent's response mode (push_to_talk, chat_triggered, always_listening)"""
    from models import SessionAgent
    
    VALID_MODES = ['push_to_talk', 'chat_triggered', 'always_listening']
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    agent = SessionAgent.query.filter_by(id=agent_id, session_id=session_id).first()
    if not agent:
        return jsonify({'error': 'Agent not found'}), 404
    
    data = request.get_json() or {}
    mode = data.get('responseMode', 'push_to_talk')
    
    if mode not in VALID_MODES:
        return jsonify({'error': f'Invalid mode. Valid modes: {VALID_MODES}'}), 400
    
    agent.response_mode = mode
    db.session.commit()
    
    return jsonify({
        'success': True,
        'responseMode': agent.response_mode,
        'agent': agent.to_dict()
    })


@app.route('/api/sessions/<session_id>/agents/<agent_id>/stage', methods=['POST'])
@login_required
def add_agent_to_stage(session_id, agent_id):
    """Add an agent to the stage"""
    from models import SessionAgent, SessionParticipant
    from datetime import datetime
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    agent = SessionAgent.query.filter_by(id=agent_id, session_id=session_id).first()
    if not agent:
        return jsonify({'error': 'Agent not found'}), 404
    
    participant = None
    if agent.participant_id:
        participant = SessionParticipant.query.get(agent.participant_id)
        if participant:
            participant.state = 'onstage'
            participant.video_state = 'on'
            participant.audio_state = 'unmuted'
            participant.joined_at = datetime.now()
    
    agent.status = 'active'
    db.session.commit()
    
    return jsonify({
        'success': True,
        'agent': agent.to_dict(),
        'participant': participant.to_dict() if participant else None
    })


@app.route('/api/sessions/<session_id>/agents/<agent_id>/backstage', methods=['POST'])
@login_required
def move_agent_backstage(session_id, agent_id):
    """Move an agent to backstage"""
    from models import SessionAgent, SessionParticipant
    
    session, error = check_session_authorization(session_id)
    if error:
        return jsonify({'error': error}), 403
    
    agent = SessionAgent.query.filter_by(id=agent_id, session_id=session_id).first()
    if not agent:
        return jsonify({'error': 'Agent not found'}), 404
    
    if agent.participant_id:
        participant = SessionParticipant.query.get(agent.participant_id)
        if participant:
            participant.state = 'backstage'
            participant.video_state = 'off'
            participant.audio_state = 'muted'
    
    agent.status = 'idle'
    agent.speaking_state = 'silent'
    db.session.commit()
    
    return jsonify({
        'success': True,
        'agent': agent.to_dict()
    })


@app.route('/api/agent-credits', methods=['GET'])
@login_required
def get_agent_credits():
    """Get current user's agent credits"""
    from agent_credit_service import AgentCreditService
    
    service = AgentCreditService(current_user)
    status = service.get_credit_status()
    
    return jsonify({
        'credits': status.to_dict(),
        'rates': {
            'ttsPerMinute': service.rates.tts_per_minute,
            'ragPerCall': service.rates.rag_per_call,
            'renderPerMinute': service.rates.render_per_minute
        }
    })


@app.route('/api/agent-credits/history', methods=['GET'])
@login_required
def get_agent_credit_history():
    """Get agent credit history"""
    from agent_credit_service import AgentCreditService
    
    limit = request.args.get('limit', 50, type=int)
    agent_id = request.args.get('agentId')
    
    service = AgentCreditService(current_user)
    history = service.get_ledger_history(limit=limit, agent_id=agent_id)
    
    return jsonify({'history': history})


@app.route('/api/emotions', methods=['GET'])
def list_emotions():
    """List available emotion presets"""
    from models import EMOTION_PRESETS
    
    return jsonify({
        'emotions': list(EMOTION_PRESETS.keys()),
        'presets': EMOTION_PRESETS
    })


@app.route('/api/languages', methods=['GET'])
def list_languages():
    """List supported languages for TTS and translation"""
    from models import SUPPORTED_LANGUAGES
    
    return jsonify({
        'languages': [
            {'code': code, **data}
            for code, data in SUPPORTED_LANGUAGES.items()
        ]
    })


# ==========================================
# STUDIO MEDIA LIBRARY API
# ==========================================

@app.route('/api/studio/media', methods=['GET'])
@login_required
def list_studio_media():
    """List all media assets for current user"""
    import studio_media_service
    
    asset_type = request.args.get('type')
    folder_id = request.args.get('folder_id')
    
    result = studio_media_service.list_media_assets(
        user_id=current_user.id,
        asset_type=asset_type,
        folder_id=folder_id
    )
    
    return jsonify(result)


@app.route('/api/studio/media', methods=['POST'])
@login_required
def upload_studio_media():
    """Upload a new media asset"""
    import studio_media_service
    
    if 'file' not in request.files:
        return jsonify({'error': 'No file provided'}), 400
    
    file = request.files['file']
    name = request.form.get('name')
    asset_type = request.form.get('asset_type')
    tags = request.form.get('tags')
    
    if tags:
        try:
            tags = json.loads(tags)
        except:
            tags = None
    
    result = studio_media_service.upload_media_asset(
        user_id=current_user.id,
        file=file,
        name=name,
        asset_type=asset_type,
        tags=tags
    )
    
    if 'error' in result:
        return jsonify(result), 400
    
    return jsonify(result), 201


@app.route('/api/studio/media/<asset_id>', methods=['GET'])
@login_required
def get_studio_media(asset_id):
    """Get a single media asset"""
    import studio_media_service
    
    result = studio_media_service.get_media_asset(asset_id, user_id=current_user.id)
    
    if 'error' in result:
        return jsonify(result), 404
    
    return jsonify(result)


@app.route('/api/studio/media/<asset_id>', methods=['PATCH'])
@login_required
def update_studio_media(asset_id):
    """Update a media asset"""
    import studio_media_service
    
    data = request.get_json() or {}
    
    result = studio_media_service.update_media_asset(
        asset_id=asset_id,
        user_id=current_user.id,
        updates=data
    )
    
    if 'error' in result:
        return jsonify(result), 404
    
    return jsonify(result)


@app.route('/api/studio/media/<asset_id>', methods=['DELETE'])
@login_required
def delete_studio_media(asset_id):
    """Delete a media asset"""
    import studio_media_service
    
    hard_delete = request.args.get('hard', 'false').lower() == 'true'
    
    result = studio_media_service.delete_media_asset(
        asset_id=asset_id,
        user_id=current_user.id,
        hard_delete=hard_delete
    )
    
    if 'error' in result:
        return jsonify(result), 404
    
    return jsonify(result)


# ==========================================
# SOUNDBOARD API
# ==========================================

@app.route('/api/studio/soundboard', methods=['GET'])
@login_required
def get_soundboard():
    """Get soundboard presets"""
    import studio_media_service
    
    result = studio_media_service.get_soundboard_presets(user_id=current_user.id)
    return jsonify(result)


@app.route('/api/studio/soundboard', methods=['POST'])
@login_required
def create_soundboard_preset():
    """Create a soundboard preset"""
    import studio_media_service
    
    data = request.get_json() or {}
    
    if not data.get('asset_id') or not data.get('label'):
        return jsonify({'error': 'asset_id and label are required'}), 400
    
    result = studio_media_service.create_soundboard_preset(
        user_id=current_user.id,
        asset_id=data['asset_id'],
        label=data['label'],
        hotkey=data.get('hotkey'),
        volume=data.get('volume', 1.0),
        color=data.get('color', '#00D4FF')
    )
    
    if 'error' in result:
        return jsonify(result), 400
    
    return jsonify(result), 201


@app.route('/api/studio/soundboard/<preset_id>', methods=['PATCH'])
@login_required
def update_soundboard_preset_route(preset_id):
    """Update a soundboard preset"""
    import studio_media_service
    
    data = request.get_json() or {}
    
    result = studio_media_service.update_soundboard_preset(
        preset_id=preset_id,
        user_id=current_user.id,
        updates=data
    )
    
    if 'error' in result:
        return jsonify(result), 404
    
    return jsonify(result)


@app.route('/api/studio/soundboard/<preset_id>', methods=['DELETE'])
@login_required
def delete_soundboard_preset_route(preset_id):
    """Delete a soundboard preset"""
    import studio_media_service
    
    result = studio_media_service.delete_soundboard_preset(
        preset_id=preset_id,
        user_id=current_user.id
    )
    
    if 'error' in result:
        return jsonify(result), 404
    
    return jsonify(result)


# ==========================================
# BACKGROUND MUSIC API
# ==========================================

@app.route('/api/studio/bgm', methods=['GET'])
@login_required
def get_background_tracks():
    """Get background music tracks"""
    import studio_media_service
    
    result = studio_media_service.get_background_tracks(user_id=current_user.id)
    return jsonify(result)


@app.route('/api/studio/bgm', methods=['POST'])
@login_required
def add_background_track_route():
    """Add a background music track"""
    import studio_media_service
    
    data = request.get_json() or {}
    
    if not data.get('asset_id') or not data.get('name'):
        return jsonify({'error': 'asset_id and name are required'}), 400
    
    result = studio_media_service.add_background_track(
        user_id=current_user.id,
        asset_id=data['asset_id'],
        name=data['name'],
        volume=data.get('volume', 0.3),
        loop=data.get('loop', True)
    )
    
    if 'error' in result:
        return jsonify(result), 400
    
    return jsonify(result), 201


@app.route('/api/studio/bgm/<track_id>', methods=['PATCH'])
@login_required
def update_background_track_route(track_id):
    """Update a background track"""
    import studio_media_service
    
    data = request.get_json() or {}
    
    result = studio_media_service.update_background_track(
        track_id=track_id,
        user_id=current_user.id,
        updates=data
    )
    
    if 'error' in result:
        return jsonify(result), 404
    
    return jsonify(result)


@app.route('/api/studio/bgm/<track_id>', methods=['DELETE'])
@login_required
def delete_background_track_route(track_id):
    """Delete a background track"""
    import studio_media_service
    
    result = studio_media_service.delete_background_track(
        track_id=track_id,
        user_id=current_user.id
    )
    
    if 'error' in result:
        return jsonify(result), 404
    
    return jsonify(result)


# ==========================================
# PLAYLISTS (INTRO/OUTRO) API
# ==========================================

@app.route('/api/studio/playlists', methods=['GET'])
@login_required
def get_playlists():
    """Get all playlists"""
    import studio_media_service
    
    kind = request.args.get('kind')
    result = studio_media_service.get_playlists(user_id=current_user.id, kind=kind)
    return jsonify(result)


@app.route('/api/studio/playlists', methods=['POST'])
@login_required
def create_playlist_route():
    """Create a new playlist"""
    import studio_media_service
    
    data = request.get_json() or {}
    
    if not data.get('name') or not data.get('kind'):
        return jsonify({'error': 'name and kind are required'}), 400
    
    result = studio_media_service.create_playlist(
        user_id=current_user.id,
        name=data['name'],
        kind=data['kind'],
        is_default=data.get('is_default', False)
    )
    
    if 'error' in result:
        return jsonify(result), 400
    
    return jsonify(result), 201


@app.route('/api/studio/playlists/<playlist_id>/items', methods=['POST'])
@login_required
def add_playlist_item_route(playlist_id):
    """Add an item to a playlist"""
    import studio_media_service
    
    data = request.get_json() or {}
    
    if not data.get('asset_id'):
        return jsonify({'error': 'asset_id is required'}), 400
    
    result = studio_media_service.add_playlist_item(
        playlist_id=playlist_id,
        user_id=current_user.id,
        asset_id=data['asset_id'],
        sort_order=data.get('sort_order'),
        trigger_type=data.get('trigger_type', 'auto'),
        transition=data.get('transition', 'fade')
    )
    
    if 'error' in result:
        return jsonify(result), 400
    
    return jsonify(result), 201


@app.route('/api/studio/playlist-items/<item_id>', methods=['DELETE'])
@login_required
def remove_playlist_item_route(item_id):
    """Remove an item from a playlist"""
    import studio_media_service
    
    result = studio_media_service.remove_playlist_item(
        item_id=item_id,
        user_id=current_user.id
    )
    
    if 'error' in result:
        return jsonify(result), 404
    
    return jsonify(result)


@app.route('/api/studio/intro-outro', methods=['GET'])
@login_required
def get_intro_outro():
    """Get current intro and outro settings"""
    import studio_media_service
    
    intro = studio_media_service.get_default_playlist(user_id=current_user.id, kind='intro')
    outro = studio_media_service.get_default_playlist(user_id=current_user.id, kind='outro')
    
    return jsonify({
        'intro': intro.get('playlist'),
        'outro': outro.get('playlist')
    })


@app.route('/api/studio/intro-outro', methods=['POST'])
@login_required
def set_intro_outro_route():
    """Set intro or outro"""
    import studio_media_service
    
    data = request.get_json() or {}
    
    kind = data.get('kind')
    asset_id = data.get('asset_id')
    
    if kind not in ['intro', 'outro']:
        return jsonify({'error': "kind must be 'intro' or 'outro'"}), 400
    
    result = studio_media_service.set_intro_outro(
        user_id=current_user.id,
        kind=kind,
        asset_id=asset_id
    )
    
    if 'error' in result:
        return jsonify(result), 400
    
    return jsonify(result)


# ==========================================
# ELEVENLABS SOUND GENERATION API
# ==========================================

@app.route('/api/studio/generate-sound', methods=['POST'])
@login_required
def generate_sound_effect():
    """Generate a sound effect using ElevenLabs"""
    import studio_media_service
    
    data = request.get_json() or {}
    
    if not data.get('text'):
        return jsonify({'error': 'text is required'}), 400
    
    result = studio_media_service.generate_sound_effect_with_elevenlabs(
        user_id=current_user.id,
        text=data['text'],
        effect_type=data.get('effect_type', 'sfx'),
        duration_seconds=data.get('duration_seconds')
    )
    
    if 'error' in result:
        return jsonify(result), 500
    
    return jsonify(result), 201


@app.route('/api/studio/soundboard-presets', methods=['GET'])
@login_required
def get_soundboard_preset_list():
    """Get list of available ElevenLabs soundboard presets"""
    import studio_media_service
    
    result = studio_media_service.get_soundboard_preset_list()
    return jsonify(result)


@app.route('/api/studio/generate-preset-sound', methods=['POST'])
@login_required
def generate_preset_sound():
    """Generate a soundboard effect from a preset (applause, laugh, etc.)"""
    import studio_media_service
    
    data = request.get_json() or {}
    
    if not data.get('preset'):
        return jsonify({'error': 'preset is required'}), 400
    
    result = studio_media_service.generate_preset_sound_effect(
        user_id=current_user.id,
        preset_name=data['preset']
    )
    
    if 'error' in result:
        return jsonify(result), 400 if 'available' in result else 500
    
    return jsonify(result), 201


@app.route('/api/studio/generate-voiceover', methods=['POST'])
@login_required
def generate_voiceover():
    """Generate a voiceover using ElevenLabs"""
    import studio_media_service
    
    data = request.get_json() or {}
    
    if not data.get('text'):
        return jsonify({'error': 'text is required'}), 400
    
    result = studio_media_service.generate_voiceover(
        user_id=current_user.id,
        text=data['text'],
        voice_id=data.get('voice_id'),
        name=data.get('name')
    )
    
    if 'error' in result:
        return jsonify(result), 500
    
    return jsonify(result), 201


@app.route('/api/studio/voices', methods=['GET'])
@login_required
def get_elevenlabs_voices():
    """Get available ElevenLabs voices"""
    import studio_media_service
    
    result = studio_media_service.get_available_voices()
    
    if 'error' in result:
        return jsonify(result), 500
    
    return jsonify(result)


# ==========================================
# SCENE SYSTEM API
# ==========================================

@app.route('/api/studio/sessions/<session_id>/scenes', methods=['GET'])
@login_required
def list_scenes(session_id):
    """Get all scenes for a session"""
    from scene_service import SceneService
    
    scenes = SceneService.get_scenes(session_id)
    return jsonify({
        'scenes': [s.to_dict() for s in scenes],
        'active_scene_id': next((s.id for s in scenes if s.is_active), None)
    })


@app.route('/api/studio/sessions/<session_id>/scenes', methods=['POST'])
@login_required
def create_scene(session_id):
    """Create a new scene"""
    from scene_service import SceneService
    from models import Session
    
    session = Session.query.get(session_id)
    if not session or session.user_id != current_user.id:
        return jsonify({'error': 'Session not found'}), 404
    
    data = request.get_json() or {}
    
    if not data.get('name'):
        return jsonify({'error': 'name is required'}), 400
    
    scene = SceneService.create_scene(
        session_id=session_id,
        user_id=current_user.id,
        name=data['name'],
        layout_preset=data.get('layout_preset', 'auto'),
        overlays=data.get('overlays'),
        intro_media_id=data.get('intro_media_id'),
        outro_media_id=data.get('outro_media_id'),
        background_color=data.get('background_color', '#0a0a14'),
        background_media_id=data.get('background_media_id')
    )
    
    return jsonify({'scene': scene.to_dict()}), 201


@app.route('/api/studio/sessions/<session_id>/scenes/default', methods=['POST'])
@login_required
def create_default_scenes(session_id):
    """Create default scenes for a session"""
    from scene_service import SceneService
    from models import Session
    
    session = Session.query.get(session_id)
    if not session or session.user_id != current_user.id:
        return jsonify({'error': 'Session not found'}), 404
    
    scenes = SceneService.create_default_scenes(session_id, current_user.id)
    
    return jsonify({
        'scenes': [s.to_dict() for s in scenes],
        'active_scene_id': next((s.id for s in scenes if s.is_active), None)
    }), 201


@app.route('/api/studio/scenes/<scene_id>', methods=['GET'])
@login_required
def get_scene(scene_id):
    """Get a specific scene"""
    from scene_service import SceneService
    
    scene = SceneService.get_scene(scene_id)
    if not scene or scene.user_id != current_user.id:
        return jsonify({'error': 'Scene not found'}), 404
    
    return jsonify({'scene': scene.to_dict()})


@app.route('/api/studio/scenes/<scene_id>', methods=['PATCH'])
@login_required
def update_scene(scene_id):
    """Update a scene"""
    from scene_service import SceneService
    
    scene = SceneService.get_scene(scene_id)
    if not scene or scene.user_id != current_user.id:
        return jsonify({'error': 'Scene not found'}), 404
    
    data = request.get_json() or {}
    
    updated_scene = SceneService.update_scene(scene_id, **data)
    
    return jsonify({'scene': updated_scene.to_dict()})


@app.route('/api/studio/scenes/<scene_id>', methods=['DELETE'])
@login_required
def delete_scene(scene_id):
    """Delete a scene"""
    from scene_service import SceneService
    
    scene = SceneService.get_scene(scene_id)
    if not scene or scene.user_id != current_user.id:
        return jsonify({'error': 'Scene not found'}), 404
    
    success = SceneService.delete_scene(scene_id)
    
    return jsonify({'success': success})


@app.route('/api/studio/scenes/<scene_id>/activate', methods=['POST'])
@login_required
def activate_scene(scene_id):
    """Activate a scene (switch to it)"""
    from scene_service import SceneService
    
    scene = SceneService.get_scene(scene_id)
    if not scene or scene.user_id != current_user.id:
        return jsonify({'error': 'Scene not found'}), 404
    
    activated_scene = SceneService.activate_scene(scene_id)
    
    return jsonify({'scene': activated_scene.to_dict()})


@app.route('/api/studio/scenes/<scene_id>/duplicate', methods=['POST'])
@login_required
def duplicate_scene(scene_id):
    """Duplicate a scene"""
    from scene_service import SceneService
    
    scene = SceneService.get_scene(scene_id)
    if not scene or scene.user_id != current_user.id:
        return jsonify({'error': 'Scene not found'}), 404
    
    new_scene = SceneService.duplicate_scene(scene_id)
    
    return jsonify({'scene': new_scene.to_dict()}), 201


@app.route('/api/studio/scenes/<scene_id>/overlay', methods=['PATCH'])
@login_required
def update_scene_overlay(scene_id):
    """Update a specific overlay on a scene"""
    from scene_service import SceneService
    
    scene = SceneService.get_scene(scene_id)
    if not scene or scene.user_id != current_user.id:
        return jsonify({'error': 'Scene not found'}), 404
    
    data = request.get_json() or {}
    
    if not data.get('overlay_type'):
        return jsonify({'error': 'overlay_type is required'}), 400
    
    updated_scene = SceneService.update_overlay(
        scene_id,
        overlay_type=data['overlay_type'],
        overlay_data=data.get('overlay_data')
    )
    
    return jsonify({'scene': updated_scene.to_dict()})


@app.route('/api/studio/sessions/<session_id>/scenes/reorder', methods=['POST'])
@login_required
def reorder_scenes(session_id):
    """Reorder scenes"""
    from scene_service import SceneService
    from models import Session
    
    session = Session.query.get(session_id)
    if not session or session.user_id != current_user.id:
        return jsonify({'error': 'Session not found'}), 404
    
    data = request.get_json() or {}
    scene_ids = data.get('scene_ids', [])
    
    if not scene_ids:
        return jsonify({'error': 'scene_ids is required'}), 400
    
    scenes = SceneService.reorder_scenes(session_id, scene_ids)
    
    return jsonify({'scenes': [s.to_dict() for s in scenes]})


# ==========================================
# BRAND KIT API
# ==========================================

@app.route('/api/studio/brand-kits', methods=['GET'])
@login_required
def list_brand_kits():
    """Get all brand kits for the current user"""
    from scene_service import BrandKitService
    
    brand_kits = BrandKitService.get_brand_kits(current_user.id)
    return jsonify({
        'brand_kits': [bk.to_dict() for bk in brand_kits],
        'default_id': next((bk.id for bk in brand_kits if bk.is_default), None)
    })


@app.route('/api/studio/brand-kits', methods=['POST'])
@login_required
def create_brand_kit():
    """Create a new brand kit"""
    from scene_service import BrandKitService
    
    data = request.get_json() or {}
    
    if not data.get('name'):
        return jsonify({'error': 'name is required'}), 400
    
    brand_kit = BrandKitService.create_brand_kit(
        user_id=current_user.id,
        name=data['name'],
        font_display=data.get('font_display', 'Space Grotesk'),
        font_body=data.get('font_body', 'Inter'),
        color_primary=data.get('color_primary', '#00D4FF'),
        color_secondary=data.get('color_secondary', '#FF0080'),
        color_accent=data.get('color_accent', '#7c3aed'),
        color_background=data.get('color_background', '#0a0a14'),
        color_text=data.get('color_text', '#ffffff'),
        logo_media_id=data.get('logo_media_id'),
        overlay_style=data.get('overlay_style')
    )
    
    return jsonify({'brand_kit': brand_kit.to_dict()}), 201


@app.route('/api/studio/brand-kits/<brand_kit_id>', methods=['GET'])
@login_required
def get_brand_kit(brand_kit_id):
    """Get a specific brand kit"""
    from scene_service import BrandKitService
    
    brand_kit = BrandKitService.get_brand_kit(brand_kit_id)
    if not brand_kit or brand_kit.user_id != current_user.id:
        return jsonify({'error': 'Brand kit not found'}), 404
    
    return jsonify({'brand_kit': brand_kit.to_dict()})


@app.route('/api/studio/brand-kits/<brand_kit_id>', methods=['PATCH'])
@login_required
def update_brand_kit(brand_kit_id):
    """Update a brand kit"""
    from scene_service import BrandKitService
    
    brand_kit = BrandKitService.get_brand_kit(brand_kit_id)
    if not brand_kit or brand_kit.user_id != current_user.id:
        return jsonify({'error': 'Brand kit not found'}), 404
    
    data = request.get_json() or {}
    
    updated_kit = BrandKitService.update_brand_kit(brand_kit_id, **data)
    
    return jsonify({'brand_kit': updated_kit.to_dict()})


@app.route('/api/studio/brand-kits/<brand_kit_id>', methods=['DELETE'])
@login_required
def delete_brand_kit(brand_kit_id):
    """Delete a brand kit"""
    from scene_service import BrandKitService
    
    brand_kit = BrandKitService.get_brand_kit(brand_kit_id)
    if not brand_kit or brand_kit.user_id != current_user.id:
        return jsonify({'error': 'Brand kit not found'}), 404
    
    success = BrandKitService.delete_brand_kit(brand_kit_id)
    if not success:
        return jsonify({'error': 'Cannot delete default brand kit'}), 400
    
    return jsonify({'success': success})


@app.route('/api/studio/brand-kits/<brand_kit_id>/default', methods=['POST'])
@login_required
def set_default_brand_kit(brand_kit_id):
    """Set a brand kit as default"""
    from scene_service import BrandKitService
    
    brand_kit = BrandKitService.get_brand_kit(brand_kit_id)
    if not brand_kit or brand_kit.user_id != current_user.id:
        return jsonify({'error': 'Brand kit not found'}), 404
    
    updated_kit = BrandKitService.set_default(brand_kit_id)
    
    return jsonify({'brand_kit': updated_kit.to_dict()})


# ==========================================
# COMMUNITY SHOWCASE API (Like Suno/Sora)
# ==========================================

@app.route('/api/showcase', methods=['GET'])
def get_showcase_items():
    """Get community showcase items for the gallery"""
    from models import CommunityShowcase
    
    category = request.args.get('category', 'all')
    page = int(request.args.get('page', 1))
    limit = min(int(request.args.get('limit', 12)), 50)
    offset = (page - 1) * limit
    
    query = CommunityShowcase.query.filter_by(is_approved=True)
    
    if category == 'featured':
        query = query.filter_by(is_featured=True)
    elif category == 'vfx':
        query = query.filter(CommunityShowcase.category == 'vfx')
    elif category == 'viral':
        query = query.filter(CommunityShowcase.category == 'viral')
    elif category == 'music':
        query = query.filter(CommunityShowcase.category == 'music')
    
    total = query.count()
    items = query.order_by(CommunityShowcase.created_at.desc()).offset(offset).limit(limit).all()
    
    return jsonify({
        'items': [item.to_dict() for item in items],
        'total': total,
        'page': page,
        'has_more': offset + len(items) < total
    })


@app.route('/api/showcase/<showcase_id>', methods=['GET'])
def get_showcase_item(showcase_id):
    """Get a single showcase item and increment view count"""
    from models import CommunityShowcase
    
    item = CommunityShowcase.query.get(showcase_id)
    if not item or not item.is_approved:
        return jsonify({'error': 'Showcase item not found'}), 404
    
    item.view_count = (item.view_count or 0) + 1
    db.session.commit()
    
    return jsonify({'item': item.to_dict()})


@app.route('/api/showcase/items', methods=['GET'])
def get_showcase_items_with_creators():
    """Get community showcase items with creator names for AJAX category switching"""
    from models import CommunityShowcase, User
    
    category = request.args.get('category', 'all')
    page = int(request.args.get('page', 1))
    limit = min(int(request.args.get('limit', 24)), 50)
    offset = (page - 1) * limit
    
    query = CommunityShowcase.query.filter_by(is_featured=True)
    
    if category != 'all':
        if category == 'featured':
            pass
        elif category in ['podcasts', 'gaming', 'music', 'vfx', 'viral']:
            query = query.filter(CommunityShowcase.category == category)
    
    total = query.count()
    items = query.order_by(CommunityShowcase.view_count.desc()).offset(offset).limit(limit).all()
    
    result_items = []
    for item in items:
        creator = User.query.get(item.user_id) if item.user_id else None
        if creator:
            name = f"{creator.first_name or ''} {creator.last_name or ''}".strip()
            creator_name = name if name else creator.email.split('@')[0]
        else:
            creator_name = 'Anonymous'
        
        result_items.append({
            'id': item.id,
            'title': item.title,
            'description': item.description,
            'video_url': item.video_url,
            'thumbnail_url': item.thumbnail_url,
            'category': item.category,
            'view_count': item.view_count or 0,
            'like_count': item.like_count or 0,
            'creator_name': creator_name
        })
    
    return jsonify({
        'items': result_items,
        'total': total,
        'page': page,
        'has_more': offset + len(items) < total
    })


@app.route('/api/showcase', methods=['POST'])
@login_required
def submit_to_showcase():
    """Submit a clip to the community showcase"""
    from models import CommunityShowcase, Clip
    
    data = request.get_json() or {}
    
    clip_id = data.get('clip_id')
    if not clip_id:
        return jsonify({'error': 'clip_id is required'}), 400
    
    clip = Clip.query.get(clip_id)
    if not clip:
        return jsonify({'error': 'Clip not found'}), 404
    
    video = clip.video
    if video and video.user_id != current_user.id:
        return jsonify({'error': 'You can only showcase your own clips'}), 403
    
    existing = CommunityShowcase.query.filter_by(clip_id=clip_id).first()
    if existing:
        return jsonify({'error': 'This clip is already in the showcase'}), 400
    
    # Use clip's AI-detected category as default, fallback to 'general'
    default_category = getattr(clip, 'category', None) or 'general'
    
    showcase_item = CommunityShowcase(
        user_id=current_user.id,
        clip_id=clip_id,
        title=data.get('title', clip.title or 'Untitled Clip'),
        description=data.get('description'),
        prompt_used=data.get('prompt_used'),
        video_url=f'/clips/{clip.filename}' if clip.filename else clip.file_path,
        thumbnail_url=clip.thumbnail,
        duration=clip.duration,
        category=data.get('category', default_category),
        tags=data.get('tags', []),
        effects_used=data.get('effects_used', []),
        ai_model_used=data.get('ai_model_used')
    )
    
    db.session.add(showcase_item)
    db.session.commit()
    
    return jsonify({'item': showcase_item.to_dict()}), 201


@app.route('/api/showcase/<showcase_id>/like', methods=['POST'])
@login_required
def toggle_showcase_like(showcase_id):
    """Like or unlike a showcase item"""
    from models import CommunityShowcase, ShowcaseLike
    
    item = CommunityShowcase.query.get(showcase_id)
    if not item:
        return jsonify({'error': 'Showcase item not found'}), 404
    
    existing_like = ShowcaseLike.query.filter_by(
        user_id=current_user.id,
        showcase_id=showcase_id
    ).first()
    
    if existing_like:
        db.session.delete(existing_like)
        item.like_count = max(0, (item.like_count or 0) - 1)
        liked = False
    else:
        new_like = ShowcaseLike(
            user_id=current_user.id,
            showcase_id=showcase_id
        )
        db.session.add(new_like)
        item.like_count = (item.like_count or 0) + 1
        liked = True
    
    db.session.commit()
    
    return jsonify({
        'liked': liked,
        'like_count': item.like_count
    })


@app.route('/api/showcase/<showcase_id>', methods=['DELETE'])
@login_required
def delete_showcase_item(showcase_id):
    """Delete a showcase item (owner or admin can delete)"""
    from models import CommunityShowcase
    
    item = CommunityShowcase.query.get(showcase_id)
    if not item:
        return jsonify({'error': 'Showcase item not found'}), 404
    
    is_admin = getattr(current_user, 'is_admin', False)
    if item.user_id != current_user.id and not is_admin:
        return jsonify({'error': 'You can only delete your own showcase items'}), 403
    
    db.session.delete(item)
    db.session.commit()
    
    return jsonify({'success': True})


# ============================================
# SEO AUTOMATION ROUTES
# ============================================
from seo_service import SEOService, EmbedWidgetService, SocialProofService

seo_service = SEOService()
embed_service = EmbedWidgetService()
social_proof_service = SocialProofService()


@app.route('/tools')
def tools_landing():
    """Main tools landing page for SEO"""
    pages = seo_service.generate_programmatic_pages()
    categories = {}
    for page in pages:
        cat = page.get('category', 'other')
        if cat not in categories:
            categories[cat] = []
        categories[cat].append(page)
    
    schema = seo_service.generate_schema_markup('software', {})
    
    return render_template('seo/tools.html', 
                          categories=categories, 
                          pages=pages[:20],
                          schema=json.dumps(schema),
                          user=current_user if current_user.is_authenticated else None)


@app.route('/tools/<slug>')
def tools_page(slug):
    """Dynamic programmatic SEO page"""
    pages = seo_service.generate_programmatic_pages()
    page_data = next((p for p in pages if p['slug'] == slug), None)
    
    if not page_data:
        return render_template('404.html'), 404
    
    faq_data = {
        "questions": [
            {"question": f"What is {page_data['title']}?", 
             "answer": f"Frenzy's {page_data['title']} feature uses AI to automatically {page_data.get('intent', 'create')} viral-ready content from your videos."},
            {"question": "How much does it cost?",
             "answer": "Frenzy offers a free tier with basic features. Pro plans start at $15/month with unlimited clips."},
            {"question": "What platforms does it support?",
             "answer": "Frenzy supports TikTok, YouTube Shorts, Instagram Reels, Twitter/X, and more. Export in any aspect ratio."},
        ]
    }
    
    faq_schema = seo_service.generate_schema_markup('faq', faq_data)
    software_schema = seo_service.generate_schema_markup('software', {})
    
    return render_template('seo/tool_page.html',
                          page=page_data,
                          faq=faq_data['questions'],
                          faq_schema=json.dumps(faq_schema),
                          software_schema=json.dumps(software_schema),
                          user=current_user if current_user.is_authenticated else None)


@app.route('/compare/frenzy-vs-<competitor>')
def comparison_page(competitor):
    """Competitor comparison page for SEO"""
    comp_data = seo_service.get_comparison_data(competitor)
    
    if not comp_data:
        return render_template('404.html'), 404
    
    return render_template('seo/comparison.html',
                          competitor=comp_data,
                          competitor_slug=competitor,
                          user=current_user if current_user.is_authenticated else None)


@app.route('/embed/<clip_id>')
@rate_limit(limit=30, window=60)
def embed_player(clip_id):
    """Embeddable video player - ONLY for public showcase items (security: no private clip access)
    
    Security measures:
    - Only serves CommunityShowcase items with is_featured=True
    - Rate limited to 30 requests/minute to prevent enumeration attacks
    - No fallback to private Clip objects
    """
    from models import CommunityShowcase
    
    showcase_item = CommunityShowcase.query.get(clip_id)
    if not showcase_item:
        return "Content not found or not publicly shared", 404
    
    if not showcase_item.is_featured:
        return "This content is not publicly available", 403
    
    return render_template('seo/embed_player.html',
                          video_url=showcase_item.video_url,
                          title=showcase_item.title,
                          clip_id=clip_id)


@app.route('/api/embed/code/<clip_id>')
@rate_limit(limit=20, window=60)
def get_embed_code(clip_id):
    """API to get embed codes - ONLY for public showcase items (security: no private clip access)
    
    Security measures:
    - Only generates codes for CommunityShowcase items with is_featured=True
    - Rate limited to 20 requests/minute to prevent enumeration attacks
    - Validates public status before generating embed markup
    """
    from models import CommunityShowcase
    
    showcase_item = CommunityShowcase.query.get(clip_id)
    if not showcase_item:
        return jsonify({'error': 'Content not found or not publicly shared'}), 404
    
    if not showcase_item.is_featured:
        return jsonify({'error': 'This content is not publicly available'}), 403
    
    style = request.args.get('style', 'default')
    codes = embed_service.generate_embed_code(clip_id, style, verified_public=True)
    return jsonify(codes)


@app.route('/api/seo/social-posts')
@login_required
def get_social_posts():
    """Get auto-generated social media posts for top clips"""
    social_proof_service.db = db
    top_clips = social_proof_service.get_top_clips_for_sharing(limit=5)
    
    posts = []
    for clip in top_clips:
        posts.append({
            'clip': clip,
            'twitter': social_proof_service.generate_social_post(clip, 'twitter'),
            'linkedin': social_proof_service.generate_social_post(clip, 'linkedin'),
            'instagram': social_proof_service.generate_social_post(clip, 'instagram')
        })
    
    return jsonify({'posts': posts})


@app.route('/api/seo/testimonials')
def get_testimonials():
    """Get social proof testimonials for display"""
    testimonials = social_proof_service.generate_testimonial_widget_data()
    return jsonify({'testimonials': testimonials})


# =====================================================
# AI VIDEO AGENT - Powerful conversational editing
# =====================================================

@app.route('/api/agent/session', methods=['POST'])
@csrf.exempt
@login_required
def create_agent_session():
    """Create a new AI agent session for editing a clip."""
    from services.video_agent_service import video_agent
    from models import Clip, Video
    
    data = request.get_json() or {}
    clip_id = data.get('clip_id')
    
    if not clip_id:
        return jsonify({'error': 'clip_id required'}), 400
    
    clip = Clip.query.get(clip_id)
    if not clip:
        return jsonify({'error': 'Clip not found'}), 404
    
    video = Video.query.get(clip.video_id)
    if video and video.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    clip_path = clip.file_path
    if not clip_path or not os.path.exists(clip_path):
        return jsonify({'error': 'Clip file not found'}), 404
    
    session = video_agent.create_session(
        clip_id=clip_id,
        user_id=current_user.id,
        clip_path=clip_path
    )
    
    return jsonify({
        'success': True,
        'session_id': session.session_id,
        'clip_id': clip_id,
        'context': {
            'clip_path': session.context.get('clip_path'),
            'workspace': session.context.get('workspace')
        }
    })


@app.route('/api/agent/chat', methods=['POST'])
@csrf.exempt
@login_required
def agent_chat():
    """Send a message to the AI agent and get a response."""
    from services.video_agent_service import video_agent
    
    data = request.get_json() or {}
    session_id = data.get('session_id')
    message = data.get('message', '').strip()
    
    if not session_id:
        return jsonify({'error': 'session_id required'}), 400
    
    if not message:
        return jsonify({'error': 'message required'}), 400
    
    session = video_agent.get_session(session_id)
    if not session:
        return jsonify({'error': 'Session not found or expired'}), 404
    
    if session.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    response = video_agent.chat(session_id, message)
    
    result = {
        'success': response.success,
        'message': response.message,
        'tool_calls': response.tool_calls,
        'output_path': response.output_path
    }
    
    if response.output_path:
        result['clip_updated'] = True
    
    if response.error:
        result['error'] = response.error
    
    return jsonify(result)


@app.route('/api/agent/session/<session_id>', methods=['GET'])
@login_required
def get_agent_session(session_id):
    """Get agent session info and history."""
    from services.video_agent_service import video_agent
    
    session = video_agent.get_session(session_id)
    if not session:
        return jsonify({'error': 'Session not found'}), 404
    
    if session.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    return jsonify({
        'success': True,
        'session_id': session.session_id,
        'clip_id': session.clip_id,
        'messages': session.messages,
        'context': {
            'current_path': session.context.get('current_path'),
            'renders': session.context.get('renders', [])
        }
    })


@app.route('/api/agent/session/<session_id>', methods=['DELETE'])
@login_required
def delete_agent_session(session_id):
    """Clean up and delete an agent session."""
    from services.video_agent_service import video_agent
    
    session = video_agent.get_session(session_id)
    if not session:
        return jsonify({'error': 'Session not found'}), 404
    
    if session.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    video_agent.cleanup_session(session_id)
    
    return jsonify({'success': True, 'message': 'Session cleaned up'})


@app.route('/api/agent/session/<session_id>/upload-image', methods=['POST'])
@csrf.exempt
@login_required
def upload_agent_image(session_id):
    """Upload an image to the agent session for overlays/watermarks."""
    from services.video_agent_service import video_agent
    import uuid as uuid_module
    
    session = video_agent.get_session(session_id)
    if not session:
        return jsonify({'error': 'Session not found'}), 404
    
    if session.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    if 'image' not in request.files:
        return jsonify({'error': 'No image file provided'}), 400
    
    file = request.files['image']
    if not file.filename:
        return jsonify({'error': 'No file selected'}), 400
    
    allowed_extensions = {'png', 'jpg', 'jpeg', 'gif', 'webp'}
    ext = file.filename.rsplit('.', 1)[-1].lower() if '.' in file.filename else ''
    if ext not in allowed_extensions:
        return jsonify({'error': f'Invalid file type. Allowed: {", ".join(allowed_extensions)}'}), 400
    
    raw_image_id = request.form.get('image_id') or f"img_{uuid_module.uuid4().hex[:8]}"
    import re
    image_id = re.sub(r'[^a-zA-Z0-9_]', '_', raw_image_id)[:30]
    
    workspace = session.context.get('workspace')
    if not workspace or not os.path.exists(workspace):
        os.makedirs(workspace, exist_ok=True)
    
    image_filename = f"{image_id}.{ext}"
    image_path = os.path.join(workspace, image_filename)
    file.save(image_path)
    
    video_agent.add_uploaded_image(session_id, image_id, image_path)
    
    return jsonify({
        'success': True,
        'image_id': image_id,
        'message': f'Image uploaded as "{image_id}". You can now use this ID in overlay commands.'
    })


@app.route('/api/agent/session/<session_id>/images', methods=['GET'])
@login_required
def list_agent_images(session_id):
    """List all uploaded images in the agent session."""
    from services.video_agent_service import video_agent
    
    session = video_agent.get_session(session_id)
    if not session:
        return jsonify({'error': 'Session not found'}), 404
    
    if session.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    images = session.context.get('uploaded_images', {})
    image_list = [{'id': img_id, 'path': path} for img_id, path in images.items()]
    
    return jsonify({'success': True, 'images': image_list})


@app.route('/api/agent/workspace/<session_id>/<path:filename>')
@login_required
def serve_agent_workspace_file(session_id, filename):
    """Serve files from agent workspace (rendered videos, etc.)."""
    from services.video_agent_service import video_agent
    from flask import send_file
    
    session = video_agent.get_session(session_id)
    if not session:
        return jsonify({'error': 'Session not found'}), 404
    
    if session.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    workspace = session.context.get('workspace', '')
    if not workspace:
        return jsonify({'error': 'No workspace'}), 404
    
    safe_filename = os.path.basename(filename)
    file_path = os.path.join(workspace, safe_filename)
    
    real_file = os.path.realpath(file_path)
    real_workspace = os.path.realpath(workspace)
    if not real_file.startswith(real_workspace):
        return jsonify({'error': 'Invalid path'}), 403
    
    if not os.path.exists(file_path):
        return jsonify({'error': 'File not found'}), 404
    
    return send_file(file_path, mimetype='video/mp4')


@app.route('/ai-editor/<int:clip_id>')
@login_required
def ai_editor(clip_id):
    """AI-powered clip editor with conversational interface. Paid tier only."""
    from models import Clip, Video, User
    from stripe_service import get_tier_features, normalize_tier
    from services.ai_editor_quota_service import ai_editor_quota_service
    
    clip = Clip.query.get_or_404(clip_id)
    video = Video.query.get(clip.video_id)
    
    if video and video.user_id != current_user.id:
        return redirect(url_for('dashboard'))
    
    user = User.query.get(current_user.id)
    user_tier = normalize_tier(user.subscription_tier) if user else 'free'
    tier_features = get_tier_features(user_tier)
    
    if not tier_features.get('ai_editor', False):
        flash('AI Editor is available on paid plans. Upgrade to unlock this feature!', 'info')
        return redirect(url_for('pricing'))
    
    clip_file_exists = clip.file_path and os.path.exists(clip.file_path)
    
    quota_info = ai_editor_quota_service.get_usage(current_user.id)
    
    return render_template('ai_editor.html', 
                          clip=clip, 
                          video=video,
                          clip_file_exists=clip_file_exists,
                          user_tier=user_tier,
                          tier_features=tier_features,
                          quota_info=quota_info)


@app.route('/api/ai-editor/quota')
@login_required
def ai_editor_quota():
    """Get AI Editor quota usage for current user."""
    from services.ai_editor_quota_service import ai_editor_quota_service
    
    quota_info = ai_editor_quota_service.get_usage(current_user.id)
    return jsonify(quota_info)


# ============================================
# REPLICATE JOB STATUS API (Polling Fallback)
# ============================================

@app.route('/api/replicate/jobs', methods=['GET'])
@login_required
def api_get_replicate_jobs():
    """Get user's recent Replicate jobs for recovery after page refresh."""
    from models import ReplicateJob
    
    limit = request.args.get('limit', 10, type=int)
    status_filter = request.args.get('status')
    
    query = ReplicateJob.query.filter_by(user_id=current_user.id)
    
    if status_filter:
        query = query.filter_by(status=status_filter)
    
    jobs = query.order_by(ReplicateJob.created_at.desc()).limit(limit).all()
    
    return jsonify({
        'success': True,
        'jobs': [job.to_dict() for job in jobs]
    })


@app.route('/api/replicate/jobs/<job_id>', methods=['GET'])
@login_required
def api_get_replicate_job(job_id):
    """Get status of a specific Replicate job. Supports ?debug=1 for diagnostics."""
    from models import ReplicateJob
    
    job = ReplicateJob.query.get(job_id)
    
    if not job:
        return jsonify({'error': 'Job not found'}), 404
    
    if job.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    response = job.to_dict()
    
    debug = request.args.get('debug', '0') == '1'
    if debug:
        response['debug'] = {
            'replicate_logs': job.replicate_logs[:500] if job.replicate_logs else None,
            'input_data_keys': list(job.input_data.keys()) if job.input_data else [],
            'elapsed_seconds': (datetime.now() - job.created_at).total_seconds() if job.created_at else 0
        }
    
    return jsonify({'success': True, 'job': response})


@app.route('/api/replicate/jobs/<job_id>/resume', methods=['POST'])
@login_required
def api_resume_replicate_job(job_id):
    """Resume checking a stale job by querying Replicate directly."""
    from models import ReplicateJob
    from services.replicate_job_manager import get_replicate_job_manager
    
    job = ReplicateJob.query.get(job_id)
    
    if not job:
        return jsonify({'error': 'Job not found'}), 404
    
    if job.user_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    manager = get_replicate_job_manager()
    success = manager.resume_stale_job(job_id)
    
    updated_job = ReplicateJob.query.get(job_id)
    
    return jsonify({
        'success': success,
        'job': updated_job.to_dict() if updated_job else None
    })


@app.route('/api/replicate/jobs/active', methods=['GET'])
@login_required
def api_get_active_replicate_jobs():
    """Get currently running Replicate jobs for the user."""
    from models import ReplicateJob
    
    active_statuses = ['pending', 'starting', 'processing']
    jobs = ReplicateJob.query.filter(
        ReplicateJob.user_id == current_user.id,
        ReplicateJob.status.in_(active_statuses)
    ).order_by(ReplicateJob.created_at.desc()).all()
    
    return jsonify({
        'success': True,
        'jobs': [job.to_dict() for job in jobs]
    })
