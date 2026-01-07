"""
AvatarRenderer - Real-time avatar rendering pipeline for AI agents.

This module provides:
- Amplitude-based lip sync from audio energy
- Emotion-to-face parameter mapping with smooth transitions
- 30fps face parameter output for canvas/WebGL rendering
- Idle animation when not speaking

Tiered approach:
- Tier 1 (MVP): Amplitude lip sync, basic emotion presets
- Tier 2: Full emotion mapping with smooth interpolation
- Tier 3: Viseme-based lip sync (future)
"""

import math
import time
from datetime import datetime
from typing import Dict, List, Optional, Tuple, Callable
from dataclasses import dataclass, field, asdict

from models import EMOTION_PRESETS


@dataclass
class FaceParams:
    """
    Normalized face parameters (0.0 to 1.0) for avatar rendering.
    Engine-agnostic - works with Canvas, WebGL, or server compositing.
    """
    mouthOpen: float = 0.0
    mouthWide: float = 0.1
    mouthNarrow: float = 0.1
    mouthFrown: float = 0.0
    jawOpen: float = 0.0
    lipPucker: float = 0.0
    
    browUp: float = 0.1
    browDown: float = 0.05
    browInnerUp: float = 0.05
    
    eyeOpen: float = 0.6
    squint: float = 0.1
    blinkRate: float = 12.0
    gazeJitter: float = 0.15
    gazeTargetBias: float = 0.5
    
    headNodRate: float = 4.0
    headShakeRate: float = 0.0
    headTilt: float = 0.0
    headMotionAmp: float = 0.15
    
    intensity: float = 0.5
    
    def to_dict(self) -> Dict:
        return asdict(self)
    
    @classmethod
    def from_preset(cls, preset_name: str, intensity: float = 0.5) -> 'FaceParams':
        """Create FaceParams from an emotion preset."""
        preset = EMOTION_PRESETS.get(preset_name, EMOTION_PRESETS['neutral'])
        params = cls()
        
        for key, value in preset.items():
            if hasattr(params, key):
                setattr(params, key, value)
        
        params.intensity = intensity
        return params
    
    def blend_with(self, other: 'FaceParams', factor: float) -> 'FaceParams':
        """Blend this FaceParams with another by factor (0.0 = self, 1.0 = other)."""
        result = FaceParams()
        
        for key in asdict(self).keys():
            self_val = getattr(self, key)
            other_val = getattr(other, key)
            blended = self_val + (other_val - self_val) * factor
            setattr(result, key, blended)
        
        return result


@dataclass
class RenderState:
    """Current state of the avatar renderer."""
    is_speaking: bool = False
    current_emotion: str = 'neutral'
    target_emotion: str = 'neutral'
    emotion_intensity: float = 0.5
    
    current_params: FaceParams = field(default_factory=FaceParams)
    target_params: FaceParams = field(default_factory=FaceParams)
    
    audio_rms: float = 0.0
    audio_peak: float = 0.0
    
    blink_timer: float = 0.0
    is_blinking: bool = False
    blink_progress: float = 0.0
    
    head_phase: float = 0.0
    gaze_offset_x: float = 0.0
    gaze_offset_y: float = 0.0
    
    last_frame_time: float = 0.0
    frame_count: int = 0


