import cv2
import numpy as np
import os
import json
from datetime import datetime
from pathlib import Path


class VideoAnalyzer:
    """Analyzes video content including metadata, scenes, and frame extraction."""
    
    def __init__(self, video_path):
        self.video_path = video_path
        self.video_name = Path(video_path).stem
        self.cap = None
        self.metadata = {}
        
    def __enter__(self):
        self.cap = cv2.VideoCapture(self.video_path)
        if not self.cap.isOpened():
            raise ValueError(f"Cannot open video file: {self.video_path}")
        return self
        
    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.cap:
            self.cap.release()
    
    def get_metadata(self):
        """Extract video metadata."""
        width = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = self.cap.get(cv2.CAP_PROP_FPS)
        
        # Handle videos with variable frame rate or fps=0
        if fps <= 0:
            fps = 30.0  # Default to 30 fps
            print("  ⚠️  Warning: FPS not detected, using default 30 fps")
        
        frame_count = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT))
        duration = frame_count / fps if fps > 0 else 0
        
        # Get file size
        file_size = os.path.getsize(self.video_path)
        file_size_mb = file_size / (1024 * 1024)
        
        self.metadata = {
            "filename": os.path.basename(self.video_path),
            "resolution": f"{width}x{height}",
            "width": width,
            "height": height,
            "fps": round(fps, 2),
            "total_frames": frame_count,
            "duration_seconds": round(duration, 2),
            "duration_formatted": self._format_duration(duration),
            "file_size_mb": round(file_size_mb, 2),
            "file_size_bytes": file_size,
        }
        
        return self.metadata
    
    def _format_duration(self, seconds):
        """Format duration as HH:MM:SS."""
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        secs = int(seconds % 60)
        
        if hours > 0:
            return f"{hours:02d}:{minutes:02d}:{secs:02d}"
        else:
            return f"{minutes:02d}:{secs:02d}"
    
    def detect_scenes(self, threshold=30.0):
        """Detect scene changes in the video."""
        print("🎬 Detecting scenes...")
        
        scenes = []
        prev_frame = None
        frame_num = 0
        
        # Ensure fps is valid for timestamp calculation
        fps = self.metadata['fps']
        if fps <= 0:
            fps = 30.0
        
        self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        
        while True:
            ret, frame = self.cap.read()
            if not ret:
                break
            
            # Convert to grayscale for comparison
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            
            if prev_frame is not None:
                # Calculate frame difference
                diff = cv2.absdiff(prev_frame, gray)
                mean_diff = np.mean(diff)
                
                # If difference exceeds threshold, it's a scene change
                if mean_diff > threshold:
                    timestamp = frame_num / fps
                    scenes.append({
                        "frame": frame_num,
                        "timestamp": round(timestamp, 2),
                        "timestamp_formatted": self._format_duration(timestamp),
                        "difference_score": round(mean_diff, 2)
                    })
            
            prev_frame = gray
            frame_num += 1
            
            # Progress indicator
            if frame_num % 100 == 0:
                progress = (frame_num / self.metadata['total_frames']) * 100
                print(f"  Progress: {progress:.1f}%", end='\r')
        
        print(f"\n  Found {len(scenes)} scene changes")
        return scenes
    
    def extract_key_frames(self, num_frames=10, output_dir="frames"):
        """Extract key frames evenly distributed throughout the video."""
        print(f"📸 Extracting {num_frames} key frames...")
        
        # Create output directory
        frame_dir = os.path.join(output_dir, self.video_name)
        os.makedirs(frame_dir, exist_ok=True)
        
        total_frames = self.metadata['total_frames']
        interval = max(1, total_frames // num_frames)
        
        # Ensure fps is valid for timestamp calculation
        fps = self.metadata['fps']
        if fps <= 0:
            fps = 30.0
        
        extracted_frames = []
        
        for i in range(num_frames):
            frame_num = i * interval
            if frame_num >= total_frames:
                break
            
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, frame_num)
            ret, frame = self.cap.read()
            
            if ret:
                timestamp = frame_num / fps
                filename = f"frame_{i+1:03d}_t{int(timestamp)}s.jpg"
                filepath = os.path.join(frame_dir, filename)
                
                cv2.imwrite(filepath, frame)
                extracted_frames.append({
                    "filename": filename,
                    "frame_number": frame_num,
                    "timestamp": round(timestamp, 2),
                    "path": filepath
                })
                
                print(f"  Saved: {filename}")
        
        return extracted_frames
    
    def analyze_brightness(self, sample_rate=30):
        """Analyze average brightness throughout the video."""
        print("💡 Analyzing brightness...")
        
        brightness_values = []
        frame_num = 0
        
        self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        
        while True:
            ret, frame = self.cap.read()
            if not ret:
                break
            
            # Sample every Nth frame
            if frame_num % sample_rate == 0:
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                brightness = np.mean(gray)
                brightness_values.append(brightness)
            
            frame_num += 1
        
        if brightness_values:
            avg_brightness = np.mean(brightness_values)
            min_brightness = np.min(brightness_values)
            max_brightness = np.max(brightness_values)
            
            return {
                "average": round(avg_brightness, 2),
                "min": round(min_brightness, 2),
                "max": round(max_brightness, 2),
                "samples": len(brightness_values)
            }
        
        return None
    
    def analyze_motion(self, sample_rate=10):
        """Analyze motion intensity in the video."""
        print("🏃 Analyzing motion...")
        
        motion_scores = []
        prev_frame = None
        frame_num = 0
        
        self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        
        while True:
            ret, frame = self.cap.read()
            if not ret:
                break
            
            if frame_num % sample_rate == 0:
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                
                if prev_frame is not None:
                    diff = cv2.absdiff(prev_frame, gray)
                    motion_score = np.mean(diff)
                    motion_scores.append(motion_score)
                
                prev_frame = gray
            
            frame_num += 1
        
        if motion_scores:
            return {
                "average_motion": round(np.mean(motion_scores), 2),
                "max_motion": round(np.max(motion_scores), 2),
                "min_motion": round(np.min(motion_scores), 2)
            }
        
        return None
    
    def full_analysis(self, extract_frames=True, num_frames=10):
        """Perform complete video analysis."""
        print(f"\n{'='*60}")
        print(f"🎥 Analyzing: {self.video_name}")
        print(f"{'='*60}\n")
        
        # Get metadata
        print("📊 Extracting metadata...")
        metadata = self.get_metadata()
        
        # Display basic info
        print(f"  Duration: {metadata['duration_formatted']}")
        print(f"  Resolution: {metadata['resolution']}")
        print(f"  FPS: {metadata['fps']}")
        print(f"  Total Frames: {metadata['total_frames']}")
        print(f"  File Size: {metadata['file_size_mb']} MB\n")
        
        # Analyze brightness
        brightness = self.analyze_brightness()
        
        # Analyze motion
        motion = self.analyze_motion()
        
        # Detect scenes
        scenes = self.detect_scenes()
        
        # Extract key frames
        extracted_frames = []
        if extract_frames:
            extracted_frames = self.extract_key_frames(num_frames)
        
        # Compile full report
        report = {
            "video_name": self.video_name,
            "analysis_date": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "metadata": metadata,
            "brightness_analysis": brightness,
            "motion_analysis": motion,
            "scene_detection": {
                "total_scenes": len(scenes),
                "scenes": scenes
            },
            "extracted_frames": extracted_frames
        }
        
        return report
    
    def save_report(self, report, output_dir="analysis"):
        """Save analysis report to JSON file."""
        os.makedirs(output_dir, exist_ok=True)
        
        filename = f"{self.video_name}_analysis.json"
        filepath = os.path.join(output_dir, filename)
        
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(report, f, indent=2, ensure_ascii=False)
        
        print(f"\n✅ Analysis report saved: {filepath}")
        return filepath
    
    def print_summary(self, report):
        """Print a summary of the analysis."""
        print(f"\n{'='*60}")
        print("📋 ANALYSIS SUMMARY")
        print(f"{'='*60}")
        
        meta = report['metadata']
        print(f"Video: {meta['filename']}")
        print(f"Duration: {meta['duration_formatted']} ({meta['duration_seconds']}s)")
        print(f"Resolution: {meta['resolution']}")
        print(f"Frame Rate: {meta['fps']} fps")
        print(f"Total Frames: {meta['total_frames']}")
        print(f"File Size: {meta['file_size_mb']} MB")
        
        if report.get('brightness_analysis'):
            bright = report['brightness_analysis']
            print(f"\nBrightness:")
            print(f"  Average: {bright['average']}/255")
            print(f"  Range: {bright['min']} - {bright['max']}")
        
        if report.get('motion_analysis'):
            motion = report['motion_analysis']
            print(f"\nMotion:")
            print(f"  Average Motion: {motion['average_motion']}")
            print(f"  Max Motion: {motion['max_motion']}")
        
        scenes = report.get('scene_detection', {})
        print(f"\nScenes Detected: {scenes.get('total_scenes', 0)}")
        
        frames = report.get('extracted_frames', [])
        print(f"Key Frames Extracted: {len(frames)}")
        
        print(f"\n{'='*60}\n")


