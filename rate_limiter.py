"""
Rate Limiter for Guest Invite Links
Provides IP-based throttling and abuse detection for the join flow.
"""

import time
from datetime import datetime, timedelta
from typing import Dict, Optional, Tuple
from collections import defaultdict
from threading import Lock
from flask import request


class RateLimiter:
    """
    In-memory rate limiter with sliding window.
    Tracks requests per IP and per session to prevent abuse.
    """
    
    def __init__(self):
        self._ip_requests: Dict[str, list] = defaultdict(list)
        self._session_requests: Dict[str, Dict[str, list]] = defaultdict(lambda: defaultdict(list))
        self._blocked_ips: Dict[str, datetime] = {}
        self._suspicious_ips: Dict[str, int] = defaultdict(int)
        self._lock = Lock()
        
        self.IP_LIMIT = 30
        self.IP_WINDOW_SECONDS = 60
        
        self.SESSION_LIMIT = 10
        self.SESSION_WINDOW_SECONDS = 60
        
        self.BLOCK_DURATION_MINUTES = 15
        self.SUSPICIOUS_THRESHOLD = 50
    
    def _get_client_ip(self) -> str:
        """Get client IP from request, handling proxies."""
        if request.headers.get('X-Forwarded-For'):
            return request.headers.get('X-Forwarded-For').split(',')[0].strip()
        return request.remote_addr or '0.0.0.0'
    
    def _cleanup_old_requests(self, requests: list, window_seconds: int) -> list:
        """Remove requests outside the sliding window."""
        cutoff = time.time() - window_seconds
        return [r for r in requests if r > cutoff]
    
    def is_blocked(self, ip: str = None) -> bool:
        """Check if an IP is currently blocked."""
        ip = ip or self._get_client_ip()
        
        with self._lock:
            if ip in self._blocked_ips:
                if datetime.now() < self._blocked_ips[ip]:
                    return True
                else:
                    del self._blocked_ips[ip]
                    self._suspicious_ips[ip] = 0
        return False
    
    def check_rate_limit(self, session_id: str = None) -> Tuple[bool, Optional[str]]:
        """
        Check if request is within rate limits.
        Returns (allowed, error_message).
        """
        ip = self._get_client_ip()
        
        if self.is_blocked(ip):
            return False, "Too many requests. Please try again later."
        
        current_time = time.time()
        
        with self._lock:
            self._ip_requests[ip] = self._cleanup_old_requests(
                self._ip_requests[ip], self.IP_WINDOW_SECONDS
            )
            
            if len(self._ip_requests[ip]) >= self.IP_LIMIT:
                self._suspicious_ips[ip] += 1
                
                if self._suspicious_ips[ip] >= 3:
                    self._blocked_ips[ip] = datetime.now() + timedelta(minutes=self.BLOCK_DURATION_MINUTES)
                    return False, "Too many requests. You have been temporarily blocked."
                
                return False, f"Rate limit exceeded. Please wait {self.IP_WINDOW_SECONDS} seconds."
            
            if session_id:
                self._session_requests[session_id][ip] = self._cleanup_old_requests(
                    self._session_requests[session_id][ip], self.SESSION_WINDOW_SECONDS
                )
                
                if len(self._session_requests[session_id][ip]) >= self.SESSION_LIMIT:
                    return False, "Too many join attempts for this session."
            
            self._ip_requests[ip].append(current_time)
            if session_id:
                self._session_requests[session_id][ip].append(current_time)
        
        return True, None
    
    def record_failed_attempt(self, session_id: str = None):
        """Record a failed join attempt (invalid token, etc)."""
        ip = self._get_client_ip()
        
        with self._lock:
            self._suspicious_ips[ip] += 1
            
            if self._suspicious_ips[ip] >= self.SUSPICIOUS_THRESHOLD:
                self._blocked_ips[ip] = datetime.now() + timedelta(minutes=self.BLOCK_DURATION_MINUTES)
    
    def is_suspicious(self, ip: str = None) -> bool:
        """Check if an IP has suspicious activity."""
        ip = ip or self._get_client_ip()
        return self._suspicious_ips.get(ip, 0) >= 5
    
    def get_stats(self) -> dict:
        """Get rate limiter statistics for monitoring."""
        with self._lock:
            return {
                'blocked_ips': len(self._blocked_ips),
                'tracked_ips': len(self._ip_requests),
                'tracked_sessions': len(self._session_requests),
                'suspicious_ips': sum(1 for v in self._suspicious_ips.values() if v >= 5)
            }


rate_limiter = RateLimiter()


class JoinAuditLog:
    """
    Audit logger for join events.
    Tracks joins, denials, kicks, and re-joins for security monitoring.
    """
    
    def __init__(self):
        self._logs: list = []
        self._lock = Lock()
        self.MAX_LOGS = 10000
    
    def log(self, event_type: str, session_id: str, details: dict = None):
        """Log a join-related event."""
        ip = request.remote_addr if request else 'unknown'
        
        log_entry = {
            'timestamp': datetime.now().isoformat(),
            'event': event_type,
            'session_id': session_id,
            'ip': ip,
            'user_agent': request.headers.get('User-Agent', 'unknown')[:200] if request else 'unknown',
            'details': details or {}
        }
        
        with self._lock:
            self._logs.append(log_entry)
            if len(self._logs) > self.MAX_LOGS:
                self._logs = self._logs[-self.MAX_LOGS:]
        
        return log_entry
    
    def log_join_attempt(self, session_id: str, success: bool, participant_id: str = None, error: str = None):
        """Log a join attempt."""
        return self.log('join_attempt', session_id, {
            'success': success,
            'participant_id': participant_id,
            'error': error
        })
    
    def log_approval(self, session_id: str, participant_id: str, approved_by: str):
        """Log a waiting room approval."""
        return self.log('approval', session_id, {
            'participant_id': participant_id,
            'approved_by': approved_by
        })
    
    def log_denial(self, session_id: str, participant_id: str, denied_by: str):
        """Log a waiting room denial."""
        return self.log('denial', session_id, {
            'participant_id': participant_id,
            'denied_by': denied_by
        })
    
    def log_kick(self, session_id: str, participant_id: str, kicked_by: str):
        """Log a participant kick."""
        return self.log('kick', session_id, {
            'participant_id': participant_id,
            'kicked_by': kicked_by
        })
    
    def get_recent_logs(self, session_id: str = None, limit: int = 100) -> list:
        """Get recent logs, optionally filtered by session."""
        with self._lock:
            logs = self._logs[-limit:]
            if session_id:
                logs = [l for l in logs if l['session_id'] == session_id]
            return logs


audit_log = JoinAuditLog()
