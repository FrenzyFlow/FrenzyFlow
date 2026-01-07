"""
Elite Parallel Clip Renderer - Process multiple clips simultaneously using multiprocessing.
Provides significant speedup for batch clip generation with progress tracking.
"""
import os
import subprocess
import logging
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import List, Dict, Any, Optional, Callable
import multiprocessing as mp
from services.security_utils import safe_subprocess_run, run_ffmpeg

logger = logging.getLogger(__name__)

MAX_WORKERS = min(4, mp.cpu_count())


@dataclass
class RenderJob:
    """Represents a single clip rendering job."""
    job_id: str
    video_path: str
    output_path: str
    start_time: float
    end_time: float
    aspect_ratio: str = "original"
    caption_file: Optional[str] = None
    crop_filter: Optional[str] = None
    use_gpu: bool = False


@dataclass
class RenderResult:
    """Result of a render job."""
    job_id: str
    success: bool
    output_path: Optional[str]
    duration_ms: float
    error: Optional[str] = None


def get_ffmpeg_gpu_encoder() -> Optional[str]:
    """Detect available GPU encoder."""
    try:
        result = run_ffmpeg(
            ["ffmpeg", "-encoders"],
            timeout=10,
            context="detect_encoders"
        )
        encoders = result.stdout
        
        if "h264_nvenc" in encoders:
            return "h264_nvenc"
        elif "h264_videotoolbox" in encoders:
            return "h264_videotoolbox"
        elif "h264_vaapi" in encoders:
            return "h264_vaapi"
        elif "h264_qsv" in encoders:
            return "h264_qsv"
    except Exception as e:
        logger.warning(f"GPU encoder detection failed: {e}")
    return None


GPU_ENCODER = get_ffmpeg_gpu_encoder()


def render_clip_worker(job: RenderJob, progress_callback: Optional[Callable[[float], None]] = None) -> RenderResult:
    """
    Worker function that renders a single clip.
    Uses ffmpeg-progress-yield for real-time progress tracking.
    """
    from ffmpeg_progress_yield import FfmpegProgress
    
    start_time = time.time()
    
    try:
        duration = job.end_time - job.start_time
        
        encoder = "libx264"
        encoder_opts = ["-preset", "fast"]
        
        if job.use_gpu and GPU_ENCODER:
            encoder = GPU_ENCODER
            if encoder == "h264_nvenc":
                encoder_opts = ["-preset", "p4", "-tune", "hq"]
            elif encoder == "h264_videotoolbox":
                encoder_opts = ["-q:v", "65"]
            elif encoder == "h264_vaapi":
                encoder_opts = ["-qp", "23"]
            else:
                encoder_opts = []
        
        cmd = [
            "ffmpeg",
            "-accurate_seek",
            "-ss", str(job.start_time),
            "-i", job.video_path,
            "-t", str(duration)
        ]
        
        vf_filters = []
        if job.crop_filter:
            vf_filters.append(job.crop_filter)
        
        if job.caption_file and os.path.exists(job.caption_file):
            escaped_path = job.caption_file.replace("\\", "/").replace(":", "\\:")
            vf_filters.append(f"subtitles='{escaped_path}'")
        
        if vf_filters:
            cmd.extend(["-vf", ",".join(vf_filters)])
        
        cmd.extend([
            "-c:v", encoder,
            *encoder_opts,
            "-vsync", "cfr",
            "-r", "30",
            "-c:a", "aac",
            "-af", "loudnorm=I=-14:TP=-1:LRA=11,aresample=async=1:first_pts=0",
            "-avoid_negative_ts", "make_zero",
            "-movflags", "+faststart",
            "-y",
            job.output_path
        ])
        
        last_progress = 0
        with FfmpegProgress(cmd) as ff:
            for progress in ff.run_command_with_progress(duration_override=duration):
                if progress_callback and progress > last_progress:
                    last_progress = progress
                    progress_callback(progress)
        
        if not os.path.exists(job.output_path):
            raise Exception("Output file was not created")
        
        elapsed_ms = (time.time() - start_time) * 1000
        return RenderResult(
            job_id=job.job_id,
            success=True,
            output_path=job.output_path,
            duration_ms=elapsed_ms
        )
        
    except Exception as e:
        elapsed_ms = (time.time() - start_time) * 1000
        logger.error(f"Render job {job.job_id} failed: {e}")
        
        if "ffmpeg" in str(e).lower() or "returncode" in str(e).lower():
            try:
                result = run_ffmpeg(
                    cmd,
                    timeout=300,
                    context="render_fallback"
                )
                if result.returncode != 0:
                    error_msg = f"FFmpeg error: {result.stderr[-500:] if result.stderr else 'Unknown error'}"
                else:
                    error_msg = str(e)
            except:
                error_msg = str(e)
        else:
            error_msg = str(e)
        
        return RenderResult(
            job_id=job.job_id,
            success=False,
            output_path=None,
            duration_ms=elapsed_ms,
            error=error_msg
        )


