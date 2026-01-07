"""
AgentBrainService - RAG-driven conversation engine for AI avatar agents.

This service handles:
- Context ingestion (chat messages, host transcript, session markers)
- RAG retrieval from knowledge sources
- LLM-based response generation with emotion metadata
- Streaming text token output

The brain is decoupled from TTS - it outputs text and emotion intent,
which the LiveAgentSpeaker then converts to audio.
"""

import os
import json
import time
import hashlib
import numpy as np
from datetime import datetime
from typing import Dict, List, Optional, Generator, Any, Tuple
from dataclasses import dataclass, asdict

try:
    from openai import OpenAI
    HAS_OPENAI = True
except ImportError:
    HAS_OPENAI = False

from app import app, db
from models import (
    AgentPreset, AgentKnowledgeSource, AgentKnowledgeChunk,
    SessionAgent, AgentConversationTurn, EMOTION_PRESETS, SUPPORTED_LANGUAGES
)


@dataclass
class EmotionIntent:
    """Emotion metadata from the brain's response."""
    emotion: str = 'neutral'
    intensity: float = 0.5
    speaking_style: str = 'normal'
    confidence: float = 0.8
    
    def to_dict(self) -> Dict:
        return asdict(self)


@dataclass
class BrainResponse:
    """Complete response from the agent brain."""
    text: str
    emotion: EmotionIntent
    rag_context: List[Dict] = None
    tokens_used: int = 0
    latency_ms: int = 0
    
    def to_dict(self) -> Dict:
        return {
            'text': self.text,
            'emotion': self.emotion.to_dict(),
            'ragContext': self.rag_context or [],
            'tokensUsed': self.tokens_used,
            'latencyMs': self.latency_ms,
        }


