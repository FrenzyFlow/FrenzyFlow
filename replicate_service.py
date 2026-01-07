"""
Replicate Service - Wan 2.2 Animate Integration for Live AI Avatars

Provides integration with Replicate's Wan 2.2 Animate model for:
- Audio-driven avatar animation
- Motion-driven avatar animation (full motion tracking)
- Character replacement in videos
"""

import os
import logging
import time
import base64
import requests
from typing import Optional, Dict, Any, Union
from io import BytesIO

logger = logging.getLogger(__name__)

REPLICATE_API_TOKEN = os.environ.get('REPLICATE_API_TOKEN')
WAN_ANIMATE_MODEL = "wan-video/wan-2.2-animate-animation"
WAN_REPLACE_MODEL = "wan-video/wan-2.2-animate-replace"

class ReplicateService:
    """Service for Wan 2.2 avatar animation via Replicate API"""
    
    def __init__(self):
        self.api_token = REPLICATE_API_TOKEN
        self.base_url = "https://api.replicate.com/v1"
        
    def is_configured(self) -> bool:
        """Check if Replicate API is configured"""
        return bool(self.api_token)
    
    def _get_headers(self) -> Dict[str, str]:
        """Get API headers"""
        return {
            "Authorization": f"Bearer {self.api_token}",
            "Content-Type": "application/json"
        }
    
    def _file_to_data_uri(self, file_path: str) -> str:
        """Convert local file to data URI for API upload"""
        import mimetypes
        
        mime_type, _ = mimetypes.guess_type(file_path)
        if not mime_type:
            if file_path.endswith('.mp4'):
                mime_type = 'video/mp4'
            elif file_path.endswith('.webm'):
                mime_type = 'video/webm'
            elif file_path.endswith('.png'):
                mime_type = 'image/png'
            elif file_path.endswith('.jpg') or file_path.endswith('.jpeg'):
                mime_type = 'image/jpeg'
            else:
                mime_type = 'application/octet-stream'
        
        with open(file_path, 'rb') as f:
            data = base64.b64encode(f.read()).decode('utf-8')
        
        return f"data:{mime_type};base64,{data}"
    
    def create_prediction(
        self,
        model: str,
        input_data: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Create a prediction on Replicate using the models endpoint"""
        if not self.is_configured():
            raise ValueError("Replicate API token not configured")
        
        response = requests.post(
            f"{self.base_url}/models/{model}/predictions",
            headers=self._get_headers(),
            json={
                "input": input_data
            }
        )
        
        if response.status_code != 201:
            logger.error(f"Replicate API error: {response.text}")
            raise Exception(f"Failed to create prediction: {response.text}")
        
        return response.json()
    
    def get_prediction(self, prediction_id: str) -> Dict[str, Any]:
        """Get prediction status and output"""
        if not self.is_configured():
            raise ValueError("Replicate API token not configured")
        
        response = requests.get(
            f"{self.base_url}/predictions/{prediction_id}",
            headers=self._get_headers()
        )
        
        if response.status_code != 200:
            logger.error(f"Replicate API error: {response.text}")
            raise Exception(f"Failed to get prediction: {response.text}")
        
        return response.json()
    
    def wait_for_prediction(
        self,
        prediction_id: str,
        timeout: int = 300,
        poll_interval: int = 2
    ) -> Dict[str, Any]:
        """Wait for prediction to complete"""
        start_time = time.time()
        
        while True:
            if time.time() - start_time > timeout:
                raise TimeoutError(f"Prediction {prediction_id} timed out after {timeout}s")
            
            result = self.get_prediction(prediction_id)
            status = result.get('status')
            
            if status == 'succeeded':
                return result
            elif status == 'failed':
                error = result.get('error', 'Unknown error')
                raise Exception(f"Prediction failed: {error}")
            elif status == 'canceled':
                raise Exception("Prediction was canceled")
            
            time.sleep(poll_interval)
    
    def animate_avatar(
        self,
        avatar_image: str,
        motion_video: str,
        resolution: str = "720p",
        mode: str = "animation",
        seed: int = -1
    ) -> Dict[str, Any]:
        """
        Animate an avatar using motion from a reference video.
        
        Args:
            avatar_image: Path to avatar image or URL
            motion_video: Path to motion reference video or URL
            resolution: Output resolution ("480p" or "720p")
            mode: "animation" (apply motion to avatar) or "replacement" (swap character)
            seed: Random seed (-1 for random)
        
        Returns:
            Prediction result with output video URL
        """
        model = WAN_ANIMATE_MODEL if mode == "animation" else WAN_REPLACE_MODEL
        
        if os.path.isfile(avatar_image):
            avatar_image = self._file_to_data_uri(avatar_image)
        
        if os.path.isfile(motion_video):
            motion_video = self._file_to_data_uri(motion_video)
        
        input_data = {
            "image": avatar_image,
            "video": motion_video,
            "resolution": resolution,
            "seed": seed
        }
        
        prediction = self.create_prediction(model, input_data)
        prediction_id = prediction.get('id')
        
        logger.info(f"Created avatar animation prediction: {prediction_id}")
        
        return {
            "prediction_id": prediction_id,
            "status": prediction.get('status'),
            "model": model,
            "mode": mode
        }
    
    def animate_avatar_sync(
        self,
        avatar_image: str,
        motion_video: str,
        resolution: str = "720p",
        mode: str = "animation",
        seed: int = -1,
        timeout: int = 300
    ) -> str:
        """
        Animate avatar and wait for result (synchronous).
        
        Returns:
            URL to the generated video
        """
        result = self.animate_avatar(
            avatar_image=avatar_image,
            motion_video=motion_video,
            resolution=resolution,
            mode=mode,
            seed=seed
        )
        
        prediction_id = result['prediction_id']
        final_result = self.wait_for_prediction(prediction_id, timeout=timeout)
        
        output = final_result.get('output')
        if isinstance(output, list) and len(output) > 0:
            return output[0]
        elif isinstance(output, str):
            return output
        else:
            raise Exception("No output video in prediction result")
    
    def download_video(self, video_url: str, output_path: str) -> str:
        """Download video from URL to local path"""
        response = requests.get(video_url, stream=True)
        response.raise_for_status()
        
        with open(output_path, 'wb') as f:
            for chunk in response.iter_content(chunk_size=8192):
                f.write(chunk)
        
        logger.info(f"Downloaded video to {output_path}")
        return output_path
    
    def get_model_info(self) -> Dict[str, Any]:
        """Get information about available Wan 2.2 models"""
        return {
            "animation_model": WAN_ANIMATE_MODEL,
            "replacement_model": WAN_REPLACE_MODEL,
            "supported_resolutions": ["480p", "720p"],
            "supported_modes": ["animation", "replacement"],
            "pricing": {
                "480p_per_5s": "$0.20",
                "720p_per_5s": "$0.40"
            },
            "generation_time": {
                "480p_5s": "~39 seconds",
                "720p_5s": "~150 seconds"
            }
        }


class AvatarAnimationSession:
    """Manages a live avatar animation session"""
    
    def __init__(self, user_id: str, avatar_id: str):
        self.user_id = user_id
        self.avatar_id = avatar_id
        self.session_id = f"session_{user_id}_{int(time.time())}"
        self.replicate_service = ReplicateService()
        self.segments = []
        self.total_duration = 0.0
        self.status = "initialized"
    
    def start(self):
        """Start the animation session"""
        self.status = "active"
        self.start_time = time.time()
        logger.info(f"Started avatar session {self.session_id}")
    
    def add_motion_segment(
        self,
        motion_video_path: str,
        avatar_image_path: str,
        duration: float
    ) -> Dict[str, Any]:
        """
        Add a motion segment to the session.
        
        This is called with motion data captured from the user's camera/tracking.
        """
        segment_id = len(self.segments)
        
        result = self.replicate_service.animate_avatar(
            avatar_image=avatar_image_path,
            motion_video=motion_video_path,
            resolution="480p",
            mode="animation"
        )
        
        segment = {
            "segment_id": segment_id,
            "prediction_id": result['prediction_id'],
            "duration": duration,
            "status": "processing"
        }
        
        self.segments.append(segment)
        self.total_duration += duration
        
        return segment
    
    def get_segment_status(self, segment_id: int) -> Dict[str, Any]:
        """Get status of a specific segment"""
        if segment_id >= len(self.segments):
            raise ValueError(f"Invalid segment ID: {segment_id}")
        
        segment = self.segments[segment_id]
        
        if segment['status'] == 'processing':
            try:
                result = self.replicate_service.get_prediction(segment['prediction_id'])
                segment['status'] = result.get('status')
                
                if segment['status'] == 'succeeded':
                    output = result.get('output')
                    if isinstance(output, list) and len(output) > 0:
                        segment['output_url'] = output[0]
                    elif isinstance(output, str):
                        segment['output_url'] = output
            except Exception as e:
                logger.error(f"Error checking segment status: {e}")
                segment['status'] = 'error'
                segment['error'] = str(e)
        
        return segment
    
    def stop(self) -> Dict[str, Any]:
        """Stop the animation session"""
        self.status = "completed"
        self.end_time = time.time()
        
        return {
            "session_id": self.session_id,
            "total_duration": self.total_duration,
            "segments_count": len(self.segments),
            "elapsed_time": self.end_time - self.start_time
        }
    
    def get_all_segment_urls(self) -> list:
        """Get all completed segment video URLs"""
        urls = []
        for segment in self.segments:
            self.get_segment_status(segment['segment_id'])
            if segment.get('output_url'):
                urls.append(segment['output_url'])
        return urls


replicate_service = ReplicateService()