class ParallelRenderer:
    """
    Manages parallel rendering of multiple clips.
    Uses ProcessPoolExecutor for CPU-bound FFmpeg operations.
    """
    
    def __init__(self, max_workers: int = None, use_gpu: bool = True):
        self.max_workers = max_workers or MAX_WORKERS
        self.use_gpu = use_gpu and GPU_ENCODER is not None
        self.gpu_encoder = GPU_ENCODER if self.use_gpu else None
        logger.info(f"ParallelRenderer initialized: workers={self.max_workers}, gpu={self.gpu_encoder}")
    
    def render_clips(
        self,
        jobs: List[RenderJob],
        progress_callback: Optional[Callable[[int, int, RenderResult], None]] = None
    ) -> List[RenderResult]:
        """
        Render multiple clips in parallel.
        
        Args:
            jobs: List of RenderJob objects
            progress_callback: Optional callback(completed, total, result) for progress updates
        
        Returns:
            List of RenderResult objects in the same order as input jobs
        """
        if not jobs:
            return []
        
        for job in jobs:
            job.use_gpu = self.use_gpu
        
        results = [None] * len(jobs)
        job_to_index = {job.job_id: i for i, job in enumerate(jobs)}
        
        completed = 0
        total = len(jobs)
        
        start_time = time.time()
        
        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            future_to_job = {executor.submit(render_clip_worker, job): job for job in jobs}
            
            for future in as_completed(future_to_job):
                job = future_to_job[future]
                try:
                    result = future.result()
                except Exception as e:
                    result = RenderResult(
                        job_id=job.job_id,
                        success=False,
                        output_path=None,
                        duration_ms=0,
                        error=str(e)
                    )
                
                idx = job_to_index[result.job_id]
                results[idx] = result
                completed += 1
                
                if progress_callback:
                    try:
                        progress_callback(completed, total, result)
                    except Exception as e:
                        logger.warning(f"Progress callback error: {e}")
        
        total_time = (time.time() - start_time) * 1000
        success_count = sum(1 for r in results if r and r.success)
        
        logger.info(
            f"Parallel render complete: {success_count}/{total} succeeded "
            f"in {total_time:.0f}ms ({total_time/total:.0f}ms avg per clip)"
        )
        
        return results
    
    def render_single(self, job: RenderJob) -> RenderResult:
        """Render a single clip (convenience method)."""
        job.use_gpu = self.use_gpu
        return render_clip_worker(job)
    
    @property
    def capabilities(self) -> Dict[str, Any]:
        """Return renderer capabilities."""
        return {
            "max_workers": self.max_workers,
            "gpu_available": GPU_ENCODER is not None,
            "gpu_encoder": GPU_ENCODER,
            "using_gpu": self.use_gpu
        }


renderer = ParallelRenderer()


def render_clips_parallel(
    clips: List[Dict],
    video_path: str,
    output_dir: str,
    aspect_ratio: str = "original",
    progress_callback: Optional[Callable] = None
) -> List[Dict]:
    """
    Convenience function to render clips in parallel.
    
    Args:
        clips: List of clip dictionaries with start_time, end_time, clip_number
        video_path: Source video path
        output_dir: Directory for output clips
        aspect_ratio: Target aspect ratio
        progress_callback: Optional progress callback
    
    Returns:
        List of clip dictionaries with updated paths and render stats
    """
    os.makedirs(output_dir, exist_ok=True)
    
    jobs = []
    for clip in clips:
        clip_num = clip.get("clip_number", len(jobs) + 1)
        output_path = os.path.join(output_dir, f"clip_{clip_num}.mp4")
        
        job = RenderJob(
            job_id=f"clip_{clip_num}",
            video_path=video_path,
            output_path=output_path,
            start_time=clip["start_time"],
            end_time=clip["end_time"],
            aspect_ratio=aspect_ratio,
            caption_file=clip.get("caption_file"),
            crop_filter=clip.get("crop_filter")
        )
        jobs.append(job)
    
    results = renderer.render_clips(jobs, progress_callback)
    
    for clip, result in zip(clips, results):
        if result.success:
            clip["path"] = result.output_path
            clip["render_time_ms"] = result.duration_ms
            clip["gpu_rendered"] = renderer.use_gpu
        else:
            clip["render_error"] = result.error
    
    return clips
