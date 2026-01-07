"""
Replit App Storage Service

Provides cloud object storage for videos, clips, and media assets.
Uses Replit's built-in App Storage (backed by Google Cloud Storage).

No external credentials required - automatically configured in Replit environment.
"""

import os
import uuid
import logging
from typing import Optional, Tuple
from dataclasses import dataclass
from datetime import datetime

logger = logging.getLogger(__name__)

try:
    from replit.object_storage import Client
    HAS_REPLIT_STORAGE = True
except ImportError:
    HAS_REPLIT_STORAGE = False
    logger.warning("replit.object-storage not installed - App Storage disabled")


@dataclass
class UploadResult:
    success: bool
    storage_key: Optional[str] = None
    public_url: Optional[str] = None
    error: Optional[str] = None
    size_bytes: int = 0


@dataclass
class DownloadResult:
    success: bool
    local_path: Optional[str] = None
    error: Optional[str] = None


class ReplitStorageService:
    """Replit App Storage service."""
    
    STORAGE_PREFIXES = {
        'video': 'videos/',
        'clip': 'clips/',
        'render': 'renders/',
        'audio': 'audio/',
        'image': 'images/',
        'temp': 'temp/',
        'generated': 'generated/'
    }
    
    def __init__(self):
        self.client = None
        self.enabled = False
        
        if HAS_REPLIT_STORAGE:
            try:
                self.client = Client()
                self.enabled = True
                logger.info("Replit App Storage initialized")
            except Exception as e:
                logger.error(f"Failed to initialize Replit Storage client: {e}")
        else:
            logger.info("Replit App Storage disabled - SDK not installed")
    
    def is_enabled(self) -> bool:
        """Check if storage is configured and enabled."""
        return self.enabled
    
    def _generate_key(self, filename: str, asset_type: str = 'temp', 
                      user_id: Optional[str] = None) -> str:
        """Generate a unique storage key for a file."""
        prefix = self.STORAGE_PREFIXES.get(asset_type, 'misc/')
        timestamp = datetime.utcnow().strftime('%Y/%m/%d')
        unique_id = uuid.uuid4().hex[:12]
        
        ext = os.path.splitext(filename)[1].lower()
        safe_name = ''.join(c if c.isalnum() or c in '.-_' else '_' for c in filename)
        safe_name = safe_name[:50]
        
        if user_id:
            return f"{prefix}{user_id}/{timestamp}/{unique_id}_{safe_name}"
        return f"{prefix}{timestamp}/{unique_id}_{safe_name}"
    
    def upload_file(self, local_path: str, asset_type: str = 'temp',
                    user_id: Optional[str] = None,
                    content_type: Optional[str] = None) -> UploadResult:
        """Upload a local file to storage."""
        if not self.enabled:
            return UploadResult(success=False, error="Storage not configured")
        
        if not os.path.exists(local_path):
            return UploadResult(success=False, error=f"File not found: {local_path}")
        
        try:
            filename = os.path.basename(local_path)
            storage_key = self._generate_key(filename, asset_type, user_id)
            
            file_size = os.path.getsize(local_path)
            
            with open(local_path, 'rb') as f:
                file_data = f.read()
            
            self.client.upload_from_bytes(storage_key, file_data)
            
            logger.info(f"Uploaded to Replit Storage: {storage_key} ({file_size} bytes)")
            
            return UploadResult(
                success=True,
                storage_key=storage_key,
                public_url=storage_key,
                size_bytes=file_size
            )
            
        except Exception as e:
            logger.error(f"Storage upload error: {e}")
            return UploadResult(success=False, error=str(e))
    
    def upload_bytes(self, data: bytes, filename: str, asset_type: str = 'temp',
                     user_id: Optional[str] = None,
                     content_type: Optional[str] = None) -> UploadResult:
        """Upload bytes directly to storage."""
        if not self.enabled:
            return UploadResult(success=False, error="Storage not configured")
        
        try:
            storage_key = self._generate_key(filename, asset_type, user_id)
            
            self.client.upload_from_bytes(storage_key, data)
            
            logger.info(f"Uploaded bytes to Replit Storage: {storage_key} ({len(data)} bytes)")
            
            return UploadResult(
                success=True,
                storage_key=storage_key,
                public_url=storage_key,
                size_bytes=len(data)
            )
            
        except Exception as e:
            logger.error(f"Storage bytes upload error: {e}")
            return UploadResult(success=False, error=str(e))
    
    def download_file(self, storage_key: str, local_path: str) -> DownloadResult:
        """Download a file from storage to local path."""
        if not self.enabled:
            return DownloadResult(success=False, error="Storage not configured")
        
        try:
            os.makedirs(os.path.dirname(local_path), exist_ok=True)
            
            self.client.download_to_filename(storage_key, local_path)
            
            logger.info(f"Downloaded from Replit Storage: {storage_key} -> {local_path}")
            
            return DownloadResult(success=True, local_path=local_path)
            
        except Exception as e:
            error_msg = str(e)
            if 'not found' in error_msg.lower():
                return DownloadResult(success=False, error="File not found in storage")
            logger.error(f"Storage download error: {e}")
            return DownloadResult(success=False, error=error_msg)
    
    def download_bytes(self, storage_key: str) -> Optional[bytes]:
        """Download a file as bytes."""
        if not self.enabled:
            return None
        
        try:
            return self.client.download_as_bytes(storage_key)
        except Exception as e:
            logger.error(f"Storage download bytes error: {e}")
            return None
    
    def get_presigned_upload_url(self, filename: str, asset_type: str = 'temp',
                                  user_id: Optional[str] = None,
                                  content_type: Optional[str] = None,
                                  expires_in: int = 3600) -> Tuple[Optional[str], Optional[str]]:
        """
        Generate a storage key for direct upload.
        Note: Replit App Storage doesn't use presigned URLs in the same way,
        but we return the storage key for compatibility.
        
        Returns:
            Tuple of (storage_key, storage_key) for compatibility
        """
        if not self.enabled:
            return None, None
        
        try:
            storage_key = self._generate_key(filename, asset_type, user_id)
            return storage_key, storage_key
        except Exception as e:
            logger.error(f"Failed to generate storage key: {e}")
            return None, None
    
    def get_presigned_download_url(self, storage_key: str, 
                                    expires_in: int = 3600) -> Optional[str]:
        """Get a download URL for a stored file.
        Note: Returns the storage key as Replit handles access internally."""
        if not self.enabled:
            return None
        return storage_key
    
    def delete_file(self, storage_key: str) -> bool:
        """Delete a file from storage."""
        if not self.enabled:
            return False
        
        try:
            self.client.delete(storage_key, ignore_not_found=True)
            logger.info(f"Deleted from Replit Storage: {storage_key}")
            return True
        except Exception as e:
            logger.error(f"Storage delete error: {e}")
            return False
    
    def file_exists(self, storage_key: str) -> bool:
        """Check if a file exists in storage."""
        if not self.enabled:
            return False
        
        try:
            return self.client.exists(storage_key)
        except Exception as e:
            logger.error(f"Storage exists check error: {e}")
            return False
    
    def get_file_info(self, storage_key: str) -> Optional[dict]:
        """Get metadata about a stored file."""
        if not self.enabled:
            return None
        
        try:
            if self.client.exists(storage_key):
                data = self.client.download_as_bytes(storage_key)
                return {
                    'size': len(data),
                    'content_type': None,
                    'last_modified': None,
                    'etag': None
                }
            return None
        except Exception as e:
            logger.error(f"Storage file info error: {e}")
            return None
    
    def list_files(self, prefix: str = '', max_keys: int = 1000) -> list:
        """List files in storage with optional prefix filter."""
        if not self.enabled:
            return []
        
        try:
            objects = self.client.list(prefix=prefix, max_results=max_keys)
            return [
                {
                    'key': obj.name,
                    'size': obj.size if hasattr(obj, 'size') else 0,
                    'last_modified': obj.updated if hasattr(obj, 'updated') else None
                }
                for obj in objects
            ]
        except Exception as e:
            logger.error(f"Storage list error: {e}")
            return []


replit_storage = ReplitStorageService()


def get_replit_storage() -> ReplitStorageService:
    """Get the Replit storage service instance."""
    return replit_storage


def get_r2_storage() -> ReplitStorageService:
    """Compatibility alias - returns Replit storage instead of R2."""
    return replit_storage
