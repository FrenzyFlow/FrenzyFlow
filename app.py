import os
import shutil
import logging
from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from flask_socketio import SocketIO
from flask_seasurf import SeaSurf
from sqlalchemy.orm import DeclarativeBase
from werkzeug.middleware.proxy_fix import ProxyFix
from whitenoise import WhiteNoise

from logging_config import setup_logging

logging.basicConfig(level=logging.DEBUG)

def check_ffmpeg():
    """Check if FFmpeg is available"""
    ffmpeg_path = shutil.which('ffmpeg')
    if ffmpeg_path:
        logging.info(f"FFmpeg found at: {ffmpeg_path}")
        return True
    else:
        logging.error("FFmpeg not found! Clip generation will fail.")
        return False

FFMPEG_AVAILABLE = check_ffmpeg()


class Base(DeclarativeBase):
    pass


app = Flask(__name__)

# Session secret must be stable across restarts to maintain user sessions
# Use fallback during build/migration (Replit build containers don't have secrets)
# Runtime checks happen in run.py before starting the server
session_secret = os.environ.get("SESSION_SECRET", "build-time-placeholder")
app.secret_key = session_secret
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)

# WhiteNoise for efficient static file serving in production (Gunicorn)
# Serves files from Flask's default static folder with compression and caching
app.wsgi_app = WhiteNoise(
    app.wsgi_app,
    root='static/',
    prefix='static/',
    max_age=31536000,  # 1 year cache for static assets
    mimetypes={
        '.css': 'text/css',
        '.js': 'application/javascript',
        '.json': 'application/json',
        '.png': 'image/png',
        '.jpg': 'image/jpeg',
        '.jpeg': 'image/jpeg',
        '.gif': 'image/gif',
        '.svg': 'image/svg+xml',
        '.ico': 'image/x-icon',
        '.webp': 'image/webp',
        '.mp4': 'video/mp4',
        '.webm': 'video/webm',
        '.woff': 'font/woff',
        '.woff2': 'font/woff2',
        '.ttf': 'font/ttf',
    }
)

app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = True
app.config["SESSION_COOKIE_HTTPONLY"] = True

app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get("DATABASE_URL")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {
    'pool_pre_ping': True,
    "pool_recycle": 300,
}

app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 31536000

db = SQLAlchemy(app, model_class=Base)


@app.after_request
def add_security_headers(response):
    """Add comprehensive security headers to all responses."""
    # Core security headers (always applied)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['X-XSS-Protection'] = '0'
    response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
    response.headers['Permissions-Policy'] = 'geolocation=(), microphone=(), camera=()'
    
    # Additional hardening headers for scanner compliance
    response.headers['X-Permitted-Cross-Domain-Policies'] = 'none'
    response.headers['X-Download-Options'] = 'noopen'
    response.headers['X-DNS-Prefetch-Control'] = 'off'
    response.headers['Cross-Origin-Opener-Policy'] = 'same-origin'
    response.headers['Cross-Origin-Resource-Policy'] = 'same-origin'
    
    if not app.debug:
        response.headers['Strict-Transport-Security'] = 'max-age=31536000; includeSubDomains; preload'
        response.headers['Content-Security-Policy'] = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' https://js.stripe.com https://cdn.jsdelivr.net https://unpkg.com https://cdnjs.cloudflare.com https://auth.magic.link; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://cdn.jsdelivr.net; "
            "font-src 'self' https://fonts.gstatic.com data:; "
            "img-src 'self' data: blob: https:; "
            "media-src 'self' blob: https:; "
            "frame-src 'self' https://js.stripe.com https://hooks.stripe.com https://auth.magic.link; "
            "connect-src 'self' https://api.stripe.com https://auth.magic.link wss: https:; "
            "object-src 'none'; "
            "base-uri 'self'; "
            "form-action 'self'; "
            "frame-ancestors 'none'; "
            "upgrade-insecure-requests"
        )
    
    return response


migrate = Migrate(app, db)

csrf = SeaSurf(app)

# CSRF is now properly enforced on all API routes
# Individual exemptions are handled with @csrf.exempt decorator for:
# - Stripe webhooks (third-party callbacks)
# - Error logging endpoint (non-sensitive)

setup_logging(app)

cors_origins = os.environ.get('CORS_ALLOWED_ORIGINS', '*').split(',')
if cors_origins == ['*']:
    cors_origins = "*"

redis_url = os.environ.get('REDIS_URL')
socketio = SocketIO(
    app, 
    cors_allowed_origins=cors_origins, 
    async_mode='eventlet',
    message_queue=redis_url if redis_url else None
)

DOWNLOADS_DIR = "downloads"
FRAMES_DIR = "frames"
ANALYSIS_DIR = "analysis"
CLIPS_DIR = "clips"

os.makedirs(DOWNLOADS_DIR, exist_ok=True)
os.makedirs(FRAMES_DIR, exist_ok=True)
os.makedirs(ANALYSIS_DIR, exist_ok=True)
os.makedirs(CLIPS_DIR, exist_ok=True)
