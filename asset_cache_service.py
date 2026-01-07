"""
Asset Cache Service - URL deduplication and video reuse
Implements bandwidth optimization through intelligent caching.
"""
import os
import re
import hashlib
import logging
import subprocess
import shutil
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, Tuple
from urllib.parse import urlparse, parse_qs, urlencode, urlunparse
from app import db

CACHE_MAX_AGE_DAYS = 30
CACHE_MAX_SIZE_GB = 50
DOWNLOADS_DIR = 'downloads'


def normalize_url(url: str) -> str:
    """
    Normalize URL for consistent hashing.
    - Lowercase host
    - Sort query params
    - Remove tracking params (utm_*, fbclid, etc.)
    - Remove fragments
    """
    try:
        parsed = urlparse(url.strip())
        
        host = parsed.netloc.lower()
        path = parsed.path.rstrip('/')
        
        query_params = parse_qs(parsed.query, keep_blank_values=False)
        
        tracking_params = {
            'utm_source', 'utm_medium', 'utm_campaign', 'utm_term', 'utm_content',
            'fbclid', 'gclid', 'dclid', 'msclkid', 'yclid', 'zanpid',
            'ref', 'ref_src', 'ref_url', 'source', 'via',
            '_ga', '_gl', 'mc_eid', 'igshid', 'feature'
        }
        
        filtered_params = {
            k: v for k, v in query_params.items() 
            if k.lower() not in tracking_params
        }
        
        sorted_params = sorted(filtered_params.items())
        query_string = urlencode(sorted_params, doseq=True)
        
        normalized = urlunparse((
            parsed.scheme.lower(),
            host,
            path,
            '',
            query_string,
            ''
        ))
        
        return normalized
    except Exception as e:
        logging.warning(f"URL normalization failed: {e}")
        return url.strip().lower()


def hash_url(url: str) -> str:
    """Create SHA-256 hash of normalized URL"""
    normalized = normalize_url(url)
    return hashlib.sha256(normalized.encode('utf-8')).hexdigest()


def hash_file(file_path: str, chunk_size: int = 8192) -> str:
    """Calculate SHA-256 hash of file content"""
    sha256 = hashlib.sha256()
    try:
        with open(file_path, 'rb') as f:
            while chunk := f.read(chunk_size):
                sha256.update(chunk)
        return sha256.hexdigest()
    except Exception as e:
        logging.error(f"File hashing failed: {e}")
        return ""


def probe_video(file_path: str) -> Dict[str, Any]:
    """Get video metadata using ffprobe"""
    try:
        result = subprocess.run([
            'ffprobe', '-v', 'quiet', '-print_format', 'json',
            '-show_format', '-show_streams', file_path
        ], capture_output=True, text=True, timeout=60)
        
        import json
        data = json.loads(result.stdout)
        
        format_info = data.get('format', {})
        video_stream = next(
            (s for s in data.get('streams', []) if s.get('codec_type') == 'video'),
            {}
        )
        audio_stream = next(
            (s for s in data.get('streams', []) if s.get('codec_type') == 'audio'),
            {}
        )
        
        return {
            'duration': float(format_info.get('duration', 0)),
            'size': int(format_info.get('size', 0)),
            'video_codec': video_stream.get('codec_name'),
            'audio_codec': audio_stream.get('codec_name'),
            'width': video_stream.get('width'),
            'height': video_stream.get('height'),
            'resolution': f"{video_stream.get('width', 0)}x{video_stream.get('height', 0)}"
        }
    except Exception as e:
        logging.warning(f"Video probe failed: {e}")
        return {}


