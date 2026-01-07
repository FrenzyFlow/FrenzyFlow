"""
Elite Asset Optimizer - WebP conversion, image compression, and asset management.
Optimizes images and static assets for faster loading.
"""
import os
import subprocess
import logging
import hashlib
from typing import Optional, Tuple, Dict, Any
from pathlib import Path
from services.security_utils import run_ffmpeg

logger = logging.getLogger(__name__)

QUALITY_PRESETS = {
    "thumbnail": {"quality": 60, "max_width": 480},
    "preview": {"quality": 75, "max_width": 854},
    "standard": {"quality": 80, "max_width": 1280},
    "high": {"quality": 90, "max_width": 1920},
}


def get_image_dimensions(image_path: str) -> Optional[Tuple[int, int]]:
    """Get image dimensions using ffprobe."""
    try:
        result = run_ffmpeg([
            "ffprobe",
            "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=width,height",
            "-of", "csv=p=0",
            image_path
        ], timeout=10, context="get_image_dimensions")
        
        if result.returncode == 0 and result.stdout.strip():
            parts = result.stdout.strip().split(',')
            if len(parts) >= 2:
                return int(parts[0]), int(parts[1])
    except Exception as e:
        logger.warning(f"Failed to get image dimensions: {e}")
    return None


def convert_to_webp(
    input_path: str,
    output_path: str = None,
    quality: int = 80,
    max_width: int = None
) -> Optional[str]:
    """
    Convert an image to WebP format with optional resizing.
    
    Args:
        input_path: Source image path
        output_path: Destination path (auto-generated if None)
        quality: WebP quality (0-100)
        max_width: Maximum width for resize
    
    Returns:
        Output path if successful, None otherwise
    """
    if not os.path.exists(input_path):
        logger.error(f"Input file not found: {input_path}")
        return None
    
    if output_path is None:
        base = os.path.splitext(input_path)[0]
        output_path = f"{base}.webp"
    
    try:
        cmd = ["ffmpeg", "-i", input_path]
        
        vf_filters = []
        if max_width:
            dims = get_image_dimensions(input_path)
            if dims and dims[0] > max_width:
                vf_filters.append(f"scale={max_width}:-1")
        
        if vf_filters:
            cmd.extend(["-vf", ",".join(vf_filters)])
        
        cmd.extend([
            "-c:v", "libwebp",
            "-quality", str(quality),
            "-y",
            output_path
        ])
        
        result = run_ffmpeg(cmd, timeout=60, context="convert_to_webp")
        
        if result.returncode == 0 and os.path.exists(output_path):
            original_size = os.path.getsize(input_path)
            new_size = os.path.getsize(output_path)
            savings = (1 - new_size / original_size) * 100
            logger.info(f"WebP conversion: {original_size} -> {new_size} bytes ({savings:.1f}% savings)")
            return output_path
        else:
            logger.error(f"WebP conversion failed: {result.stderr.decode()[:200]}")
            
    except Exception as e:
        logger.error(f"WebP conversion error: {e}")
    
    return None


def optimize_image(
    input_path: str,
    preset: str = "standard",
    output_dir: str = None,
    keep_format: bool = False
) -> Optional[str]:
    """
    Optimize an image using preset configuration.
    
    Args:
        input_path: Source image path
        preset: Quality preset name
        output_dir: Output directory (same as input if None)
        keep_format: If True, keep original format instead of WebP
    
    Returns:
        Optimized image path if successful
    """
    if preset not in QUALITY_PRESETS:
        preset = "standard"
    
    config = QUALITY_PRESETS[preset]
    
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)
        filename = os.path.basename(input_path)
        base = os.path.splitext(filename)[0]
        ext = ".webp" if not keep_format else os.path.splitext(filename)[1]
        output_path = os.path.join(output_dir, f"{base}_opt{ext}")
    else:
        base = os.path.splitext(input_path)[0]
        output_path = f"{base}_opt.webp"
    
    return convert_to_webp(
        input_path,
        output_path,
        quality=config["quality"],
        max_width=config["max_width"]
    )


def generate_responsive_images(
    input_path: str,
    output_dir: str,
    sizes: list = None
) -> Dict[str, str]:
    """
    Generate multiple sizes of an image for responsive loading.
    
    Args:
        input_path: Source image path
        output_dir: Output directory
        sizes: List of width sizes (default: [320, 640, 1024, 1920])
    
    Returns:
        Dictionary mapping size to output path
    """
    if sizes is None:
        sizes = [320, 640, 1024, 1920]
    
    os.makedirs(output_dir, exist_ok=True)
    
    base = os.path.splitext(os.path.basename(input_path))[0]
    results = {}
    
    for size in sizes:
        output_path = os.path.join(output_dir, f"{base}_{size}w.webp")
        result = convert_to_webp(
            input_path,
            output_path,
            quality=80,
            max_width=size
        )
        if result:
            results[f"{size}w"] = result
    
    return results


def get_content_hash(file_path: str) -> str:
    """Generate content hash for cache busting."""
    with open(file_path, 'rb') as f:
        return hashlib.md5(f.read()).hexdigest()[:8]


def minify_css(css_content: str) -> str:
    """Simple CSS minification."""
    import re
    css = css_content
    css = re.sub(r'/\*.*?\*/', '', css, flags=re.DOTALL)
    css = re.sub(r'\s+', ' ', css)
    css = re.sub(r'\s*([{};:,])\s*', r'\1', css)
    css = css.strip()
    return css


def minify_js(js_content: str) -> str:
    """Simple JS minification (removes comments and extra whitespace)."""
    import re
    js = js_content
    js = re.sub(r'//.*?$', '', js, flags=re.MULTILINE)
    js = re.sub(r'/\*.*?\*/', '', js, flags=re.DOTALL)
    js = re.sub(r'\n\s*\n', '\n', js)
    return js.strip()


class AssetOptimizer:
    """Manages asset optimization with caching."""
    
    def __init__(self, cache_dir: str = "static/optimized"):
        self.cache_dir = cache_dir
        os.makedirs(cache_dir, exist_ok=True)
        self._processed: Dict[str, str] = {}
    
    def optimize(self, asset_path: str, preset: str = "standard") -> str:
        """Optimize an asset and cache the result."""
        if asset_path in self._processed:
            cached = self._processed[asset_path]
            if os.path.exists(cached):
                return cached
        
        result = optimize_image(asset_path, preset, self.cache_dir)
        if result:
            self._processed[asset_path] = result
            return result
        
        return asset_path
    
    def get_stats(self) -> Dict[str, Any]:
        """Get optimization statistics."""
        total_original = 0
        total_optimized = 0
        
        for original, optimized in self._processed.items():
            if os.path.exists(original) and os.path.exists(optimized):
                total_original += os.path.getsize(original)
                total_optimized += os.path.getsize(optimized)
        
        return {
            "files_optimized": len(self._processed),
            "original_bytes": total_original,
            "optimized_bytes": total_optimized,
            "savings_bytes": total_original - total_optimized,
            "savings_percent": round((1 - total_optimized / total_original) * 100, 2) if total_original > 0 else 0
        }


optimizer = AssetOptimizer()
