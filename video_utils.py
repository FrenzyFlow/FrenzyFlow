import os
import subprocess
import cv2
import logging
from services.security_utils import run_ffmpeg

THUMBNAILS_DIR = 'thumbnails'

def ensure_thumbnails_dir():
    if not os.path.exists(THUMBNAILS_DIR):
        os.makedirs(THUMBNAILS_DIR)

def generate_thumbnail(video_path, video_id):
    """Generate a thumbnail from a video file using OpenCV."""
    ensure_thumbnails_dir()
    
    thumbnail_filename = f"thumb_{video_id}.jpg"
    thumbnail_path = os.path.join(THUMBNAILS_DIR, thumbnail_filename)
    
    try:
        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            logging.error(f"Could not open video: {video_path}")
            return None
        
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = cap.get(cv2.CAP_PROP_FPS)
        duration = total_frames / fps if fps > 0 else 0
        
        target_frame = min(int(fps * 2), total_frames - 1) if total_frames > 1 else 0
        cap.set(cv2.CAP_PROP_POS_FRAMES, target_frame)
        
        ret, frame = cap.read()
        cap.release()
        
        if not ret or frame is None:
            logging.error(f"Could not read frame from video: {video_path}")
            return None
        
        height, width = frame.shape[:2]
        target_width = 320
        target_height = int(height * (target_width / width))
        resized = cv2.resize(frame, (target_width, target_height), interpolation=cv2.INTER_AREA)
        
        cv2.imwrite(thumbnail_path, resized, [cv2.IMWRITE_JPEG_QUALITY, 85])
        
        logging.info(f"Generated thumbnail: {thumbnail_path}")
        return thumbnail_path, duration
        
    except Exception as e:
        logging.error(f"Error generating thumbnail: {e}")
        return None

def format_duration(seconds):
    """Format duration in seconds to MM:SS or HH:MM:SS."""
    if seconds is None:
        return "Unknown"
    
    seconds = int(seconds)
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60
    
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


CLIP_THUMBNAILS_DIR = 'clip_thumbnails'
VIDEO_THUMBNAILS_DIR = 'thumbnails'

def ensure_clip_thumbnails_dir():
    if not os.path.exists(CLIP_THUMBNAILS_DIR):
        os.makedirs(CLIP_THUMBNAILS_DIR)

def ensure_video_thumbnails_dir():
    if not os.path.exists(VIDEO_THUMBNAILS_DIR):
        os.makedirs(VIDEO_THUMBNAILS_DIR)

def get_video_duration(video_path):
    """Get video duration in seconds using ffprobe."""
    try:
        cmd = [
            'ffprobe', '-v', 'error',
            '-show_entries', 'format=duration',
            '-of', 'default=noprint_wrappers=1:nokey=1',
            video_path
        ]
        result = run_ffmpeg(cmd, timeout=10, context="get_video_duration")
        if result.returncode == 0 and result.stdout.strip():
            return float(result.stdout.strip())
    except Exception as e:
        logging.warning(f"Could not get video duration: {e}")
    return None


def generate_video_thumbnail(video_path, video_id):
    """Generate a thumbnail from a video file using FFmpeg.
    
    Uses best practices from open-source projects (Immich, etc.):
    - Places -ss BEFORE -i for 3-4x faster seeking
    - Checks video duration for short videos
    - Falls back to first frame if seeking fails
    - Uses -frames:v instead of deprecated -vframes
    """
    ensure_video_thumbnails_dir()
    
    thumbnail_filename = f"thumb_{video_id}.jpg"
    thumbnail_path = os.path.join(VIDEO_THUMBNAILS_DIR, thumbnail_filename)
    
    if not os.path.exists(video_path):
        logging.warning(f"Video file not found for thumbnail: {video_path}")
        return None
    
    duration = get_video_duration(video_path)
    
    if duration is not None and duration < 1.0:
        seek_time = '0'
    elif duration is not None and duration < 3.0:
        seek_time = str(duration * 0.1)
    else:
        seek_time = '1'
    
    try:
        cmd = [
            'ffmpeg', '-y',
            '-ss', seek_time,
            '-i', video_path,
            '-frames:v', '1',
            '-vf', 'scale=480:-1',
            '-q:v', '2',
            thumbnail_path
        ]
        result = run_ffmpeg(cmd, timeout=15, context="generate_video_thumbnail")
        
        if result.returncode == 0 and os.path.exists(thumbnail_path):
            logging.info(f"Generated video thumbnail: {thumbnail_path}")
            return thumbnail_path
        
        logging.warning(f"First thumbnail attempt failed for {video_path}, trying fallback...")
        fallback_cmd = [
            'ffmpeg', '-y',
            '-i', video_path,
            '-frames:v', '1',
            '-vf', 'thumbnail=30,scale=480:-1',
            '-q:v', '2',
            thumbnail_path
        ]
        fallback_result = run_ffmpeg(fallback_cmd, timeout=30, context="video_thumbnail_fallback")
        
        if fallback_result.returncode == 0 and os.path.exists(thumbnail_path):
            logging.info(f"Generated video thumbnail (fallback): {thumbnail_path}")
            return thumbnail_path
        
        logging.warning(f"FFmpeg failed to generate thumbnail for {video_path}: {fallback_result.stderr.decode()[:200]}")
        return None
            
    except Exception as e:
        logging.error(f"Error generating video thumbnail: {e}")
        return None

def generate_clip_thumbnail(clip_path, clip_id):
    """Generate a thumbnail from a clip file using FFmpeg.
    
    Uses best practices:
    - Places -ss BEFORE -i for faster seeking
    - Checks duration for short clips
    - Falls back to first frame if seeking fails
    """
    ensure_clip_thumbnails_dir()
    
    thumbnail_filename = f"clip_thumb_{clip_id}.jpg"
    thumbnail_path = os.path.join(CLIP_THUMBNAILS_DIR, thumbnail_filename)
    
    if not os.path.exists(clip_path):
        logging.warning(f"Clip file not found for thumbnail: {clip_path}")
        return None
    
    duration = get_video_duration(clip_path)
    
    if duration is not None and duration < 0.5:
        seek_time = '0'
    elif duration is not None and duration < 2.0:
        seek_time = str(duration * 0.1)
    else:
        seek_time = '0.5'
    
    try:
        cmd = [
            'ffmpeg', '-y',
            '-ss', seek_time,
            '-i', clip_path,
            '-frames:v', '1',
            '-vf', 'scale=320:-1',
            '-q:v', '3',
            thumbnail_path
        ]
        result = run_ffmpeg(cmd, timeout=10, context="generate_clip_thumbnail")
        
        if result.returncode == 0 and os.path.exists(thumbnail_path):
            logging.info(f"Generated clip thumbnail: {thumbnail_path}")
            return thumbnail_path
        
        fallback_cmd = [
            'ffmpeg', '-y',
            '-i', clip_path,
            '-frames:v', '1',
            '-vf', 'scale=320:-1',
            '-q:v', '3',
            thumbnail_path
        ]
        fallback_result = run_ffmpeg(fallback_cmd, timeout=10, context="clip_thumbnail_fallback")
        
        if fallback_result.returncode == 0 and os.path.exists(thumbnail_path):
            logging.info(f"Generated clip thumbnail (fallback): {thumbnail_path}")
            return thumbnail_path
        
        logging.warning(f"FFmpeg failed to generate thumbnail for {clip_path}")
        return None
            
    except Exception as e:
        logging.error(f"Error generating clip thumbnail: {e}")
        return None
