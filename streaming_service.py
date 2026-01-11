import subprocess
import threading
import logging
import os
import re
from datetime import datetime

logging.basicConfig(level=logging.DEBUG)

RTMP_URL_PATTERN = re.compile(r'^rtmps?://[a-zA-Z0-9\-._~:/?#\[\]@!$&\'()*+,;=%]+$')
DANGEROUS_CHARS = ['|', ';', '&', '$', '`', '(', ')', '{', '}', '<', '>', '\n', '\r', '\x00']


def _validate_rtmp_url(url: str) -> str:
    """Validate RTMP URL to prevent command injection."""
    if not url or not isinstance(url, str):
        raise ValueError("Invalid RTMP URL")
    for char in DANGEROUS_CHARS:
        if char in url:
            raise ValueError(f"Invalid character in URL: {repr(char)}")
    if not RTMP_URL_PATTERN.match(url):
        raise ValueError("URL must be a valid RTMP/RTMPS URL")
    return url


class RTMPStreamer:
    """Manages FFmpeg process for RTMP streaming"""
    
    RTMP_URLS = {
        'youtube': 'rtmp://a.rtmp.youtube.com/live2/',
        'twitch': 'rtmp://live.twitch.tv/app/',
        'kick': 'rtmp://fa723fc1b171.global-contribute.live-video.net/app/',
        'facebook': 'rtmps://live-api-s.facebook.com:443/rtmp/',
        'linkedin': 'rtmps://rtmp-api.linkedin.com:443/rtmp/',
        'x': 'rtmp://ingest.pscp.tv:80/x/',
        'instagram': 'rtmps://live-upload.instagram.com:443/rtmp/',
    }
    
    def __init__(self, user_id):
        self.user_id = user_id
        self.process = None
        self.is_streaming = False
        self.destinations = []
        self.destination_status = {}
        self.start_time = None
        self.bytes_sent = 0
        self.dropped_frames = 0
        self.current_bitrate = 0
        self._lock = threading.Lock()
        self._metrics_thread = None
    
    def add_destination(self, platform, stream_key, rtmp_url=None, dest_id=None, name=None):
        """Add a streaming destination"""
        if platform == 'custom' and rtmp_url:
            url = rtmp_url.rstrip('/') + '/' + stream_key
        else:
            base_url = self.RTMP_URLS.get(platform, '')
            url = base_url + stream_key
        
        url = _validate_rtmp_url(url)
        
        dest_info = {
            'id': dest_id,
            'platform': platform,
            'name': name or platform,
            'url': url
        }
        self.destinations.append(dest_info)
        
        self.destination_status[dest_id or platform] = {
            'status': 'pending',
            'connected_at': None,
            'error': None,
            'dropped_frames': 0,
            'bitrate': 0
        }
    
    def start(self, width=1280, height=720, fps=30):
        """Start FFmpeg process for streaming"""
        if self.is_streaming:
            return False
        
        if not self.destinations:
            logging.error("No stream destinations configured")
            return False
        
        with self._lock:
            try:
                tee_outputs = []
                for i, dest in enumerate(self.destinations):
                    tee_outputs.append(f"[f=flv]{dest['url']}")
                tee_string = '|'.join(tee_outputs)
                
                cmd = [
                    'ffmpeg',
                    '-y',
                    '-f', 'webm',
                    '-i', 'pipe:0',
                    '-c:v', 'libx264',
                    '-preset', 'veryfast',
                    '-tune', 'zerolatency',
                    '-b:v', '3000k',
                    '-maxrate', '3500k',
                    '-bufsize', '6000k',
                    '-g', str(fps * 2),
                    '-keyint_min', str(fps),
                    '-c:a', 'aac',
                    '-b:a', '128k',
                    '-ar', '44100',
                    '-ac', '2',
                    '-f', 'tee',
                    '-map', '0:v',
                    '-map', '0:a?',
                    tee_string
                ]
                
                logging.info(f"Starting FFmpeg stream: {' '.join(cmd[:10])}...")
                
                if not isinstance(cmd, list) or len(cmd) == 0:
                    raise ValueError("Command must be a non-empty list")
                if os.path.basename(cmd[0]) != 'ffmpeg':
                    raise ValueError(f"Binary not allowed: {cmd[0]}")
                validated_cmd = []
                for arg in cmd:
                    arg_str = str(arg) if not isinstance(arg, str) else arg
                    if '\x00' in arg_str:
                        raise ValueError("Null byte in argument")
                    validated_cmd.append(arg_str)
                
                self.process = subprocess.Popen(
                    validated_cmd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    shell=False  # Explicit: no shell interpretation of arguments
                )
                
                self.is_streaming = True
                self.start_time = datetime.now()
                
                for dest_id in self.destination_status:
                    self.destination_status[dest_id]['status'] = 'connecting'
                
                stderr_thread = threading.Thread(target=self._log_stderr, daemon=True)
                stderr_thread.start()
                
                self._metrics_thread = threading.Thread(target=self._update_metrics, daemon=True)
                self._metrics_thread.start()
                
                logging.info(f"FFmpeg stream started for user {self.user_id}")
                return True
                
            except Exception as e:
                logging.error(f"Failed to start FFmpeg: {e}")
                self.is_streaming = False
                return False
    
    def _log_stderr(self):
        """Log FFmpeg stderr output and detect per-destination errors.
        
        Only marks destinations as 'error' when their URL appears in error messages.
        Status promotion to 'live' is handled by _update_metrics based on time.
        """
        import re
        
        if self.process and self.process.stderr:
            for line in iter(self.process.stderr.readline, b''):
                if line:
                    decoded = line.decode('utf-8', errors='ignore').strip()
                    logging.debug(f"FFmpeg: {decoded}")
                    
                    for dest in self.destinations:
                        dest_id = dest.get('id') or dest['platform']
                        dest_url = dest.get('url', '')
                        
                        if dest_url:
                            dest_markers = [
                                dest_url.split('/')[-1][:30],
                                dest_url.split('@')[-1].split('/')[0] if '@' in dest_url else '',
                            ]
                            dest_markers = [m for m in dest_markers if m and len(m) > 5]
                            
                            for marker in dest_markers:
                                if marker in decoded:
                                    if any(err in decoded.lower() for err in ['error', 'failed', 'refused', 'timeout', 'broken', 'connection reset']):
                                        self.destination_status[dest_id]['status'] = 'error'
                                        self.destination_status[dest_id]['error'] = decoded[:200]
                                        logging.warning(f"Destination {dest_id} error: {decoded[:100]}")
                    
                    bitrate_match = re.search(r'bitrate=\s*([\d.]+)kbits/s', decoded)
                    if bitrate_match:
                        self.current_bitrate = float(bitrate_match.group(1))
                    
                    dropped_match = re.search(r'drop=(\d+)', decoded)
                    if dropped_match:
                        self.dropped_frames = int(dropped_match.group(1))
    
    def _update_metrics(self):
        """Periodically update stream metrics and emit status to frontend.
        
        Per-destination status transitions:
        - pending → connecting (after 2s)
        - connecting → live (after 8s if no error detected)
        - connecting → error (if error detected in logs OR timeout after 15s)
        """
        import time
        live_threshold = 8
        error_timeout = 15
        
        while self.is_streaming:
            if self.start_time:
                elapsed = (datetime.now() - self.start_time).total_seconds()
                
                for dest_id in list(self.destination_status.keys()):
                    status = self.destination_status[dest_id]
                    current_status = status['status']
                    
                    if current_status == 'pending' and elapsed > 2:
                        status['status'] = 'connecting'
                    
                    elif current_status == 'connecting':
                        if elapsed > error_timeout:
                            status['status'] = 'error'
                            status['error'] = 'Connection timeout - no response from server'
                        elif elapsed > live_threshold:
                            status['status'] = 'live'
                            status['connected_at'] = datetime.now().isoformat()
                
                self._emit_status_update()
            time.sleep(3)
    
    def _emit_status_update(self):
        """Emit status update to connected clients"""
        try:
            from app import socketio
            status = self.get_status()
            socketio.emit('stream_status', status, room=f'user_{self.user_id}')
        except Exception as e:
            logging.debug(f"Failed to emit status: {e}")
    
    def write_chunk(self, data):
        """Write video data chunk to FFmpeg stdin (thread-safe)"""
        with self._lock:
            if not self.is_streaming or not self.process or not self.process.stdin:
                return False
            
            try:
                self.process.stdin.write(data)
                self.process.stdin.flush()
                self.bytes_sent += len(data)
                return True
            except (BrokenPipeError, OSError) as e:
                logging.error(f"Failed to write chunk: {e}")
                return False
    
    def reset(self):
        """Reset streamer state for new session"""
        self.destinations = []
        self.destination_status = {}
        self.bytes_sent = 0
        self.dropped_frames = 0
        self.current_bitrate = 0
        self.start_time = None
    
    def stop(self):
        """Stop the FFmpeg process"""
        with self._lock:
            if self.process:
                try:
                    if self.process.stdin:
                        self.process.stdin.close()
                    self.process.terminate()
                    self.process.wait(timeout=5)
                except:
                    try:
                        self.process.kill()
                    except:
                        pass
                finally:
                    self.process = None
            
            self.is_streaming = False
            duration = (datetime.now() - self.start_time).total_seconds() if self.start_time else 0
            bytes_sent = self.bytes_sent
            logging.info(f"Stream stopped for user {self.user_id}. Duration: {duration:.1f}s, Bytes: {bytes_sent}")
            
            self.reset()
            
            return {
                'duration': duration,
                'bytes_sent': bytes_sent
            }
    
    def get_status(self):
        """Get current streaming status"""
        duration = 0
        if self.start_time and self.is_streaming:
            duration = (datetime.now() - self.start_time).total_seconds()
        
        return {
            'is_streaming': self.is_streaming,
            'destinations': [{'id': d.get('id'), 'platform': d['platform'], 'name': d.get('name')} for d in self.destinations],
            'destination_status': self.destination_status,
            'duration': duration,
            'bytes_sent': self.bytes_sent,
            'bitrate': self.current_bitrate,
            'dropped_frames': self.dropped_frames
        }


class StreamManager:
    """Manages all active streaming sessions"""
    
    def __init__(self):
        self._streamers = {}
        self._lock = threading.Lock()
    
    def get_streamer(self, user_id):
        """Get or create a streamer for a user"""
        with self._lock:
            if user_id not in self._streamers:
                self._streamers[user_id] = RTMPStreamer(user_id)
            return self._streamers[user_id]
    
    def remove_streamer(self, user_id):
        """Remove and stop a streamer"""
        with self._lock:
            if user_id in self._streamers:
                self._streamers[user_id].stop()
                del self._streamers[user_id]
    
    def get_active_streams(self):
        """Get all active streams"""
        with self._lock:
            return {
                user_id: streamer.get_status()
                for user_id, streamer in self._streamers.items()
                if streamer.is_streaming
            }


stream_manager = StreamManager()
