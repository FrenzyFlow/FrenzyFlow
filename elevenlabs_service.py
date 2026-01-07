import os
import io
import json
import time
from functools import wraps
from elevenlabs import ElevenLabs
from elevenlabs.core.api_error import ApiError

ELEVENLABS_API_KEY = os.environ.get('ELEVENS_LAB_API_KEY')

client = None
if ELEVENLABS_API_KEY:
    client = ElevenLabs(api_key=ELEVENLABS_API_KEY)

_voices_cache = None
_voices_cache_time = 0
VOICES_CACHE_TTL = 300


def with_retry(max_retries: int = 3, base_delay: float = 1.0, backoff: float = 2.0):
    """Decorator to add exponential backoff retry to API calls."""
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            last_error = None
            for attempt in range(max_retries):
                try:
                    return func(*args, **kwargs)
                except ApiError as e:
                    last_error = e
                    if attempt < max_retries - 1:
                        delay = base_delay * (backoff ** attempt)
                        print(f"[ElevenLabs] {func.__name__} failed (attempt {attempt + 1}), retrying in {delay:.1f}s: {e}")
                        time.sleep(delay)
                    else:
                        print(f"[ElevenLabs] {func.__name__} failed after {max_retries} attempts: {e}")
                except Exception as e:
                    last_error = e
                    print(f"[ElevenLabs] {func.__name__} unexpected error: {e}")
                    break
            return {"error": str(last_error)}
        return wrapper
    return decorator

def get_voices():
    """Get all available voices with 5-minute caching"""
    global _voices_cache, _voices_cache_time
    
    if not client:
        return {"error": "ElevenLabs API key not configured"}
    
    if _voices_cache and (time.time() - _voices_cache_time) < VOICES_CACHE_TTL:
        return _voices_cache
    
    try:
        response = client.voices.get_all()
        voices = []
        for voice in response.voices:
            voices.append({
                "voice_id": voice.voice_id,
                "name": voice.name,
                "category": voice.category,
                "description": voice.description,
                "preview_url": voice.preview_url,
                "labels": voice.labels
            })
        _voices_cache = {"voices": voices}
        _voices_cache_time = time.time()
        return _voices_cache
    except ApiError as e:
        return {"error": str(e)}

def get_models():
    """Get all available models"""
    if not client:
        return {"error": "ElevenLabs API key not configured"}
    
    try:
        models = client.models.list()
        result = []
        for model in models:
            result.append({
                "model_id": model.model_id,
                "name": model.name,
                "description": model.description,
                "languages": [{"code": lang.language_id, "name": lang.name} for lang in (model.languages or [])]
            })
        return {"models": result}
    except ApiError as e:
        return {"error": str(e)}

@with_retry(max_retries=3, base_delay=1.0)
def text_to_speech(text, voice_id="JBFqnCBsd6RMkjVDRZzb", model_id="eleven_multilingual_v2", output_path=None):
    """Convert text to speech and save to file with automatic retry on failure."""
    if not client:
        return {"error": "ElevenLabs API key not configured"}
    
    audio_generator = client.text_to_speech.convert(
        text=text,
        voice_id=voice_id,
        model_id=model_id,
        output_format="mp3_44100_128"
    )
    
    audio_bytes = b"".join(audio_generator)
    
    if output_path:
        with open(output_path, "wb") as f:
            f.write(audio_bytes)
        return {"success": True, "file_path": output_path, "size_bytes": len(audio_bytes)}
    
    return {"success": True, "audio_data": audio_bytes}

def text_to_speech_stream(text, voice_id="JBFqnCBsd6RMkjVDRZzb", model_id="eleven_multilingual_v2"):
    """Stream text to speech for real-time playback"""
    if not client:
        return None
    
    try:
        audio_stream = client.text_to_speech.convert(
            text=text,
            voice_id=voice_id,
            model_id=model_id,
            output_format="mp3_44100_128"
        )
        return audio_stream
    except ApiError as e:
        print(f"TTS Stream error: {e}")
        return None

def clone_voice(name, audio_files, description=""):
    """Clone a voice from audio samples (Instant Voice Cloning)"""
    if not client:
        return {"error": "ElevenLabs API key not configured"}
    
    try:
        voice = client.voices.add(
            name=name,
            description=description,
            files=audio_files
        )
        return {
            "success": True,
            "voice_id": voice.voice_id,
            "name": voice.name
        }
    except ApiError as e:
        return {"error": str(e)}

@with_retry(max_retries=3, base_delay=1.0)
def speech_to_speech(audio_path, voice_id, model_id="eleven_english_sts_v2", output_path=None):
    """Transform audio from one voice to another with automatic retry."""
    if not client:
        return {"error": "ElevenLabs API key not configured"}
    
    with open(audio_path, "rb") as audio_file:
        audio_generator = client.speech_to_speech.convert(
            audio=audio_file,
            voice_id=voice_id,
            model_id=model_id,
            output_format="mp3_44100_128"
        )
        
        audio_bytes = b"".join(audio_generator)
        
        if output_path:
            with open(output_path, "wb") as f:
                f.write(audio_bytes)
            return {"success": True, "file_path": output_path, "size_bytes": len(audio_bytes)}
        
        return {"success": True, "audio_data": audio_bytes}

def generate_voiceover_for_clip(transcript_text, voice_id="JBFqnCBsd6RMkjVDRZzb", output_dir="voiceovers"):
    """Generate a voiceover for a clip based on transcript"""
    if not client:
        return {"error": "ElevenLabs API key not configured"}
    
    os.makedirs(output_dir, exist_ok=True)
    
    import hashlib
    filename = hashlib.md5(transcript_text.encode()).hexdigest()[:12] + ".mp3"
    output_path = os.path.join(output_dir, filename)
    
    return text_to_speech(transcript_text, voice_id=voice_id, output_path=output_path)

