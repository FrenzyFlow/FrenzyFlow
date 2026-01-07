"""
Vision Analysis Worker - GPT-4 Vision Frame Analysis (Optimized)

Analyzes video frames using GPT-4 Vision to score:
- Visual engagement: Speaker presence, energy, expressions
- Visual quality: Production value, lighting, framing
- Visual dynamics: Motion, scene changes, graphics

OPTIMIZATIONS:
- Pre-extracts all frames once before API calls
- Uses ThreadPoolExecutor for parallel API calls (safe with Flask/eventlet)
- Processes 4 segments concurrently (configurable)
- Exponential backoff for rate limit handling
"""

import os
import json
import cv2
import base64
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import List, Optional, Dict, Any, Callable
from dataclasses import dataclass, asdict
import openai


@dataclass
class VisualScore:
    """Visual analysis scores for a time segment."""
    start: float
    end: float
    visual_engagement: float = 0.5
    visual_quality: float = 0.5
    visual_dynamics: float = 0.5
    visual_notes: str = ""
    
    def average_score(self) -> float:
        """Get average visual score."""
        return (self.visual_engagement + self.visual_quality + self.visual_dynamics) / 3


@dataclass
class VisionAnalysisJSON:
    """vision.json schema - Output of vision worker."""
    video_id: str
    total_segments: int
    frames_analyzed: int
    segment_scores: List[VisualScore]
    overall_visual_engagement: float = 0.5
    overall_visual_quality: float = 0.5
    overall_visual_dynamics: float = 0.5
    
    def to_dict(self) -> Dict:
        return {
            "video_id": self.video_id,
            "total_segments": self.total_segments,
            "frames_analyzed": self.frames_analyzed,
            "segment_scores": [asdict(s) for s in self.segment_scores],
            "overall_visual_engagement": self.overall_visual_engagement,
            "overall_visual_quality": self.overall_visual_quality,
            "overall_visual_dynamics": self.overall_visual_dynamics
        }
    
    def save(self, path: str):
        with open(path, 'w') as f:
            json.dump(self.to_dict(), f, indent=2)
    
    @classmethod
    def load(cls, path: str) -> 'VisionAnalysisJSON':
        with open(path, 'r') as f:
            data = json.load(f)
        
        segment_scores = [
            VisualScore(**s) for s in data.get('segment_scores', [])
        ]
        
        return cls(
            video_id=data.get('video_id', ''),
            total_segments=data.get('total_segments', 0),
            frames_analyzed=data.get('frames_analyzed', 0),
            segment_scores=segment_scores,
            overall_visual_engagement=data.get('overall_visual_engagement', 0.5),
            overall_visual_quality=data.get('overall_visual_quality', 0.5),
            overall_visual_dynamics=data.get('overall_visual_dynamics', 0.5)
        )


