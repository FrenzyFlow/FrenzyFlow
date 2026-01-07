"""
Timeline Worker - Perception Layer

Extracts all raw signals from a video:
- ASR with word-level timestamps (OpenAI Whisper)
- Speaker diarization (simplified using silence detection)
- Scene boundaries (using frame difference analysis)
- OCR text events (using pytesseract)
- Audio energy envelope
- Motion statistics

Outputs: timeline.json
"""

import os
import json
import subprocess
import tempfile
from pathlib import Path
from datetime import datetime
from typing import List, Optional, Dict, Any, Callable
import cv2
import numpy as np

from services.security_utils import safe_subprocess_run, run_ffmpeg
from .data_contracts import (
    TimelineJSON, WordEvent, SpeakerSegment, SceneBoundary,
    OCREvent, AudioEnergy, MotionStats, EventType
)


class TimelineWorker:
    """Builds the timeline.json artifact from a video file."""
    
    def __init__(self, video_path: str, artifacts_dir: str = None, output_dir: str = "artifacts"):
        self.video_path = video_path
        self.video_id = Path(video_path).stem
        if artifacts_dir:
            self.artifacts_dir = artifacts_dir
            self.output_dir = os.path.dirname(artifacts_dir)
        else:
            self.output_dir = output_dir
            self.artifacts_dir = os.path.join(output_dir, self.video_id)
        os.makedirs(self.artifacts_dir, exist_ok=True)
        
        self.cap = None
        self.duration = 0.0
        self.fps = 30.0
        self.total_frames = 0
        
    def run(self, 
            enable_asr: bool = True,
            enable_scenes: bool = True, 
            enable_ocr: bool = False,
            enable_audio: bool = True,
            enable_motion: bool = True,
            progress_callback: Optional[Callable[[str, int], None]] = None) -> TimelineJSON:
        """
        Run the full timeline extraction pipeline.
        
        Args:
            enable_asr: Extract words with timestamps using Whisper
            enable_scenes: Detect scene boundaries
            enable_ocr: Extract on-screen text (slower)
            enable_audio: Analyze audio energy
            enable_motion: Analyze motion
            progress_callback: Optional callback(stage, percent) for progress updates
        
        Returns:
            TimelineJSON object with all extracted events
        """
        
        def update_progress(stage: str, percent: int):
            if progress_callback:
                progress_callback(stage, percent)
            print(f"  [{stage}] {percent}%")
        
        print(f"\n{'='*60}")
        print(f"Timeline Worker: {self.video_id}")
        print(f"{'='*60}\n")
        
        self.cap = cv2.VideoCapture(self.video_path)
        if not self.cap.isOpened():
            raise ValueError(f"Cannot open video: {self.video_path}")
        
        self.fps = self.cap.get(cv2.CAP_PROP_FPS) or 30.0
        self.total_frames = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT))
        self.duration = self.total_frames / self.fps if self.fps > 0 else 0
        
        timeline = TimelineJSON(
            video_id=0,
            duration=round(self.duration, 2)
        )
        
        if enable_asr:
            update_progress("ASR", 0)
            timeline.words = self._extract_transcript()
            update_progress("ASR", 100)
            timeline.speakers = self._generate_speaker_segments(timeline.words)
        
        if enable_scenes:
            update_progress("Scenes", 0)
            timeline.scenes = self._detect_scenes(progress_callback=lambda p: update_progress("Scenes", p))
            update_progress("Scenes", 100)
        
        if enable_audio:
            update_progress("Audio", 0)
            timeline.audio_energy = self._analyze_audio_energy()
            update_progress("Audio", 100)
        
        if enable_motion:
            update_progress("Motion", 0)
            timeline.motion_stats = self._analyze_motion(progress_callback=lambda p: update_progress("Motion", p))
            update_progress("Motion", 100)
        
        if enable_ocr:
            update_progress("OCR", 0)
            timeline.ocr_events = self._extract_ocr(progress_callback=lambda p: update_progress("OCR", p))
            update_progress("OCR", 100)
        
        self.cap.release()
        
        output_path = os.path.join(self.artifacts_dir, "timeline.json")
        timeline.save(output_path)
        print(f"\nSaved timeline to: {output_path}")
        
        self._print_summary(timeline)
        
        return timeline
    
    def _extract_transcript(self) -> List[WordEvent]:
        """Extract transcript with word-level timestamps using OpenAI Whisper API."""
        print("  Extracting audio for transcription...")
        
        audio_path = os.path.join(self.artifacts_dir, "audio.mp3")
        
        try:
            run_ffmpeg([
                "ffmpeg", "-y", "-i", self.video_path,
                "-vn", "-acodec", "libmp3lame", "-q:a", "4",
                audio_path
            ], timeout=300, context="audio_extraction_transcript")
        except Exception as e:
            print(f"  Warning: FFmpeg audio extraction failed: {e}")
            return []
        
        if not os.path.exists(audio_path):
            print("  Warning: Audio extraction failed")
            return []
        
        print("  Transcribing with OpenAI Whisper API...")
        
        try:
            import openai
            api_key = os.environ.get('OpenAI_API_Key')
            if not api_key:
                print("  ERROR: OpenAI_API_Key not found in environment - AI transcription disabled")
                print("  ERROR: Clips will be generated without intelligent analysis!")
                return []
            print("  OpenAI API key found, connecting to Whisper...")
            client = openai.OpenAI(api_key=api_key)
            
            with open(audio_path, "rb") as audio_file:
                transcript = client.audio.transcriptions.create(
                    model="whisper-1",
                    file=audio_file,
                    response_format="verbose_json",
                    timestamp_granularities=["word"]
                )
            
            words = []
            if hasattr(transcript, 'words') and transcript.words:
                for i, word_data in enumerate(transcript.words):
                    words.append(WordEvent(
                        start=word_data.start,
                        end=word_data.end,
                        word=word_data.word,
                        confidence=1.0
                    ))
            elif hasattr(transcript, 'segments') and transcript.segments:
                for segment in transcript.segments:
                    if hasattr(segment, 'words') and segment.words:
                        for i, word_data in enumerate(segment.words):
                            words.append(WordEvent(
                                start=word_data.get('start', 0),
                                end=word_data.get('end', 0),
                                word=word_data.get('word', ''),
                                confidence=1.0
                            ))
                    else:
                        segment_words = segment.text.split()
                        segment_duration = segment.end - segment.start
                        word_duration = segment_duration / len(segment_words) if segment_words else 0
                        for j, word in enumerate(segment_words):
                            start = segment.start + (j * word_duration)
                            end = start + word_duration
                            words.append(WordEvent(
                                start=round(start, 3),
                                end=round(end, 3),
                                word=word,
                                confidence=0.8
                            ))
            
            print(f"  Extracted {len(words)} words")
            return words
            
        except Exception as e:
            print(f"  ERROR: Whisper transcription FAILED: {e}")
            print(f"  ERROR: Clips will be generated without AI-powered speech analysis!")
            import traceback
            traceback.print_exc()
            return []
        finally:
            if os.path.exists(audio_path):
                os.remove(audio_path)
    
    def _generate_speaker_segments(self, words: List[WordEvent]) -> List[SpeakerSegment]:
        """
        Generate simplified speaker segments based on pauses in speech.
        True diarization would require pyannote-audio or similar.
        """
        if not words:
            return []
        
        segments = []
        current_speaker = "SPEAKER_0"
        segment_start = words[0].start
        speaker_counter = 0
        
        PAUSE_THRESHOLD = 2.0
        
        for i in range(1, len(words)):
            gap = words[i].start - words[i-1].end
            
            if gap > PAUSE_THRESHOLD:
                segments.append(SpeakerSegment(
                    start=segment_start,
                    end=words[i-1].end,
                    speaker_id=current_speaker,
                    confidence=0.7
                ))
                speaker_counter = (speaker_counter + 1) % 2
                current_speaker = f"SPEAKER_{speaker_counter}"
                segment_start = words[i].start
        
        if words:
            segments.append(SpeakerSegment(
                start=segment_start,
                end=words[-1].end,
                speaker_id=current_speaker,
                confidence=0.7
            ))
        
        print(f"  Generated {len(segments)} speaker segments (simplified)")
        return segments
    
    def _detect_scenes(self, threshold: float = 30.0, progress_callback: Optional[Callable[[int], None]] = None) -> List[SceneBoundary]:
        """Detect scene boundaries using frame difference analysis."""
        print("  Detecting scene boundaries...")
        
        scenes = []
        prev_frame = None
        frame_num = 0
        
        self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        
        sample_rate = max(1, int(self.fps / 5))
        
        while True:
            ret, frame = self.cap.read()
            if not ret:
                break
            
            if frame_num % sample_rate == 0:
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                gray = cv2.resize(gray, (160, 90))
                
                if prev_frame is not None:
                    diff = cv2.absdiff(prev_frame, gray)
                    mean_diff = np.mean(diff)
                    
                    if mean_diff > threshold:
                        timestamp = frame_num / self.fps
                        scenes.append(SceneBoundary(
                            time=round(timestamp, 3),
                            confidence=min(1.0, mean_diff / 100),
                            scene_type="cut"
                        ))
                
                prev_frame = gray
            
            frame_num += 1
            
            if progress_callback and frame_num % (self.total_frames // 10 + 1) == 0:
                progress_callback(int((frame_num / self.total_frames) * 100))
        
        print(f"  Found {len(scenes)} scene boundaries")
        return scenes
    
    def _analyze_audio_energy(self, sample_interval: float = 0.5) -> List[AudioEnergy]:
        """Analyze audio energy levels over time."""
        print("  Analyzing audio energy...")
        
        audio_path = os.path.join(self.artifacts_dir, "audio_analysis.wav")
        
        try:
            run_ffmpeg([
                "ffmpeg", "-y", "-i", self.video_path,
                "-vn", "-acodec", "pcm_s16le", "-ar", "16000", "-ac", "1",
                audio_path
            ], timeout=300, context="audio_extraction_energy")
        except Exception:
            print("  Warning: Audio extraction for energy analysis failed")
            return []
        
        if not os.path.exists(audio_path):
            return []
        
        try:
            import wave
            
            with wave.open(audio_path, 'rb') as wav:
                sample_rate = wav.getframerate()
                n_channels = wav.getnchannels()
                n_frames = wav.getnframes()
                
                samples_per_interval = int(sample_rate * sample_interval)
                
                energy_data = []
                time = 0.0
                
                while True:
                    frames = wav.readframes(samples_per_interval)
                    if not frames:
                        break
                    
                    audio_data = np.frombuffer(frames, dtype=np.int16)
                    if len(audio_data) == 0:
                        break
                    
                    rms = np.sqrt(np.mean(audio_data.astype(float) ** 2))
                    normalized_energy = min(1.0, rms / 10000)
                    
                    is_spike = bool(normalized_energy > 0.5)
                    
                    energy_data.append(AudioEnergy(
                        time=round(time, 3),
                        energy=float(normalized_energy),
                        is_spike=is_spike
                    ))
                    
                    time += sample_interval
            
            print(f"  Analyzed {len(energy_data)} audio samples")
            return energy_data
            
        except Exception as e:
            print(f"  Warning: Audio energy analysis failed: {e}")
            return []
        finally:
            if os.path.exists(audio_path):
                os.remove(audio_path)
    
    def _analyze_motion(self, sample_rate: int = 6, progress_callback: Optional[Callable[[int], None]] = None) -> List[MotionStats]:
        """Analyze motion intensity throughout the video."""
        print("  Analyzing motion...")
        
        motion_data = []
        prev_frame = None
        frame_num = 0
        
        self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        
        while True:
            ret, frame = self.cap.read()
            if not ret:
                break
            
            if frame_num % sample_rate == 0:
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                gray = cv2.resize(gray, (160, 90))
                
                if prev_frame is not None:
                    diff = cv2.absdiff(prev_frame, gray)
                    motion_score = np.mean(diff)
                    normalized = min(1.0, motion_score / 50)
                    
                    timestamp = frame_num / self.fps
                    motion_data.append(MotionStats(
                        time=round(timestamp, 3),
                        magnitude=float(normalized),
                        is_spike=bool(normalized > 0.5)
                    ))
                
                prev_frame = gray
            
            frame_num += 1
            
            if progress_callback and frame_num % (self.total_frames // 10 + 1) == 0:
                progress_callback(int((frame_num / self.total_frames) * 100))
        
        print(f"  Analyzed {len(motion_data)} motion samples")
        return motion_data
    
    def _extract_ocr(self, sample_interval: float = 2.0, progress_callback: Optional[Callable[[int], None]] = None) -> List[OCREvent]:
        """Extract on-screen text using OCR (optional, slower)."""
        print("  Extracting on-screen text (OCR)...")
        
        try:
            import pytesseract
        except ImportError:
            print("  Warning: pytesseract not installed, skipping OCR")
            return []
        
        ocr_events = []
        sample_frames = int(self.fps * sample_interval)
        frame_num = 0
        current_text = ""
        text_start = 0.0
        
        self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        
        while True:
            ret, frame = self.cap.read()
            if not ret:
                break
            
            if frame_num % sample_frames == 0:
                timestamp = frame_num / self.fps
                
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                
                try:
                    text = pytesseract.image_to_string(gray, timeout=5).strip()
                except Exception:
                    text = ""
                
                if text and text != current_text:
                    if current_text:
                        ocr_events.append(OCREvent(
                            start=text_start,
                            end=timestamp,
                            text=current_text,
                            confidence=0.8
                        ))
                    current_text = text
                    text_start = timestamp
                elif not text and current_text:
                    ocr_events.append(OCREvent(
                        start=text_start,
                        end=timestamp,
                        text=current_text,
                        confidence=0.8
                    ))
                    current_text = ""
            
            frame_num += 1
            
            if progress_callback and frame_num % (self.total_frames // 10 + 1) == 0:
                progress_callback(int((frame_num / self.total_frames) * 100))
        
        if current_text:
            ocr_events.append(OCREvent(
                start=text_start,
                end=self.duration,
                text=current_text,
                confidence=0.8
            ))
        
        print(f"  Found {len(ocr_events)} OCR events")
        return ocr_events
    
    def _print_summary(self, timeline: TimelineJSON):
        """Print summary of extracted timeline."""
        print(f"\n{'='*60}")
        print("Timeline Summary")
        print(f"{'='*60}")
        print(f"Duration: {timeline.duration:.2f}s")
        print(f"Words: {len(timeline.words)}")
        print(f"Speaker Segments: {len(timeline.speakers)}")
        print(f"Scene Boundaries: {len(timeline.scenes)}")
        print(f"Audio Samples: {len(timeline.audio_energy)}")
        print(f"Motion Samples: {len(timeline.motion_stats)}")
        print(f"OCR Events: {len(timeline.ocr_events)}")
        print(f"{'='*60}\n")


def run_timeline_worker(video_path: str, 
                        output_dir: str = "artifacts",
                        video_id: Optional[int] = None,
                        enable_ocr: bool = False) -> Dict[str, Any]:
    """
    Convenience function to run the timeline worker.
    
    Args:
        video_path: Path to video file
        output_dir: Directory for artifacts
        video_id: Database video ID (optional)
        enable_ocr: Enable OCR text extraction
    
    Returns:
        Dict with timeline path and stats
    """
    worker = TimelineWorker(video_path, output_dir)
    timeline = worker.run(enable_ocr=enable_ocr)
    
    if video_id:
        timeline.video_id = video_id
        output_path = os.path.join(worker.artifacts_dir, "timeline.json")
        timeline.save(output_path)
    
    return {
        "timeline_path": os.path.join(worker.artifacts_dir, "timeline.json"),
        "video_id": video_id,
        "duration": timeline.duration,
        "word_count": len(timeline.words),
        "scene_count": len(timeline.scenes),
        "speaker_count": len(timeline.speakers),
        "audio_samples": len(timeline.audio_energy),
        "motion_samples": len(timeline.motion_stats),
        "ocr_events": len(timeline.ocr_events)
    }
