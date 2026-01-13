"""
Generative Video Service
Comprehensive AI video generation using multiple Replicate models.

Features:
- B-roll generation (Wan 2.2/2.5, Veo 3.1)
- Background removal/replacement
- Lip sync
- Face swap
- Scene extension
- Video topic analysis for context-aware generation
"""

import os
import subprocess
import uuid
import time
import requests
import json
import replicate
from typing import Dict, Optional, Any, List, Tuple
from dataclasses import dataclass, field
from enum import Enum

from services.security_utils import safe_subprocess_run, run_ffmpeg


class GenerativeModel(Enum):
    WAN_21_T2V = "wavespeedai/wan-2.1-t2v-480p"
    WAN_21_I2V = "wavespeedai/wan-2.1-i2v-480p"
    WAN_21_T2V_720P = "wavespeedai/wan-2.1-t2v-720p"
    WAN_21_I2V_720P = "wavespeedai/wan-2.1-i2v-720p"
    REMBG = "lucataco/rembg"
    WAV2LIP = "devxpy/cog-wav2lip"
    FACE_SWAP = "codeplugtech/face-swap:278a81e7ebb22db98bcba54de985d22cc1abeead2754eb1f2af717247be69b34"


BROLL_STYLE_PROMPTS = {
    "cinematic": "cinematic footage, professional cinematography, dramatic lighting, 4K quality",
    "documentary": "documentary style footage, natural lighting, authentic, real-world",
    "news": "news broadcast style, professional, clear, informative visuals",
    "social_media": "trendy social media style, dynamic, eye-catching, vertical format friendly",
    "corporate": "professional corporate footage, clean, modern, business-appropriate",
    "artistic": "artistic cinematography, creative angles, stylized, visually striking",
    "vlog": "vlog style, personal, authentic, natural lighting, relatable",
    "nature": "nature documentary style, beautiful landscapes, wildlife, serene"
}

TOPIC_CATEGORIES = {
    "technology": ["tech", "software", "computer", "ai", "robot", "digital", "code", "programming", "startup", "innovation"],
    "business": ["business", "money", "finance", "investment", "entrepreneur", "startup", "market", "sales", "revenue"],
    "lifestyle": ["life", "travel", "food", "health", "fitness", "wellness", "fashion", "beauty", "home"],
    "entertainment": ["movie", "music", "game", "show", "celebrity", "entertainment", "comedy", "drama"],
    "education": ["learn", "teach", "school", "university", "study", "course", "education", "knowledge"],
    "sports": ["sport", "game", "team", "player", "win", "championship", "athlete", "fitness"],
    "news": ["news", "politics", "government", "economy", "world", "breaking", "update"],
    "science": ["science", "research", "study", "discovery", "experiment", "data", "analysis"]
}


@dataclass
class GenerationResult:
    success: bool
    output_path: Optional[str] = None
    duration: float = 0
    model_used: str = ""
    credits_used: float = 0
    error: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class TopicAnalysis:
    primary_topic: str
    keywords: List[str]
    suggested_broll: List[str]
    mood: str
    visual_style: str


