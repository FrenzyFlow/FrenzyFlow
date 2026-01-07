"""
LiveAgentSpeaker - Real-time TTS streaming for AI avatar agents.

This service wraps ElevenLabs TTS for live streaming with:
- Streaming audio chunk output for low-latency playback
- Caption token emission via SSE
- Speaking state management
- Multi-language support

The speaker is decoupled from the brain - it receives text and emotion,
and outputs audio chunks and caption events.
"""

import os
import io
import json
import time
import base64
from datetime import datetime
from typing import Dict, List, Optional, Generator, Any, Callable
from dataclasses import dataclass, asdict

try:
    from elevenlabs import ElevenLabs
    from elevenlabs.core.api_error import ApiError
    HAS_ELEVENLABS = True
except ImportError:
    HAS_ELEVENLABS = False

from app import app, db
from models import SessionAgent, AgentPreset, SUPPORTED_LANGUAGES


ELEVENLABS_API_KEY = os.environ.get('ELEVENS_LAB_API_KEY')


@dataclass
class SpeakingState:
    """Current speaking state of an agent."""
    is_speaking: bool = False
    current_text: str = ""
    audio_progress: float = 0.0
    emotion: str = "neutral"
    intensity: float = 0.5
    language: str = "en"
    started_at: float = None
    
    def to_dict(self) -> Dict:
        return asdict(self)


@dataclass
class AudioChunk:
    """A chunk of audio data for streaming."""
    data: bytes
    format: str = "mp3"
    sample_rate: int = 44100
    duration_ms: int = 0
    is_final: bool = False
    
    def to_base64(self) -> str:
        return base64.b64encode(self.data).decode('utf-8')


@dataclass
class CaptionEvent:
    """Caption event for real-time subtitles."""
    text: str
    is_partial: bool = True
    language: str = "en"
    timestamp_ms: int = 0
    emotion: str = "neutral"
    
    def to_dict(self) -> Dict:
        return asdict(self)


class LiveAgentSpeaker:
    """
    Real-time TTS streaming service for AI avatar agents.
    
    Responsibilities:
    1. Accept text and emotion metadata
    2. Call ElevenLabs streaming TTS
    3. Emit audio chunks for the mixer
    4. Emit caption tokens for subtitles
    5. Track speaking state
    """
    
    def __init__(self, agent: SessionAgent):
        self.agent = agent
        self.preset = agent.preset if agent.preset_id else None
        self.state = SpeakingState()
        self.client = None
        
        if HAS_ELEVENLABS and ELEVENLABS_API_KEY:
            self.client = ElevenLabs(api_key=ELEVENLABS_API_KEY)
    
    def get_voice_id(self) -> str:
        """Get the ElevenLabs voice ID from preset or default."""
        if self.preset and self.preset.voice_id:
            return self.preset.voice_id
        return "JBFqnCBsd6RMkjVDRZzb"
    
    def get_model_id(self, language: str = None) -> str:
        """Get the appropriate ElevenLabs model for the language."""
        lang = language or self.agent.language_code or 'en'
        lang_config = SUPPORTED_LANGUAGES.get(lang, SUPPORTED_LANGUAGES.get('en'))
        return lang_config.get('elevenlabs_model', 'eleven_multilingual_v2')
    
    def get_voice_settings(self) -> Dict:
        """Get voice settings from preset."""
        if self.preset and self.preset.voice_style:
            return {
                'stability': self.preset.voice_style.get('stability', 0.5),
                'similarity_boost': self.preset.voice_style.get('similarityBoost', 0.75),
            }
        return {'stability': 0.5, 'similarity_boost': 0.75}
    
    def start_speaking(
        self,
        text: str,
        emotion: str = "neutral",
        intensity: float = 0.5,
        language: str = None
    ):
        """Mark the agent as speaking."""
        self.state = SpeakingState(
            is_speaking=True,
            current_text=text,
            audio_progress=0.0,
            emotion=emotion,
            intensity=intensity,
            language=language or self.agent.language_code or 'en',
            started_at=time.time()
        )
        
        self.agent.speaking_state = 'speaking'
        self.agent.current_text = text
        self.agent.current_emotion = emotion
        self.agent.emotion_intensity = intensity
        db.session.commit()
    
    def stop_speaking(self):
        """Mark the agent as done speaking."""
        duration = 0
        if self.state.started_at:
            duration = time.time() - self.state.started_at
        
        self.state.is_speaking = False
        self.state.audio_progress = 1.0
        
        self.agent.speaking_state = 'silent'
        self.agent.tts_seconds_used += duration
        self.agent.last_spoke_at = datetime.now()
        db.session.commit()
        
        return duration
    
    def speak(
        self,
        text: str,
        emotion: str = "neutral",
        intensity: float = 0.5,
        language: str = None,
        output_path: str = None
    ) -> Dict:
        """
        Generate TTS audio for the given text.
        
        Args:
            text: Text to speak
            emotion: Current emotion for voice modulation
            intensity: Emotion intensity
            language: Language code
            output_path: Optional path to save audio file
        
        Returns:
            Dict with audio data or file path
        """
        if not self.client:
            return {'error': 'ElevenLabs not configured', 'text': text}
        
        self.start_speaking(text, emotion, intensity, language)
        
        try:
            voice_id = self.get_voice_id()
            model_id = self.get_model_id(language)
            
            audio_generator = self.client.text_to_speech.convert(
                text=text,
                voice_id=voice_id,
                model_id=model_id,
                output_format="mp3_44100_128"
            )
            
            audio_bytes = b"".join(audio_generator)
            
            duration = self.stop_speaking()
            
            if output_path:
                with open(output_path, 'wb') as f:
                    f.write(audio_bytes)
                return {
                    'success': True,
                    'file_path': output_path,
                    'duration_seconds': duration,
                    'size_bytes': len(audio_bytes)
                }
            
            return {
                'success': True,
                'audio_data': audio_bytes,
                'audio_base64': base64.b64encode(audio_bytes).decode('utf-8'),
                'duration_seconds': duration,
                'size_bytes': len(audio_bytes)
            }
            
        except Exception as e:
            self.stop_speaking()
            return {'error': str(e), 'text': text}
    
    def speak_stream(
        self,
        text: str,
        emotion: str = "neutral",
        intensity: float = 0.5,
        language: str = None,
        on_audio_chunk: Callable[[AudioChunk], None] = None,
        on_caption: Callable[[CaptionEvent], None] = None
    ) -> Generator[Dict, None, None]:
        """
        Stream TTS audio chunks for real-time playback.
        
        Yields dicts with:
        - type: 'audio' | 'caption' | 'state' | 'done'
        - content: AudioChunk, CaptionEvent, or state data
        """
        if not self.client:
            yield {'type': 'error', 'content': 'ElevenLabs not configured'}
            return
        
        self.start_speaking(text, emotion, intensity, language)
        
        words = text.split()
        for i, word in enumerate(words):
            caption = CaptionEvent(
                text=word,
                is_partial=(i < len(words) - 1),
                language=language or 'en',
                timestamp_ms=int(time.time() * 1000),
                emotion=emotion
            )
            yield {'type': 'caption', 'content': caption.to_dict()}
            if on_caption:
                on_caption(caption)
        
        try:
            voice_id = self.get_voice_id()
            model_id = self.get_model_id(language)
            
            audio_stream = self.client.text_to_speech.convert(
                text=text,
                voice_id=voice_id,
                model_id=model_id,
                output_format="mp3_44100_128"
            )
            
            all_audio = b""
            chunk_index = 0
            
            for audio_data in audio_stream:
                if isinstance(audio_data, bytes):
                    all_audio += audio_data
                    
                    chunk = AudioChunk(
                        data=audio_data,
                        format="mp3",
                        sample_rate=44100,
                        is_final=False
                    )
                    
                    yield {
                        'type': 'audio',
                        'content': {
                            'chunk_index': chunk_index,
                            'data_base64': chunk.to_base64(),
                            'format': chunk.format,
                            'is_final': False
                        }
                    }
                    
                    if on_audio_chunk:
                        on_audio_chunk(chunk)
                    
                    chunk_index += 1
            
            duration = self.stop_speaking()
            
            estimated_duration_ms = int(len(all_audio) / 16000 * 1000)
            
            yield {
                'type': 'done',
                'content': {
                    'total_chunks': chunk_index,
                    'total_bytes': len(all_audio),
                    'duration_seconds': duration,
                    'estimated_duration_ms': estimated_duration_ms,
                    'text': text,
                    'emotion': emotion
                }
            }
            
        except Exception as e:
            self.stop_speaking()
            yield {'type': 'error', 'content': str(e)}
    
    def interrupt(self):
        """Interrupt current speech immediately."""
        if self.state.is_speaking:
            self.stop_speaking()
            return True
        return False
    
    def get_speaking_state(self) -> Dict:
        """Get current speaking state."""
        return self.state.to_dict()


