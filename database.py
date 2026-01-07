import os
import psycopg2
from psycopg2.extras import RealDictCursor
import json


def get_db_connection():
    """Get a database connection."""
    return psycopg2.connect(os.environ['DATABASE_URL'])


def get_all_videos():
    """Get all videos from database."""
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("""
        SELECT v.*, a.analysis_data 
        FROM videos v 
        LEFT JOIN analyses a ON v.id = a.video_id 
        ORDER BY v.created_at DESC
    """)
    videos = cur.fetchall()
    cur.close()
    conn.close()
    return videos


def get_video_by_id(video_id):
    """Get a single video by ID."""
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("""
        SELECT v.*, a.analysis_data 
        FROM videos v 
        LEFT JOIN analyses a ON v.id = a.video_id 
        WHERE v.id = %s
    """, (video_id,))
    video = cur.fetchone()
    cur.close()
    conn.close()
    return video


def create_video(url):
    """Create a new video record."""
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("""
        INSERT INTO videos (url, status) 
        VALUES (%s, 'downloading') 
        RETURNING *
    """, (url,))
    video = cur.fetchone()
    conn.commit()
    cur.close()
    conn.close()
    return video


def update_video_status(video_id, status, filename=None, file_path=None, file_size=None, error_message=None):
    """Update video status and metadata."""
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("""
        UPDATE videos 
        SET status = %s, 
            filename = COALESCE(%s, filename),
            file_path = COALESCE(%s, file_path),
            file_size_bytes = COALESCE(%s, file_size_bytes),
            error_message = %s
        WHERE id = %s
        RETURNING *
    """, (status, filename, file_path, file_size, error_message, video_id))
    video = cur.fetchone()
    conn.commit()
    cur.close()
    conn.close()
    return video


def save_analysis(video_id, analysis_data):
    """Save analysis results for a video."""
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("DELETE FROM analyses WHERE video_id = %s", (video_id,))
    cur.execute("""
        INSERT INTO analyses (video_id, analysis_data) 
        VALUES (%s, %s) 
        RETURNING *
    """, (video_id, json.dumps(analysis_data)))
    analysis = cur.fetchone()
    conn.commit()
    cur.close()
    conn.close()
    return analysis


def get_analysis(video_id):
    """Get analysis for a video."""
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("SELECT * FROM analyses WHERE video_id = %s", (video_id,))
    analysis = cur.fetchone()
    cur.close()
    conn.close()
    return analysis


def video_exists_by_url(url):
    """Check if a video with this URL already exists."""
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("SELECT * FROM videos WHERE url = %s", (url,))
    video = cur.fetchone()
    cur.close()
    conn.close()
    return video


def sync_existing_videos(downloads_dir="downloads"):
    """Sync existing video files into the database."""
    if not os.path.exists(downloads_dir):
        return []
    
    video_extensions = ['.mp4', '.avi', '.mov', '.mkv', '.flv', '.wmv']
    synced = []
    
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    
    for filename in os.listdir(downloads_dir):
        if any(filename.lower().endswith(ext) for ext in video_extensions):
            file_path = os.path.join(downloads_dir, filename)
            file_size = os.path.getsize(file_path)
            
            cur.execute("SELECT id FROM videos WHERE file_path = %s", (file_path,))
            if not cur.fetchone():
                cur.execute("""
                    INSERT INTO videos (url, filename, file_path, file_size_bytes, status) 
                    VALUES (%s, %s, %s, %s, 'ready') 
                    RETURNING *
                """, (f"local://{filename}", filename, file_path, file_size))
                video = cur.fetchone()
                synced.append(video)
    
    conn.commit()
    cur.close()
    conn.close()
    return synced


def delete_video(video_id):
    """Delete a video from database (file must be deleted separately)."""
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("DELETE FROM videos WHERE id = %s", (video_id,))
    conn.commit()
    cur.close()
    conn.close()


def save_clip(video_id, clip_data):
    """Save a generated clip to the database."""
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("""
        INSERT INTO clips (video_id, clip_number, file_path, start_time, end_time, 
                          duration, transcript_text, hook_score, reason, status)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING *
    """, (
        video_id,
        clip_data.get('clip_number'),
        clip_data.get('path'),
        clip_data.get('start_time'),
        clip_data.get('end_time'),
        clip_data.get('duration'),
        clip_data.get('text'),
        clip_data.get('hook_score'),
        clip_data.get('reason'),
        'ready'
    ))
    clip = cur.fetchone()
    conn.commit()
    cur.close()
    conn.close()
    return clip


def get_clips_for_video(video_id):
    """Get all clips for a video."""
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("""
        SELECT * FROM clips 
        WHERE video_id = %s 
        ORDER BY clip_number
    """, (video_id,))
    clips = cur.fetchall()
    cur.close()
    conn.close()
    return clips


def get_all_clips():
    """Get all clips with video info."""
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("""
        SELECT c.*, v.filename as video_filename
        FROM clips c
        JOIN videos v ON c.video_id = v.id
        ORDER BY c.created_at DESC
    """)
    clips = cur.fetchall()
    cur.close()
    conn.close()
    return clips


def delete_clips_for_video(video_id):
    """Delete all clips for a video."""
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("DELETE FROM clips WHERE video_id = %s", (video_id,))
    conn.commit()
    cur.close()
    conn.close()


def delete_clip(clip_id):
    """Delete a single clip."""
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("SELECT file_path FROM clips WHERE id = %s", (clip_id,))
    clip = cur.fetchone()
    cur.execute("DELETE FROM clips WHERE id = %s", (clip_id,))
    conn.commit()
    cur.close()
    conn.close()
    return clip
