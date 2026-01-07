"""
VModel API Client for Fast Video Face Swap

VModel processes entire videos in ~15 seconds vs frame-by-frame which takes hours.
API docs: https://vmodel.ai/models/vmodel/video-face-swap-pro/
Cost: ~$0.03 per second of video (Pro model)

Note: Files are temporarily uploaded to 0x0.st for VModel to access.
These are short-lived URLs and files auto-expire.
"""

import os
import time
import requests
import base64
from typing import Optional, Dict, Any, Callable
from dataclasses import dataclass


@dataclass
class VModelResult:
    success: bool
    video_url: Optional[str] = None
    task_id: Optional[str] = None
    error: Optional[str] = None
    processing_time: float = 0


class VModelClient:
    BASE_URL = "https://api.vmodel.ai/api/tasks/v1"
    VIDEO_FACE_SWAP_PRO = "537e83f7ed84751dc56aa80fb2391b07696c85a49967c72c64f002a0ca2bb224"
    VIDEO_FACE_SWAP = "85e248d268bcc04f5302cf9645663c2c12acd03c953ec1a4bbfdc252a65bddc0"
    
    def __init__(self):
        self.api_token = os.environ.get('VMODEL_API_TOKEN')
        
    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_token}",
            "Content-Type": "application/json"
        }
    
    def _upload_to_0x0(self, file_path: str) -> Optional[str]:
        """Upload to 0x0.st for temporary public hosting (auto-expires)."""
        if not os.path.exists(file_path):
            return None
            
        try:
            with open(file_path, 'rb') as f:
                resp = requests.post(
                    'https://0x0.st',
                    files={'file': f},
                    timeout=300
                )
                if resp.status_code == 200:
                    return resp.text.strip()
                print(f"[VModel] 0x0.st returned status {resp.status_code}")
        except Exception as e:
            print(f"[VModel] 0x0.st upload failed: {e}")
        
        return None
    
    def _upload_to_fileio(self, file_path: str) -> Optional[str]:
        """Upload to file.io as backup (files expire after download)."""
        if not os.path.exists(file_path):
            return None
            
        try:
            with open(file_path, 'rb') as f:
                resp = requests.post(
                    'https://file.io',
                    files={'file': f},
                    timeout=300
                )
                if resp.status_code == 200:
                    data = resp.json()
                    if data.get('success'):
                        return data.get('link')
                print(f"[VModel] file.io returned: {resp.text[:200]}")
        except Exception as e:
            print(f"[VModel] file.io upload failed: {e}")
        
        return None
    
    def _upload_to_catbox(self, file_path: str) -> Optional[str]:
        """Upload to catbox.moe (more reliable, 200MB limit)."""
        if not os.path.exists(file_path):
            return None
            
        try:
            with open(file_path, 'rb') as f:
                resp = requests.post(
                    'https://catbox.moe/user/api.php',
                    data={'reqtype': 'fileupload'},
                    files={'fileToUpload': f},
                    timeout=300
                )
                if resp.status_code == 200 and resp.text.startswith('https://'):
                    return resp.text.strip()
                print(f"[VModel] catbox.moe returned: {resp.text[:200]}")
        except Exception as e:
            print(f"[VModel] catbox.moe upload failed: {e}")
        
        return None
    
    def upload_file(self, file_path: str) -> Optional[str]:
        """Upload file to temp CDN and return public URL. Tries multiple services."""
        url = self._upload_to_catbox(file_path)
        if url:
            print(f"[VModel] Uploaded via catbox: {url[:60]}...")
            return url
        
        url = self._upload_to_0x0(file_path)
        if url:
            print(f"[VModel] Uploaded via 0x0.st: {url[:60]}...")
            return url
        
        url = self._upload_to_fileio(file_path)
        if url:
            print(f"[VModel] Uploaded via file.io: {url[:60]}...")
            return url
        
        print(f"[VModel] All upload methods failed for {file_path}")
        return None
    
    def face_swap_video(
        self,
        video_path: str,
        face_image_path: str,
        progress_callback: Optional[Callable[[int, str], None]] = None,
        use_pro: bool = True
    ) -> VModelResult:
        """
        Swap face in video using VModel API.
        
        Args:
            video_path: Local path to source video (target where face appears)
            face_image_path: Local path to source face image (face to swap in)
            progress_callback: Optional callback(percent, status)
            use_pro: Use Pro model ($0.03/sec) vs Standard ($0.04/sec)
            
        Returns:
            VModelResult with video URL or error
        """
        if not self.api_token:
            return VModelResult(success=False, error="VMODEL_API_TOKEN not configured")
        
        start_time = time.time()
        
        if progress_callback:
            progress_callback(5, "Uploading video...")
        
        video_url = self.upload_file(video_path)
        if not video_url:
            return VModelResult(success=False, error="Failed to upload video")
        
        if progress_callback:
            progress_callback(15, "Uploading face image...")
        
        face_url = self.upload_file(face_image_path)
        if not face_url:
            return VModelResult(success=False, error="Failed to upload face image")
        
        print(f"[VModel] Video URL: {video_url}")
        print(f"[VModel] Face URL: {face_url}")
        
        if progress_callback:
            progress_callback(20, "Starting face swap...")
        
        version = self.VIDEO_FACE_SWAP_PRO if use_pro else self.VIDEO_FACE_SWAP
        
        try:
            resp = requests.post(
                f"{self.BASE_URL}/create",
                headers=self._headers(),
                json={
                    "version": version,
                    "input": {
                        "source": video_url,
                        "target": face_url,
                        "disable_safety_checker": False
                    }
                },
                timeout=30
            )
            
            if resp.status_code != 200:
                return VModelResult(
                    success=False, 
                    error=f"API error {resp.status_code}: {resp.text}"
                )
            
            data = resp.json()
            
            if data.get('result') and data['result'].get('task_id'):
                task_id = data['result']['task_id']
            else:
                task_id = data.get('task_id')
            
            if not task_id:
                return VModelResult(success=False, error=f"No task_id in response: {data}")
            
            print(f"[VModel] Task created: {task_id}")
            
        except Exception as e:
            return VModelResult(success=False, error=f"Request failed: {e}")
        
        if progress_callback:
            progress_callback(30, "Processing video...")
        
        max_wait = 300
        poll_interval = 3
        elapsed = 0
        
        while elapsed < max_wait:
            try:
                status_resp = requests.get(
                    f"{self.BASE_URL}/get/{task_id}",
                    headers=self._headers(),
                    timeout=15
                )
                
                if status_resp.status_code == 200:
                    response_data = status_resp.json()
                    result_data = response_data.get('result', {})
                    status = result_data.get('status', '').lower()
                    
                    print(f"[VModel] Status: {status}")
                    
                    if status == 'succeeded':
                        output = result_data.get('output', [])
                        if output and len(output) > 0:
                            if progress_callback:
                                progress_callback(100, "Complete!")
                            return VModelResult(
                                success=True,
                                video_url=output[0],
                                task_id=task_id,
                                processing_time=time.time() - start_time
                            )
                        return VModelResult(success=False, error="Completed but no output URL")
                    
                    elif status == 'failed':
                        error_msg = result_data.get('error') or 'Processing failed'
                        return VModelResult(
                            success=False,
                            task_id=task_id,
                            error=error_msg
                        )
                    
                    elif status in ['processing', 'pending', 'starting']:
                        progress_pct = min(90, 30 + int(elapsed / max_wait * 60))
                        if progress_callback:
                            progress_callback(progress_pct, f"Processing... ({status})")
                    
            except Exception as e:
                print(f"[VModel] Status check error: {e}")
            
            time.sleep(poll_interval)
            elapsed += poll_interval
        
        return VModelResult(
            success=False,
            task_id=task_id,
            error=f"Timeout after {max_wait}s"
        )


def get_vmodel_client() -> VModelClient:
    """Get singleton VModel client instance."""
    return VModelClient()