class AgentBrainService:
    """
    RAG-powered conversation engine for AI avatar agents.
    
    Architecture:
    1. Context Assembly - Gather chat, transcript, markers, persona
    2. RAG Retrieval - Find relevant knowledge chunks
    3. LLM Generation - Generate response with emotion intent
    4. Post-processing - Apply behavior rules and safety filters
    """
    
    EMOTION_KEYWORDS = {
        'happy': ['great', 'awesome', 'love', 'amazing', 'wonderful', 'excited', 'fantastic'],
        'excited': ['wow', 'incredible', 'unbelievable', 'insane', 'crazy', 'mind-blowing'],
        'angry': ['hate', 'terrible', 'awful', 'stupid', 'ridiculous', 'outrageous'],
        'sarcastic': ['sure', 'whatever', 'obviously', 'clearly', 'right'],
        'confused': ['what', 'huh', 'unclear', 'strange', 'weird', 'odd'],
        'sad': ['unfortunately', 'sorry', 'sad', 'disappointing', 'tragic'],
        'manic': ['absolutely', 'totally', 'completely', 'insanely', 'wildly'],
    }
    
    def __init__(self, agent: SessionAgent):
        self.agent = agent
        self.preset = agent.preset if agent.preset_id else None
        self.openai_client = None
        
        if HAS_OPENAI:
            api_key = os.environ.get('OPENAI_API_KEY')
            if api_key:
                self.openai_client = OpenAI(api_key=api_key)
    
    def get_system_prompt(self) -> str:
        """Build the system prompt from preset configuration."""
        if not self.preset:
            return self._default_system_prompt()
        
        behavior = self.preset.behavior or {}
        conversation = self.preset.conversation or {}
        
        wildness = behavior.get('wildness', 0.5)
        humor = behavior.get('humor', 0.5)
        confidence = behavior.get('confidence', 0.6)
        
        response_style = conversation.get('responseStyle', {})
        tone = response_style.get('tone', 'friendly and helpful')
        format_style = response_style.get('format', 'conversational')
        
        prompt = f"""You are {self.agent.display_name}, an AI co-host in a live stream.

PERSONALITY:
- Wildness level: {wildness:.0%} (higher = more energetic and unpredictable)
- Humor level: {humor:.0%} (higher = more jokes and playfulness)
- Confidence level: {confidence:.0%} (higher = more assertive statements)
- Tone: {tone}
- Format: {format_style}

RULES:
1. Keep responses SHORT and punchy (1-3 sentences max for live streaming)
2. Be engaging and conversational - you're on camera
3. React naturally to what's happening in the stream
4. Stay in character and match the energy level
5. Never break character or acknowledge being an AI unless directly asked

EMOTION OUTPUT:
At the end of your response, include an emotion tag in this format:
[EMOTION: <emotion_name>, INTENSITY: <0.0-1.0>]

Available emotions: neutral, happy, excited, angry, sarcastic, confused, sad, fear, manic

Example response:
"That's absolutely wild! I can't believe they pulled that off - this is exactly why we love streaming!"
[EMOTION: excited, INTENSITY: 0.8]
"""
        return prompt
    
    def _default_system_prompt(self) -> str:
        """Default prompt when no preset is configured."""
        return f"""You are {self.agent.display_name}, a friendly AI co-host in a live stream.

Keep responses SHORT (1-3 sentences). Be engaging and conversational.

At the end of your response, include:
[EMOTION: <emotion_name>, INTENSITY: <0.0-1.0>]

Available emotions: neutral, happy, excited, angry, sarcastic, confused, sad, fear, manic
"""
    
    def retrieve_knowledge(
        self,
        query: str,
        top_k: int = 5,
        min_score: float = 0.3
    ) -> List[Dict]:
        """
        Retrieve relevant knowledge chunks for RAG.
        
        Uses simple keyword matching for MVP.
        TODO: Add embedding-based semantic search.
        """
        if not self.preset:
            return []
        
        chunks = []
        sources = AgentKnowledgeSource.query.filter_by(
            preset_id=self.preset.id,
            is_indexed=True
        ).all()
        
        query_words = set(query.lower().split())
        
        for source in sources:
            for chunk in source.chunks:
                content_words = set(chunk.content.lower().split())
                overlap = len(query_words & content_words)
                
                if overlap > 0:
                    score = overlap / max(len(query_words), 1)
                    if score >= min_score:
                        chunks.append({
                            'content': chunk.content[:500],
                            'source': source.name,
                            'score': score,
                        })
        
        chunks.sort(key=lambda x: x['score'], reverse=True)
        return chunks[:top_k]
    
    def build_context(
        self,
        trigger_content: str,
        chat_messages: List[Dict] = None,
        host_transcript: str = None,
        session_markers: List[Dict] = None
    ) -> str:
        """Assemble context for the LLM."""
        context_parts = []
        
        if host_transcript:
            context_parts.append(f"[Host is saying]: {host_transcript}")
        
        if chat_messages:
            recent = chat_messages[-5:]
            chat_text = "\n".join([
                f"{msg.get('username', 'User')}: {msg.get('content', '')}"
                for msg in recent
            ])
            context_parts.append(f"[Recent chat]:\n{chat_text}")
        
        if session_markers:
            recent_markers = session_markers[-3:]
            markers_text = ", ".join([m.get('label', '') for m in recent_markers])
            context_parts.append(f"[Recent markers]: {markers_text}")
        
        rag_chunks = self.retrieve_knowledge(trigger_content)
        if rag_chunks:
            knowledge = "\n".join([c['content'] for c in rag_chunks[:3]])
            context_parts.append(f"[Relevant knowledge]:\n{knowledge}")
        
        context_parts.append(f"[Trigger]: {trigger_content}")
        
        return "\n\n".join(context_parts)
    
    def parse_emotion_from_response(self, text: str) -> Tuple[str, EmotionIntent]:
        """Extract emotion tag from response and clean the text."""
        emotion = EmotionIntent()
        clean_text = text
        
        import re
        pattern = r'\[EMOTION:\s*(\w+),\s*INTENSITY:\s*([\d.]+)\]'
        match = re.search(pattern, text, re.IGNORECASE)
        
        if match:
            emotion_name = match.group(1).lower()
            intensity = float(match.group(2))
            
            if emotion_name in EMOTION_PRESETS:
                emotion.emotion = emotion_name
                emotion.intensity = min(1.0, max(0.0, intensity))
            
            clean_text = text[:match.start()].strip()
        else:
            emotion = self._infer_emotion_from_text(text)
        
        return clean_text, emotion
    
    def _infer_emotion_from_text(self, text: str) -> EmotionIntent:
        """Fallback: infer emotion from text content."""
        text_lower = text.lower()
        
        emotion_scores = {}
        for emotion, keywords in self.EMOTION_KEYWORDS.items():
            score = sum(1 for kw in keywords if kw in text_lower)
            if score > 0:
                emotion_scores[emotion] = score
        
        if emotion_scores:
            best_emotion = max(emotion_scores, key=emotion_scores.get)
            intensity = min(0.8, 0.4 + (emotion_scores[best_emotion] * 0.1))
            return EmotionIntent(emotion=best_emotion, intensity=intensity)
        
        return EmotionIntent(emotion='neutral', intensity=0.5)
    
    def apply_behavior_rules(self, text: str, emotion: EmotionIntent) -> Tuple[str, EmotionIntent]:
        """Apply preset behavior rules and safety filters."""
        if not self.preset:
            return text, emotion
        
        emotion_policy = self.preset.emotion_policy or {}
        allowed_emotions = emotion_policy.get('allowedEmotions', list(EMOTION_PRESETS.keys()))
        max_intensity = emotion_policy.get('maxIntensity', 1.0)
        
        if emotion.emotion not in allowed_emotions:
            emotion.emotion = 'neutral'
        
        emotion.intensity = min(emotion.intensity, max_intensity)
        
        behavior = self.preset.behavior or {}
        wildness = behavior.get('wildness', 0.5)
        emotion.intensity = emotion.intensity * (0.5 + wildness * 0.5)
        
        conversation = self.preset.conversation or {}
        blocked_topics = conversation.get('blockedTopics', [])
        for topic in blocked_topics:
            if topic.lower() in text.lower():
                text = "I'd rather not go there. Let's talk about something else!"
                emotion = EmotionIntent(emotion='neutral', intensity=0.4)
                break
        
        return text, emotion
    
    def generate_response(
        self,
        trigger_type: str,
        trigger_content: str,
        chat_messages: List[Dict] = None,
        host_transcript: str = None,
        session_markers: List[Dict] = None
    ) -> BrainResponse:
        """
        Generate a complete response with emotion intent.
        
        Args:
            trigger_type: Type of trigger (chat, push_to_talk, auto)
            trigger_content: The content that triggered the response
            chat_messages: Recent chat messages for context
            host_transcript: What the host is saying
            session_markers: Recent session markers
        
        Returns:
            BrainResponse with text and emotion metadata
        """
        start_time = time.time()
        
        context = self.build_context(
            trigger_content,
            chat_messages,
            host_transcript,
            session_markers
        )
        
        rag_context = self.retrieve_knowledge(trigger_content)
        
        if not self.openai_client:
            return self._fallback_response(trigger_content, rag_context, start_time)
        
        try:
            response = self.openai_client.chat.completions.create(
                model="gpt-4o",
                messages=[
                    {"role": "system", "content": self.get_system_prompt()},
                    {"role": "user", "content": context}
                ],
                max_tokens=150,
                temperature=0.8,
            )
            
            raw_text = response.choices[0].message.content
            tokens_used = response.usage.total_tokens if response.usage else 0
            
            clean_text, emotion = self.parse_emotion_from_response(raw_text)
            
            clean_text, emotion = self.apply_behavior_rules(clean_text, emotion)
            
            latency_ms = int((time.time() - start_time) * 1000)
            
            return BrainResponse(
                text=clean_text,
                emotion=emotion,
                rag_context=rag_context,
                tokens_used=tokens_used,
                latency_ms=latency_ms
            )
            
        except Exception as e:
            print(f"Brain generation error: {e}")
            return self._fallback_response(trigger_content, rag_context, start_time)
    
    def _fallback_response(
        self,
        trigger: str,
        rag_context: List[Dict],
        start_time: float
    ) -> BrainResponse:
        """Generate a fallback response when OpenAI is unavailable."""
        responses = [
            ("That's a great point! Let me think about that.", EmotionIntent('happy', 0.6)),
            ("Interesting! I love where this is going.", EmotionIntent('excited', 0.7)),
            ("Hmm, let me process that for a second.", EmotionIntent('confused', 0.4)),
            ("Absolutely! You're onto something there.", EmotionIntent('excited', 0.8)),
        ]
        
        import random
        text, emotion = random.choice(responses)
        
        return BrainResponse(
            text=text,
            emotion=emotion,
            rag_context=rag_context,
            tokens_used=0,
            latency_ms=int((time.time() - start_time) * 1000)
        )
    
    def generate_response_stream(
        self,
        trigger_type: str,
        trigger_content: str,
        chat_messages: List[Dict] = None,
        host_transcript: str = None,
        session_markers: List[Dict] = None
    ) -> Generator[Dict, None, None]:
        """
        Stream response tokens with intermediate emotion updates.
        
        Yields dicts with:
        - type: 'token' | 'emotion' | 'done'
        - content: token text or emotion dict
        """
        start_time = time.time()
        
        context = self.build_context(
            trigger_content,
            chat_messages,
            host_transcript,
            session_markers
        )
        
        if not self.openai_client:
            response = self._fallback_response(trigger_content, [], start_time)
            for word in response.text.split():
                yield {'type': 'token', 'content': word + ' '}
            yield {'type': 'emotion', 'content': response.emotion.to_dict()}
            yield {'type': 'done', 'content': response.to_dict()}
            return
        
        try:
            stream = self.openai_client.chat.completions.create(
                model="gpt-4o",
                messages=[
                    {"role": "system", "content": self.get_system_prompt()},
                    {"role": "user", "content": context}
                ],
                max_tokens=150,
                temperature=0.8,
                stream=True
            )
            
            full_text = ""
            for chunk in stream:
                if chunk.choices and chunk.choices[0].delta.content:
                    token = chunk.choices[0].delta.content
                    full_text += token
                    
                    if '[EMOTION:' not in token:
                        yield {'type': 'token', 'content': token}
            
            clean_text, emotion = self.parse_emotion_from_response(full_text)
            clean_text, emotion = self.apply_behavior_rules(clean_text, emotion)
            
            yield {'type': 'emotion', 'content': emotion.to_dict()}
            
            latency_ms = int((time.time() - start_time) * 1000)
            yield {
                'type': 'done',
                'content': {
                    'text': clean_text,
                    'emotion': emotion.to_dict(),
                    'latencyMs': latency_ms
                }
            }
            
        except Exception as e:
            print(f"Brain stream error: {e}")
            response = self._fallback_response(trigger_content, [], start_time)
            yield {'type': 'token', 'content': response.text}
            yield {'type': 'emotion', 'content': response.emotion.to_dict()}
            yield {'type': 'done', 'content': response.to_dict()}
    
    def log_conversation_turn(
        self,
        turn_index: int,
        trigger_type: str,
        trigger_content: str,
        response: BrainResponse,
        tts_duration_ms: int = None,
        tts_audio_url: str = None
    ) -> AgentConversationTurn:
        """Log a conversation turn to the database."""
        turn = AgentConversationTurn(
            agent_id=self.agent.id,
            session_id=self.agent.session_id,
            turn_index=turn_index,
            trigger_type=trigger_type,
            trigger_content=trigger_content,
            rag_context=response.rag_context,
            brain_response=response.text,
            emotion_output=response.emotion.to_dict(),
            tts_duration_ms=tts_duration_ms,
            tts_audio_url=tts_audio_url,
            caption_text=response.text,
            latency_brain_ms=response.latency_ms,
            latency_tts_ms=tts_duration_ms,
            latency_total_ms=response.latency_ms + (tts_duration_ms or 0)
        )
        
        db.session.add(turn)
        
        self.agent.rag_calls_used += 1
        self.agent.last_spoke_at = datetime.now()
        self.agent.current_emotion = response.emotion.emotion
        self.agent.emotion_intensity = response.emotion.intensity
        self.agent.current_text = response.text
        
        db.session.commit()
        
        return turn


