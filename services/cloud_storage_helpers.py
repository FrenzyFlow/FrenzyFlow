"""
Cloud Storage Helper Utilities

Provides unified patterns for R2 storage integration across pipelines:
- ensure_local_source: Download from R2 if needed for processing
- persist_asset: Upload to R2 and create MediaAsset record
- link_media_asset: Associate MediaAsset with Video/Clip records
"""

import os
import logging
from typing import Optional, Tuple
from datetime import datetime

logger = logging.getLogger(__name__)


def ensure_local_source(storage_key: str, local_path: str) -> bool:
    """
    Ensure a source file exists locally for processing.
    Downloads from R2 if not present locally.
    
    Args:
        storage_key: R2 storage key
        local_path: Desired local file path
        
    Returns:
        True if file is available locally, False otherwise
    """
    if os.path.exists(local_path):
        return True
    
    try:
        from services.replit_storage_service import get_r2_storage
        r2 = get_r2_storage()
        
        if not r2.is_enabled():
            logger.warning("R2 not enabled, cannot download source")
            return False
        
        result = r2.download_file(storage_key, local_path)
        if result.success:
            logger.info(f"Downloaded from R2: {storage_key} -> {local_path}")
            return True
        else:
            logger.error(f"R2 download failed: {result.error}")
            return False
            
    except Exception as e:
        logger.error(f"ensure_local_source error: {e}")
        return False


def persist_asset(local_path: str, asset_type: str, user_id: Optional[str] = None,
                  video_id: Optional[int] = None, clip_id: Optional[int] = None,
                  delete_local: bool = False, db_session=None) -> Optional[dict]:
    """
    Upload a local file to R2 and create a MediaAsset record.
    
    Args:
        local_path: Path to local file
        asset_type: Type of asset (video, clip, render, audio, image, temp)
        user_id: Owner user ID
        video_id: Associated video ID
        clip_id: Associated clip ID
        delete_local: Whether to delete local file after upload
        db_session: Optional SQLAlchemy session (for worker context). If None, uses app context.
        
    Returns:
        MediaAsset dict if successful, None otherwise
    """
    if not os.path.exists(local_path):
        logger.error(f"persist_asset: file not found: {local_path}")
        return None
    
    try:
        from services.replit_storage_service import get_r2_storage
        from models import MediaAsset
        
        if db_session is None:
            from app import db
            db_session = db.session
        
        r2 = get_r2_storage()
        
        if not r2.is_enabled():
            logger.info("R2 not enabled, skipping cloud upload")
            return None
        
        filename = os.path.basename(local_path)
        ext = os.path.splitext(filename)[1].lower()
        content_types = {
            '.mp4': 'video/mp4', '.webm': 'video/webm', '.mov': 'video/quicktime',
            '.mp3': 'audio/mpeg', '.wav': 'audio/wav', '.m4a': 'audio/mp4',
            '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png',
            '.webp': 'image/webp', '.gif': 'image/gif'
        }
        content_type = content_types.get(ext, 'application/octet-stream')
        
        result = r2.upload_file(
            local_path=local_path,
            asset_type=asset_type,
            user_id=user_id,
            content_type=content_type
        )
        
        if not result.success:
            logger.error(f"R2 upload failed: {result.error}")
            return None
        
        asset = MediaAsset(
            user_id=user_id,
            asset_type=asset_type,
            storage_key=result.storage_key,
            storage_url=result.public_url,
            original_filename=filename,
            content_type=content_type,
            size_bytes=result.size_bytes,
            video_id=video_id,
            clip_id=clip_id,
            status='active'
        )
        db_session.add(asset)
        db_session.commit()
        
        logger.info(f"Asset persisted: {asset.id} -> {result.storage_key}")
        
        if delete_local:
            try:
                os.remove(local_path)
                logger.info(f"Deleted local file: {local_path}")
            except Exception as e:
                logger.warning(f"Failed to delete local file: {e}")
        
        return asset.to_dict()
        
    except Exception as e:
        logger.error(f"persist_asset error: {e}")
        return None


def get_presigned_upload_url(filename: str, asset_type: str, user_id: Optional[str] = None,
                              content_type: Optional[str] = None) -> Tuple[Optional[str], Optional[str]]:
    """
    Generate a presigned URL for direct browser-to-R2 upload.
    
    Args:
        filename: Original filename
        asset_type: Type of asset
        user_id: Owner user ID
        content_type: MIME type
        
    Returns:
        Tuple of (upload_url, storage_key) or (None, None)
    """
    try:
        from services.replit_storage_service import get_r2_storage
        r2 = get_r2_storage()
        
        if not r2.is_enabled():
            return None, None
        
        return r2.get_presigned_upload_url(
            filename=filename,
            asset_type=asset_type,
            user_id=user_id,
            content_type=content_type,
            expires_in=3600
        )
        
    except Exception as e:
        logger.error(f"get_presigned_upload_url error: {e}")
        return None, None


def get_download_url(storage_key: str, expires_in: int = 3600) -> Optional[str]:
    """
    Generate a presigned download URL for a stored asset.
    
    Args:
        storage_key: R2 storage key
        expires_in: URL validity in seconds
        
    Returns:
        Presigned download URL or None
    """
    try:
        from services.replit_storage_service import get_r2_storage
        r2 = get_r2_storage()
        
        if not r2.is_enabled():
            return None
        
        return r2.get_presigned_download_url(storage_key, expires_in)
        
    except Exception as e:
        logger.error(f"get_download_url error: {e}")
        return None


def cleanup_temp_files(directory: str, max_age_hours: int = 24) -> int:
    """
    Clean up temporary files older than max_age_hours.
    
    Args:
        directory: Directory to clean
        max_age_hours: Maximum file age in hours
        
    Returns:
        Number of files deleted
    """
    import time
    
    deleted = 0
    cutoff = time.time() - (max_age_hours * 3600)
    
    try:
        for root, dirs, files in os.walk(directory):
            for filename in files:
                filepath = os.path.join(root, filename)
                try:
                    if os.path.getmtime(filepath) < cutoff:
                        os.remove(filepath)
                        deleted += 1
                except Exception:
                    pass
                    
        logger.info(f"Cleaned up {deleted} temp files from {directory}")
        return deleted
        
    except Exception as e:
        logger.error(f"cleanup_temp_files error: {e}")
        return 0