def analyze_video(video_path, extract_frames=True, num_frames=10):
    """Main function to analyze a video file."""
    if not os.path.exists(video_path):
        print(f"❌ Error: Video file not found: {video_path}")
        return None
    
    try:
        with VideoAnalyzer(video_path) as analyzer:
            report = analyzer.full_analysis(extract_frames, num_frames)
            analyzer.print_summary(report)
            report_path = analyzer.save_report(report)
            return report
    except Exception as e:
        print(f"❌ Analysis failed: {e}")
        return None


def analyze_directory(directory="downloads", extract_frames=True):
    """Analyze all video files in a directory."""
    if not os.path.exists(directory):
        print(f"❌ Directory not found: {directory}")
        return
    
    # Find all video files
    video_extensions = ['.mp4', '.avi', '.mov', '.mkv', '.flv', '.wmv']
    video_files = []
    
    for file in os.listdir(directory):
        if any(file.lower().endswith(ext) for ext in video_extensions):
            video_files.append(os.path.join(directory, file))
    
    if not video_files:
        print(f"❌ No video files found in {directory}")
        return
    
    print(f"Found {len(video_files)} video(s) to analyze\n")
    
    results = []
    for i, video_path in enumerate(video_files, 1):
        print(f"\n[{i}/{len(video_files)}] Processing: {os.path.basename(video_path)}")
        report = analyze_video(video_path, extract_frames)
        if report:
            results.append(report)
    
    print(f"\n✅ Completed analysis of {len(results)} video(s)")
    return results
