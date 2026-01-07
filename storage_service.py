"""
Replit Object Storage Service for Frenzy

This module provides cloud storage for user videos and clips using Replit's Object Storage.
Videos are stored with user-based organization and automatic expiration based on subscription status.

Storage Structure:
- /<bucket>/videos/<user_id>/<video_id>.<ext>
- /<bucket>/clips/<user_id>/<clip_id>.<ext>
- /<bucket>/uploads/<user_id>/<filename>

Pricing:
- Storage: $0.03 per GB/month
- Data Transfer: $0.10 per GB
- Operations: ~$0.0006 per 1K requests
"""

import os
import json
import requests
from datetime import datetime, timedelta
from typing import Optional, Dict, Any
import hashlib

REPLIT_SIDECAR_ENDPOINT = "http://127.0.0.1:1106"

class StorageService:
    """Service for managing video and clip storage in Replit Object Storage"""
    
    def __init__(self):
        self.bucket_name = os.environ.get('STORAGE_BUCKET', 'frenzy-storage')
        self.private_object_dir = os.environ.get('PRIVATE_OBJECT_DIR', f'/{self.bucket_name}/private')
        self.public_object_dir = os.environ.get('PUBLIC_OBJECT_DIR', f'/{self.bucket_name}/public')
    
    def _sign_url(self, bucket_name: str, object_name: str, method: str = 'GET', ttl_sec: int = 3600) -> str:
        """Generate a signed URL for object access"""
        request_data = {
            'bucket_name': bucket_name,
            'object_name': object_name,
            'method': method,
            'expires_at': (datetime.utcnow() + timedelta(seconds=ttl_sec)).isoformat() + 'Z'
        }
        
        try:
            response = requests.post(
                f'{REPLIT_SIDECAR_ENDPOINT}/object-storage/signed-object-url',
                headers={'Content-Type': 'application/json'},
                json=request_data,
                timeout=10
            )
            
            if response.ok:
                return response.json().get('signed_url', '')
            else:
                print(f"Failed to sign URL: {response.status_code} - {response.text}")
                return ''
        except Exception as e:
            print(f"Error signing URL: {e}")
            return ''
    
    def get_upload_url(self, user_id: str, filename: str, content_type: str = 'video/mp4') -> Dict[str, Any]:
        """Get a presigned URL for uploading a file"""
        timestamp = datetime.utcnow().strftime('%Y%m%d_%H%M%S')
        safe_filename = f"{timestamp}_{hashlib.md5(filename.encode()).hexdigest()[:8]}_{filename}"
        object_path = f"uploads/{user_id}/{safe_filename}"
        
        signed_url = self._sign_url(
            self.bucket_name,
            object_path,
            method='PUT',
            ttl_sec=900
        )
        
        if signed_url:
            return {
                'success': True,
                'upload_url': signed_url,
                'object_path': f"/{self.bucket_name}/{object_path}",
                'expires_in': 900
            }
        else:
            return {
                'success': False,
                'error': 'Failed to generate upload URL. Object storage may not be configured.'
            }
    
    def get_download_url(self, object_path: str, ttl_sec: int = 3600) -> Optional[str]:
        """Get a presigned URL for downloading a file"""
        if object_path.startswith('/'):
            object_path = object_path[1:]
        
        parts = object_path.split('/', 1)
        if len(parts) < 2:
            return None
        
        bucket_name = parts[0]
        object_name = parts[1]
        
        return self._sign_url(bucket_name, object_name, method='GET', ttl_sec=ttl_sec)
    
    def store_video(self, user_id: str, video_id: int, local_path: str) -> Dict[str, Any]:
        """Upload a local video file to object storage"""
        if not os.path.exists(local_path):
            return {'success': False, 'error': 'Local file not found'}
        
        ext = os.path.splitext(local_path)[1] or '.mp4'
        object_path = f"videos/{user_id}/{video_id}{ext}"
        
        signed_url = self._sign_url(
            self.bucket_name,
            object_path,
            method='PUT',
            ttl_sec=3600
        )
        
        if not signed_url:
            return {'success': False, 'error': 'Failed to get upload URL'}
        
        try:
            with open(local_path, 'rb') as f:
                response = requests.put(
                    signed_url,
                    data=f,
                    headers={'Content-Type': 'video/mp4'},
                    timeout=600
                )
            
            if response.ok:
                return {
                    'success': True,
                    'object_path': f"/{self.bucket_name}/{object_path}",
                    'size_bytes': os.path.getsize(local_path)
                }
            else:
                return {'success': False, 'error': f'Upload failed: {response.status_code}'}
        except Exception as e:
            return {'success': False, 'error': str(e)}
    
    def store_clip(self, user_id: str, clip_id: int, local_path: str) -> Dict[str, Any]:
        """Upload a clip file to object storage"""
        if not os.path.exists(local_path):
            return {'success': False, 'error': 'Local file not found'}
        
        ext = os.path.splitext(local_path)[1] or '.mp4'
        object_path = f"clips/{user_id}/{clip_id}{ext}"
        
        signed_url = self._sign_url(
            self.bucket_name,
            object_path,
            method='PUT',
            ttl_sec=3600
        )
        
        if not signed_url:
            return {'success': False, 'error': 'Failed to get upload URL'}
        
        try:
            with open(local_path, 'rb') as f:
                response = requests.put(
                    signed_url,
                    data=f,
                    headers={'Content-Type': 'video/mp4'},
                    timeout=300
                )
            
            if response.ok:
                return {
                    'success': True,
                    'object_path': f"/{self.bucket_name}/{object_path}",
                    'size_bytes': os.path.getsize(local_path)
                }
            else:
                return {'success': False, 'error': f'Upload failed: {response.status_code}'}
        except Exception as e:
            return {'success': False, 'error': str(e)}
    
    def delete_object(self, object_path: str) -> bool:
        """Delete an object from storage"""
        if object_path.startswith('/'):
            object_path = object_path[1:]
        
        parts = object_path.split('/', 1)
        if len(parts) < 2:
            return False
        
        bucket_name = parts[0]
        object_name = parts[1]
        
        signed_url = self._sign_url(bucket_name, object_name, method='DELETE', ttl_sec=60)
        
        if not signed_url:
            return False
        
        try:
            response = requests.delete(signed_url, timeout=30)
            return response.ok
        except Exception as e:
            print(f"Error deleting object: {e}")
            return False
    
    def cleanup_expired_content(self, user_id: str, subscription_active: bool, days_since_expiry: int = 0) -> Dict[str, Any]:
        """
        Check user content based on subscription status.
        
        Frenzy Policy: User content is ALWAYS available, even after subscription expires.
        Users own their content - we never delete it.
        
        When subscription expires:
        - Content remains accessible (read-only)
        - User can download/export their clips
        - New clip generation requires active subscription
        """
        return {'message': 'Content always available - users own their content', 'content_preserved': True}


def get_storage_service() -> StorageService:
    """Get the storage service instance"""
    return StorageService()


def check_storage_configured() -> Dict[str, Any]:
    """Check if object storage is properly configured"""
    bucket = os.environ.get('STORAGE_BUCKET')
    private_dir = os.environ.get('PRIVATE_OBJECT_DIR')
    
    if not bucket or not private_dir:
        return {
            'configured': False,
            'message': 'Object Storage not configured. Create a bucket in the Object Storage tool and set STORAGE_BUCKET and PRIVATE_OBJECT_DIR environment variables.'
        }
    
    return {
        'configured': True,
        'bucket': bucket,
        'private_dir': private_dir
    }