class TranslationService:
    """
    Real-time translation service for multi-language subtitles.
    Uses OpenAI for translation to keep it simple.
    """
    
    def __init__(self):
        self.openai_client = None
        try:
            from openai import OpenAI
            api_key = os.environ.get('OPENAI_API_KEY')
            if api_key:
                self.openai_client = OpenAI(api_key=api_key)
        except ImportError:
            pass
    
    def translate(
        self,
        text: str,
        source_lang: str,
        target_lang: str
    ) -> Optional[str]:
        """
        Translate text from source to target language.
        
        Args:
            text: Text to translate
            source_lang: Source language code
            target_lang: Target language code
        
        Returns:
            Translated text or None if translation fails
        """
        if source_lang == target_lang:
            return text
        
        if not self.openai_client:
            return None
        
        source_name = SUPPORTED_LANGUAGES.get(source_lang, {}).get('name', source_lang)
        target_name = SUPPORTED_LANGUAGES.get(target_lang, {}).get('name', target_lang)
        
        try:
            response = self.openai_client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {
                        "role": "system",
                        "content": f"Translate the following text from {source_name} to {target_name}. "
                                   "Only output the translation, nothing else."
                    },
                    {"role": "user", "content": text}
                ],
                max_tokens=200,
                temperature=0.3
            )
            return response.choices[0].message.content.strip()
        except Exception as e:
            print(f"Translation error: {e}")
            return None
    
    def translate_batch(
        self,
        texts: List[str],
        source_lang: str,
        target_langs: List[str]
    ) -> Dict[str, List[str]]:
        """
        Translate multiple texts to multiple languages.
        
        Returns:
            Dict mapping language codes to translated texts
        """
        results = {source_lang: texts}
        
        for target_lang in target_langs:
            if target_lang == source_lang:
                continue
            
            translations = []
            for text in texts:
                translated = self.translate(text, source_lang, target_lang)
                translations.append(translated or text)
            
            results[target_lang] = translations
        
        return results


def create_agent_speaker(agent_id: str) -> Optional[LiveAgentSpeaker]:
    """
    Create a LiveAgentSpeaker for the given agent.
    
    Args:
        agent_id: The SessionAgent ID
    
    Returns:
        LiveAgentSpeaker instance or None if agent not found
    """
    agent = SessionAgent.query.get(agent_id)
    if not agent:
        return None
    return LiveAgentSpeaker(agent)