class GenerativeVideoService:
    """
    Comprehensive generative video service using Replicate models.
    Supports B-roll generation, background replacement, lip sync, face swap, and more.
    """
    
    def __init__(self):
        self.replicate_token = os.environ.get('REPLICATE_API_TOKEN')
        self.anthropic_key = os.environ.get('AI_INTEGRATIONS_ANTHROPIC_API_KEY') or os.environ.get('ANTHROPIC_API_KEY')
        self.anthropic_base_url = os.environ.get('AI_INTEGRATIONS_ANTHROPIC_BASE_URL')
        self.output_dir = "static/generated_media"
        self.temp_dir = "/tmp/generative_video"
        os.makedirs(self.output_dir, exist_ok=True)
        os.makedirs(self.temp_dir, exist_ok=True)
    
    def extract_video_frames(self, video_path: str, count: int = 5) -> List[str]:
        """Extract key frames from video for visual analysis."""
        import cv2
        import base64
        
        if not os.path.exists(video_path):
            return []
        
        cap = cv2.VideoCapture(video_path)
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = cap.get(cv2.CAP_PROP_FPS) or 30
        duration = total_frames / fps
        
        if total_frames < count:
            count = max(1, total_frames)
        
        frame_indices = [int(i * total_frames / (count + 1)) for i in range(1, count + 1)]
        
        frames_b64 = []
        for idx in frame_indices:
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ret, frame = cap.read()
            if ret:
                frame = cv2.resize(frame, (512, 288))
                _, buffer = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 70])
                frames_b64.append(base64.b64encode(buffer).decode('utf-8'))
        
        cap.release()
        return frames_b64
    
    def analyze_video_visually(self, video_path: str, transcript: str = "", title: str = "") -> TopicAnalysis:
        """
        Actually WATCH the video - extract frames and analyze visually.
        Uses GPT-4 Vision to understand what's shown on screen.
        """
        openai_key = os.environ.get('OpenAI_API_Key') or os.environ.get('OPENAI_API_KEY')
        if not openai_key:
            print("[GenerativeVideoService] No OpenAI key for vision, falling back to transcript analysis")
            return self._fallback_topic_analysis(transcript, title)
        
        try:
            import openai
            client = openai.OpenAI(api_key=openai_key)
            
            frames_b64 = self.extract_video_frames(video_path, count=5)
            
            if not frames_b64:
                return self._fallback_topic_analysis(transcript, title)
            
            content = [{"type": "text", "text": "I'm going to show you frames from a video. Look at what's actually shown - the people, setting, objects, screens, activities. Then suggest B-roll that would match."}]
            
            for frame in frames_b64:
                content.append({
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:image/jpeg;base64,{frame}",
                        "detail": "low"
                    }
                })
            
            prompt_text = f"""Based on what you SEE in these video frames (not just words), provide:

1. What's visually shown (people, setting, objects, screens, activities)
2. Primary topic category (technology, business, lifestyle, entertainment, education, sports, news, science, other)
3. 5 specific B-roll suggestions that would MATCH what's visually shown
4. Overall visual mood
5. Recommended visual style

Title: {title}
Transcript (secondary): {transcript[:500] if transcript else 'N/A'}

Respond in JSON format only:
{{"visual_description": "...", "primary_topic": "...", "keywords": [...], "suggested_broll": [...], "mood": "...", "visual_style": "..."}}"""
            
            content.append({"type": "text", "text": prompt_text})
            
            response = client.chat.completions.create(
                model="gpt-4o",
                max_tokens=700,
                messages=[{"role": "user", "content": content}]
            )
            
            result_text = response.choices[0].message.content
            if "```json" in result_text:
                result_text = result_text.split("```json")[1].split("```")[0]
            elif "```" in result_text:
                result_text = result_text.split("```")[1].split("```")[0]
            
            result = json.loads(result_text.strip())
            print(f"[GenerativeVideoService] Visual analysis: {result.get('visual_description', 'N/A')}")
            
            return TopicAnalysis(
                primary_topic=result.get("primary_topic", "general"),
                keywords=result.get("keywords", []),
                suggested_broll=result.get("suggested_broll", []),
                mood=result.get("mood", "neutral"),
                visual_style=result.get("visual_style", "cinematic")
            )
        except Exception as e:
            print(f"[GenerativeVideoService] Visual analysis failed: {e}")
            return self._fallback_topic_analysis(transcript, title)
    
    def analyze_video_topic(self, transcript: str, title: str = "", video_path: str = "") -> TopicAnalysis:
        """
        Analyze video topic - uses visual analysis if video_path provided.
        Falls back to transcript analysis if no video.
        """
        if video_path and os.path.exists(video_path):
            return self.analyze_video_visually(video_path, transcript, title)
        
        if not self.anthropic_key:
            return self._fallback_topic_analysis(transcript, title)
        
        try:
            import anthropic
            if self.anthropic_base_url:
                client = anthropic.Anthropic(api_key=self.anthropic_key, base_url=self.anthropic_base_url)
            else:
                client = anthropic.Anthropic(api_key=self.anthropic_key)
            
            prompt = f"""Analyze this video transcript and provide:
1. Primary topic category (technology, business, lifestyle, entertainment, education, sports, news, science, other)
2. 5-10 key keywords/themes
3. 5 specific B-roll video suggestions that would complement this content
4. Overall mood (energetic, calm, dramatic, educational, inspiring, funny, serious)
5. Recommended visual style (cinematic, documentary, social_media, corporate, artistic, vlog)

Title: {title}
Transcript excerpt: {transcript[:2000]}

Respond in JSON format:
{{"primary_topic": "...", "keywords": [...], "suggested_broll": [...], "mood": "...", "visual_style": "..."}}"""
            
            response = client.messages.create(
                model="claude-3-5-sonnet-20241022",
                max_tokens=500,
                messages=[{"role": "user", "content": prompt}]
            )
            
            result = json.loads(response.content[0].text)
            return TopicAnalysis(
                primary_topic=result.get("primary_topic", "general"),
                keywords=result.get("keywords", []),
                suggested_broll=result.get("suggested_broll", []),
                mood=result.get("mood", "neutral"),
                visual_style=result.get("visual_style", "cinematic")
            )
        except Exception as e:
            print(f"[GenerativeVideoService] Claude analysis failed: {e}")
            return self._fallback_topic_analysis(transcript, title)
    
    def _fallback_topic_analysis(self, transcript: str, title: str = "") -> TopicAnalysis:
        """Simple keyword-based topic analysis fallback."""
        text = f"{title} {transcript}".lower()
        
        detected_topic = "general"
        for topic, keywords in TOPIC_CATEGORIES.items():
            if any(kw in text for kw in keywords):
                detected_topic = topic
                break
        
        words = text.split()
        common_words = {"the", "a", "an", "is", "are", "was", "were", "be", "been", "being", 
                       "have", "has", "had", "do", "does", "did", "will", "would", "could",
                       "should", "may", "might", "must", "shall", "can", "and", "or", "but",
                       "if", "then", "else", "when", "where", "why", "how", "all", "each",
                       "every", "both", "few", "more", "most", "other", "some", "such", "no",
                       "nor", "not", "only", "own", "same", "so", "than", "too", "very", "to",
                       "of", "in", "for", "on", "with", "at", "by", "from", "up", "about",
                       "into", "over", "after", "i", "you", "he", "she", "it", "we", "they",
                       "what", "which", "who", "this", "that", "these", "those", "am", "as"}
        
        keywords = [w for w in set(words) if len(w) > 3 and w not in common_words][:10]
        
        return TopicAnalysis(
            primary_topic=detected_topic,
            keywords=keywords,
            suggested_broll=[
                f"{detected_topic} related footage",
                "establishing shots",
                "people interacting",
                "close-up details",
                "motion graphics"
            ],
            mood="neutral",
            visual_style="cinematic"
        )
    
    def generate_broll(
        self,
        prompt: str,
        duration: float = 5.0,
        style: str = "cinematic",
        model: str = "wan22",
        resolution: str = "480p",
        topic_context: Optional[TopicAnalysis] = None,
        progress_callback: Optional[callable] = None
    ) -> GenerationResult:
        """
        Generate B-roll footage from a text prompt.
        
        Args:
            prompt: Description of desired B-roll
            duration: Target duration in seconds (3-8s depending on model)
            style: Visual style preset
            model: Model to use (wan22, wan25, veo31, kling)
            resolution: Output resolution
            topic_context: Optional topic analysis for enhanced prompts
            progress_callback: Optional callback(percent, status) for progress updates
        
        Returns:
            GenerationResult with video path
        """
        if not self.replicate_token:
            return GenerationResult(success=False, error="Replicate API token not configured")
        
        style_enhancement = BROLL_STYLE_PROMPTS.get(style, BROLL_STYLE_PROMPTS["cinematic"])
        
        enhanced_prompt = f"{prompt}, {style_enhancement}"
        if topic_context:
            context_keywords = ", ".join(topic_context.keywords[:3])
            enhanced_prompt = f"{prompt} related to {context_keywords}, {style_enhancement}"
        
        model_map = {
            "wan21": GenerativeModel.WAN_21_T2V.value,
            "wan21_720p": GenerativeModel.WAN_21_T2V_720P.value,
            "wan22": GenerativeModel.WAN_21_T2V.value,  # Fallback to wan21
            "wan25": GenerativeModel.WAN_21_T2V.value,  # Fallback to wan21
            "veo31": GenerativeModel.WAN_21_T2V.value,  # Fallback to wan21
            "kling": GenerativeModel.WAN_21_T2V.value   # Fallback to wan21
        }
        
        selected_model = model_map.get(model, GenerativeModel.WAN_21_T2V.value)
        
        try:
            print(f"[GenerativeVideoService] Generating B-roll with {selected_model}")
            print(f"[GenerativeVideoService] Prompt: {enhanced_prompt[:100]}...")
            
            output = self._run_replicate(
                selected_model,
                {
                    "prompt": enhanced_prompt,
                    "duration": min(duration, 8),
                    "num_frames": int(duration * 24)
                },
                progress_callback=progress_callback
            )
            
            if not output:
                return GenerationResult(success=False, error="Generation failed - no output")
            
            output_filename = f"broll_{uuid.uuid4().hex[:8]}.mp4"
            output_path = os.path.join(self.output_dir, output_filename)
            
            self._download_video(output, output_path)
            
            if os.path.exists(output_path):
                return GenerationResult(
                    success=True,
                    output_path=output_path,
                    duration=duration,
                    model_used=selected_model,
                    metadata={"prompt": prompt, "style": style}
                )
            else:
                return GenerationResult(success=False, error="Failed to download generated video")
                
        except Exception as e:
            print(f"[GenerativeVideoService] B-roll generation error: {e}")
            return GenerationResult(success=False, error=str(e))
    
    def generate_from_image(
        self,
        image_path: str,
        prompt: str = "",
        duration: float = 5.0,
        model: str = "wan22"
    ) -> GenerationResult:
        """
        Generate video from a reference image (image-to-video).
        
        Args:
            image_path: Path to reference image
            prompt: Motion/action description
            duration: Target duration
            model: Model to use
        
        Returns:
            GenerationResult with video path
        """
        if not self.replicate_token:
            return GenerationResult(success=False, error="Replicate API token not configured")
        
        if not os.path.exists(image_path):
            return GenerationResult(success=False, error="Image file not found")
        
        model_map = {
            "wan22": GenerativeModel.WAN_22_I2V.value,
            "kling": GenerativeModel.KLING_21_I2V.value
        }
        
        selected_model = model_map.get(model, GenerativeModel.WAN_22_I2V.value)
        
        try:
            with open(image_path, "rb") as f:
                import base64
                image_data = base64.b64encode(f.read()).decode("utf-8")
                image_uri = f"data:image/png;base64,{image_data}"
            
            output = self._run_replicate(
                selected_model,
                {
                    "image": image_uri,
                    "prompt": prompt or "gentle camera movement, cinematic",
                    "duration": min(duration, 5)
                }
            )
            
            if not output:
                return GenerationResult(success=False, error="Generation failed")
            
            output_filename = f"i2v_{uuid.uuid4().hex[:8]}.mp4"
            output_path = os.path.join(self.output_dir, output_filename)
            
            self._download_video(output, output_path)
            
            if os.path.exists(output_path):
                return GenerationResult(
                    success=True,
                    output_path=output_path,
                    duration=duration,
                    model_used=selected_model
                )
            else:
                return GenerationResult(success=False, error="Failed to download video")
                
        except Exception as e:
            return GenerationResult(success=False, error=str(e))
    
    def remove_background(
        self,
        video_path: str,
        new_background: Optional[str] = None,
        background_color: str = "#00FF00",
        progress_callback: Optional[callable] = None
    ) -> GenerationResult:
        """
        Remove background from video, optionally replace with new background.
        
        Args:
            video_path: Source video path
            new_background: Optional path to background video/image
            background_color: Fallback solid color if no background provided
            progress_callback: Optional callback(percent, status) for progress updates
        
        Returns:
            GenerationResult with processed video path
        """
        if not os.path.exists(video_path):
            return GenerationResult(success=False, error="Video file not found")
        
        try:
            frames_dir = os.path.join(self.temp_dir, f"frames_{uuid.uuid4().hex[:8]}")
            masked_dir = os.path.join(self.temp_dir, f"masked_{uuid.uuid4().hex[:8]}")
            os.makedirs(frames_dir, exist_ok=True)
            os.makedirs(masked_dir, exist_ok=True)
            
            run_ffmpeg([
                "ffmpeg", "-y", "-i", video_path,
                "-vf", "fps=24",
                f"{frames_dir}/frame_%04d.png"
            ], timeout=120, context="extract_frames_rembg")
            
            frames = sorted([f for f in os.listdir(frames_dir) if f.endswith('.png')])
            frames_to_process = frames[:60]
            total_frames = len(frames_to_process)
            
            from rembg import remove, new_session
            from PIL import Image
            import gc
            
            session = new_session("u2net_human_seg")
            
            for i, frame_file in enumerate(frames_to_process):
                frame_path = os.path.join(frames_dir, frame_file)
                output_frame = os.path.join(masked_dir, frame_file)
                
                if progress_callback and total_frames > 0:
                    progress = int(10 + (i / total_frames) * 80)
                    progress_callback(progress, f"Processing frame {i+1}/{total_frames}")
                
                try:
                    input_img = Image.open(frame_path)
                    if input_img.width > 1920:
                        ratio = 1920 / input_img.width
                        new_size = (1920, int(input_img.height * ratio))
                        input_img = input_img.resize(new_size, Image.LANCZOS)
                    
                    output_img = remove(input_img, session=session, alpha_matting=False)
                    output_img.save(output_frame, "PNG")
                    
                    del input_img, output_img
                    if i % 10 == 0:
                        gc.collect()
                except Exception as e:
                    print(f"[GenerativeVideoService] Frame {i+1} failed: {e}")
            
            del session
            gc.collect()
            
            output_filename = f"nobg_{uuid.uuid4().hex[:8]}.mp4"
            output_path = os.path.join(self.output_dir, output_filename)
            
            masked_frames = sorted([f for f in os.listdir(masked_dir) if f.endswith('.png')])
            if not masked_frames:
                return GenerationResult(success=False, error="No frames were processed - background removal failed")
            
            first_frame = os.path.join(masked_dir, masked_frames[0])
            from PIL import Image
            with Image.open(first_frame) as img:
                frame_width, frame_height = img.size
            
            if new_background:
                ffmpeg_result = run_ffmpeg([
                    "ffmpeg", "-y",
                    "-stream_loop", "-1",
                    "-i", new_background,
                    "-framerate", "24",
                    "-f", "image2",
                    "-i", f"{masked_dir}/frame_%04d.png",
                    "-i", video_path,
                    "-filter_complex",
                    f"[0:v]scale={frame_width}:{frame_height}:force_original_aspect_ratio=increase,"
                    f"crop={frame_width}:{frame_height},format=rgba,setsar=1[bg];"
                    f"[1:v]format=rgba[fg];"
                    f"[bg][fg]overlay=format=auto:shortest=1[vout]",
                    "-map", "[vout]",
                    "-map", "2:a?",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "192k",
                    "-shortest",
                    output_path
                ], timeout=180, context="composite_background")
                if ffmpeg_result.returncode != 0:
                    print(f"[GenerativeVideoService] FFmpeg composite error: {ffmpeg_result.stderr}")
            else:
                hex_color = background_color.lstrip('#')
                ffmpeg_result = run_ffmpeg([
                    "ffmpeg", "-y",
                    "-f", "lavfi",
                    "-i", f"color=c=0x{hex_color}:s={frame_width}x{frame_height}:r=24:d=10",
                    "-framerate", "24",
                    "-f", "image2",
                    "-i", f"{masked_dir}/frame_%04d.png",
                    "-i", video_path,
                    "-filter_complex",
                    f"[0:v]format=rgba[bg];"
                    f"[1:v]format=rgba[fg];"
                    f"[bg][fg]overlay=format=auto:shortest=1[vout]",
                    "-map", "[vout]",
                    "-map", "2:a?",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "192k",
                    "-shortest",
                    output_path
                ], timeout=180, context="composite_color_background")
                if ffmpeg_result.returncode != 0:
                    print(f"[GenerativeVideoService] FFmpeg color composite error: {ffmpeg_result.stderr}")
            
            import shutil
            shutil.rmtree(frames_dir, ignore_errors=True)
            shutil.rmtree(masked_dir, ignore_errors=True)
            
            if os.path.exists(output_path):
                return GenerationResult(
                    success=True,
                    output_path=output_path,
                    model_used="rembg",
                    metadata={"background_replaced": new_background is not None}
                )
            else:
                return GenerationResult(success=False, error="Background removal failed")
                
        except Exception as e:
            return GenerationResult(success=False, error=str(e))
    
    def apply_lip_sync(
        self,
        video_path: str,
        audio_path: str,
        progress_callback: Optional[callable] = None
    ) -> GenerationResult:
        """
        Apply lip sync to match video to new audio.
        
        Args:
            video_path: Source video with face
            audio_path: Target audio to sync lips to
            progress_callback: Optional callback(percent, status) for progress updates
        
        Returns:
            GenerationResult with synced video path
        """
        if not self.replicate_token:
            return GenerationResult(success=False, error="Replicate API token not configured")
        
        if not os.path.exists(video_path) or not os.path.exists(audio_path):
            return GenerationResult(success=False, error="Video or audio file not found")
        
        try:
            import base64
            
            with open(video_path, "rb") as f:
                video_data = base64.b64encode(f.read()).decode("utf-8")
                video_uri = f"data:video/mp4;base64,{video_data}"
            
            with open(audio_path, "rb") as f:
                audio_data = base64.b64encode(f.read()).decode("utf-8")
                audio_uri = f"data:audio/wav;base64,{audio_data}"
            
            output = self._run_replicate(
                GenerativeModel.WAV2LIP.value,
                {
                    "face": video_uri,
                    "audio": audio_uri,
                    "fps": 25,
                    "pads": "0 10 0 0",
                    "smooth": True,
                    "resize_factor": 1
                },
                progress_callback=progress_callback
            )
            
            if not output:
                return GenerationResult(success=False, error="Lip sync generation failed")
            
            output_filename = f"lipsync_{uuid.uuid4().hex[:8]}.mp4"
            output_path = os.path.join(self.output_dir, output_filename)
            
            self._download_video(output, output_path)
            
            if os.path.exists(output_path):
                return GenerationResult(
                    success=True,
                    output_path=output_path,
                    model_used="wav2lip"
                )
            else:
                return GenerationResult(success=False, error="Failed to download lip synced video")
                
        except Exception as e:
            return GenerationResult(success=False, error=str(e))
    
    def face_swap(
        self,
        source_video: str,
        target_face_image: str,
        progress_callback: Optional[callable] = None,
        force_replicate: bool = False
    ) -> GenerationResult:
        """
        Swap face in video with face from target image.
        
        Uses VModel API first (~15 sec, $0.03/sec) with Replicate fallback.
        
        Args:
            source_video: Video containing face to replace
            target_face_image: Image of face to swap in
            progress_callback: Optional callback(progress_percent, status) for progress updates
            force_replicate: Force using Replicate frame-by-frame (slower, for debugging)
        
        Returns:
            GenerationResult with face-swapped video
        """
        if not os.path.exists(source_video) or not os.path.exists(target_face_image):
            return GenerationResult(success=False, error="Video or face image not found")
        
        vmodel_token = os.environ.get('VMODEL_API_TOKEN')
        if vmodel_token and not force_replicate:
            result = self._face_swap_vmodel(source_video, target_face_image, progress_callback)
            if result.success:
                return result
            print(f"[GenerativeVideoService] VModel failed: {result.error}, falling back to Replicate")
        
        if not self.replicate_token:
            return GenerationResult(success=False, error="No API tokens configured for face swap")
        
        return self._face_swap_replicate(source_video, target_face_image, progress_callback)
    
    def _face_swap_vmodel(
        self,
        source_video: str,
        target_face_image: str,
        progress_callback: Optional[callable] = None
    ) -> GenerationResult:
        """Fast face swap using VModel API (~15 seconds for any video length)."""
        try:
            from services.vmodel_client import get_vmodel_client
            
            client = get_vmodel_client()
            print(f"[GenerativeVideoService] Using VModel for fast face swap")
            
            result = client.face_swap_video(
                video_path=source_video,
                face_image_path=target_face_image,
                progress_callback=progress_callback
            )
            
            if not result.success:
                return GenerationResult(success=False, error=result.error)
            
            output_filename = f"faceswap_vmodel_{uuid.uuid4().hex[:8]}.mp4"
            output_path = os.path.join(self.output_dir, output_filename)
            
            if progress_callback:
                progress_callback(95, "Downloading result...")
            
            self._download_video(result.video_url, output_path)
            
            if os.path.exists(output_path):
                print(f"[GenerativeVideoService] VModel face swap complete in {result.processing_time:.1f}s")
                return GenerationResult(
                    success=True,
                    output_path=output_path,
                    model_used="vmodel",
                    metadata={"processing_time": result.processing_time}
                )
            else:
                return GenerationResult(success=False, error="Failed to download VModel result")
                
        except Exception as e:
            print(f"[GenerativeVideoService] VModel error: {e}")
            return GenerationResult(success=False, error=str(e))
    
    def _face_swap_replicate(
        self,
        source_video: str,
        target_face_image: str,
        progress_callback: Optional[callable] = None
    ) -> GenerationResult:
        """Fallback face swap using Replicate frame-by-frame (slower but reliable)."""
        try:
            import base64
            
            workspace_temp = os.path.join(os.path.dirname(os.path.dirname(__file__)), "temp_processing")
            frames_dir = os.path.join(workspace_temp, f"swap_frames_{uuid.uuid4().hex[:8]}")
            swapped_dir = os.path.join(workspace_temp, f"swapped_{uuid.uuid4().hex[:8]}")
            os.makedirs(frames_dir, exist_ok=True)
            os.makedirs(swapped_dir, exist_ok=True)
            
            run_ffmpeg([
                "ffmpeg", "-y", "-i", source_video,
                "-vf", "fps=12",
                f"{frames_dir}/frame_%04d.jpg"
            ], timeout=120, context="extract_frames_faceswap")
            
            with open(target_face_image, "rb") as f:
                target_data = base64.b64encode(f.read()).decode("utf-8")
                ext = os.path.splitext(target_face_image)[1].lower()
                mime = "image/png" if ext == ".png" else "image/jpeg"
                target_uri = f"data:{mime};base64,{target_data}"
            
            frames = sorted([f for f in os.listdir(frames_dir) if f.endswith('.jpg')])
            frames_to_process = frames[:60]
            total_frames = len(frames_to_process)
            
            for i, frame_file in enumerate(frames_to_process):
                frame_path = os.path.join(frames_dir, frame_file)
                output_frame = os.path.join(swapped_dir, frame_file)
                
                if progress_callback and total_frames > 0:
                    progress = int(10 + (i / total_frames) * 80)
                    progress_callback(progress, f"Processing frame {i+1}/{total_frames}")
                
                with open(frame_path, "rb") as f:
                    source_data = base64.b64encode(f.read()).decode("utf-8")
                    source_uri = f"data:image/jpeg;base64,{source_data}"
                
                result = self._run_replicate(
                    GenerativeModel.FACE_SWAP.value,
                    {
                        "swap_image": target_uri,
                        "input_image": source_uri
                    }
                )
                
                if result:
                    self._download_image(result, output_frame.replace('.jpg', '.png'))
                else:
                    import shutil
                    shutil.copy(frame_path, output_frame.replace('.jpg', '.png'))
            
            output_filename = f"faceswap_{uuid.uuid4().hex[:8]}.mp4"
            output_path = os.path.join(self.output_dir, output_filename)
            
            run_ffmpeg([
                "ffmpeg", "-y",
                "-framerate", "12",
                "-i", f"{swapped_dir}/frame_%04d.png",
                "-i", source_video,
                "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-map", "0:v", "-map", "1:a?",
                "-shortest",
                output_path
            ], timeout=120, context="reassemble_faceswap")
            
            import shutil
            shutil.rmtree(frames_dir, ignore_errors=True)
            shutil.rmtree(swapped_dir, ignore_errors=True)
            
            if os.path.exists(output_path):
                return GenerationResult(
                    success=True,
                    output_path=output_path,
                    model_used="face_swap_replicate"
                )
            else:
                return GenerationResult(success=False, error="Face swap failed")
                
        except Exception as e:
            return GenerationResult(success=False, error=str(e))
    
    def extend_scene(
        self,
        video_path: str,
        direction: str = "forward",
        duration: float = 3.0,
        prompt: str = ""
    ) -> GenerationResult:
        """
        Extend a scene by generating continuation footage.
        
        Args:
            video_path: Source video to extend
            direction: Extension direction (forward, backward)
            duration: Duration to extend by
            prompt: Optional guidance for extension
        
        Returns:
            GenerationResult with extended video
        """
        if not os.path.exists(video_path):
            return GenerationResult(success=False, error="Video file not found")
        
        try:
            frame_path = os.path.join(self.temp_dir, f"extend_frame_{uuid.uuid4().hex[:8]}.png")
            
            if direction == "backward":
                run_ffmpeg([
                    "ffmpeg", "-y", "-i", video_path,
                    "-vf", "select=eq(n\\,0)",
                    "-vframes", "1",
                    frame_path
                ], timeout=30, context="extract_first_frame")
            else:
                result = run_ffmpeg([
                    "ffprobe", "-v", "error", "-select_streams", "v:0",
                    "-count_frames", "-show_entries", "stream=nb_read_frames",
                    "-of", "csv=p=0", video_path
                ], timeout=30, context="count_frames")
                
                try:
                    total_frames = int(result.stdout.strip())
                except:
                    total_frames = 100
                
                run_ffmpeg([
                    "ffmpeg", "-y", "-i", video_path,
                    "-vf", f"select=eq(n\\,{total_frames-1})",
                    "-vframes", "1",
                    frame_path
                ], timeout=30, context="extract_last_frame")
            
            if not os.path.exists(frame_path):
                return GenerationResult(success=False, error="Failed to extract frame for extension")
            
            extension_prompt = prompt or f"continue the scene smoothly, {direction} motion"
            result = self.generate_from_image(
                frame_path,
                prompt=extension_prompt,
                duration=duration,
                model="wan22"
            )
            
            if not result.success:
                return result
            
            output_filename = f"extended_{uuid.uuid4().hex[:8]}.mp4"
            output_path = os.path.join(self.output_dir, output_filename)
            
            if direction == "backward":
                concat_list = os.path.join(self.temp_dir, "concat.txt")
                with open(concat_list, "w") as f:
                    f.write(f"file '{result.output_path}'\n")
                    f.write(f"file '{video_path}'\n")
            else:
                concat_list = os.path.join(self.temp_dir, "concat.txt")
                with open(concat_list, "w") as f:
                    f.write(f"file '{video_path}'\n")
                    f.write(f"file '{result.output_path}'\n")
            
            run_ffmpeg([
                "ffmpeg", "-y", "-f", "concat", "-safe", "0",
                "-i", concat_list,
                "-c:v", "libx264", "-pix_fmt", "yuv420p",
                output_path
            ], timeout=120, context="concat_extension")
            
            os.remove(frame_path)
            os.remove(concat_list)
            
            if os.path.exists(output_path):
                return GenerationResult(
                    success=True,
                    output_path=output_path,
                    model_used="wan22",
                    metadata={"direction": direction, "extension_duration": duration}
                )
            else:
                return GenerationResult(success=False, error="Scene extension failed")
                
        except Exception as e:
            return GenerationResult(success=False, error=str(e))
    
    def generate_scene_match(
        self,
        transcript: str,
        title: str = "",
        count: int = 3,
        style: str = "cinematic",
        video_path: str = ""
    ) -> List[GenerationResult]:
        """
        WATCH the video, analyze what's shown, and generate matching B-roll.
        
        Args:
            transcript: Video transcript (secondary)
            title: Video title
            count: Number of B-roll clips to generate
            style: Visual style
            video_path: Path to video file for visual analysis (primary)
        
        Returns:
            List of GenerationResults with generated B-roll
        """
        topic_analysis = self.analyze_video_topic(transcript, title, video_path=video_path)
        print(f"[GenerativeVideoService] Topic: {topic_analysis.primary_topic}, B-roll suggestions: {topic_analysis.suggested_broll}")
        
        results = []
        
        for i, suggestion in enumerate(topic_analysis.suggested_broll[:count]):
            print(f"[GenerativeVideoService] Generating scene {i+1}/{count}: {suggestion}")
            
            result = self.generate_broll(
                prompt=suggestion,
                duration=5.0,
                style=topic_analysis.visual_style,
                model="wan22",
                topic_context=topic_analysis
            )
            
            results.append(result)
        
        return results
    
    def _run_replicate(
        self, 
        model: str, 
        inputs: Dict[str, Any], 
        progress_callback: Optional[callable] = None,
        user_id: Optional[str] = None,
        job_type: Optional[str] = None
    ) -> Optional[str]:
        """
        Run a Replicate model using official client and return output URL with progress streaming.
        
        If user_id is provided, uses ReplicateJobManager for persistent tracking and Socket.IO streaming.
        """
        job_manager = None
        job_id = None
        
        if user_id:
            try:
                from services.replicate_job_manager import get_replicate_job_manager
                job_manager = get_replicate_job_manager()
                
                job_id = job_manager.create_job(
                    user_id=user_id,
                    model=model,
                    job_type=job_type or 'replicate',
                    input_data=inputs
                )
                print(f"[Replicate] Created tracked job: {job_id}")
                
                output_url = job_manager.run_prediction(job_id, progress_callback)
                return output_url
                
            except Exception as e:
                print(f"[Replicate] Job manager error, falling back to direct API: {e}")
        
        try:
            if not self.replicate_token:
                print("[Replicate] ERROR: No API token configured")
                if progress_callback:
                    progress_callback(0, "error: No API token configured")
                return None
            
            os.environ["REPLICATE_API_TOKEN"] = self.replicate_token
            
            print(f"[Replicate] Creating prediction for model: {model}")
            print(f"[Replicate] Inputs: {list(inputs.keys())}")
            
            if progress_callback:
                progress_callback(5, "starting")
            
            start_time = time.time()
            last_progress = 5
            
            if ":" in model and len(model.split(":")[1]) > 20:
                version_hash = model.split(":")[1]
                prediction = replicate.predictions.create(
                    version=version_hash,
                    input=inputs
                )
            else:
                prediction = replicate.models.predictions.create(
                    model=model,
                    input=inputs
                )
            
            print(f"[Replicate] Prediction created: {prediction.id}")
            
            while prediction.status not in ["succeeded", "failed", "canceled"]:
                time.sleep(2)
                prediction.reload()
                elapsed = time.time() - start_time
                
                if prediction.status == "starting":
                    progress = min(10, 5 + int(elapsed / 3))
                elif prediction.status == "processing":
                    progress = min(90, 10 + int(elapsed / 2))
                else:
                    progress = last_progress
                
                if progress > last_progress and progress_callback:
                    last_progress = progress
                    progress_callback(progress, prediction.status)
                
                if elapsed > 360:
                    print("[Replicate] Prediction timed out after 6 minutes")
                    if progress_callback:
                        progress_callback(0, "timeout")
                    return None
            
            if prediction.status == "succeeded":
                if progress_callback:
                    progress_callback(95, "downloading")
                output = prediction.output
                if isinstance(output, list):
                    return output[0] if output else None
                return output
            elif prediction.status == "failed":
                error_msg = str(prediction.error) if prediction.error else "Unknown error"
                print(f"[Replicate] Prediction failed: {error_msg}")
                if progress_callback:
                    progress_callback(0, f"failed: {error_msg[:100]}")
                return None
            else:
                if progress_callback:
                    progress_callback(0, "canceled")
                return None
            
        except replicate.exceptions.ReplicateError as e:
            print(f"[Replicate] API Error: {e}")
            if progress_callback:
                progress_callback(0, f"API error: {str(e)[:100]}")
            return None
        except Exception as e:
            print(f"[Replicate] Error: {e}")
            if progress_callback:
                progress_callback(0, f"error: {str(e)[:100]}")
            return None
    
    def _download_video(self, url: str, output_path: str) -> bool:
        """Download video from URL."""
        try:
            response = requests.get(url, stream=True, timeout=120)
            response.raise_for_status()
            
            with open(output_path, "wb") as f:
                for chunk in response.iter_content(chunk_size=8192):
                    f.write(chunk)
            
            return True
        except Exception as e:
            print(f"[GenerativeVideoService] Download error: {e}")
            return False
    
    def _download_image(self, url: str, output_path: str) -> bool:
        """Download image from URL."""
        try:
            response = requests.get(url, timeout=60)
            response.raise_for_status()
            
            with open(output_path, "wb") as f:
                f.write(response.content)
            
            return True
        except Exception as e:
            print(f"[GenerativeVideoService] Image download error: {e}")
            return False
    
    def get_available_models(self) -> Dict[str, Dict[str, Any]]:
        """Get list of available generative models with descriptions."""
        return {
            "wan22": {
                "name": "Wan 2.2",
                "description": "Fast, cheap, open-source video generation",
                "types": ["text-to-video", "image-to-video"],
                "max_duration": 5,
                "resolution": "480p",
                "cost": "~$0.01-0.05"
            },
            "wan25": {
                "name": "Wan 2.5",
                "description": "Higher quality with audio support",
                "types": ["text-to-video", "image-to-video"],
                "max_duration": 10,
                "resolution": "720p-1080p",
                "cost": "~$0.05-0.15"
            },
            "veo31": {
                "name": "Google Veo 3.1",
                "description": "Cinema-grade with native audio",
                "types": ["text-to-video", "image-to-video"],
                "max_duration": 8,
                "resolution": "1080p",
                "cost": "~$0.20-0.50"
            },
            "kling": {
                "name": "Kling 2.1",
                "description": "Excellent dynamics and lip-sync",
                "types": ["text-to-video", "image-to-video"],
                "max_duration": 10,
                "resolution": "720p-1080p",
                "cost": "~$0.25-0.50"
            }
        }
    
    def get_available_styles(self) -> Dict[str, str]:
        """Get available B-roll style presets."""
        return BROLL_STYLE_PROMPTS.copy()


generative_video = GenerativeVideoService()