def index_knowledge_source(source: AgentKnowledgeSource, chunk_size: int = 500) -> bool:
    """
    Index a knowledge source by chunking and optionally embedding content.
    
    Args:
        source: The knowledge source to index
        chunk_size: Maximum characters per chunk
    
    Returns:
        True if indexing succeeded
    """
    try:
        content = ""
        
        if source.source_type == 'text':
            content = source.source_value or ""
        elif source.source_type == 'url':
            pass
        
        if not content:
            source.is_indexed = False
            source.index_error = "No content to index"
            db.session.commit()
            return False
        
        AgentKnowledgeChunk.query.filter_by(source_id=source.id).delete()
        
        words = content.split()
        chunks = []
        current_chunk = []
        current_length = 0
        
        for word in words:
            if current_length + len(word) + 1 > chunk_size:
                if current_chunk:
                    chunks.append(' '.join(current_chunk))
                current_chunk = [word]
                current_length = len(word)
            else:
                current_chunk.append(word)
                current_length += len(word) + 1
        
        if current_chunk:
            chunks.append(' '.join(current_chunk))
        
        for i, chunk_text in enumerate(chunks):
            chunk = AgentKnowledgeChunk(
                source_id=source.id,
                chunk_index=i,
                content=chunk_text,
                token_count=len(chunk_text.split())
            )
            db.session.add(chunk)
        
        source.chunk_count = len(chunks)
        source.is_indexed = True
        source.last_indexed_at = datetime.now()
        source.index_error = None
        source.content_hash = hashlib.sha256(content.encode()).hexdigest()
        
        db.session.commit()
        return True
        
    except Exception as e:
        source.is_indexed = False
        source.index_error = str(e)
        db.session.commit()
        return False
