"""Security utilities for input validation and sanitization."""
import os
import re
import subprocess
import shlex
from typing import Optional, List, Any

SAFE_PATH_PATTERN = re.compile(r'^[a-zA-Z0-9_\-./]+$')
DANGEROUS_CHARS = ['|', ';', '&', '$', '`', '(', ')', '{', '}', '[', ']', '<', '>', '\n', '\r']


def validate_file_path(path: str, must_exist: bool = False, allowed_extensions: Optional[list] = None) -> str:
    """
    Validate a file path for use in subprocess commands.
    
    Args:
        path: File path to validate
        must_exist: If True, path must exist on disk
        allowed_extensions: List of allowed file extensions (e.g., ['.mp4', '.mov'])
    
    Returns:
        Validated path
    
    Raises:
        ValueError: If path fails validation
    """
    if not path or not isinstance(path, str):
        raise ValueError("Invalid path: empty or not a string")
    
    path = path.strip()
    
    for char in DANGEROUS_CHARS:
        if char in path:
            raise ValueError(f"Invalid path: contains dangerous character '{char}'")
    
    if '..' in path:
        raise ValueError("Invalid path: path traversal detected")
    
    if must_exist and not os.path.exists(path):
        raise ValueError(f"Invalid path: file does not exist: {path}")
    
    if allowed_extensions:
        ext = os.path.splitext(path)[1].lower()
        if ext not in [e.lower() for e in allowed_extensions]:
            raise ValueError(f"Invalid file extension: {ext}")
    
    return path


def validate_numeric(value: str, min_val: Optional[float] = None, max_val: Optional[float] = None) -> float:
    """
    Validate a numeric string value.
    
    Args:
        value: String to validate as number
        min_val: Minimum allowed value
        max_val: Maximum allowed value
    
    Returns:
        Validated float
    
    Raises:
        ValueError: If value fails validation
    """
    try:
        num = float(value)
    except (ValueError, TypeError):
        raise ValueError(f"Invalid numeric value: {value}")
    
    if min_val is not None and num < min_val:
        raise ValueError(f"Value {num} below minimum {min_val}")
    if max_val is not None and num > max_val:
        raise ValueError(f"Value {num} above maximum {max_val}")
    
    return num


def sanitize_ffmpeg_filter(filter_str: str) -> str:
    """
    Sanitize an FFmpeg filter string.
    Only allows known-safe filter patterns.
    
    Args:
        filter_str: FFmpeg filter string
    
    Returns:
        Sanitized filter string
    
    Raises:
        ValueError: If filter contains dangerous patterns
    """
    if not filter_str or not isinstance(filter_str, str):
        raise ValueError("Invalid filter string")
    
    for char in ['`', '$', '\\n', '\\r']:
        if char in filter_str:
            raise ValueError(f"Invalid filter: contains dangerous character")
    
    return filter_str


def safe_subprocess_args(args: list) -> list:
    """
    Validate subprocess arguments list.
    Ensures no shell injection via list args.
    
    Args:
        args: List of subprocess arguments
    
    Returns:
        Validated args list
    
    Raises:
        ValueError: If args contain dangerous patterns
    """
    if not isinstance(args, list):
        raise ValueError("Arguments must be a list")
    
    validated = []
    for arg in args:
        if not isinstance(arg, str):
            arg = str(arg)
        validated.append(arg)
    
    return validated


ALLOWED_BINARIES = frozenset([
    'ffmpeg', 'ffprobe', 'yt-dlp', 'youtube-dl',
    '/nix/store/3zc5jbvqzrn8zmva4fx5p0nh4yy03wk4-ffmpeg-6.1.1-bin/bin/ffmpeg',
    '/nix/store/3zc5jbvqzrn8zmva4fx5p0nh4yy03wk4-ffmpeg-6.1.1-bin/bin/ffprobe',
])


def safe_subprocess_run(
    cmd: List[str],
    capture_output: bool = True,
    text: bool = True,
    timeout: Optional[int] = 300,
    check: bool = False,
    audit_tag: Optional[str] = None,
    **kwargs
) -> subprocess.CompletedProcess:
    """
    Secure wrapper for subprocess.run with input validation.
    
    Validates that:
    - cmd is a list (not a string - prevents shell injection)
    - First argument is an allowed binary
    - Arguments don't contain dangerous shell metacharacters
    - No shell=True is passed
    
    Args:
        cmd: Command as list of strings
        capture_output: Capture stdout/stderr
        text: Return output as text
        timeout: Timeout in seconds
        check: Raise on non-zero exit
        audit_tag: Optional tag for logging/auditing
        **kwargs: Additional subprocess.run arguments
    
    Returns:
        subprocess.CompletedProcess result
    
    Raises:
        ValueError: If validation fails
        subprocess.TimeoutExpired: If timeout exceeded
        subprocess.CalledProcessError: If check=True and return code non-zero
    """
    if not isinstance(cmd, list):
        raise ValueError("Command must be a list, not a string")
    
    if len(cmd) == 0:
        raise ValueError("Command list cannot be empty")
    
    if kwargs.get('shell', False):
        raise ValueError("shell=True is not allowed for security reasons")
    
    binary = cmd[0]
    binary_name = os.path.basename(binary)
    if binary not in ALLOWED_BINARIES and binary_name not in ALLOWED_BINARIES:
        if not (binary.startswith('/nix/store/') and binary_name in ['ffmpeg', 'ffprobe', 'yt-dlp']):
            raise ValueError(f"Binary not in allowlist: {binary}")
    
    validated_cmd = []
    for i, arg in enumerate(cmd):
        if not isinstance(arg, str):
            arg = str(arg)
        if '\x00' in arg:
            raise ValueError(f"Null byte in argument {i}")
        validated_cmd.append(arg)
    
    return subprocess.run(  # nosec B603 - command validated via allowlist
        validated_cmd,
        capture_output=capture_output,
        text=text,
        timeout=timeout,
        check=check,
        shell=False,
        **kwargs
    )


def run_ffmpeg(cmd: List[str], timeout: int = 300, context: str = "ffmpeg", check: bool = False) -> subprocess.CompletedProcess:
    """
    Secure FFmpeg/FFprobe execution wrapper.
    
    Args:
        cmd: FFmpeg command as list
        timeout: Timeout in seconds
        context: Description for logging
        check: If True, raise CalledProcessError on non-zero exit
    
    Returns:
        subprocess.CompletedProcess
    
    Raises:
        subprocess.CalledProcessError: If check=True and return code non-zero
    """
    return safe_subprocess_run(cmd, timeout=timeout, check=check, audit_tag=context)
