"""
Unified Video Ingestion Manager

Handles both URL downloads and file uploads with:
- Filename sanitization (Unicode → ASCII-safe slugs)
- File validation (exists, size, can open)
- Atomic status updates only after verification
"""

import os
import re
import cv2
import hashlib
import logging
import unicodedata
from datetime import datetime
from typing import Optional, Tuple, Dict, Any

logger = logging.getLogger(__name__)


class IngestError(Exception):
    """Base exception for ingestion errors."""
    def __init__(self, message: str, user_message: str = None):
        super().__init__(message)
        self.user_message = user_message or message


class DownloadError(IngestError):
    """Error during URL download."""
    pass


class UploadError(IngestError):
    """Error during file upload."""
    pass


class ValidationError(IngestError):
    """Error during video validation."""
    pass


class IngestManager:
    """
    Manages video ingestion from URLs and file uploads.
    
    Ensures files are properly saved, validated, and only marked ready
    after verification passes.
    """
    
    DOWNLOADS_DIR = "downloads"
    UPLOADS_DIR = "uploads"
    
    SUPPORTED_EXTENSIONS = {'.mp4', '.webm', '.mkv', '.mov', '.avi', '.m4v', '.flv', '.wmv'}
    MAX_FILENAME_LENGTH = 100
    MIN_FILE_SIZE = 1024  # 1KB minimum
    
    def __init__(self):
        os.makedirs(self.DOWNLOADS_DIR, exist_ok=True)
        os.makedirs(self.UPLOADS_DIR, exist_ok=True)
    
    @staticmethod
    def sanitize_filename(filename: str, video_id: int = None) -> str:
        """
        Convert any filename to a safe ASCII slug.
        
        - Removes Unicode/control characters
        - Replaces spaces and special chars with underscores
        - Prepends video_id for uniqueness
        - Preserves extension
        """
        if not filename:
            filename = "video"
        
        base, ext = os.path.splitext(filename)
        ext = ext.lower()
        
        if ext not in IngestManager.SUPPORTED_EXTENSIONS:
            ext = '.mp4'
        
        normalized = unicodedata.normalize('NFKD', base)
        ascii_only = normalized.encode('ascii', 'ignore').decode('ascii')
        
        safe = re.sub(r'[^a-zA-Z0-9_\-]', '_', ascii_only)
        safe = re.sub(r'_+', '_', safe)
        safe = safe.strip('_')
        
        if not safe:
            safe = "video"
        
        if len(safe) > IngestManager.MAX_FILENAME_LENGTH:
            safe = safe[:IngestManager.MAX_FILENAME_LENGTH]
        
        if video_id:
            safe = f"v{video_id}_{safe}"
        else:
            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            safe = f"{timestamp}_{safe}"
        
        return f"{safe}{ext}"
    
    @staticmethod
    def validate_video_file(filepath: str) -> Tuple[bool, str, Dict[str, Any]]:
        """
        Validate a video file can be opened and read.
        
        Returns:
            (success, error_message, metadata_dict)
        """
        if not filepath:
            return False, "No file path provided", {}
        
        if not os.path.exists(filepath):
            return False, f"File does not exist: {filepath}", {}
        
        file_size = os.path.getsize(filepath)
        if file_size < IngestManager.MIN_FILE_SIZE:
            return False, f"File too small ({file_size} bytes). Upload may have failed.", {}
        
        try:
            cap = cv2.VideoCapture(filepath)
            if not cap.isOpened():
                cap.release()
                return False, "Cannot open video file. Format may be unsupported.", {}
            
            width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            fps = cap.get(cv2.CAP_PROP_FPS)
            frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            
            ret, frame = cap.read()
            cap.release()
            
            if not ret or frame is None:
                return False, "Cannot read video frames. File may be corrupted.", {}
            
            if width == 0 or height == 0:
                return False, "Invalid video dimensions.", {}
            
            duration = frame_count / fps if fps > 0 else 0
            
            metadata = {
                'width': width,
                'height': height,
                'fps': round(fps, 2),
                'frame_count': frame_count,
                'duration': round(duration, 2),
                'file_size': file_size
            }
            
            return True, "", metadata
            
        except Exception as e:
            logger.error(f"Video validation error for {filepath}: {e}")
            return False, f"Video validation failed: {str(e)}", {}
    
    def process_upload(self, file_storage, original_filename: str, video_id: int = None, 
                       expected_size: int = None) -> Tuple[str, Dict[str, Any]]:
        """
        Process a file upload with validation.
        
        Args:
            file_storage: Flask FileStorage object
            original_filename: Original filename from client
            video_id: Optional video ID for naming
            expected_size: Expected file size (for mobile upload verification)
        
        Returns:
            (safe_filepath, metadata_dict)
        
        Raises:
            UploadError: If upload fails validation
        """
        safe_filename = self.sanitize_filename(original_filename, video_id)
        filepath = os.path.join(self.UPLOADS_DIR, safe_filename)
        
        logger.info(f"Processing upload: {original_filename} → {safe_filename}")
        
        try:
            file_storage.save(filepath)
            
            with open(filepath, 'rb') as f:
                os.fsync(f.fileno())
            
        except Exception as e:
            logger.error(f"Failed to save upload: {e}")
            if os.path.exists(filepath):
                try:
                    os.remove(filepath)
                except:
                    pass
            raise UploadError(
                f"Failed to save file: {e}",
                "Upload failed. Please try again."
            )
        
        if not os.path.exists(filepath):
            raise UploadError(
                "File not found after save",
                "Upload failed to save. Please try again."
            )
        
        actual_size = os.path.getsize(filepath)
        
        if expected_size and actual_size < expected_size * 0.9:
            logger.warning(f"Upload incomplete: expected {expected_size}, got {actual_size}")
            try:
                os.remove(filepath)
            except:
                pass
            raise UploadError(
                f"Incomplete upload: {actual_size}/{expected_size} bytes",
                "Upload was incomplete. Please check your connection and try again."
            )
        
        valid, error_msg, metadata = self.validate_video_file(filepath)
        
        if not valid:
            logger.error(f"Upload validation failed: {error_msg}")
            try:
                os.remove(filepath)
            except:
                pass
            raise ValidationError(error_msg, error_msg)
        
        logger.info(f"Upload validated: {filepath} ({metadata.get('duration', 0):.1f}s)")
        
        return filepath, metadata
    
    def process_download(self, url: str, video_id: int, 
                        progress_callback=None) -> Tuple[str, Dict[str, Any]]:
        """
        Download and validate a video from URL.
        
        Args:
            url: Video URL (YouTube, Twitter, direct link, etc.)
            video_id: Video ID for naming
            progress_callback: Optional callback(percent, message)
        
        Returns:
            (safe_filepath, metadata_dict)
        
        Raises:
            DownloadError: If download fails
            ValidationError: If validation fails
        """
        import yt_dlp
        
        temp_template = os.path.join(self.DOWNLOADS_DIR, f'temp_{video_id}_%(title).50s.%(ext)s')
        
        ydl_opts = {
            'format': 'best[ext=mp4]/best',
            'outtmpl': temp_template,
            'quiet': True,
            'no_warnings': True,
            'extract_flat': False,
            'socket_timeout': 30,
            'retries': 3,
            'fragment_retries': 3,
        }
        
        if progress_callback:
            def progress_hook(d):
                if d['status'] == 'downloading':
                    percent = d.get('_percent_str', '0%').strip()
                    progress_callback(percent, 'Downloading...')
                elif d['status'] == 'finished':
                    progress_callback('100%', 'Download complete, validating...')
            
            ydl_opts['progress_hooks'] = [progress_hook]
        
        logger.info(f"Starting download for video {video_id}: {url}")
        
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                
                if not info:
                    raise DownloadError(
                        "No video info returned",
                        "Could not find video at this URL."
                    )
                
                temp_path = ydl.prepare_filename(info)
                title = info.get('title', 'video')
                
        except yt_dlp.utils.DownloadError as e:
            error_str = str(e).lower()
            if 'private' in error_str:
                user_msg = "This video is private and cannot be downloaded."
            elif 'unavailable' in error_str or 'not found' in error_str:
                user_msg = "Video not found. It may have been deleted or made private."
            elif 'age' in error_str:
                user_msg = "This video is age-restricted and cannot be downloaded."
            elif 'copyright' in error_str:
                user_msg = "This video cannot be downloaded due to copyright restrictions."
            elif 'rate limit' in error_str or '429' in error_str:
                user_msg = "Download rate limited. Please try again in a few minutes."
            else:
                user_msg = "Failed to download video. Please check the URL and try again."
            
            logger.error(f"Download failed for {url}: {e}")
            raise DownloadError(str(e), user_msg)
        
        except Exception as e:
            logger.error(f"Unexpected download error: {e}")
            raise DownloadError(
                str(e),
                "Download failed unexpectedly. Please try again."
            )
        
        if not os.path.exists(temp_path):
            possible_files = [f for f in os.listdir(self.DOWNLOADS_DIR) 
                           if f.startswith(f'temp_{video_id}_')]
            if possible_files:
                temp_path = os.path.join(self.DOWNLOADS_DIR, possible_files[0])
            else:
                raise DownloadError(
                    "Downloaded file not found on disk",
                    "Download completed but file was not saved. Please try again."
                )
        
        safe_filename = self.sanitize_filename(title, video_id)
        safe_path = os.path.join(self.DOWNLOADS_DIR, safe_filename)
        
        if temp_path != safe_path:
            try:
                os.rename(temp_path, safe_path)
                logger.info(f"Renamed: {temp_path} → {safe_path}")
            except Exception as e:
                logger.warning(f"Could not rename file: {e}, using temp path")
                safe_path = temp_path
        
        valid, error_msg, metadata = self.validate_video_file(safe_path)
        
        if not valid:
            logger.error(f"Downloaded video validation failed: {error_msg}")
            try:
                os.remove(safe_path)
            except:
                pass
            raise ValidationError(
                error_msg,
                "Downloaded video appears corrupted. Please try a different video."
            )
        
        metadata['title'] = title
        metadata['source_url'] = url
        
        logger.info(f"Download validated: {safe_path} ({metadata.get('duration', 0):.1f}s)")
        
        return safe_path, metadata
    
    def verify_existing_video(self, filepath: str) -> Tuple[bool, str]:
        """
        Verify an existing video file before pipeline processing.
        
        Returns:
            (is_valid, error_message)
        """
        if not filepath:
            return False, "No video path specified"
        
        if not os.path.exists(filepath):
            return False, f"Video file not found: {filepath}"
        
        valid, error_msg, _ = self.validate_video_file(filepath)
        return valid, error_msg


ingest_manager = IngestManager()