class AssetCacheService:
    """Manages cached video assets for URL deduplication"""
    
    def __init__(self, downloads_dir: str = DOWNLOADS_DIR):
        self.downloads_dir = downloads_dir
        os.makedirs(downloads_dir, exist_ok=True)
    
    def lookup(self, url: str) -> Optional[Dict[str, Any]]:
        """
        Check if URL is already cached.
        Returns cache entry if found and valid, None otherwise.
        """
        from models import VideoAssetCache
        
        url_hash = hash_url(url)
        
        cache_entry = VideoAssetCache.query.filter_by(
            normalized_url_hash=url_hash,
            status='complete'
        ).first()
        
        if not cache_entry:
            return None
        
        if cache_entry.storage_path and os.path.exists(cache_entry.storage_path):
            cache_entry.usage_count += 1
            cache_entry.last_used_at = datetime.now()
            db.session.commit()
            
            logging.info(f"Cache hit for URL: {url[:50]}... (used {cache_entry.usage_count} times)")
            
            return {
                'id': cache_entry.id,
                'path': cache_entry.storage_path,
                'duration': cache_entry.duration_seconds,
                'size': cache_entry.file_size_bytes,
                'content_hash': cache_entry.content_hash,
                'platform': cache_entry.source_platform,
                'title': cache_entry.source_title
            }
        else:
            cache_entry.status = 'missing'
            db.session.commit()
            return None
    
    def register(self, url: str, file_path: str, 
                 platform: str = None, title: str = None) -> Optional[int]:
        """
        Register a downloaded file in the cache.
        Returns cache entry ID.
        """
        from models import VideoAssetCache
        
        url_hash = hash_url(url)
        content_hash = hash_file(file_path)
        probe_data = probe_video(file_path)
        
        try:
            file_size = os.path.getsize(file_path)
        except:
            file_size = probe_data.get('size', 0)
        
        existing = VideoAssetCache.query.filter_by(
            normalized_url_hash=url_hash
        ).first()
        
        if existing:
            existing.storage_path = file_path
            existing.content_hash = content_hash
            existing.file_size_bytes = file_size
            existing.duration_seconds = probe_data.get('duration')
            existing.video_codec = probe_data.get('video_codec')
            existing.audio_codec = probe_data.get('audio_codec')
            existing.resolution = probe_data.get('resolution')
            existing.status = 'complete'
            existing.last_used_at = datetime.now()
            existing.source_platform = platform
            existing.source_title = title
            db.session.commit()
            return existing.id
        
        cache_entry = VideoAssetCache(
            original_url=url,
            normalized_url_hash=url_hash,
            content_hash=content_hash,
            storage_path=file_path,
            file_size_bytes=file_size,
            duration_seconds=probe_data.get('duration'),
            video_codec=probe_data.get('video_codec'),
            audio_codec=probe_data.get('audio_codec'),
            resolution=probe_data.get('resolution'),
            status='complete',
            usage_count=1,
            last_used_at=datetime.now(),
            source_platform=platform,
            source_title=title,
            expires_at=datetime.now() + timedelta(days=CACHE_MAX_AGE_DAYS)
        )
        
        db.session.add(cache_entry)
        db.session.commit()
        
        logging.info(f"Registered cache entry for: {url[:50]}...")
        
        return cache_entry.id
    
    def reuse_for_video(self, cache_entry: Dict, video_id: int) -> str:
        """
        Create a symlink or copy for a video record to use cached asset.
        Returns the path to use.
        """
        cached_path = cache_entry['path']
        
        video_filename = f"video_{video_id}{os.path.splitext(cached_path)[1]}"
        video_path = os.path.join(self.downloads_dir, video_filename)
        
        if os.path.exists(video_path):
            if os.path.samefile(cached_path, video_path):
                return video_path
            os.remove(video_path)
        
        try:
            os.symlink(os.path.abspath(cached_path), video_path)
            logging.info(f"Created symlink from cache for video {video_id}")
        except OSError:
            shutil.copy2(cached_path, video_path)
            logging.info(f"Copied from cache for video {video_id}")
        
        return video_path
    
    def cleanup_expired(self) -> int:
        """Remove expired cache entries and their files"""
        from models import VideoAssetCache
        
        cutoff = datetime.now() - timedelta(days=CACHE_MAX_AGE_DAYS)
        
        expired = VideoAssetCache.query.filter(
            VideoAssetCache.last_used_at < cutoff,
            VideoAssetCache.status == 'complete'
        ).all()
        
        removed = 0
        for entry in expired:
            if entry.storage_path and os.path.exists(entry.storage_path):
                try:
                    os.remove(entry.storage_path)
                    removed += 1
                except Exception as e:
                    logging.warning(f"Could not remove cached file: {e}")
            
            entry.status = 'expired'
        
        db.session.commit()
        
        logging.info(f"Cleaned up {removed} expired cache entries")
        return removed
    
    def get_cache_stats(self) -> Dict[str, Any]:
        """Get cache usage statistics"""
        from models import VideoAssetCache
        
        total = VideoAssetCache.query.filter_by(status='complete').count()
        
        from sqlalchemy import func
        size_result = db.session.query(
            func.sum(VideoAssetCache.file_size_bytes)
        ).filter_by(status='complete').scalar()
        
        total_size = size_result or 0
        
        return {
            'total_entries': total,
            'total_size_bytes': total_size,
            'total_size_gb': round(total_size / (1024**3), 2),
            'max_size_gb': CACHE_MAX_SIZE_GB,
            'max_age_days': CACHE_MAX_AGE_DAYS
        }


asset_cache = AssetCacheService()