class AvatarRenderer:
    """
    Real-time avatar face parameter generator.
    
    Runs at 30fps and outputs face parameters for rendering.
    Smoothly interpolates between emotion states.
    Drives lip sync from audio energy.
    """
    
    FRAME_RATE = 30
    FRAME_TIME = 1.0 / FRAME_RATE
    
    MOUTH_SMOOTHING_FAST = 0.08
    MOUTH_SMOOTHING_SLOW = 0.15
    BROW_SMOOTHING = 0.25
    HEAD_SMOOTHING = 0.3
    
    BLINK_DURATION = 0.15
    BLINK_CLOSED_DURATION = 0.05
    
    def __init__(
        self,
        initial_emotion: str = 'neutral',
        intensity: float = 0.5
    ):
        self.state = RenderState(
            current_emotion=initial_emotion,
            target_emotion=initial_emotion,
            emotion_intensity=intensity,
            current_params=FaceParams.from_preset(initial_emotion, intensity),
            target_params=FaceParams.from_preset(initial_emotion, intensity),
            last_frame_time=time.time()
        )
        
        import random
        self._random = random
        self._schedule_next_blink()
    
    def _schedule_next_blink(self):
        """Schedule next blink based on blink rate."""
        base_interval = 60.0 / max(1, self.state.current_params.blinkRate)
        variance = base_interval * 0.3
        next_blink = base_interval + self._random.uniform(-variance, variance)
        self.state.blink_timer = next_blink
    
    def set_emotion(self, emotion: str, intensity: float = 0.5):
        """Set target emotion for smooth transition."""
        if emotion not in EMOTION_PRESETS:
            emotion = 'neutral'
        
        self.state.target_emotion = emotion
        self.state.emotion_intensity = min(1.0, max(0.0, intensity))
        self.state.target_params = FaceParams.from_preset(emotion, intensity)
    
    def set_speaking(self, is_speaking: bool):
        """Set speaking state."""
        self.state.is_speaking = is_speaking
    
    def set_audio_energy(self, rms: float, peak: float = None):
        """
        Set current audio energy for lip sync.
        
        Args:
            rms: Root mean square energy (0.0 to 1.0)
            peak: Peak energy (0.0 to 1.0), defaults to rms
        """
        self.state.audio_rms = min(1.0, max(0.0, rms))
        self.state.audio_peak = min(1.0, max(0.0, peak if peak is not None else rms))
    
    def _lerp(self, current: float, target: float, factor: float) -> float:
        """Linear interpolation with smoothing."""
        return current + (target - current) * min(1.0, factor)
    
    def _smooth_param(
        self,
        current: float,
        target: float,
        half_life_seconds: float,
        delta_time: float
    ) -> float:
        """Exponential smoothing for parameters."""
        if half_life_seconds <= 0:
            return target
        
        factor = 1.0 - math.pow(0.5, delta_time / half_life_seconds)
        return current + (target - current) * factor
    
    def _update_lip_sync(self, delta_time: float):
        """Update mouth parameters from audio energy."""
        params = self.state.current_params
        target = self.state.target_params
        
        if self.state.is_speaking and self.state.audio_rms > 0.01:
            mouth_target = min(1.0, self.state.audio_rms * 2.5)
            jaw_target = mouth_target * 0.65
            
            emotion_wide_bias = target.mouthWide
            
            params.mouthOpen = self._smooth_param(
                params.mouthOpen,
                mouth_target,
                self.MOUTH_SMOOTHING_FAST,
                delta_time
            )
            params.jawOpen = self._smooth_param(
                params.jawOpen,
                jaw_target,
                self.MOUTH_SMOOTHING_FAST,
                delta_time
            )
            
            params.mouthWide = self._smooth_param(
                params.mouthWide,
                emotion_wide_bias + mouth_target * 0.2,
                self.MOUTH_SMOOTHING_SLOW,
                delta_time
            )
        else:
            params.mouthOpen = self._smooth_param(
                params.mouthOpen, 0.0, self.MOUTH_SMOOTHING_SLOW, delta_time
            )
            params.jawOpen = self._smooth_param(
                params.jawOpen, 0.0, self.MOUTH_SMOOTHING_SLOW, delta_time
            )
            params.mouthWide = self._smooth_param(
                params.mouthWide, target.mouthWide, self.MOUTH_SMOOTHING_SLOW, delta_time
            )
    
    def _update_blink(self, delta_time: float):
        """Update eye blink animation."""
        params = self.state.current_params
        
        self.state.blink_timer -= delta_time
        
        if self.state.blink_timer <= 0 and not self.state.is_blinking:
            self.state.is_blinking = True
            self.state.blink_progress = 0.0
        
        if self.state.is_blinking:
            self.state.blink_progress += delta_time / self.BLINK_DURATION
            
            if self.state.blink_progress < 0.5:
                blink_factor = self.state.blink_progress * 2
            else:
                blink_factor = 1.0 - (self.state.blink_progress - 0.5) * 2
            
            blink_factor = max(0.0, min(1.0, blink_factor))
            
            base_eye_open = self.state.target_params.eyeOpen
            params.eyeOpen = base_eye_open * (1.0 - blink_factor * 0.9)
            
            if self.state.blink_progress >= 1.0:
                self.state.is_blinking = False
                self._schedule_next_blink()
        else:
            params.eyeOpen = self._smooth_param(
                params.eyeOpen,
                self.state.target_params.eyeOpen,
                0.1,
                delta_time
            )
    
    def _update_head_motion(self, delta_time: float):
        """Update idle head motion."""
        params = self.state.current_params
        target = self.state.target_params
        
        self.state.head_phase += delta_time
        
        nod_freq = target.headNodRate / 60.0
        shake_freq = target.headShakeRate / 60.0
        amp = target.headMotionAmp
        
        nod_motion = math.sin(self.state.head_phase * nod_freq * 2 * math.pi) * amp * 0.3
        shake_motion = math.sin(self.state.head_phase * shake_freq * 2 * math.pi) * amp * 0.3
        
        params.headTilt = self._smooth_param(
            params.headTilt,
            target.headTilt + nod_motion,
            self.HEAD_SMOOTHING,
            delta_time
        )
        params.headMotionAmp = self._smooth_param(
            params.headMotionAmp,
            target.headMotionAmp,
            self.HEAD_SMOOTHING,
            delta_time
        )
    
    def _update_gaze(self, delta_time: float):
        """Update gaze jitter for natural eye movement."""
        jitter = self.state.target_params.gazeJitter
        
        if self._random.random() < jitter * delta_time * 2:
            self.state.gaze_offset_x = self._random.uniform(-jitter, jitter)
            self.state.gaze_offset_y = self._random.uniform(-jitter * 0.5, jitter * 0.5)
    
    def _update_expression(self, delta_time: float):
        """Smoothly transition expression parameters."""
        params = self.state.current_params
        target = self.state.target_params
        
        params.browUp = self._smooth_param(
            params.browUp, target.browUp, self.BROW_SMOOTHING, delta_time
        )
        params.browDown = self._smooth_param(
            params.browDown, target.browDown, self.BROW_SMOOTHING, delta_time
        )
        params.browInnerUp = self._smooth_param(
            params.browInnerUp, target.browInnerUp, self.BROW_SMOOTHING, delta_time
        )
        
        params.squint = self._smooth_param(
            params.squint, target.squint, self.BROW_SMOOTHING, delta_time
        )
        
        params.mouthNarrow = self._smooth_param(
            params.mouthNarrow, target.mouthNarrow, self.MOUTH_SMOOTHING_SLOW, delta_time
        )
        params.mouthFrown = self._smooth_param(
            params.mouthFrown, target.mouthFrown, self.MOUTH_SMOOTHING_SLOW, delta_time
        )
        params.lipPucker = self._smooth_param(
            params.lipPucker, target.lipPucker, self.MOUTH_SMOOTHING_SLOW, delta_time
        )
        
        params.intensity = self._smooth_param(
            params.intensity, target.intensity, self.BROW_SMOOTHING, delta_time
        )
    
    def update(self, delta_time: float = None) -> FaceParams:
        """
        Update avatar state and return current face parameters.
        
        Args:
            delta_time: Time since last frame in seconds.
                       If None, calculates from last call.
        
        Returns:
            Current FaceParams for rendering.
        """
        current_time = time.time()
        
        if delta_time is None:
            delta_time = current_time - self.state.last_frame_time
        
        delta_time = min(delta_time, 0.1)
        
        self.state.last_frame_time = current_time
        self.state.frame_count += 1
        
        self._update_lip_sync(delta_time)
        self._update_blink(delta_time)
        self._update_head_motion(delta_time)
        self._update_gaze(delta_time)
        self._update_expression(delta_time)
        
        return self.state.current_params
    
    def get_render_data(self) -> Dict:
        """Get complete render data for client-side rendering."""
        return {
            'params': self.state.current_params.to_dict(),
            'emotion': self.state.current_emotion,
            'targetEmotion': self.state.target_emotion,
            'intensity': self.state.emotion_intensity,
            'isSpeaking': self.state.is_speaking,
            'audioRms': self.state.audio_rms,
            'gazeOffset': {
                'x': self.state.gaze_offset_x,
                'y': self.state.gaze_offset_y
            },
            'isBlinking': self.state.is_blinking,
            'frameCount': self.state.frame_count
        }


