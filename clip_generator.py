import os
import json
import subprocess
import tempfile
import cv2
import numpy as np
from openai import OpenAI
from typing import List, Dict, Optional, Tuple, Any
from dataclasses import dataclass, asdict
from functools import wraps
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from services.security_utils import run_ffmpeg


def with_timeout(timeout_seconds: int, default_return=None):
    """Decorator to add timeout to functions. Returns default_return on timeout."""
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            with ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(func, *args, **kwargs)
                try:
                    return future.result(timeout=timeout_seconds)
                except FuturesTimeoutError:
                    print(f"[Timeout] {func.__name__} timed out after {timeout_seconds}s")
                    return default_return
                except Exception as e:
                    print(f"[Error] {func.__name__} failed: {e}")
                    return default_return
        return wrapper
    return decorator

try:
    from pipeline_workers.perception_layer import PerceptionLayer, VideoPerception
    from pipeline_workers.filler_detector import FillerDetector, FillerAnalysis
    PERCEPTION_AVAILABLE = True
except ImportError:
    PERCEPTION_AVAILABLE = False
    PerceptionLayer = None
    VideoPerception = None
    FillerDetector = None
    FillerAnalysis = None

try:
    from pipeline_workers.face_tracker_mediapipe import MediaPipeFaceTracker
    MEDIAPIPE_AVAILABLE = True
except ImportError:
    MEDIAPIPE_AVAILABLE = False
    MediaPipeFaceTracker = None

@dataclass
class ClipSegment:
    start_time: float
    end_time: float
    text: str
    hook_score: float  # 0-99 viral probability (Opus-style, fused transcript+visual+trend)
    reason: str
    # Content-aware title and theme
    title: str = ""  # Descriptive title based on content (e.g., "The $100K Secret")
    theme: str = ""  # Topic category (e.g., "money tips", "motivation", "tutorial")
    hook_line: str = ""  # Opening hook line that grabs attention
    reasons: str = ""  # JSON array of performance reasons
    platform_fit: str = ""  # JSON object with platform scores {"shorts": 0.88, "reels": 0.84, "tiktok": 0.81}
    # Opus-style dimension scores (0.0-1.0)
    hook: float = 0.0
    flow: float = 0.0
    value: float = 0.0
    trend: float = 0.0
    hook_analysis: str = ""
    # Visual analysis scores (0.0-1.0) from GPT-4 Vision
    visual_engagement: float = 0.0  # Facial expressions, gestures, energy
    visual_quality: float = 0.0     # Production value, framing, lighting
    visual_dynamics: float = 0.0    # Scene changes, movement, graphics
    visual_score: float = 0.0       # Combined visual score (0.0-1.0)
    # Trend analysis (Phase 3) from trend_service
    trend_enhanced: float = 0.0     # Enhanced trend score after trend matching
    best_platform: str = ""         # Recommended platform (tiktok/reels/shorts)
    trend_matches: str = ""         # JSON string of matched trends
    trend_opportunities: str = ""   # Suggestions for better trend alignment

@dataclass
class TranscriptWord:
    word: str
    start: float
    end: float

class FaceTracker:
    def __init__(self, use_mediapipe: bool = True):
        self.use_mediapipe = use_mediapipe and MEDIAPIPE_AVAILABLE
        self.mediapipe_tracker = None
        
        if self.use_mediapipe:
            try:
                self.mediapipe_tracker = MediaPipeFaceTracker()
                print("[FaceTracker] Using MediaPipe face detection")
            except Exception as e:
                print(f"[FaceTracker] MediaPipe init failed, falling back to Haar: {e}")
                self.use_mediapipe = False
        
        self.face_cascade = cv2.CascadeClassifier(
            cv2.data.haarcascades + 'haarcascade_frontalface_default.xml'
        )
        self.profile_cascade = cv2.CascadeClassifier(
            cv2.data.haarcascades + 'haarcascade_profileface.xml'
        )
        
        self.motion_smoothing = 0.3
        self.last_crop_center = None
    
    def detect_faces(self, frame: np.ndarray) -> List[Tuple[int, int, int, int]]:
        if self.use_mediapipe and self.mediapipe_tracker:
            try:
                faces = self.mediapipe_tracker.detect_faces(frame, use_mesh=False)
                return [(f.x, f.y, f.width, f.height) for f in faces]
            except Exception:
                pass
        
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        faces = self.face_cascade.detectMultiScale(gray, 1.1, 4, minSize=(30, 30))
        if len(faces) == 0:
            faces = self.profile_cascade.detectMultiScale(gray, 1.1, 4, minSize=(30, 30))
        return list(faces)
    
    def get_face_center(self, faces: List[Tuple[int, int, int, int]], frame_width: int) -> Optional[int]:
        if len(faces) == 0:
            return None
        largest_face = max(faces, key=lambda f: f[2] * f[3])
        x, y, w, h = largest_face
        return x + w // 2
    
    def get_smart_crop_center(self, face_center_x: int, frame_width: int) -> int:
        safe_left = int(frame_width * 0.15)
        safe_right = int(frame_width * 0.85)
        
        target = max(safe_left, min(safe_right, face_center_x))
        
        if self.last_crop_center is not None:
            smoothed = int(
                self.last_crop_center * (1 - self.motion_smoothing) +
                target * self.motion_smoothing
            )
            self.last_crop_center = smoothed
            return smoothed
        else:
            self.last_crop_center = target
            return target
    
    @with_timeout(120, default_return=[])
    def analyze_video_faces(self, video_path: str, sample_interval: float = 0.5) -> List[Dict]:
        """Analyze faces in video with 2-minute timeout to prevent hanging."""
        self.last_crop_center = None
        
        if self.use_mediapipe and self.mediapipe_tracker:
            self.mediapipe_tracker.last_crop_center = None
            try:
                analyses = self.mediapipe_tracker.analyze_video(video_path, sample_interval)
                return [
                    {
                        'frame': a.frame_number,
                        'time': a.timestamp,
                        'center_x': a.primary_face_center[0] if a.primary_face_center else None,
                        'center_y': a.primary_face_center[1] if a.primary_face_center else None,
                        'faces': a.faces,
                        'face_count': a.face_count,
                        'motion': a.motion_vector,
                        'smart_crop_center': a.suggested_crop_center
                    }
                    for a in analyses
                ]
            except Exception as e:
                print(f"[FaceTracker] MediaPipe analysis failed: {e}")
        
        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            return []
        
        fps = cap.get(cv2.CAP_PROP_FPS)
        frame_interval = max(1, int(fps * sample_interval))
        frame_width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        frame_height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        
        face_positions = []
        frame_count = 0
        
        while True:
            ret, frame = cap.read()
            if not ret:
                break
            
            if frame_count % frame_interval == 0:
                faces = self.detect_faces(frame)
                center = self.get_face_center(faces, frame_width)
                smart_center = self.get_smart_crop_center(center, frame_width) if center else None
                face_bboxes = [{'x': int(f[0]), 'y': int(f[1]), 'w': int(f[2]), 'h': int(f[3])} for f in faces]
                face_positions.append({
                    'frame': frame_count,
                    'time': frame_count / fps,
                    'center_x': center,
                    'faces': face_bboxes,
                    'face_count': len(faces),
                    'frame_width': frame_width,
                    'frame_height': frame_height,
                    'smart_crop_center': smart_center
                })
            
            frame_count += 1
        
        cap.release()
        return face_positions
    
    @with_timeout(90, default_return=[])
    def get_reframe_keyframes(self, video_path: str, target_aspect: str = "9:16",
                               sample_interval: float = 0.5) -> List[Dict]:
        """Generate reframe keyframes with 90-second timeout."""
        self.last_crop_center = None
        
        if self.use_mediapipe and self.mediapipe_tracker:
            self.mediapipe_tracker.last_crop_center = None
            try:
                cap = cv2.VideoCapture(video_path)
                width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
                height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
                cap.release()
                
                analyses = self.mediapipe_tracker.analyze_video(video_path, sample_interval)
                return self.mediapipe_tracker.generate_reframe_keyframes(
                    analyses, width, height, target_aspect
                )
            except Exception as e:
                print(f"[FaceTracker] Keyframe generation failed: {e}")
        
        return []


