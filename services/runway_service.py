"""
Runway ML Service - AI-powered video generation and editing.
Uses Runway's Gen-4, Veo 3.1, and other models for professional video generation.
"""

import os
import json
import time
import logging
import requests
from typing import Optional, Dict, Any, List
from dataclasses import dataclass
from enum import Enum

logger = logging.getLogger(__name__)


class RunwayModel(Enum):
    GEN4_TURBO = "gen4_turbo"
    GEN4_ALEPH = "gen4_aleph"
    GEN3A_TURBO = "gen3a_turbo"
    VEO3 = "veo3"
    VEO3_1 = "veo3.1"
    VEO3_1_FAST = "veo3.1_fast"
    ACT_TWO = "act_two"
    UPSCALE_V1 = "upscale_v1"


RUNWAY_PRICING = {
    "gen4_turbo": 5,
    "gen4_aleph": 15,
    "gen3a_turbo": 5,
    "veo3": 40,
    "veo3.1": 40,
    "veo3.1_fast": 15,
    "act_two": 5,
    "upscale_v1": 2,
}


@dataclass
class RunwayTask:
    task_id: str
    status: str
    model: str
    output_url: Optional[str] = None
    error: Optional[str] = None
    progress: float = 0.0


class RunwayService:
    """
    Service for interacting with Runway ML API.
    Handles text-to-video, image-to-video, and video editing.
    """
    
    BASE_URL = "https://api.dev.runwayml.com/v1"
    
    def __init__(self):
        pass
    
    @property
    def api_key(self) -> Optional[str]:
        """Get API key dynamically from environment."""
        return os.environ.get("RUNWAY_API_KEY")
    
    def _get_headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "X-Runway-Version": "2024-11-06"
        }
    
    def is_available(self) -> bool:
        """Check if Runway API is available (API key is set)."""
        return bool(self.api_key)
    
    def estimate_credits(self, duration_seconds: float, model: str = "gen4_turbo") -> int:
        credits_per_second = RUNWAY_PRICING.get(model, 5)
        return int(duration_seconds * credits_per_second)
    
    def estimate_cost_usd(self, duration_seconds: float, model: str = "gen4_turbo") -> float:
        credits = self.estimate_credits(duration_seconds, model)
        return credits * 0.01
    
    def text_to_video(
        self,
        prompt: str,
        duration: int = 6,
        model: str = "veo3.1",
        ratio: str = "1280:720",
        seed: Optional[int] = None,
        audio: bool = True
    ) -> RunwayTask:
        """
        Generate video from text prompt.
        
        Args:
            prompt: Text description of the video to generate
            duration: Length in seconds (4, 6, or 8)
            model: Model to use (veo3.1, veo3.1_fast, veo3)
            ratio: Aspect ratio (1280:720, 720:1280, 1920:1080, 1080:1920)
            seed: Random seed for reproducibility
            audio: Whether to generate audio (affects pricing)
            
        Returns:
            RunwayTask with task_id for polling
        """
        if not self.is_available():
            raise ValueError("Runway API key not configured")
        
        payload = {
            "model": model,
            "promptText": prompt,
            "duration": duration,
            "ratio": ratio,
            "audio": audio
        }
        
        try:
            response = requests.post(
                f"{self.BASE_URL}/text_to_video",
                headers=self._get_headers(),
                json=payload,
                timeout=30
            )
            response.raise_for_status()
            data = response.json()
            
            return RunwayTask(
                task_id=data.get("id", ""),
                status=data.get("status", "PENDING"),
                model=model
            )
        except requests.exceptions.RequestException as e:
            logger.error(f"Runway API error: {e}")
            raise
    
    def image_to_video(
        self,
        prompt: str,
        image_url: str,
        duration: int = 5,
        model: str = "gen4_turbo",
        ratio: str = "1280:720",
        seed: Optional[int] = None
    ) -> RunwayTask:
        """
        Generate video from image + text prompt.
        
        Args:
            prompt: Text description of the motion/video to generate
            image_url: URL to starting image
            duration: Length in seconds (2-10)
            model: Model to use (gen4_turbo, veo3.1, gen3a_turbo)
            ratio: Aspect ratio (1280:720, 720:1280, 960:960, etc)
            seed: Random seed
            
        Returns:
            RunwayTask with task_id for polling
        """
        if not self.is_available():
            raise ValueError("Runway API key not configured")
        
        payload = {
            "model": model,
            "promptImage": image_url,
            "ratio": ratio,
            "duration": duration
        }
        
        if prompt:
            payload["promptText"] = prompt
        
        if seed is not None:
            payload["seed"] = seed
        
        try:
            response = requests.post(
                f"{self.BASE_URL}/image_to_video",
                headers=self._get_headers(),
                json=payload,
                timeout=30
            )
            response.raise_for_status()
            data = response.json()
            
            return RunwayTask(
                task_id=data.get("id", ""),
                status=data.get("status", "PENDING"),
                model=model
            )
        except requests.exceptions.RequestException as e:
            logger.error(f"Runway API error: {e}")
            raise
    
    def video_to_video(
        self,
        prompt: str,
        video_url: str,
        duration: int = 5,
        model: str = "gen4_aleph",
        ratio: str = "1280:720",
        seed: Optional[int] = None,
        watermark: bool = False
    ) -> RunwayTask:
        """
        Transform video based on text prompt (style transfer, effects, etc.).
        
        Args:
            prompt: Text description of the transformation
            video_url: URL to source video
            duration: Length in seconds
            model: Model to use (gen4_aleph only)
            ratio: Aspect ratio (1280:720, 720:1280, etc)
            seed: Random seed
            watermark: Include watermark (not used in API)
            
        Returns:
            RunwayTask with task_id for polling
        """
        if not self.is_available():
            raise ValueError("Runway API key not configured")
        
        payload = {
            "model": "gen4_aleph",
            "promptText": prompt,
            "videoUri": video_url,
            "ratio": ratio
        }
        
        if seed is not None:
            payload["seed"] = seed
        
        try:
            response = requests.post(
                f"{self.BASE_URL}/video_to_video",
                headers=self._get_headers(),
                json=payload,
                timeout=30
            )
            response.raise_for_status()
            data = response.json()
            
            return RunwayTask(
                task_id=data.get("id", ""),
                status=data.get("status", "PENDING"),
                model=model
            )
        except requests.exceptions.RequestException as e:
            logger.error(f"Runway API error: {e}")
            raise
    
    def upscale_video(
        self,
        video_url: str,
        resolution: str = "4k"
    ) -> RunwayTask:
        """
        Upscale video to higher resolution.
        
        Args:
            video_url: URL to source video
            resolution: Target resolution (2k, 4k)
            
        Returns:
            RunwayTask with task_id for polling
        """
        if not self.is_available():
            raise ValueError("Runway API key not configured")
        
        payload = {
            "videoUri": video_url
        }
        
        try:
            response = requests.post(
                f"{self.BASE_URL}/video_upscale",
                headers=self._get_headers(),
                json=payload,
                timeout=30
            )
            response.raise_for_status()
            data = response.json()
            
            return RunwayTask(
                task_id=data.get("id", ""),
                status=data.get("status", "PENDING"),
                model="upscale"
            )
        except requests.exceptions.RequestException as e:
            logger.error(f"Runway API error: {e}")
            raise
    
    def get_task_status(self, task_id: str) -> RunwayTask:
        """
        Check the status of a generation task.
        
        Args:
            task_id: The task ID to check
            
        Returns:
            RunwayTask with current status
        """
        if not self.is_available():
            raise ValueError("Runway API key not configured")
        
        try:
            response = requests.get(
                f"{self.BASE_URL}/tasks/{task_id}",
                headers=self._get_headers(),
                timeout=30
            )
            response.raise_for_status()
            data = response.json()
            
            output_url = None
            if data.get("output"):
                output_url = data["output"].get("url") or (data["output"][0] if isinstance(data["output"], list) else None)
            
            return RunwayTask(
                task_id=task_id,
                status=data.get("status", "unknown"),
                model=data.get("model", "unknown"),
                output_url=output_url,
                error=data.get("error"),
                progress=data.get("progress", 0.0)
            )
        except requests.exceptions.RequestException as e:
            logger.error(f"Runway API error: {e}")
            raise
    
    def wait_for_completion(
        self,
        task_id: str,
        timeout: int = 300,
        poll_interval: int = 5,
        progress_callback: Optional[callable] = None
    ) -> RunwayTask:
        """
        Wait for a task to complete, polling for status.
        
        Args:
            task_id: The task ID to wait for
            timeout: Maximum time to wait in seconds
            poll_interval: Time between status checks
            progress_callback: Optional callback for progress updates
            
        Returns:
            RunwayTask with final status and output URL
        """
        start_time = time.time()
        
        while time.time() - start_time < timeout:
            task = self.get_task_status(task_id)
            
            if progress_callback:
                progress_callback(task.progress, task.status)
            
            if task.status == "SUCCEEDED":
                return task
            elif task.status in ("FAILED", "CANCELLED"):
                raise RuntimeError(f"Task {task_id} failed: {task.error}")
            
            time.sleep(poll_interval)
        
        raise TimeoutError(f"Task {task_id} did not complete within {timeout} seconds")
    
    def cancel_task(self, task_id: str) -> bool:
        """
        Cancel a running task.
        
        Args:
            task_id: The task ID to cancel
            
        Returns:
            True if cancelled successfully
        """
        if not self.is_available():
            raise ValueError("Runway API key not configured")
        
        try:
            response = requests.delete(
                f"{self.BASE_URL}/tasks/{task_id}",
                headers=self._get_headers(),
                timeout=30
            )
            response.raise_for_status()
            return True
        except requests.exceptions.RequestException as e:
            logger.error(f"Runway API error: {e}")
            return False
    
    def download_output(self, output_url: str, save_path: str) -> str:
        """
        Download generated video to local file.
        
        Args:
            output_url: URL from completed task
            save_path: Local path to save video
            
        Returns:
            Path to saved file
        """
        try:
            response = requests.get(output_url, stream=True, timeout=120)
            response.raise_for_status()
            
            with open(save_path, 'wb') as f:
                for chunk in response.iter_content(chunk_size=8192):
                    f.write(chunk)
            
            return save_path
        except requests.exceptions.RequestException as e:
            logger.error(f"Download error: {e}")
            raise
    
    def generate_video(
        self,
        prompt: str,
        source_image: Optional[str] = None,
        source_video: Optional[str] = None,
        duration: int = 5,
        model: str = "gen4_turbo",
        ratio: str = "16:9",
        output_path: Optional[str] = None,
        progress_callback: Optional[callable] = None
    ) -> str:
        """
        High-level method to generate a video and optionally download it.
        
        Args:
            prompt: Text description
            source_image: Optional starting image URL
            source_video: Optional source video URL for transformation
            duration: Length in seconds
            model: Model to use
            ratio: Aspect ratio
            output_path: If provided, download to this path
            progress_callback: Optional progress callback
            
        Returns:
            URL to generated video (or local path if output_path provided)
        """
        if source_video:
            task = self.video_to_video(prompt, source_video, duration, model, ratio)
        elif source_image:
            task = self.image_to_video(prompt, source_image, duration, model, ratio)
        else:
            task = self.text_to_video(prompt, duration, model, ratio)
        
        completed_task = self.wait_for_completion(
            task.task_id,
            progress_callback=progress_callback
        )
        
        if output_path and completed_task.output_url:
            return self.download_output(completed_task.output_url, output_path)
        
        return completed_task.output_url or ""


runway_service = RunwayService()