class VisionWorker:
    """Analyzes video frames with GPT-4 Vision - Optimized with parallel threads."""
    
    MAX_FRAMES_PER_SEGMENT = 3
    MAX_TOTAL_FRAMES = 30
    SEGMENT_DURATION = 30.0
    CONCURRENT_WORKERS = 4
    MAX_RETRIES = 3
    
    def __init__(self, video_path: str, artifacts_dir: str):
        self.video_path = video_path
        self.artifacts_dir = artifacts_dir
        self.video_id = Path(video_path).stem
        
        api_key = os.environ.get('OpenAI_API_Key')
        if not api_key:
            raise ValueError("OpenAI_API_Key not found in environment")
        self.api_key = api_key
    
    def run(self, 
            progress_callback: Optional[Callable[[str, int], None]] = None,
            transcript_text: str = "") -> VisionAnalysisJSON:
        """
        Run vision analysis on video with parallel API calls using threads.
        Thread-safe approach that works with Flask/eventlet.
        """
        def update_progress(stage: str, percent: int):
            if progress_callback:
                progress_callback(stage, percent)
            print(f"  [{stage}] {percent}%")
        
        print(f"\n{'='*60}")
        print("Vision Worker: GPT-4 Vision Analysis (Parallel Mode)")
        print(f"{'='*60}\n")
        
        cap = cv2.VideoCapture(self.video_path)
        if not cap.isOpened():
            print("  ERROR: Could not open video for vision analysis")
            return self._empty_result()
        
        fps = cap.get(cv2.CAP_PROP_FPS) or 30
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        duration = total_frames / fps
        
        print(f"  Video: {duration:.1f}s @ {fps:.1f} fps")
        
        num_segments = max(1, int(duration / self.SEGMENT_DURATION))
        segment_duration = duration / num_segments
        
        print(f"  Analyzing {num_segments} segments ({segment_duration:.1f}s each)")
        print(f"  Parallel workers: {self.CONCURRENT_WORKERS}")
        
        update_progress("Vision", 5)
        
        segments_data = []
        total_frames_extracted = 0
        
        for seg_idx in range(num_segments):
            seg_start = seg_idx * segment_duration
            seg_end = min((seg_idx + 1) * segment_duration, duration)
            
            frames_b64 = self._extract_frames(cap, fps, seg_start, seg_end)
            total_frames_extracted += len(frames_b64)
            seg_transcript = self._get_segment_transcript(transcript_text, seg_start, seg_end, duration)
            
            segments_data.append({
                'seg_idx': seg_idx,
                'start': seg_start,
                'end': seg_end,
                'frames_b64': frames_b64,
                'transcript': seg_transcript
            })
        
        cap.release()
        
        print(f"  Extracted {total_frames_extracted} frames from {num_segments} segments")
        update_progress("Vision", 20)
        
        segment_results = {}
        processed = [0]
        
        def process_segment(seg_data: Dict) -> tuple:
            """Process a single segment - called in parallel threads."""
            seg_idx = seg_data['seg_idx']
            try:
                scores = self._analyze_frames_with_retry(
                    seg_data['frames_b64'], 
                    seg_data['transcript']
                )
                return (seg_idx, seg_data['start'], seg_data['end'], scores, None)
            except Exception as e:
                return (seg_idx, seg_data['start'], seg_data['end'], None, str(e))
        
        with ThreadPoolExecutor(max_workers=self.CONCURRENT_WORKERS) as executor:
            future_to_seg = {
                executor.submit(process_segment, seg): seg 
                for seg in segments_data
            }
            
            for future in as_completed(future_to_seg):
                seg_idx, start, end, scores, error = future.result()
                
                if error:
                    print(f"    Segment {seg_idx + 1} failed: {error}")
                    scores = {
                        'visual_engagement': 0.5,
                        'visual_quality': 0.5,
                        'visual_dynamics': 0.5,
                        'visual_notes': f'Analysis failed: {error[:50]}'
                    }
                else:
                    print(f"    Segment {seg_idx + 1}/{num_segments}: "
                          f"engagement={scores['visual_engagement']:.2f}, "
                          f"quality={scores['visual_quality']:.2f}")
                
                segment_results[seg_idx] = VisualScore(
                    start=start,
                    end=end,
                    visual_engagement=scores['visual_engagement'],
                    visual_quality=scores['visual_quality'],
                    visual_dynamics=scores['visual_dynamics'],
                    visual_notes=scores['visual_notes']
                )
                
                processed[0] += 1
                progress_pct = 20 + int((processed[0] / num_segments) * 75)
                update_progress("Vision", progress_pct)
        
        ordered_scores = [segment_results[i] for i in sorted(segment_results.keys())]
        
        if ordered_scores:
            overall_engagement = sum(s.visual_engagement for s in ordered_scores) / len(ordered_scores)
            overall_quality = sum(s.visual_quality for s in ordered_scores) / len(ordered_scores)
            overall_dynamics = sum(s.visual_dynamics for s in ordered_scores) / len(ordered_scores)
        else:
            overall_engagement = overall_quality = overall_dynamics = 0.5
        
        result = VisionAnalysisJSON(
            video_id=self.video_id,
            total_segments=num_segments,
            frames_analyzed=total_frames_extracted,
            segment_scores=ordered_scores,
            overall_visual_engagement=overall_engagement,
            overall_visual_quality=overall_quality,
            overall_visual_dynamics=overall_dynamics
        )
        
        output_path = os.path.join(self.artifacts_dir, "vision.json")
        result.save(output_path)
        print(f"\n  Saved vision analysis to: {output_path}")
        print(f"  Overall: engagement={overall_engagement:.2f}, quality={overall_quality:.2f}, dynamics={overall_dynamics:.2f}")
        
        update_progress("Vision", 100)
        
        return result
    
    def _extract_frames(self, cap: cv2.VideoCapture, fps: float, 
                        start: float, end: float) -> List[str]:
        """Extract and encode frames from a segment as base64."""
        frames_b64 = []
        duration = end - start
        
        sample_times = [
            start + 0.5,
            start + duration * 0.5,
            end - 0.5
        ]
        sample_times = [t for t in sample_times if start <= t <= end]
        
        for t in sample_times[:self.MAX_FRAMES_PER_SEGMENT]:
            frame_num = int(t * fps)
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_num)
            ret, frame = cap.read()
            
            if ret:
                h, w = frame.shape[:2]
                scale = min(512 / max(h, w), 1.0)
                if scale < 1.0:
                    frame = cv2.resize(frame, (int(w * scale), int(h * scale)))
                
                _, buffer = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
                b64 = base64.b64encode(buffer).decode('utf-8')
                frames_b64.append(b64)
        
        return frames_b64
    
    def _get_segment_transcript(self, full_transcript: str, start: float, 
                                 end: float, total_duration: float) -> str:
        """Extract approximate transcript for a segment."""
        if not full_transcript:
            return "[no transcript]"
        
        words = full_transcript.split()
        if not words:
            return "[no transcript]"
        
        words_per_second = len(words) / total_duration if total_duration > 0 else 0
        start_word = int(start * words_per_second)
        end_word = int(end * words_per_second)
        
        segment_words = words[start_word:end_word]
        return " ".join(segment_words)[:500] or "[no transcript for segment]"
    
    def _analyze_frames_with_retry(self, frames_b64: List[str], transcript: str) -> Dict[str, Any]:
        """Analyze frames with GPT-4 Vision with exponential backoff retry."""
        if not frames_b64:
            return {
                'visual_engagement': 0.5,
                'visual_quality': 0.5,
                'visual_dynamics': 0.5,
                'visual_notes': 'No frames available'
            }
        
        last_error = None
        for attempt in range(self.MAX_RETRIES):
            try:
                return self._analyze_frames(frames_b64, transcript)
            except openai.RateLimitError as e:
                last_error = e
                wait_time = (2 ** attempt) + 1
                print(f"    Rate limited, waiting {wait_time}s (attempt {attempt + 1}/{self.MAX_RETRIES})")
                time.sleep(wait_time)
            except Exception as e:
                last_error = e
                if attempt < self.MAX_RETRIES - 1:
                    time.sleep(1)
        
        raise last_error or Exception("Unknown error")
    
    def _analyze_frames(self, frames_b64: List[str], transcript: str) -> Dict[str, Any]:
        """Analyze frames with GPT-4 Vision - single attempt."""
        client = openai.OpenAI(api_key=self.api_key)
        
        content: List[Dict[str, Any]] = [
            {
                "type": "text",
                "text": f"""Analyze these video frames for viral potential on TikTok/Reels/Shorts.

TRANSCRIPT CONTEXT: "{transcript}"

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
        
        for b64 in frames_b64[:3]:
            content.append({
                "type": "image_url",
                "image_url": {
                    "url": f"data:image/jpeg;base64,{b64}",
                    "detail": "low"
                }
            })
        
        response = client.chat.completions.create(
            model="gpt-4o",
            messages=[{"role": "user", "content": content}],
            max_tokens=200,
            temperature=0.3
        )
        
        result_text = response.choices[0].message.content
        if result_text is None:
            raise ValueError("Empty response from GPT-4 Vision")
        
        result_text = result_text.strip()
        
        if result_text.startswith("```"):
            result_text = result_text.split("```")[1]
            if result_text.startswith("json"):
                result_text = result_text[4:]
        result_text = result_text.strip()
        
        scores = json.loads(result_text)
        
        return {
            'visual_engagement': max(0.0, min(1.0, float(scores.get('visual_engagement', 0.5)))),
            'visual_quality': max(0.0, min(1.0, float(scores.get('visual_quality', 0.5)))),
            'visual_dynamics': max(0.0, min(1.0, float(scores.get('visual_dynamics', 0.5)))),
            'visual_notes': str(scores.get('visual_notes', ''))
        }
    
    def _empty_result(self) -> VisionAnalysisJSON:
        """Return empty result when video cannot be opened."""
        return VisionAnalysisJSON(
            video_id=self.video_id,
            total_segments=0,
            frames_analyzed=0,
            segment_scores=[],
            overall_visual_engagement=0.5,
            overall_visual_quality=0.5,
            overall_visual_dynamics=0.5
        )
    
    def get_visual_score_for_segment(self, vision_data: VisionAnalysisJSON, 
                                      start: float, end: float) -> VisualScore:
        """Get visual score for a specific time range by interpolating segments."""
        if not vision_data.segment_scores:
            return VisualScore(start=start, end=end)
        
        relevant_scores = [
            s for s in vision_data.segment_scores
            if not (s.end < start or s.start > end)
        ]
        
        if not relevant_scores:
            return VisualScore(
                start=start,
                end=end,
                visual_engagement=vision_data.overall_visual_engagement,
                visual_quality=vision_data.overall_visual_quality,
                visual_dynamics=vision_data.overall_visual_dynamics
            )
        
        avg_engagement = sum(s.visual_engagement for s in relevant_scores) / len(relevant_scores)
        avg_quality = sum(s.visual_quality for s in relevant_scores) / len(relevant_scores)
        avg_dynamics = sum(s.visual_dynamics for s in relevant_scores) / len(relevant_scores)
        
        return VisualScore(
            start=start,
            end=end,
            visual_engagement=avg_engagement,
            visual_quality=avg_quality,
            visual_dynamics=avg_dynamics
        )


def run_vision_worker(video_path: str, artifacts_dir: str,
                      progress_callback: Optional[Callable[[str, int], None]] = None,
                      transcript_text: str = "") -> VisionAnalysisJSON:
    """Convenience function to run vision worker."""
    worker = VisionWorker(video_path, artifacts_dir)
    return worker.run(progress_callback=progress_callback, transcript_text=transcript_text)