class AgentAvatarNode:
    """
    Stream graph node for AI avatar agent.
    
    This node type represents an avatar in the stream graph:
    - Outputs video (avatar rendering)
    - Outputs audio (TTS stream)
    - Outputs events (captions, emotions)
    """
    
    NODE_TYPE = 'input.agent_avatar'
    
    def __init__(
        self,
        agent_id: str,
        preset_id: str = None,
        language: str = 'en'
    ):
        self.agent_id = agent_id
        self.preset_id = preset_id
        self.language = language
        
        self.renderer = AvatarRenderer()
        self.is_active = False
        
        self._video_callbacks: List[Callable] = []
        self._audio_callbacks: List[Callable] = []
        self._event_callbacks: List[Callable] = []
    
    def activate(self):
        """Activate the avatar node."""
        self.is_active = True
    
    def deactivate(self):
        """Deactivate the avatar node."""
        self.is_active = False
    
    def set_emotion(self, emotion: str, intensity: float):
        """Set avatar emotion."""
        self.renderer.set_emotion(emotion, intensity)
    
    def set_speaking(self, is_speaking: bool, audio_rms: float = 0.0):
        """Set speaking state with audio energy."""
        self.renderer.set_speaking(is_speaking)
        self.renderer.set_audio_energy(audio_rms)
    
    def on_video_frame(self, callback: Callable):
        """Register callback for video frame output."""
        self._video_callbacks.append(callback)
    
    def on_audio_chunk(self, callback: Callable):
        """Register callback for audio chunk output."""
        self._audio_callbacks.append(callback)
    
    def on_event(self, callback: Callable):
        """Register callback for events (captions, state changes)."""
        self._event_callbacks.append(callback)
    
    def emit_video_frame(self, frame_data: Dict):
        """Emit video frame to all subscribers."""
        for callback in self._video_callbacks:
            callback(frame_data)
    
    def emit_audio_chunk(self, audio_data: Dict):
        """Emit audio chunk to all subscribers."""
        for callback in self._audio_callbacks:
            callback(audio_data)
    
    def emit_event(self, event_type: str, data: Dict):
        """Emit event to all subscribers."""
        event = {
            'type': event_type,
            'agentId': self.agent_id,
            'timestamp': time.time(),
            'data': data
        }
        for callback in self._event_callbacks:
            callback(event)
    
    def render_frame(self) -> Dict:
        """Render a single frame and return render data."""
        if not self.is_active:
            return None
        
        params = self.renderer.update()
        render_data = self.renderer.get_render_data()
        
        self.emit_video_frame(render_data)
        
        return render_data
    
    def get_node_config(self) -> Dict:
        """Get node configuration for stream graph."""
        return {
            'type': self.NODE_TYPE,
            'agentId': self.agent_id,
            'presetId': self.preset_id,
            'language': self.language,
            'isActive': self.is_active,
            'outputs': ['video_out', 'audio_out', 'events_out']
        }


def create_avatar_renderer(
    emotion: str = 'neutral',
    intensity: float = 0.5
) -> AvatarRenderer:
    """Create a new AvatarRenderer instance."""
    return AvatarRenderer(initial_emotion=emotion, intensity=intensity)


def get_emotion_face_params(emotion: str, intensity: float = 0.5) -> Dict:
    """Get face parameters for a specific emotion."""
    params = FaceParams.from_preset(emotion, intensity)
    return params.to_dict()


def blend_emotions(
    from_emotion: str,
    to_emotion: str,
    factor: float,
    intensity: float = 0.5
) -> Dict:
    """Blend between two emotions and return face parameters."""
    from_params = FaceParams.from_preset(from_emotion, intensity)
    to_params = FaceParams.from_preset(to_emotion, intensity)
    blended = from_params.blend_with(to_params, factor)
    return blended.to_dict()