class ClipGenerator:
    def __init__(self):
        api_key = os.environ.get('OpenAI_API_Key')
        if not api_key:
            raise ValueError("OpenAI_API_Key not found in environment variables")
        self.client = OpenAI(api_key=api_key)
        self.clips_dir = "clips"
        os.makedirs(self.clips_dir, exist_ok=True)
        self.face_tracker = FaceTracker()
        
        self.perception_layer = None
        self.filler_detector = None
        if PERCEPTION_AVAILABLE:
            try:
                self.perception_layer = PerceptionLayer()
                self.filler_detector = FillerDetector()
                print("[ClipGenerator] Multi-signal perception layer initialized")
            except Exception as e:
                print(f"[ClipGenerator] Perception layer init failed: {e}")
        
        self._video_perception_cache = {}
    
    def calculate_optimal_clip_count(self, video_duration_seconds: float, tier_limit: int = -1) -> int:
        """Calculate optimal number of clips based on video duration like Opus.pro.
        
        Heuristic: ~1 clip per 3 minutes of content, scaled by quality potential.
        - Under 5 min: 2-4 clips
        - 5-15 min: 4-8 clips  
        - 15-30 min: 6-12 clips
        - 30-60 min: 10-18 clips
        - 60+ min: 15-25 clips
        
        Returns the maximum clips to request from GPT-4o (it may return fewer).
        Tier limit is applied as a cap after generation, not before.
        """
        minutes = video_duration_seconds / 60
        
        if minutes < 5:
            target = max(2, int(minutes * 0.8))
            max_clips = 4
        elif minutes < 15:
            target = int(minutes * 0.6)
            max_clips = 8
        elif minutes < 30:
            target = int(minutes * 0.5)
            max_clips = 12
        elif minutes < 60:
            target = int(minutes * 0.4)
            max_clips = 18
        else:
            target = int(minutes * 0.35)
            max_clips = 25
        
        # Clamp to reasonable range
        optimal = max(3, min(target, max_clips))
        
        # If tier has a limit, use it as the cap (but still request optimal for quality)
        if tier_limit > 0:
            return min(optimal, tier_limit)
        
        return optimal
    
    def extract_audio(self, video_path: str) -> str:
        audio_path = tempfile.mktemp(suffix=".mp3")
        cmd = [
            "ffmpeg", "-i", video_path,
            "-vn", "-acodec", "libmp3lame", 
            "-b:a", "64k",
            "-ar", "16000",
            "-ac", "1",
            "-y", audio_path
        ]
        run_ffmpeg(cmd, timeout=120, context="extract_audio", check=True)
        
        if os.path.getsize(audio_path) > 24 * 1024 * 1024:
            compressed_path = tempfile.mktemp(suffix=".mp3")
            cmd = [
                "ffmpeg", "-i", audio_path,
                "-b:a", "32k",
                "-ar", "16000",
                "-ac", "1",
                "-y", compressed_path
            ]
            run_ffmpeg(cmd, timeout=120, context="compress_audio", check=True)
            os.remove(audio_path)
            return compressed_path
        
        return audio_path
    
    def extract_frames_for_clip(self, video_path: str, start_time: float, end_time: float, 
                                 num_frames: int = 3) -> List[str]:
        """Extract key frames from a video segment for visual analysis.
        
        Samples frames at: start (hook), middle (content), and end (conclusion).
        Returns list of base64-encoded JPEG images.
        """
        import base64
        
        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            return []
        
        fps = cap.get(cv2.CAP_PROP_FPS)
        duration = end_time - start_time
        
        # Sample at start, middle, and end of clip
        sample_times = [
            start_time + 0.5,  # Hook frame (first second)
            start_time + duration * 0.5,  # Middle frame
            end_time - 0.5  # Conclusion frame
        ]
        
        frames_base64 = []
        for t in sample_times[:num_frames]:
            frame_num = int(t * fps)
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_num)
            ret, frame = cap.read()
            
            if ret:
                # Resize for API efficiency (max 512px on longest side)
                h, w = frame.shape[:2]
                scale = min(512 / max(h, w), 1.0)
                if scale < 1.0:
                    frame = cv2.resize(frame, (int(w * scale), int(h * scale)))
                
                # Encode as JPEG base64
                _, buffer = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
                b64 = base64.b64encode(buffer).decode('utf-8')
                frames_base64.append(b64)
        
        cap.release()
        return frames_base64
    
    def analyze_visual_engagement(self, frames_base64: List[str], transcript_text: str) -> Dict:
        """Use GPT-4 Vision to analyze visual engagement of clip frames.
        
        Returns scores for:
        - visual_engagement: Facial expressions, gestures, energy level (0.0-1.0)
        - visual_quality: Production value, framing, lighting (0.0-1.0)
        - visual_dynamics: Scene changes, movement, graphics/text (0.0-1.0)
        """
        if not frames_base64:
            return {
                'visual_engagement': 0.5,
                'visual_quality': 0.5,
                'visual_dynamics': 0.5,
                'visual_notes': 'No frames available for analysis'
            }
        
        # Build vision message with frames
        content = [
            {
                "type": "text",
                "text": f"""Analyze these video frames for viral potential on TikTok/Reels/Shorts.

TRANSCRIPT CONTEXT: "{transcript_text[:500]}"

Score each dimension from 0.0 to 1.0:

**1. VISUAL ENGAGEMENT** - Speaker presence and energy
- Facial expressions (animated, emotive vs flat)
- Hand gestures and body language
- Eye contact with camera
- Overall energy and enthusiasm

**2. VISUAL QUALITY** - Production value
- Lighting quality (well-lit vs dark/harsh)
- Framing and composition
- Background aesthetics
- Overall professional appearance

**3. VISUAL DYNAMICS** - Motion and variety
- Movement in frame (pacing, gestures)
- Scene changes or cuts
- On-screen graphics, text, or effects
- Visual variety vs static shot

Return ONLY a JSON object:
{{"visual_engagement": 0.0-1.0, "visual_quality": 0.0-1.0, "visual_dynamics": 0.0-1.0, "visual_notes": "brief observation"}}"""
            }
        ]
        
        # Add frames as images
        for i, b64 in enumerate(frames_base64[:3]):
            content.append({
                "type": "image_url",
                "image_url": {
                    "url": f"data:image/jpeg;base64,{b64}",
                    "detail": "low"  # Use low detail for efficiency
                }
            })
        
        try:
            response = self.client.chat.completions.create(
                model="gpt-4o",
                messages=[{"role": "user", "content": content}],
                max_tokens=200,
                temperature=0.3
            )
            
            result_text = response.choices[0].message.content.strip()
            # Clean JSON response
            if result_text.startswith("```"):
                result_text = result_text.split("```")[1]
                if result_text.startswith("json"):
                    result_text = result_text[4:]
            result_text = result_text.strip()
            
            scores = json.loads(result_text)
            
            # Validate and clamp scores
            return {
                'visual_engagement': max(0.0, min(1.0, float(scores.get('visual_engagement', 0.5)))),
                'visual_quality': max(0.0, min(1.0, float(scores.get('visual_quality', 0.5)))),
                'visual_dynamics': max(0.0, min(1.0, float(scores.get('visual_dynamics', 0.5)))),
                'visual_notes': scores.get('visual_notes', '')
            }
        except Exception as e:
            print(f"Visual analysis failed: {e}")
            # Return neutral scores on failure with visual_notes
            return {
                'visual_engagement': 0.5,
                'visual_quality': 0.5,
                'visual_dynamics': 0.5,
                'visual_notes': 'Vision analysis unavailable'
            }
    
    def calculate_fused_viral_score(self, transcript_score: float, visual_score: float,
                                     transcript_weight: float = 0.7, visual_weight: float = 0.3) -> int:
        """Fuse transcript and visual scores into final 0-99 virality probability.
        
        Default weighting: 70% transcript, 30% visual
        - Transcript captures hook/flow/value/trend from content
        - Visual captures engagement/quality/dynamics from frames
        """
        fused = (transcript_score * transcript_weight) + (visual_score * visual_weight)
        return max(0, min(99, round(fused * 99)))
    
    def analyze_video_perception(self, video_path: str) -> Optional[Any]:
        """Run full perception layer analysis on video (cached)."""
        if not self.perception_layer:
            return None
        
        if video_path in self._video_perception_cache:
            return self._video_perception_cache[video_path]
        
        try:
            print(f"[Perception] Analyzing video: {video_path}")
            perception = self.perception_layer.analyze_video(video_path)
            self._video_perception_cache[video_path] = perception
            print(f"[Perception] Analysis complete - {len(perception.segment_perceptions)} segments")
            return perception
        except Exception as e:
            print(f"[Perception] Analysis failed: {e}")
            return None
    
    def enhance_clip_with_perception(self, clip: ClipSegment, video_path: str, 
                                      perception: Optional[Any] = None) -> ClipSegment:
        """Enhance clip scoring with multi-signal perception data.
        
        Opus-style multi-signal fusion:
        - Hook (28%): Transcript-based hook strength  
        - Payoff (18%): Content value and resolution
        - Clarity (14%): Speech density, no filler
        - Visual Change (14%): Scene dynamism
        - Emotion (10%): Audio energy peaks
        - Subtitle Readability (8%): Speech pacing
        - Visual Continuity (8%): Scene stability
        """
        if not perception or not self.perception_layer:
            return clip
        
        try:
            clip_perception = self.perception_layer.get_perception_for_clip(
                perception, clip.start_time, clip.end_time
            )
            
            signals = clip_perception.get('signals', {})
            
            hook_score = clip.hook
            payoff_score = clip.value
            clarity_score = signals.get('speech_density', 0.5) * (1 - signals.get('silence_ratio', 0))
            visual_change_score = signals.get('scene_dynamism', 0.5)
            emotion_score = signals.get('peak_intensity', 0.5) * signals.get('audio_energy', 0.5)
            readability_score = min(1.0, signals.get('speech_density', 0.5) * 1.2)
            continuity_score = 1.0 - min(0.5, signals.get('scene_dynamism', 0.5) * 0.5)
            
            fused_score = (
                hook_score * 0.28 +
                payoff_score * 0.18 +
                clarity_score * 0.14 +
                visual_change_score * 0.14 +
                emotion_score * 0.10 +
                readability_score * 0.08 +
                continuity_score * 0.08
            )
            
            perception_boost = clip_perception.get('perception_score', 0.5) - 0.5
            fused_score = max(0.0, min(1.0, fused_score + perception_boost * 0.1))
            
            new_hook_score = max(0, min(99, round(fused_score * 99)))
            
            clip.hook_score = new_hook_score
            
            if clip_perception.get('is_silence_heavy', False):
                clip.reason = clip.reason + " [Note: Contains pauses]"
            
            if len(clip_perception.get('high_energy_moments', [])) > 2:
                clip.reason = clip.reason + " [High energy]"
            
            return clip
            
        except Exception as e:
            print(f"[Perception] Clip enhancement failed: {e}")
            return clip
    
    def detect_filler_words(self, words: List[Dict]) -> Optional[Any]:
        """Detect filler words in transcript for removal suggestions."""
        if not self.filler_detector:
            return None
        
        try:
            return self.filler_detector.analyze_transcript(words)
        except Exception as e:
            print(f"[FillerDetector] Analysis failed: {e}")
            return None
    
    SUPPORTED_LANGUAGES = {
        'auto': None,
        'en': 'English',
        'es': 'Spanish',
        'fr': 'French',
        'de': 'German',
        'it': 'Italian',
        'pt': 'Portuguese',
        'nl': 'Dutch',
        'pl': 'Polish',
        'ru': 'Russian',
        'ja': 'Japanese',
        'ko': 'Korean',
        'zh': 'Chinese',
        'ar': 'Arabic',
        'hi': 'Hindi',
        'tr': 'Turkish',
        'vi': 'Vietnamese',
        'th': 'Thai',
        'id': 'Indonesian',
        'sv': 'Swedish',
        'da': 'Danish',
        'no': 'Norwegian',
        'fi': 'Finnish'
    }
    
    def transcribe_video(self, video_path: str, language: str = 'auto') -> Dict:
        audio_path = None
        try:
            audio_path = self.extract_audio(video_path)
            
            transcription_params = {
                "model": "whisper-1",
                "file": open(audio_path, "rb"),
                "response_format": "verbose_json",
                "timestamp_granularities": ["word", "segment"]
            }
            
            if language and language != 'auto' and language in self.SUPPORTED_LANGUAGES:
                transcription_params["language"] = language
            
            transcript = self.client.audio.transcriptions.create(**transcription_params)
            transcription_params["file"].close()
            
            detected_language = getattr(transcript, 'language', language if language != 'auto' else 'en')
            
            return {
                "text": transcript.text,
                "language": detected_language,
                "segments": [
                    {
                        "start": seg.start,
                        "end": seg.end,
                        "text": seg.text
                    }
                    for seg in (transcript.segments or [])
                ],
                "words": [
                    {
                        "word": w.word,
                        "start": w.start,
                        "end": w.end
                    }
                    for w in (transcript.words or [])
                ],
                "duration": transcript.duration
            }
        finally:
            if audio_path and os.path.exists(audio_path):
                os.remove(audio_path)
    
    def identify_viral_moments(self, transcript: Dict, num_clips: int = 10, 
                                min_duration: int = 30, max_duration: int = 60) -> List[ClipSegment]:
        """Identify viral moments using Opus.pro's Hook/Flow/Value/Trend model.
        
        num_clips is a MAXIMUM - GPT finds as many quality clips as exist.
        Uses normalized 0-1 scores converted to 0-99 virality probability.
        """
        segments_text = "\n".join([
            f"[{seg['start']:.1f}s - {seg['end']:.1f}s]: {seg['text']}"
            for seg in transcript.get('segments', [])
        ])
        
        print(f"[DEBUG] Identifying viral moments from {len(transcript.get('segments', []))} segments")
        print(f"[DEBUG] Total transcript duration: {transcript.get('duration', 0):.1f}s")
        print(f"[DEBUG] Min duration: {min_duration}s, Max duration: {max_duration}s")
        print(f"[DEBUG] First 500 chars of segments_text: {segments_text[:500] if segments_text else 'EMPTY'}")
        
        prompt = f"""You are an expert viral content grader for TikTok, Reels, and YouTube Shorts.
Analyze this transcript and identify the BEST viral clip opportunities.

TRANSCRIPT:
{segments_text}

## YOUR TASK:
Find UP TO {num_clips} viral-worthy clips. Return FEWER if quality doesn't support more.
Only include clips with genuine viral potential (overall score > 0.6).

## OPUS-STYLE VIRALITY SCORING (4 dimensions, each 0.0 to 1.0):

**1. HOOK (35% weight)** - Does the intro grab attention?
Score 0.0-1.0 based on:
- Pattern interrupt in first 3 seconds (unexpected statement, question, bold claim)
- Curiosity gap that creates "I need to know more" feeling
- Direct connection to the main topic/value proposition
- Examples of strong hooks: "I made $100K doing...", "Nobody talks about this but...", "Here's what they don't want you to know..."

**2. FLOW (25% weight)** - Does it move logically and end satisfyingly?
Score 0.0-1.0 based on:
- Logical progression from start to finish
- Clear transitions between ideas
- Satisfying conclusion or payoff
- No awkward cuts or incomplete thoughts
- Self-contained (makes sense without context)

**3. VALUE (25% weight)** - Does it deliver something worth watching?
Score 0.0-1.0 based on:
- Teaches something useful OR hits strong emotions
- Feels personally relevant and relatable ("that's so me" reaction)
- Has clear takeaway or memorable moment
- Would someone save this or share with a friend?

**4. TREND (15% weight)** - Does it align with current interests?
Score 0.0-1.0 based on:
- Topic relevance to current platform trends
- Format fits short-form video best practices
- Appeals to broad audience or passionate niche
- Timely or evergreen content that performs well

## CLIP REQUIREMENTS:
- Duration: {min_duration}-{max_duration} seconds (MANDATORY)
- Strong hook in first 3 seconds - NO slow buildups
- Complete thought/story arc - fully self-contained
- NO overlapping clips - each moment used only once
- Minimum 10 seconds gap between clips
- Quality over quantity - skip mediocre moments

## OUTPUT FORMAT:
Return a JSON array. Each clip object must have:
- start_time: float (seconds)
- end_time: float (seconds) 
- text: string (transcript excerpt for this clip)
- title: string (REQUIRED: catchy, descriptive title 4-9 words, no generic words like "clip", e.g., "The $100K Side Hustle Secret", "Why Nobody Talks About This")
- theme: string (REQUIRED: topic category, e.g., "money tips", "motivation", "tutorial", "behind the scenes", "hot take")
- hook_line: string (REQUIRED: the exact opening line that hooks viewers, first 1-2 sentences)
- reasons: array of strings (REQUIRED: 3-5 specific reasons why this clip will perform well, e.g., ["Strong hook with curiosity gap", "Clear payoff within 30s", "High emotional energy"])
- platform_fit: object (REQUIRED: {"shorts": 0.0-1.0, "reels": 0.0-1.0, "tiktok": 0.0-1.0} scores for each platform)
- hook: float (0.0-1.0)
- flow: float (0.0-1.0)
- value: float (0.0-1.0)
- trend: float (0.0-1.0)
- hook_analysis: string (1-2 sentences explaining the hook strength)
- reason: string (one-line summary of why this clip will perform well)

Return ONLY the JSON array, no markdown or explanation."""

        response = self.client.chat.completions.create(
            model="gpt-4o",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.7
        )
        
        response_text = response.choices[0].message.content.strip()
        if response_text.startswith("```"):
            response_text = response_text.split("```")[1]
            if response_text.startswith("json"):
                response_text = response_text[4:]
        response_text = response_text.strip()
        
        clips_data = json.loads(response_text)
        
        print(f"[VIRAL-DEBUG] GPT-4o found {len(clips_data)} viral clips")
        for i, c in enumerate(clips_data):
            dur = c.get('end_time', 0) - c.get('start_time', 0)
            print(f"[VIRAL-DEBUG] Clip {i+1}: {c.get('start_time', 0):.1f}s - {c.get('end_time', 0):.1f}s ({dur:.0f}s), hook={c.get('hook', 0):.2f}")
        
        validated_clips = []
        video_duration = transcript.get('duration', 0)
        
        for clip in clips_data:
            start = clip['start_time']
            end = clip['end_time']
            duration = end - start
            
            if duration < min_duration:
                print(f"[VIRAL-DEBUG] Expanding clip from {duration:.0f}s to {min_duration}s")
                extra_needed = min_duration - duration
                half_extra = extra_needed / 2
                new_start = max(0, start - half_extra)
                new_end = min(video_duration, end + half_extra) if video_duration else end + half_extra
                
                if new_end - new_start < min_duration:
                    if new_start == 0:
                        new_end = min(video_duration, min_duration) if video_duration else min_duration
                    else:
                        new_start = max(0, new_end - min_duration)
                
                start = new_start
                end = new_end
            
            if duration > max_duration:
                end = start + max_duration
            
            # Validate all 4 Opus-style dimension scores are present
            required_dims = ['hook', 'flow', 'value', 'trend']
            missing_dims = [d for d in required_dims if d not in clip or clip[d] is None]
            if missing_dims:
                print(f"Skipping clip: missing dimension scores: {missing_dims}")
                continue
            
            # Parse and validate scores (0.0-1.0)
            try:
                hook_val = float(clip['hook'])
                flow_val = float(clip['flow'])
                value_val = float(clip['value'])
                trend_val = float(clip['trend'])
            except (TypeError, ValueError) as e:
                print(f"Skipping clip: invalid score format: {e}")
                continue
            
            # Validate 0-1 range
            scores = {'hook': hook_val, 'flow': flow_val, 'value': value_val, 'trend': trend_val}
            invalid = [k for k, v in scores.items() if not (0.0 <= v <= 1.0)]
            if invalid:
                print(f"Skipping clip: scores out of 0-1 range: {invalid}")
                continue
            
            # Calculate weighted virality score (Opus weights: 35/25/25/15)
            weighted_score = (
                hook_val * 0.35 +
                flow_val * 0.25 +
                value_val * 0.25 +
                trend_val * 0.15
            )
            
            # Convert to 0-99 virality probability
            viral_probability = round(weighted_score * 99)
            
            hook_analysis = clip.get('hook_analysis', '')
            clip_title = clip.get('title', '')
            clip_theme = clip.get('theme', 'general')
            hook_line = clip.get('hook_line', '')
            
            reasons_data = clip.get('reasons', [])
            if isinstance(reasons_data, list):
                reasons_json = json.dumps(reasons_data)
            else:
                reasons_json = json.dumps([reasons_data]) if reasons_data else '[]'
            
            platform_fit_data = clip.get('platform_fit', {'shorts': 0.8, 'reels': 0.8, 'tiktok': 0.8})
            if isinstance(platform_fit_data, dict):
                platform_fit_json = json.dumps(platform_fit_data)
            else:
                platform_fit_json = json.dumps({'shorts': 0.8, 'reels': 0.8, 'tiktok': 0.8})
            
            if not clip_title or clip_title.lower().startswith('clip '):
                words = clip['text'].split()[:10]
                if len(words) >= 4:
                    clip_title = ' '.join(words[:6]).rstrip('.,!?') + '...'
                else:
                    clip_title = f"Viral Moment #{len(validated_clips) + 1}"
            
            validated_clips.append(ClipSegment(
                start_time=start,
                end_time=end,
                text=clip['text'],
                hook_score=viral_probability,
                reason=clip.get('reason', ''),
                title=clip_title,
                theme=clip_theme,
                hook_line=hook_line,
                reasons=reasons_json,
                platform_fit=platform_fit_json,
                hook=hook_val,
                flow=flow_val,
                value=value_val,
                trend=trend_val,
                hook_analysis=hook_analysis
            ))
        
        return validated_clips
    
    def search_moments_by_topic(self, transcript: Dict, topic: str, num_clips: int = 5,
                                  min_duration: int = 30, max_duration: int = 60) -> List[ClipSegment]:
        """Search for moments about a specific topic using Hook/Flow/Value/Trend model."""
        segments_text = "\n".join([
            f"[{seg['start']:.1f}s - {seg['end']:.1f}s]: {seg['text']}"
            for seg in transcript.get('segments', [])
        ])
        
        prompt = f"""You are an expert at finding viral-worthy content about specific topics.
Find the BEST moments in this transcript about: "{topic}"

TRANSCRIPT:
{segments_text}

## YOUR TASK:
Find up to {num_clips} segments that discuss "{topic}" AND have viral potential.
Only include segments that genuinely relate to the topic.
Return [] if no relevant moments found.

## OPUS-STYLE SCORING (0.0 to 1.0 each):
- hook: Does it grab attention? Strong opener about "{topic}"?
- flow: Logical progression with satisfying conclusion?
- value: Teaches something or creates emotional impact about "{topic}"?
- trend: Topic relevance and short-form format fit?

## REQUIREMENTS:
- Duration: {min_duration}-{max_duration} seconds (MANDATORY)
- Must genuinely discuss "{topic}"
- Self-contained clips that make sense alone
- No overlapping clips

## OUTPUT FORMAT:
JSON array with each clip having:
- start_time: float (seconds)
- end_time: float (seconds)
- text: string (transcript excerpt)
- hook: float (0.0-1.0)
- flow: float (0.0-1.0)
- value: float (0.0-1.0)
- trend: float (0.0-1.0)
- hook_analysis: string (brief explanation)
- reason: string (why this relates to "{topic}" and will perform well)

Return ONLY the JSON array, no markdown."""

        response = self.client.chat.completions.create(
            model="gpt-4o",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.5
        )
        
        response_text = response.choices[0].message.content.strip()
        if response_text.startswith("```"):
            response_text = response_text.split("```")[1]
            if response_text.startswith("json"):
                response_text = response_text[4:]
        response_text = response_text.strip()
        
        clips_data = json.loads(response_text)
        
        validated_clips = []
        video_duration = transcript.get('duration', 0)
        
        for clip in clips_data:
            start = clip['start_time']
            end = clip['end_time']
            duration = end - start
            
            if duration < min_duration:
                extra_needed = min_duration - duration
                half_extra = extra_needed / 2
                new_start = max(0, start - half_extra)
                new_end = min(video_duration, end + half_extra) if video_duration else end + half_extra
                
                if new_end - new_start < min_duration:
                    if new_start == 0:
                        new_end = min(video_duration, min_duration) if video_duration else min_duration
                    else:
                        new_start = max(0, new_end - min_duration)
                
                start = new_start
                end = new_end
            
            if duration > max_duration:
                end = start + max_duration
            
            # Validate all 4 Opus-style dimension scores are present
            required_dims = ['hook', 'flow', 'value', 'trend']
            missing_dims = [d for d in required_dims if d not in clip or clip[d] is None]
            if missing_dims:
                continue
            
            try:
                hook_val = float(clip['hook'])
                flow_val = float(clip['flow'])
                value_val = float(clip['value'])
                trend_val = float(clip['trend'])
            except (TypeError, ValueError):
                continue
            
            # Validate 0-1 range
            if not all(0.0 <= v <= 1.0 for v in [hook_val, flow_val, value_val, trend_val]):
                continue
            
            weighted_score = hook_val * 0.35 + flow_val * 0.25 + value_val * 0.25 + trend_val * 0.15
            viral_probability = round(weighted_score * 99)
            
            validated_clips.append(ClipSegment(
                start_time=start,
                end_time=end,
                text=clip['text'],
                hook_score=viral_probability,
                reason=clip.get('reason', ''),
                hook=hook_val,
                flow=flow_val,
                value=value_val,
                trend=trend_val,
                hook_analysis=clip.get('hook_analysis', '')
            ))
        
        return validated_clips
    
    def remove_filler_words(self, transcript: Dict) -> Dict:
        """Remove filler words (um, uh, ah, etc.) from transcript and create clean version."""
        filler_patterns = ['um', 'uh', 'ah', 'er', 'eh', 'like,', 'you know,', 'basically,', 'literally,', 'actually,']
        
        words = transcript.get('words', [])
        segments = transcript.get('segments', [])
        
        clean_words = []
        filler_timestamps = []
        
        for word in words:
            word_text = word['word'].strip().lower()
            is_filler = any(filler in word_text for filler in filler_patterns)
            
            if is_filler:
                filler_timestamps.append({
                    'start': word['start'],
                    'end': word['end'],
                    'word': word['word']
                })
            else:
                clean_words.append(word)
        
        clean_text = ' '.join([w['word'] for w in clean_words])
        
        return {
            "text": clean_text,
            "words": clean_words,
            "segments": segments,
            "duration": transcript.get('duration'),
            "removed_fillers": filler_timestamps,
            "filler_count": len(filler_timestamps)
        }
    
    def detect_silence_gaps(self, transcript: Dict, min_gap: float = 0.5) -> List[Dict]:
        """Detect silence gaps in audio that could be trimmed."""
        words = transcript.get('words', [])
        if len(words) < 2:
            return []
        
        silences = []
        for i in range(1, len(words)):
            gap = words[i]['start'] - words[i-1]['end']
            if gap >= min_gap:
                silences.append({
                    'start': words[i-1]['end'],
                    'end': words[i]['start'],
                    'duration': gap
                })
        
        return silences
    
    def get_segment_words(self, transcript: Dict, start_time: float, end_time: float) -> List[Dict]:
        words = transcript.get('words', [])
        return [
            w for w in words
            if w['start'] >= start_time - 0.5 and w['end'] <= end_time + 0.5
        ]
    
    def calculate_caption_layout(self, video_width: int, video_height: int,
                                   aspect_ratio: str = "9:16",
                                   face_positions: List[Dict] = None) -> Dict:
        """
        Calculate optimal caption positioning based on aspect ratio and face detection.
        Returns layout config with Y position, font scale, and safe margins.
        
        Opus-style positioning:
        - 9:16 vertical: y = height * 0.87 (bottom margin 100-180px)
        - 1:1 square: y = height * 0.82 (bottom margin 70px)
        - 16:9 horizontal: y = height * 0.88 (bottom margin 90px)
        - 4:5 portrait: y = height * 0.84 (between square and vertical)
        
        Face-aware: If faces occupy the caption zone, shift captions UP above the face
        to avoid covering the speaker.
        """
        ratio_configs = {
            "9:16": {"y_factor": 0.87, "font_scale": 1.0, "margin_bottom": 180},
            "1:1": {"y_factor": 0.82, "font_scale": 0.95, "margin_bottom": 70},
            "16:9": {"y_factor": 0.88, "font_scale": 0.85, "margin_bottom": 90},
            "4:5": {"y_factor": 0.84, "font_scale": 0.98, "margin_bottom": 100},
            "original": {"y_factor": 0.85, "font_scale": 0.9, "margin_bottom": 80}
        }
        
        config = ratio_configs.get(aspect_ratio, ratio_configs["9:16"])
        
        base_y = int(video_height * config["y_factor"])
        center_x = video_width // 2
        
        base_font_size = int(video_height * 0.06)
        scaled_font_size = int(base_font_size * config["font_scale"])
        scaled_font_size = max(48, min(140, scaled_font_size))
        
        insufficient_clearance = False
        if face_positions:
            caption_zone_start = int(video_height * 0.55)
            conflicting_face_tops = []
            
            for fp in face_positions:
                if 'faces' in fp and fp['faces']:
                    for face in fp['faces']:
                        face_y = face.get('y', 0)
                        face_h = face.get('h', 0)
                        face_bottom = face_y + face_h
                        
                        if face_bottom > caption_zone_start:
                            conflicting_face_tops.append(face_y)
            
            if conflicting_face_tops:
                clearance = int(scaled_font_size * 2.2)
                top_edge_limit = int(video_height * 0.02)
                
                lowest_face_top = min(conflicting_face_tops)
                required_y = lowest_face_top - clearance
                
                if required_y >= top_edge_limit:
                    base_y = required_y
                else:
                    base_y = top_edge_limit
                    insufficient_clearance = True
                
                if insufficient_clearance:
                    scaled_font_size = max(28, int(scaled_font_size * 0.8))
                    clearance = int(scaled_font_size * 1.5)
                    required_y = lowest_face_top - clearance
                    if required_y >= top_edge_limit:
                        base_y = required_y
                        insufficient_clearance = False
        
        safe_margin_lr = max(40, video_width // 20)
        max_text_width = video_width - (safe_margin_lr * 2)
        
        return {
            "x": center_x,
            "y": base_y,
            "font_size": scaled_font_size,
            "max_width": max_text_width,
            "margin_lr": safe_margin_lr,
            "margin_bottom": config["margin_bottom"]
        }
    
    def generate_animated_ass(self, words: List[Dict], offset: float, 
                               video_width: int, video_height: int,
                               style: str = "modern",
                               aspect_ratio: str = "9:16",
                               face_positions: List[Dict] = None) -> str:
        layout = self.calculate_caption_layout(
            video_width, video_height, aspect_ratio, face_positions
        )
        
        styles = {
            "modern": {
                "font": "Arial Black",
                "size": layout["font_size"],
                "primary": "&H00FFFFFF",
                "highlight": "&H0000FFFF",
                "outline": "&H00000000",
                "shadow": "&H80000000",
                "outline_width": 5,
                "shadow_depth": 3
            },
            "classic": {
                "font": "Times New Roman",
                "size": layout["font_size"],
                "primary": "&H00FFFFFF",
                "highlight": "&H0080FFFF",
                "outline": "&H00000000",
                "shadow": "&H80000000",
                "outline_width": 4,
                "shadow_depth": 3
            },
            "bold": {
                "font": "Impact",
                "size": int(layout["font_size"] * 1.1),
                "primary": "&H00FFFFFF",
                "highlight": "&H0000FF00",
                "outline": "&H00000000",
                "shadow": "&H80000000",
                "outline_width": 6,
                "shadow_depth": 3
            },
            "minimal": {
                "font": "Helvetica",
                "size": int(layout["font_size"] * 0.9),
                "primary": "&H00FFFFFF",
                "highlight": "&H00FF00FF",
                "outline": "&H00000000",
                "shadow": "&H00000000",
                "outline_width": 4,
                "shadow_depth": 0
            },
            "karaoke": {
                "font": "Arial Black",
                "size": int(layout["font_size"] * 1.05),
                "primary": "&H00FFFFFF",
                "highlight": "&H000080FF",
                "outline": "&H00FF0080",
                "shadow": "&H80000000",
                "outline_width": 5,
                "shadow_depth": 3
            }
        }
        
        speaker_colors = [
            "&H00FFFF00",
            "&H00FF80FF",
            "&H0080FF80",
            "&H00FF8080",
            "&H008080FF",
            "&H00FFFF80",
        ]
        
        s = styles.get(style, styles["modern"])
        
        ass_header = f"""[Script Info]
Title: Animated Captions
ScriptType: v4.00+
PlayResX: {video_width}
PlayResY: {video_height}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{s['font']},{s['size']},{s['primary']},{s['highlight']},{s['outline']},{s['shadow']},1,0,0,0,100,100,0,0,1,{s['outline_width']},{s['shadow_depth']},2,{layout['margin_lr']},{layout['margin_lr']},{layout['margin_bottom']},1
Style: Highlight,{s['font']},{s['size']},{s['highlight']},{s['primary']},{s['outline']},{s['shadow']},1,0,0,0,100,100,0,0,1,{s['outline_width']},{s['shadow_depth']},2,{layout['margin_lr']},{layout['margin_lr']},{layout['margin_bottom']},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
        
        events = []
        pos_override = f"{{\\an2\\pos({layout['x']},{layout['y']})}}"
        
        chunk_size = 4
        word_chunks = []
        current_chunk = []
        
        for word in words:
            current_chunk.append(word)
            if len(current_chunk) >= chunk_size:
                word_chunks.append(current_chunk)
                current_chunk = []
        
        if current_chunk:
            word_chunks.append(current_chunk)
        
        for chunk in word_chunks:
            chunk_start = chunk[0]['start'] - offset
            chunk_end = chunk[-1]['end'] - offset + 0.3
            
            karaoke_parts = []
            for w in chunk:
                word_duration_cs = int((w['end'] - w['start']) * 100)
                karaoke_parts.append(f"{{\\kf{word_duration_cs}\\c{s['highlight'][2:]}}}{w['word']}{{\\r}}")
            
            text = pos_override + ' '.join(karaoke_parts)
            
            start_ts = self._seconds_to_ass_time(max(0, chunk_start))
            end_ts = self._seconds_to_ass_time(max(0, chunk_end))
            
            events.append(f"Dialogue: 0,{start_ts},{end_ts},Default,,0,0,0,,{text}")
        
        return ass_header + '\n'.join(events)
    
    def generate_srt(self, words: List[Dict], offset: float = 0) -> str:
        if not words:
            return ""
        
        srt_lines = []
        subtitle_idx = 1
        
        current_words = []
        current_start = None
        
        for word in words:
            if current_start is None:
                current_start = word['start'] - offset
                current_words = [word['word']]
            else:
                current_words.append(word['word'])
            
            if len(current_words) >= 5 or word == words[-1]:
                current_end = word['end'] - offset
                
                start_ts = self._seconds_to_srt_time(max(0, current_start))
                end_ts = self._seconds_to_srt_time(max(0, current_end))
                
                text = ' '.join(current_words).strip()
                srt_lines.append(f"{subtitle_idx}")
                srt_lines.append(f"{start_ts} --> {end_ts}")
                srt_lines.append(text)
                srt_lines.append("")
                
                subtitle_idx += 1
                current_words = []
                current_start = None
        
        return '\n'.join(srt_lines)
    
    def _seconds_to_srt_time(self, seconds: float) -> str:
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        secs = int(seconds % 60)
        millis = int((seconds % 1) * 1000)
        return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"
    
    def _seconds_to_ass_time(self, seconds: float) -> str:
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        secs = seconds % 60
        return f"{hours}:{minutes:02d}:{secs:05.2f}"
    
    def calculate_crop_region(self, face_positions: List[Dict], 
                               aspect_ratio: str = "9:16") -> Dict:
        if not face_positions:
            return None
        
        frame_width = face_positions[0]['frame_width']
        frame_height = face_positions[0]['frame_height']
        
        ratios = {
            "9:16": 9/16,
            "1:1": 1.0,
            "4:5": 4/5,
            "16:9": 16/9
        }
        target_ratio = ratios.get(aspect_ratio, 9/16)
        
        current_ratio = frame_width / frame_height
        
        if abs(current_ratio - target_ratio) < 0.05:
            return None
        
        if target_ratio < current_ratio:
            target_width = int(frame_height * target_ratio)
            target_height = frame_height
        else:
            target_width = frame_width
            target_height = int(frame_width / target_ratio)
        
        if target_width > frame_width or target_height > frame_height:
            return None
        
        valid_positions = [p for p in face_positions if p['center_x'] is not None]
        
        if valid_positions:
            avg_center_x = sum(p['center_x'] for p in valid_positions) / len(valid_positions)
        else:
            avg_center_x = frame_width // 2
        
        crop_x = int(avg_center_x - target_width // 2)
        crop_x = max(0, min(crop_x, frame_width - target_width))
        
        crop_y = (frame_height - target_height) // 2
        
        return {
            'x': crop_x,
            'y': crop_y,
            'width': target_width,
            'height': target_height,
            'original_width': frame_width,
            'original_height': frame_height
        }
    
    def extract_clip(self, video_path: str, clip: ClipSegment, 
                     output_name: str, add_captions: bool = True,
                     transcript: Dict = None, aspect_ratio: str = "original",
                     caption_style: str = "modern", animated_captions: bool = True,
                     add_watermark: bool = False, custom_logo_path: str = None,
                     logo_position: str = 'bottom-right') -> str:
        base_name = os.path.splitext(os.path.basename(video_path))[0]
        ratio_suffix = {"9:16": "_vertical", "1:1": "_square", "4:5": "_portrait", "16:9": "_landscape"}
        suffix = ratio_suffix.get(aspect_ratio, "")
        output_filename = f"{base_name}_{output_name}{suffix}.mp4"
        output_path = os.path.join(self.clips_dir, output_filename)
        
        duration = clip.end_time - clip.start_time
        
        cap = cv2.VideoCapture(video_path)
        frame_width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        frame_height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        cap.release()
        
        crop_filter = ""
        face_positions = None
        
        temp_clip = tempfile.mktemp(suffix=".mp4")
        try:
            cmd = [
                "ffmpeg",
                "-accurate_seek",
                "-i", video_path,
                "-ss", str(clip.start_time),
                "-t", str(duration),
                "-c:v", "libx264", "-preset", "fast",
                "-vsync", "cfr", "-r", "30",
                "-c:a", "aac",
                "-af", "loudnorm=I=-14:TP=-1:LRA=11,aresample=async=1:first_pts=0",
                "-avoid_negative_ts", "make_zero",
                "-movflags", "+faststart",
                "-y", temp_clip
            ]
            run_ffmpeg(cmd, timeout=300, context="extract_clip_segment")
            
            face_positions = self.face_tracker.analyze_video_faces(temp_clip)
            
            if aspect_ratio != "original":
                crop_region = self.calculate_crop_region(face_positions, aspect_ratio)
                
                if crop_region:
                    crop_filter = f"crop={crop_region['width']}:{crop_region['height']}:{crop_region['x']}:{crop_region['y']},"
                    frame_width = crop_region['width']
                    frame_height = crop_region['height']
        finally:
            if os.path.exists(temp_clip):
                os.remove(temp_clip)
        
        use_custom_logo = custom_logo_path and os.path.exists(custom_logo_path)
        if use_custom_logo:
            watermark_path = custom_logo_path
            use_watermark = True
        else:
            watermark_path = os.path.join(os.path.dirname(__file__), 'static', 'images', 'frenzy-logo-transparent.png')
            use_watermark = add_watermark and os.path.exists(watermark_path)
        wm_scale = max(30, min(frame_width, frame_height) // 6)
        crop_vf = crop_filter.rstrip(',') if crop_filter else ""
        
        def build_watermark_filter(base_filter=""):
            if logo_position == 'top-left':
                overlay_coords = "20:20"
            elif logo_position == 'top-right':
                overlay_coords = "W-w-20:20"
            elif logo_position == 'bottom-left':
                overlay_coords = "20:H-h-20"
            else:
                overlay_coords = "W-w-20:H-h-20"
            if base_filter:
                return f"[0:v]{base_filter}[base];[1:v]scale={wm_scale}:-1,format=rgba,colorchannelmixer=aa=0.6[wm];[base][wm]overlay={overlay_coords}[out]"
            else:
                return f"[1:v]scale={wm_scale}:-1,format=rgba,colorchannelmixer=aa=0.6[wm];[0:v][wm]overlay={overlay_coords}[out]"
        
        if add_captions and transcript:
            words = self.get_segment_words(transcript, clip.start_time, clip.end_time)
            
            if words and animated_captions:
                first_word_start = words[0].get('start', 0) if words else 0
                if first_word_start < 1.0:
                    caption_offset = 0
                else:
                    caption_offset = clip.start_time
                
                print(f"[CAPTION-DEBUG] First word start: {first_word_start}, using offset: {caption_offset}")
                print(f"[CAPTION-DEBUG] Word count: {len(words)}, First 3 words: {words[:3] if len(words) >= 3 else words}")
                
                ass_content = self.generate_animated_ass(
                    words, 
                    offset=caption_offset,
                    video_width=frame_width,
                    video_height=frame_height,
                    style=caption_style,
                    aspect_ratio=aspect_ratio,
                    face_positions=face_positions
                )
                
                sub_path = tempfile.mktemp(suffix=".ass")
                try:
                    with open(sub_path, 'w') as f:
                        f.write(ass_content)
                    
                    if use_watermark:
                        base_filter = f"{crop_vf},ass={sub_path}" if crop_vf else f"ass={sub_path}"
                        cmd = [
                            "ffmpeg",
                            "-accurate_seek",
                            "-i", video_path, "-i", watermark_path,
                            "-ss", str(clip.start_time),
                            "-t", str(duration),
                            "-filter_complex", build_watermark_filter(base_filter),
                            "-map", "[out]", "-map", "0:a?",
                            "-c:v", "libx264", "-preset", "fast",
                            "-vsync", "cfr", "-r", "30",
                            "-c:a", "aac", "-af", "loudnorm=I=-14:TP=-1:LRA=11,aresample=async=1:first_pts=0",
                            "-avoid_negative_ts", "make_zero",
                            "-movflags", "+faststart",
                            "-y", output_path
                        ]
                    else:
                        vf = f"{crop_vf},ass={sub_path}" if crop_vf else f"ass={sub_path}"
                        cmd = [
                            "ffmpeg",
                            "-accurate_seek",
                            "-i", video_path,
                            "-ss", str(clip.start_time),
                            "-t", str(duration),
                            "-vf", vf,
                            "-c:v", "libx264", "-preset", "fast",
                            "-vsync", "cfr", "-r", "30",
                            "-c:a", "aac", "-af", "loudnorm=I=-14:TP=-1:LRA=11,aresample=async=1:first_pts=0",
                            "-avoid_negative_ts", "make_zero",
                            "-movflags", "+faststart",
                            "-y", output_path
                        ]
                    result = run_ffmpeg(cmd, timeout=300, context="render_clip_animated_captions")
                    if result.returncode != 0:
                        print(f"[CAPTION-DEBUG] FFmpeg error: {result.stderr[:500] if result.stderr else ''}")
                    else:
                        print(f"[CAPTION-DEBUG] FFmpeg success, output: {output_path}")
                finally:
                    if os.path.exists(sub_path):
                        os.remove(sub_path)
                
                return output_path
            
            elif words:
                first_word_start = words[0].get('start', 0) if words else 0
                srt_offset = 0 if first_word_start < 1.0 else clip.start_time
                srt_content = self.generate_srt(words, offset=srt_offset)
                
                if srt_content:
                    srt_path = tempfile.mktemp(suffix=".srt")
                    try:
                        with open(srt_path, 'w') as f:
                            f.write(srt_content)
                        
                        srt_layout = self.calculate_caption_layout(frame_width, frame_height, aspect_ratio)
                        style = f"FontName=Arial Black,FontSize={srt_layout['font_size']},PrimaryColour=&HFFFFFF,OutlineColour=&H000000,Outline=5,Shadow=3,Alignment=2,MarginV={srt_layout['margin_bottom']}"
                        if use_watermark:
                            base_filter = f"{crop_vf},subtitles={srt_path}:force_style='{style}'" if crop_vf else f"subtitles={srt_path}:force_style='{style}'"
                            cmd = [
                                "ffmpeg",
                                "-accurate_seek",
                                "-i", video_path, "-i", watermark_path,
                                "-ss", str(clip.start_time),
                                "-t", str(duration),
                                "-filter_complex", build_watermark_filter(base_filter),
                                "-map", "[out]", "-map", "0:a?",
                                "-c:v", "libx264", "-preset", "fast",
                                "-vsync", "cfr", "-r", "30",
                                "-c:a", "aac", "-af", "loudnorm=I=-14:TP=-1:LRA=11,aresample=async=1:first_pts=0",
                                "-avoid_negative_ts", "make_zero",
                                "-movflags", "+faststart",
                                "-y", output_path
                            ]
                        else:
                            vf = f"{crop_vf},subtitles={srt_path}:force_style='{style}'" if crop_vf else f"subtitles={srt_path}:force_style='{style}'"
                            cmd = [
                                "ffmpeg",
                                "-accurate_seek",
                                "-i", video_path,
                                "-ss", str(clip.start_time),
                                "-t", str(duration),
                                "-vf", vf,
                                "-c:v", "libx264", "-preset", "fast",
                                "-vsync", "cfr", "-r", "30",
                                "-c:a", "aac", "-af", "loudnorm=I=-14:TP=-1:LRA=11,aresample=async=1:first_pts=0",
                                "-avoid_negative_ts", "make_zero",
                                "-movflags", "+faststart",
                                "-y", output_path
                            ]
                        run_ffmpeg(cmd, timeout=300, context="render_clip_srt_captions")
                    finally:
                        if os.path.exists(srt_path):
                            os.remove(srt_path)
                    
                    return output_path
        
        if use_watermark:
            cmd = [
                "ffmpeg",
                "-accurate_seek",
                "-i", video_path, "-i", watermark_path,
                "-ss", str(clip.start_time),
                "-t", str(duration),
                "-filter_complex", build_watermark_filter(crop_vf),
                "-map", "[out]", "-map", "0:a?",
                "-c:v", "libx264", "-preset", "fast",
                "-vsync", "cfr", "-r", "30",
                "-c:a", "aac", "-af", "loudnorm=I=-14:TP=-1:LRA=11,aresample=async=1:first_pts=0",
                "-avoid_negative_ts", "make_zero",
                "-movflags", "+faststart",
                "-y", output_path
            ]
        else:
            cmd = [
                "ffmpeg",
                "-accurate_seek",
                "-i", video_path,
                "-ss", str(clip.start_time),
                "-t", str(duration)
            ]
            if crop_vf:
                cmd.extend(["-vf", crop_vf])
            cmd.extend([
                "-c:v", "libx264", "-preset", "fast",
                "-vsync", "cfr", "-r", "30",
                "-c:a", "aac", "-af", "loudnorm=I=-14:TP=-1:LRA=11,aresample=async=1:first_pts=0",
                "-avoid_negative_ts", "make_zero",
                "-movflags", "+faststart",
                "-y", output_path
            ])
        
        run_ffmpeg(cmd, timeout=300, context="render_clip_final")
        
        return output_path
    
    def generate_clips(self, video_path: str, num_clips: int = 3,
                       min_duration: int = 30, max_duration: int = 120,
                       add_captions: bool = True, aspect_ratio: str = "original",
                       caption_style: str = "modern", animated_captions: bool = True,
                       search_topic: str = None, remove_fillers: bool = False,
                       language: str = "auto") -> Dict:
        result = {
            "video_path": video_path,
            "transcript": None,
            "clips": [],
            "status": "processing",
            "settings": {
                "aspect_ratio": aspect_ratio,
                "caption_style": caption_style,
                "animated_captions": animated_captions,
                "search_topic": search_topic,
                "remove_fillers": remove_fillers,
                "language": language
            }
        }
        
        try:
            perception = self.analyze_video_perception(video_path)
            if perception:
                result["perception_stats"] = perception.global_stats
                print(f"[generate_clips] Perception analysis complete: {perception.global_stats.get('peak_moment_count', 0)} peak moments")
            
            transcript = self.transcribe_video(video_path, language=language)
            
            filler_analysis = None
            if remove_fillers:
                transcript = self.remove_filler_words(transcript)
                result["filler_count"] = transcript.get("filler_count", 0)
            
            if self.filler_detector and transcript.get('words'):
                filler_analysis = self.detect_filler_words(transcript.get('words', []))
                if filler_analysis:
                    result["filler_density"] = filler_analysis.filler_density
                    result["removable_time"] = filler_analysis.removable_time
            
            result["transcript"] = transcript
            
            if search_topic:
                viral_moments = self.search_moments_by_topic(
                    transcript,
                    topic=search_topic,
                    num_clips=num_clips,
                    min_duration=min_duration,
                    max_duration=max_duration
                )
            else:
                viral_moments = self.identify_viral_moments(
                    transcript, 
                    num_clips=num_clips,
                    min_duration=min_duration,
                    max_duration=max_duration
                )
            
            for i, clip in enumerate(viral_moments):
                # Phase 2: Visual analysis with GPT-4 Vision
                frames = self.extract_frames_for_clip(video_path, clip.start_time, clip.end_time)
                visual_scores = self.analyze_visual_engagement(frames, clip.text)
                
                # Calculate combined visual score (average of 3 dimensions)
                visual_score = (
                    visual_scores['visual_engagement'] * 0.4 +
                    visual_scores['visual_quality'] * 0.3 +
                    visual_scores['visual_dynamics'] * 0.3
                )
                
                # Calculate transcript score from Opus dimensions
                transcript_score = (
                    clip.hook * 0.35 +
                    clip.flow * 0.25 +
                    clip.value * 0.25 +
                    clip.trend * 0.15
                )
                
                # Fuse transcript and visual scores (70/30 weighting)
                fused_viral_score = self.calculate_fused_viral_score(transcript_score, visual_score)
                
                # Update clip with visual scores
                clip.visual_engagement = visual_scores['visual_engagement']
                clip.visual_quality = visual_scores['visual_quality']
                clip.visual_dynamics = visual_scores['visual_dynamics']
                clip.visual_score = visual_score
                clip.hook_score = fused_viral_score  # Update to fused score
                
                if perception:
                    clip = self.enhance_clip_with_perception(clip, video_path, perception)
                    fused_viral_score = clip.hook_score
                
                clip_path = self.extract_clip(
                    video_path, 
                    clip, 
                    f"clip_{i+1}",
                    add_captions=add_captions,
                    transcript=transcript,
                    aspect_ratio=aspect_ratio,
                    caption_style=caption_style,
                    animated_captions=animated_captions
                )
                
                result["clips"].append({
                    "clip_number": i + 1,
                    "path": clip_path,
                    "start_time": clip.start_time,
                    "end_time": clip.end_time,
                    "duration": clip.end_time - clip.start_time,
                    "text": clip.text,
                    "hook_score": fused_viral_score,
                    "reason": clip.reason,
                    "aspect_ratio": aspect_ratio,
                    # Opus-style transcript scores
                    "hook": clip.hook,
                    "flow": clip.flow,
                    "value": clip.value,
                    "trend": clip.trend,
                    # Visual analysis scores
                    "visual_engagement": visual_scores['visual_engagement'],
                    "visual_quality": visual_scores['visual_quality'],
                    "visual_dynamics": visual_scores['visual_dynamics'],
                    "visual_score": visual_score,
                    "visual_notes": visual_scores.get('visual_notes', ''),
                    "perception_enhanced": perception is not None
                })
            
            result["status"] = "completed"
            
        except Exception as e:
            result["status"] = "error"
            result["error"] = str(e)
        
        return result


def generate_clips_for_video(video_path: str, num_clips: int = 3,
                             add_captions: bool = True, aspect_ratio: str = "original",
                             caption_style: str = "modern", animated_captions: bool = True,
                             search_topic: str = None, remove_fillers: bool = False,
                             language: str = "auto") -> Dict:
    generator = ClipGenerator()
    return generator.generate_clips(
        video_path, 
        num_clips=num_clips, 
        add_captions=add_captions,
        aspect_ratio=aspect_ratio,
        caption_style=caption_style,
        animated_captions=animated_captions,
        search_topic=search_topic,
        remove_fillers=remove_fillers,
        language=language
    )
