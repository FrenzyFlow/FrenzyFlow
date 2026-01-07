"""
Elite Cache Service - Redis-backed distributed caching with in-memory fallback.
Provides thread-safe caching with TTL, prefix-based invalidation, and automatic failover.
"""
import os
import json
import time
import threading
import logging
import hashlib
from typing import Any, Optional, Callable
from functools import wraps

logger = logging.getLogger(__name__)


class InMemoryCache:
    """Thread-safe in-memory cache with TTL support."""
    
    def __init__(self):
        self.cache = {}
        self.lock = threading.RLock()
    
    def get(self, key: str) -> Optional[Any]:
        with self.lock:
            if key in self.cache:
                value, expires_at = self.cache[key]
                if time.time() < expires_at:
                    return value
                del self.cache[key]
        return None
    
    def set(self, key: str, value: Any, ttl: int = 60) -> bool:
        with self.lock:
            self.cache[key] = (value, time.time() + ttl)
        return True
    
    def delete(self, key: str) -> bool:
        with self.lock:
            if key in self.cache:
                del self.cache[key]
                return True
        return False
    
    def clear_prefix(self, prefix: str) -> int:
        count = 0
        with self.lock:
            keys_to_delete = [k for k in self.cache.keys() if k.startswith(prefix)]
            for k in keys_to_delete:
                del self.cache[k]
                count += 1
        return count
    
    def clear_all(self) -> int:
        with self.lock:
            count = len(self.cache)
            self.cache.clear()
            return count
    
    def stats(self) -> dict:
        with self.lock:
            now = time.time()
            valid_keys = sum(1 for k, (v, exp) in self.cache.items() if exp > now)
            return {
                "type": "in_memory",
                "total_keys": len(self.cache),
                "valid_keys": valid_keys,
                "expired_keys": len(self.cache) - valid_keys
            }


class RedisCache:
    """Redis-backed distributed cache."""
    
    def __init__(self, redis_url: str):
        import redis
        self.client = redis.from_url(redis_url, decode_responses=True)
        self.prefix = "frenzy:"
    
    def _key(self, key: str) -> str:
        return f"{self.prefix}{key}"
    
    def get(self, key: str) -> Optional[Any]:
        try:
            data = self.client.get(self._key(key))
            if data:
                return json.loads(data)
        except Exception as e:
            logger.warning(f"Redis get error: {e}")
        return None
    
    def set(self, key: str, value: Any, ttl: int = 60) -> bool:
        try:
            self.client.setex(self._key(key), ttl, json.dumps(value))
            return True
        except Exception as e:
            logger.warning(f"Redis set error: {e}")
            return False
    
    def delete(self, key: str) -> bool:
        try:
            return self.client.delete(self._key(key)) > 0
        except Exception as e:
            logger.warning(f"Redis delete error: {e}")
            return False
    
    def clear_prefix(self, prefix: str) -> int:
        try:
            pattern = f"{self.prefix}{prefix}*"
            keys = self.client.keys(pattern)
            if keys:
                return self.client.delete(*keys)
        except Exception as e:
            logger.warning(f"Redis clear_prefix error: {e}")
        return 0
    
    def clear_all(self) -> int:
        try:
            pattern = f"{self.prefix}*"
            keys = self.client.keys(pattern)
            if keys:
                return self.client.delete(*keys)
        except Exception as e:
            logger.warning(f"Redis clear_all error: {e}")
        return 0
    
    def stats(self) -> dict:
        try:
            info = self.client.info("keyspace")
            db_info = info.get("db0", {})
            return {
                "type": "redis",
                "connected": True,
                "keys": db_info.get("keys", 0) if isinstance(db_info, dict) else 0,
                "expires": db_info.get("expires", 0) if isinstance(db_info, dict) else 0
            }
        except Exception as e:
            return {"type": "redis", "connected": False, "error": str(e)}


class CacheService:
    """
    Unified cache service with Redis primary and in-memory fallback.
    Automatically fails over to in-memory if Redis is unavailable.
    """
    
    def __init__(self):
        self.redis_cache = None
        self.memory_cache = InMemoryCache()
        self._init_redis()
    
    def _init_redis(self):
        redis_url = os.environ.get('REDIS_URL')
        if redis_url:
            try:
                self.redis_cache = RedisCache(redis_url)
                self.redis_cache.client.ping()
                logger.info("Redis cache connected successfully")
            except Exception as e:
                logger.warning(f"Redis connection failed, using in-memory cache: {e}")
                self.redis_cache = None
    
    @property
    def backend(self):
        """Get the active cache backend."""
        return self.redis_cache if self.redis_cache else self.memory_cache
    
    def get(self, key: str) -> Optional[Any]:
        return self.backend.get(key)
    
    def set(self, key: str, value: Any, ttl: int = 60) -> bool:
        return self.backend.set(key, value, ttl)
    
    def delete(self, key: str) -> bool:
        return self.backend.delete(key)
    
    def clear_prefix(self, prefix: str) -> int:
        return self.backend.clear_prefix(prefix)
    
    def clear_all(self) -> int:
        return self.backend.clear_all()
    
    def stats(self) -> dict:
        return self.backend.stats()
    
    def invalidate_user(self, user_id: str):
        """Invalidate all cached data for a user."""
        self.clear_prefix(f"lifecycle:{user_id}")
        self.clear_prefix(f"dashboard:{user_id}")
        self.clear_prefix(f"videos:{user_id}")
        self.clear_prefix(f"clips:{user_id}")
    
    def cached(self, ttl: int = 60, key_prefix: str = ""):
        """Decorator for caching function results."""
        def decorator(func: Callable):
            @wraps(func)
            def wrapper(*args, **kwargs):
                cache_key = self._generate_key(key_prefix, func.__name__, args, kwargs)
                cached_result = self.get(cache_key)
                if cached_result is not None:
                    return cached_result
                result = func(*args, **kwargs)
                self.set(cache_key, result, ttl)
                return result
            return wrapper
        return decorator
    
    def _generate_key(self, prefix: str, func_name: str, args: tuple, kwargs: dict) -> str:
        """Generate a unique cache key from function call signature."""
        key_parts = [prefix, func_name]
        for arg in args:
            if hasattr(arg, 'id'):
                key_parts.append(str(arg.id))
            elif isinstance(arg, (str, int, float, bool)):
                key_parts.append(str(arg))
        for k, v in sorted(kwargs.items()):
            key_parts.append(f"{k}={v}")
        key_str = ":".join(key_parts)
        if len(key_str) > 200:
            key_str = f"{prefix}:{func_name}:{hashlib.md5(key_str.encode()).hexdigest()}"
        return key_str


cache = CacheService()
