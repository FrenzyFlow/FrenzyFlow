"""
Elite Lazy Module Loader - Defer loading heavy libraries until needed.
Reduces startup time and memory usage significantly.
"""
import sys
import time
import logging
import importlib
from typing import Any, Optional, Dict
from functools import wraps

logger = logging.getLogger(__name__)

_loaded_modules: Dict[str, Any] = {}
_load_times: Dict[str, float] = {}


class LazyModule:
    """Proxy for lazily-loaded modules."""
    
    def __init__(self, module_name: str):
        self._module_name = module_name
        self._module = None
    
    def _load(self):
        if self._module is None:
            start = time.time()
            self._module = importlib.import_module(self._module_name)
            elapsed = (time.time() - start) * 1000
            _loaded_modules[self._module_name] = self._module
            _load_times[self._module_name] = elapsed
            logger.info(f"Lazy loaded {self._module_name} in {elapsed:.1f}ms")
        return self._module
    
    def __getattr__(self, name: str) -> Any:
        return getattr(self._load(), name)
    
    def __dir__(self):
        return dir(self._load())


def lazy_import(module_name: str) -> LazyModule:
    """Create a lazy import proxy for a module."""
    return LazyModule(module_name)


def get_cv2():
    """Get OpenCV module (lazy loaded)."""
    if 'cv2' not in _loaded_modules:
        start = time.time()
        import cv2
        _loaded_modules['cv2'] = cv2
        _load_times['cv2'] = (time.time() - start) * 1000
        logger.info(f"Lazy loaded cv2 in {_load_times['cv2']:.1f}ms")
    return _loaded_modules['cv2']


def get_mediapipe():
    """Get MediaPipe module (lazy loaded)."""
    if 'mediapipe' not in _loaded_modules:
        start = time.time()
        import mediapipe
        _loaded_modules['mediapipe'] = mediapipe
        _load_times['mediapipe'] = (time.time() - start) * 1000
        logger.info(f"Lazy loaded mediapipe in {_load_times['mediapipe']:.1f}ms")
    return _loaded_modules['mediapipe']


def get_numpy():
    """Get NumPy module (lazy loaded)."""
    if 'numpy' not in _loaded_modules:
        start = time.time()
        import numpy
        _loaded_modules['numpy'] = numpy
        _load_times['numpy'] = (time.time() - start) * 1000
        logger.info(f"Lazy loaded numpy in {_load_times['numpy']:.1f}ms")
    return _loaded_modules['numpy']


def get_librosa():
    """Get Librosa module (lazy loaded)."""
    if 'librosa' not in _loaded_modules:
        start = time.time()
        import librosa
        _loaded_modules['librosa'] = librosa
        _load_times['librosa'] = (time.time() - start) * 1000
        logger.info(f"Lazy loaded librosa in {_load_times['librosa']:.1f}ms")
    return _loaded_modules['librosa']


def get_openai():
    """Get OpenAI module (lazy loaded)."""
    if 'openai' not in _loaded_modules:
        start = time.time()
        from openai import OpenAI
        _loaded_modules['openai'] = OpenAI
        _load_times['openai'] = (time.time() - start) * 1000
        logger.info(f"Lazy loaded openai in {_load_times['openai']:.1f}ms")
    return _loaded_modules['openai']


def requires_module(*module_names: str):
    """Decorator that ensures modules are loaded before function execution."""
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            for module_name in module_names:
                if module_name == 'cv2':
                    get_cv2()
                elif module_name == 'mediapipe':
                    get_mediapipe()
                elif module_name == 'numpy':
                    get_numpy()
                elif module_name == 'librosa':
                    get_librosa()
                elif module_name == 'openai':
                    get_openai()
            return func(*args, **kwargs)
        return wrapper
    return decorator


def get_load_stats() -> Dict[str, Any]:
    """Get statistics about loaded modules."""
    return {
        "loaded_modules": list(_loaded_modules.keys()),
        "load_times_ms": _load_times.copy(),
        "total_load_time_ms": sum(_load_times.values()),
        "module_count": len(_loaded_modules)
    }


def preload_modules(*module_names: str):
    """Preload specified modules in the background."""
    import threading
    
    def _preload():
        for name in module_names:
            try:
                if name == 'cv2':
                    get_cv2()
                elif name == 'mediapipe':
                    get_mediapipe()
                elif name == 'numpy':
                    get_numpy()
                elif name == 'librosa':
                    get_librosa()
                elif name == 'openai':
                    get_openai()
            except Exception as e:
                logger.warning(f"Failed to preload {name}: {e}")
    
    thread = threading.Thread(target=_preload, daemon=True)
    thread.start()
    return thread