def get_demo_script():
    """Get the demo walkthrough script"""
    return [
        {
            "step": 1,
            "title": "Welcome to Frenzy",
            "text": "Welcome to Frenzy, the AI-powered platform that turns your long videos into viral clips. Let me show you how it works.",
            "duration": 6
        },
        {
            "step": 2,
            "title": "Paste Any URL",
            "text": "First, paste any video URL from YouTube, TikTok, Instagram, or over 1800 other platforms. We'll download it instantly.",
            "duration": 6
        },
        {
            "step": 3,
            "title": "AI Analysis",
            "text": "Our AI analyzes your video to find the most engaging moments. We use advanced speech recognition and GPT-4 to detect viral potential.",
            "duration": 7
        },
        {
            "step": 4,
            "title": "Generate Clips",
            "text": "With one click, generate multiple clips optimized for TikTok, YouTube Shorts, and Instagram Reels. Each clip includes a virality score.",
            "duration": 7
        },
        {
            "step": 5,
            "title": "AI Voiceovers",
            "text": "Add professional AI voiceovers in over 70 languages, or clone your own voice for a personal touch. Powered by ElevenLabs.",
            "duration": 7
        },
        {
            "step": 6,
            "title": "Targeting Feature",
            "text": "Use our Targeting feature to capture any content from X, process it through Frenzy, and repurpose it across all platforms.",
            "duration": 6
        },
        {
            "step": 7,
            "title": "Coming Soon: Auto-Pilot",
            "text": "Coming soon: Full automation. Set it and forget it. Frenzy will automatically find, clip, and post viral content for you.",
            "duration": 6
        },
        {
            "step": 8,
            "title": "Get Started",
            "text": "Ready to go viral? Start creating your first clips now. The future of content creation is here.",
            "duration": 5
        }
    ]

def generate_demo_audio():
    """Generate all demo walkthrough audio files"""
    if not client:
        return {"error": "ElevenLabs API key not configured"}
    
    os.makedirs("static/demo", exist_ok=True)
    script = get_demo_script()
    results = []
    
    # Using Liam's voice - energetic young adult male, perfect for social media/reels
    liam_voice_id = "TX3LPaxmHKxFdv7VOQHJ"
    
    for step in script:
        output_path = f"static/demo/step_{step['step']}.mp3"
        result = text_to_speech(
            text=step['text'],
            voice_id=liam_voice_id,
            output_path=output_path
        )
        if "error" in result:
            results.append({"step": step['step'], "error": result['error']})
        else:
            results.append({"step": step['step'], "file": output_path, "success": True})
    
    return {"results": results}


def generate_sound_effect(text, duration_seconds=None, prompt_influence=0.3, output_path=None):
    """Generate a sound effect from text description using ElevenLabs Sound Effects API"""
    if not client:
        return {"error": "ElevenLabs API key not configured"}
    
    try:
        kwargs = {
            "text": text,
            "prompt_influence": prompt_influence
        }
        if duration_seconds:
            kwargs["duration_seconds"] = min(duration_seconds, 22)
        
        audio_generator = client.text_to_sound_effects.convert(**kwargs)
        audio_bytes = b"".join(audio_generator)
        
        if output_path:
            with open(output_path, "wb") as f:
                f.write(audio_bytes)
            return {"success": True, "file_path": output_path, "size_bytes": len(audio_bytes)}
        
        return {"success": True, "audio_data": audio_bytes, "size_bytes": len(audio_bytes)}
    
    except ApiError as e:
        return {"error": str(e)}
    except Exception as e:
        return {"error": f"Sound effect generation failed: {str(e)}"}


SOUNDBOARD_PRESETS = {
    "applause": "crowd applause and cheering in a studio audience",
    "laugh": "audience laughter, sitcom style laugh track",
    "airhorn": "loud air horn sound effect, sports celebration",
    "drumroll": "dramatic snare drum roll building suspense",
    "ding": "bright bell ding notification sound",
    "woosh": "swoosh transition whoosh sound effect",
    "sad_trombone": "sad trombone wah wah wah failure sound",
    "victory": "triumphant victory fanfare with horns",
    "suspense": "suspenseful tension building orchestral hit",
    "rimshot": "ba dum tss comedy rimshot drums",
    "wrong": "game show wrong answer buzzer",
    "correct": "game show correct answer ding ding",
    "explosion": "big cinematic explosion boom",
    "record_scratch": "vinyl record scratch stop sound",
    "cricket": "awkward silence cricket chirping",
    "thunder": "dramatic thunder clap storm sound",
    "whomp": "deep bass drop whomp impact",
    "magic": "magical sparkle shimmer fairy dust sound",
    "boing": "cartoon spring boing bounce sound",
    "pop": "satisfying bubble pop sound effect"
}


def get_soundboard_presets():
    """Get available soundboard preset descriptions"""
    return SOUNDBOARD_PRESETS


def generate_soundboard_effect(preset_name, output_path=None):
    """Generate a soundboard effect from preset"""
    if preset_name not in SOUNDBOARD_PRESETS:
        return {"error": f"Unknown preset: {preset_name}. Available: {list(SOUNDBOARD_PRESETS.keys())}"}
    
    return generate_sound_effect(
        text=SOUNDBOARD_PRESETS[preset_name],
        duration_seconds=3,
        prompt_influence=0.5,
        output_path=output_path
    )
