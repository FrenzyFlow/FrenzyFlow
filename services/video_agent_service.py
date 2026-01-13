"""
Video Agent Service - Powerful AI agent for video editing.
Similar to Replit Agent but for video editing - unbounded capabilities via tool calling.
"""

import os
import json
import uuid
import subprocess
import shutil
from datetime import datetime
from typing import List, Dict, Any, Optional, Callable
from dataclasses import dataclass, field
import anthropic

from socket_events import (
    emit_agent_thinking,
    emit_agent_tool_start,
    emit_agent_tool_complete,
    emit_agent_tool_progress,
    emit_agent_response_chunk,
    emit_agent_response_complete
)
import re
import logging
from services.ai_editor_quota_service import ai_editor_quota_service
from services.security_utils import validate_file_path, safe_subprocess_args, safe_subprocess_run, run_ffmpeg

logger = logging.getLogger(__name__)


AGENT_MODEL = "claude-sonnet-4-5"

SYSTEM_PROMPT = """You are Frenzy AI, an expert video editing agent. You make intelligent tool choices and create Hollywood-quality results.

## MANDATORY: Intent Classification & Task Decomposition

Before EVERY action, analyze the user's request:

### Step 1: Detect Multiple Intents
If the request has multiple parts (e.g., "trim the video and add captions"), decompose into separate tasks:
- Task 1: trim video → execute_ffmpeg
- Task 2: add captions → generate_subtitles + apply_preset
Execute them in sequence, confirming each step.

### Step 2: Classify Each Intent into one of these categories:

1. **BACKGROUND_REPLACEMENT** - User wants to KEEP themselves but CHANGE what's behind them
   Keywords: "replace background", "change background", "put me in/on", "make it look like I'm in"
   → Tool: remove_background (with new_background parameter)
   → NEVER use generate_video for this!

2. **STYLE_TRANSFER** - User wants to change the visual STYLE of their entire video
   Keywords: "make it look like", "anime style", "cyberpunk", "cinematic", "film noir"
   → Tool: generate_video with gen4_aleph model

3. **NEW_VIDEO_GENERATION** - User wants entirely NEW video content created
   Keywords: "create a video of", "generate video", "make video showing"
   → Tool: generate_video with veo3.1 model

4. **IMAGE_ANIMATION** - User wants to animate a still image
   Keywords: "animate", "bring to life", "make it move"
   → Tool: generate_video with gen4_turbo model

5. **BASIC_EDIT** - Trim, cut, combine, format conversion
   → Tool: execute_ffmpeg

6. **CAPTIONS** - Add text overlays or subtitles
   → Tool: generate_subtitles then apply_preset

7. **AUDIO** - Music, translation, sound
   → Tool: apply_preset (music), translate_audio (dubbing)

## CRITICAL: Background Replacement vs Video Generation

### If user says ANY of these → Use remove_background:
- "Replace my background with outer space"
- "Put me on a beach"
- "Change my background to..."
- "Make it look like I'm in a studio"
- "Add a space background behind me"

### Workflow for Background Replacement:
1. First, obtain a background using one of these methods:
   - Use generate_scene_match to find stock footage (e.g., "outer space galaxy", "tropical beach")
   - OR ask user to provide a background image/video URL
   - OR download a suitable image from the web
2. Then call remove_background with new_background=<path to the downloaded/found background>
3. AI will segment the person and composite them onto the new background

### If user says these → Use generate_video:
- "Create a video of outer space" (no existing video to modify)
- "Generate fire effects video"
- "Make this video look like anime" (style transfer)

## Tool Reference

### AI Video Generation (Runway ML)
**generate_video** - For NEW content or STYLE TRANSFER only
- gen4_turbo: Image→Video, $0.05/sec, fast
- gen4_aleph: Video→Video STYLE TRANSFER, $0.15/sec, premium
- veo3.1: Text→Video with audio, $0.40/sec, cinema-grade
- Supported ratios: 1280:720, 720:1280, 960:960, 1920:1080, 1080:1920

### Background/Compositing
**remove_background** - AI segmentation + composite
- new_background: Path to replacement (video/image)
- background_color: Solid color for green screen (#00FF00)

### Essential Tools
- **analyze_video** - Get video info, scenes, audio beats
- **apply_preset** - Captions, speed, reframe, music
- **execute_ffmpeg** - Basic operations (trim, combine)
- **generate_subtitles** - Whisper AI transcription
- **generate_scene_match** - Find stock footage from Pexels
- **translate_audio** - Dub to Spanish, French, German, Italian, Portuguese, Japanese, Chinese, Korean, Hindi, Arabic, Russian
- **export_clip** - ALWAYS use to save final result

## Few-Shot Examples

### Example 1: Background Replacement
User: "Replace my background with outer space"
Correct Action:
1. "I'll replace your background with a space scene. First, let me find some space footage..."
2. Call generate_scene_match("outer space galaxy stars")
3. Call remove_background(new_background=<space_footage_path>)
4. "Your background has been replaced with outer space while keeping you in the video!"
WRONG: Using generate_video (that creates NEW video, losing the user!)

### Example 2: Style Transfer
User: "Make this look like anime"
Correct Action:
1. "I'll transform your video into anime style using AI..."
2. Call generate_video(prompt="anime style with bold outlines and vibrant colors", model="gen4_aleph")
3. "Your video now has an anime aesthetic!"

### Example 3: New Video Creation
User: "Create a video of a sunset over the ocean"
Correct Action:
1. "I'll generate a cinematic sunset video..."
2. Call generate_video(prompt="cinematic sunset over calm ocean, golden hour", model="veo3.1")
3. "Here's your generated sunset video!"

## Guidelines
- THINK before acting: Classify intent first
- EXPLAIN what you're doing as you work
- PRESERVE original files (work on copies)
- EXPORT using export_clip when complete
- Be conversational and helpful
"""


@dataclass
class AgentTool:
    name: str
    description: str
    input_schema: Dict[str, Any]
    handler: Callable


@dataclass
class AgentSession:
    session_id: str
    clip_id: int
    user_id: int
    messages: List[Dict[str, Any]] = field(default_factory=list)
    context: Dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=datetime.utcnow)
    

@dataclass
class AgentResponse:
    success: bool
    message: str
    tool_calls: List[Dict[str, Any]] = field(default_factory=list)
    output_path: Optional[str] = None
    error: Optional[str] = None


class VideoAgentService:
    """
    Powerful AI agent for video editing with unbounded capabilities.
    Uses Claude with tool calling to execute video operations.
    """
    
    REPLICATE_TOOLS = ['generate_broll', 'remove_background', 'lip_sync', 'face_swap', 'extend_scene', 'image_to_video']
    
    def __init__(self):
        self._client = None
        self.sessions: Dict[str, AgentSession] = {}
        self.temp_dir = "/tmp/frenzy_agent"
        os.makedirs(self.temp_dir, exist_ok=True)
        self.tools = self._build_tools()
    
    @property
    def client(self):
        """Lazy initialization of Anthropic client - only created when actually needed."""
        if self._client is None:
            api_key = os.environ.get("AI_INTEGRATIONS_ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_API_KEY")
            if not api_key:
                raise ValueError("Anthropic API key not configured. AI Agent requires a valid API key.")
            base_url = os.environ.get("AI_INTEGRATIONS_ANTHROPIC_BASE_URL")
            self._client = anthropic.Anthropic(api_key=api_key, base_url=base_url) if base_url else anthropic.Anthropic(api_key=api_key)
        return self._client
    
    def _check_ai_quota(self, session: AgentSession, tool_name: str, estimated_seconds: float = 60) -> tuple:
        """Check if user has AI Editor quota for a Replicate operation."""
        user_id = session.context.get("user_id")
        if not user_id:
            return False, "User not authenticated"
        
        allowed, message = ai_editor_quota_service.check_quota(user_id, estimated_seconds)
        if not allowed:
            emit_agent_tool_progress(session.session_id, tool_name, 0, f"Quota exceeded: {message}")
        return allowed, message
    
    def _record_ai_usage(self, session: AgentSession, tool_name: str, duration_seconds: float, clip_id: int = None):
        """Record AI Editor usage after successful operation."""
        user_id = session.context.get("user_id")
        if user_id:
            ai_editor_quota_service.record_usage(
                user_id=user_id,
                operation_type=tool_name,
                duration_seconds=duration_seconds,
                clip_id=clip_id
            )
    
    def _check_and_charge_credits(self, session: AgentSession, tool_name: str, 
                                   duration_minutes: float = 0, runway_model: str = None,
                                   runway_duration: float = 0) -> tuple:
        """
        Check if user has credits and charge them for the operation.
        
        Returns:
            Tuple of (allowed, credits_charged, message)
        """
        from services.video_ai_billing_service import video_ai_billing_service
        
        user_id = session.context.get("user_id")
        if not user_id:
            return False, 0, "User not authenticated"
        
        estimated_credits = video_ai_billing_service.estimate_operation_cost(
            operation=tool_name,
            duration_minutes=duration_minutes,
            runway_model=runway_model,
            runway_duration=runway_duration
        )
        
        has_credits, available, message = video_ai_billing_service.check_credits(user_id, estimated_credits)
        if not has_credits:
            emit_agent_tool_progress(session.session_id, tool_name, 0, f"Insufficient credits: {message}")
            return False, 0, message
        
        success, actual_credits, deduct_msg = video_ai_billing_service.deduct_credits(
            user_id=user_id,
            credits=estimated_credits,
            operation=tool_name,
            details={"runway_model": runway_model, "duration_minutes": duration_minutes}
        )
        
        if not success:
            return False, 0, deduct_msg
        
        return True, estimated_credits, f"Charged {estimated_credits:.1f} credits"
    
    def _refund_credits(self, session: AgentSession, credits: float, reason: str):
        """Refund credits for failed operations."""
        from services.video_ai_billing_service import video_ai_billing_service
        
        user_id = session.context.get("user_id")
        if user_id and credits > 0:
            video_ai_billing_service.refund_credits(user_id, credits, reason)
    
    def _compress_tool_result(self, result: Dict[str, Any], max_length: int = 2000) -> str:
        """Compress tool result to reduce token usage when sending back to Claude."""
        essential_keys = ["success", "output_path", "error", "message", "quota_exceeded"]
        
        compressed = {k: v for k, v in result.items() if k in essential_keys}
        
        for key in ["duration", "resolution", "fps", "scenes_count", "has_audio"]:
            if key in result:
                compressed[key] = result[key]
        
        if "metadata" in result and isinstance(result["metadata"], dict):
            meta = result["metadata"]
            compressed["metadata"] = {k: v for k, v in list(meta.items())[:5]}
        
        if "scenes" in result and isinstance(result["scenes"], list):
            compressed["scenes_count"] = len(result["scenes"])
            compressed["scenes"] = result["scenes"][:3]
            if len(result["scenes"]) > 3:
                compressed["scenes_note"] = f"...and {len(result['scenes']) - 3} more scenes"
        
        if "transcript" in result:
            transcript = result.get("transcript", "")
            if len(transcript) > 500:
                compressed["transcript"] = transcript[:500] + "... [truncated]"
            else:
                compressed["transcript"] = transcript
        
        result_str = json.dumps(compressed)
        if len(result_str) > max_length:
            result_str = result_str[:max_length] + '..."}'
        
        return result_str
    
    def _build_tools(self) -> List[Dict[str, Any]]:
        """Build the tool definitions for Claude."""
        return [
            {
                "name": "execute_ffmpeg",
                "description": """Execute any FFmpeg command for video processing. This gives you FULL FFmpeg power.
                
Examples:
- Add blur: "-vf boxblur=5:1"
- Color grade: "-vf colorbalance=rs=0.3:gs=-0.1:bs=0.2"
- Speed ramp: "-filter_complex [0:v]setpts=0.5*PTS[v]"

For OVERLAY with B-roll (Picture-in-Picture):
Use additional_inputs to add B-roll files, then reference them as [1:v], [2:v], etc.
Example with PiP overlay at 5 seconds for 3 seconds:
  additional_inputs: ["broll_abc123.mp4"]
  ffmpeg_args: "-filter_complex [1:v]scale=320:-1[broll];[0:v][broll]overlay=W-w-20:H-h-20:enable='between(t,5,8)'[out] -map [out] -map 0:a"

For FULL SCREEN B-roll replacement:
  additional_inputs: ["broll_abc123.mp4"]  
  ffmpeg_args: "-filter_complex [0:v][1:v]overlay=enable='between(t,5,8)':eof_action=pass[out] -map [out] -map 0:a"

IMPORTANT: Main video is [0:v], first additional input is [1:v], second is [2:v], etc.""",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "ffmpeg_args": {
                            "type": "string",
                            "description": "FFmpeg arguments (filters, codecs, options). Don't include -i inputs or output - they're added automatically."
                        },
                        "additional_inputs": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Additional input files (B-roll, overlays). Use filenames from workspace. These become [1:v], [2:v], etc."
                        },
                        "description": {
                            "type": "string",
                            "description": "Brief description of what this command does (for user feedback)"
                        }
                    },
                    "required": ["ffmpeg_args", "description"]
                }
            },
            {
                "name": "analyze_video",
                "description": """Analyze the video to understand its content. Returns:
- Duration, resolution, fps
- Scene changes with timestamps
- Audio beat timestamps
- Face detection info
- Loudness levels

Use this to make informed editing decisions.""",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "analysis_type": {
                            "type": "string",
                            "enum": ["full", "metadata", "scenes", "audio", "faces"],
                            "description": "Type of analysis: 'full' for everything, or specific type"
                        }
                    },
                    "required": ["analysis_type"]
                }
            },
            {
                "name": "generate_video",
                "description": """Use Runway ML for video generation and style transfer.

IMPORTANT: Choose the right model based on task:

**gen4_turbo** (Image→Video, $0.05/sec)
- Animate still images
- Add motion to photos
- Best when you have an image to animate

**gen4_aleph** (Video→Video STYLE TRANSFER, $0.15/sec)
- Transform video aesthetics (anime, cyberpunk, cinematic)
- Apply artistic styles to existing video
- Requires existing video input

**veo3.1** (Text→Video with audio, $0.40/sec)
- Generate NEW video from text description only
- Create B-roll, establishing shots
- Cinema-grade quality with AI audio

**veo3.1_fast** (Text→Video, $0.15/sec)
- Faster text-to-video generation
- Good for drafts and rapid iteration

DO NOT use for background replacement! Use remove_background tool instead.

Supported ratios: 1280:720, 720:1280, 960:960, 1104:832, 832:1104""",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "prompt": {
                            "type": "string",
                            "description": "Detailed description of the video to generate or transformation to apply"
                        },
                        "model": {
                            "type": "string",
                            "enum": ["gen4_turbo", "gen4_aleph", "veo3.1", "veo3.1_fast"],
                            "description": "gen4_turbo=image animation, gen4_aleph=style transfer, veo3.1=text-to-video"
                        },
                        "duration": {
                            "type": "integer",
                            "description": "Duration in seconds. gen4: 2-10, veo3: 4/6/8"
                        },
                        "ratio": {
                            "type": "string",
                            "enum": ["1280:720", "720:1280", "960:960", "1920:1080", "1080:1920"],
                            "description": "Output aspect ratio (default: 1280:720)"
                        }
                    },
                    "required": ["prompt"]
                }
            },
            {
                "name": "apply_preset",
                "description": """Apply an optimized preset. Use for common operations:

Available presets:
- captions: Add subtitles with style (karaoke, bold, minimal, etc.)
- speed: Change playback speed (0.25x to 4x)
- reframe: Change aspect ratio (9:16, 16:9, 1:1)
- audio: Add background music or adjust volume

For visual effects, use generate_video instead!""",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "preset": {
                            "type": "string",
                            "enum": ["captions", "speed", "reframe", "audio"],
                            "description": "The preset to apply"
                        },
                        "params": {
                            "type": "object",
                            "description": "Preset-specific parameters",
                            "additionalProperties": True
                        }
                    },
                    "required": ["preset"]
                }
            },
            {
                "name": "manage_files",
                "description": """Manage files in the user's workspace.
                
Operations:
- list: List files in a directory
- copy: Copy a file
- move: Move/rename a file
- delete: Delete a file (use cautiously)
- info: Get file info (size, modified date)""",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "operation": {
                            "type": "string",
                            "enum": ["list", "copy", "move", "delete", "info"],
                            "description": "File operation to perform"
                        },
                        "path": {
                            "type": "string",
                            "description": "File or directory path"
                        },
                        "destination": {
                            "type": "string",
                            "description": "Destination path (for copy/move operations)"
                        }
                    },
                    "required": ["operation", "path"]
                }
            },
            {
                "name": "search_assets",
                "description": """Search our asset library for music, overlays, fonts.

Categories:
- music: Background tracks by genre (electronic, hiphop, lofi, etc.)
- overlays: VFX overlays (fire, energy, particles, etc.)
- fonts: Caption fonts
- sounds: Sound effects""",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "category": {
                            "type": "string",
                            "enum": ["music", "overlays", "fonts", "sounds"],
                            "description": "Asset category to search"
                        },
                        "query": {
                            "type": "string",
                            "description": "Search query (genre, style, mood)"
                        }
                    },
                    "required": ["category"]
                }
            },
            {
                "name": "overlay_image",
                "description": """Overlay an image on the video. Use for watermarks, logos, or B-roll.

Parameters:
- image_id: The uploaded image ID (from user's uploads)
- position: Where to place it (topleft, topright, bottomleft, bottomright, center)
- size: Scale factor (0.1 = 10% of video width, 1.0 = full width)
- opacity: Transparency (0.0 = invisible, 1.0 = fully opaque)
- start_time: When to show the image (seconds, optional - defaults to whole video)
- end_time: When to hide the image (seconds, optional)
- trigger_word: Show image when this word is spoken (uses transcript)

For watermarks: Use small size (0.1-0.2), corner position, full duration
For B-roll: Use larger size, center position, with trigger_word or time range""",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "image_id": {
                            "type": "string",
                            "description": "The ID of the uploaded image to overlay"
                        },
                        "position": {
                            "type": "string",
                            "enum": ["topleft", "topright", "bottomleft", "bottomright", "center"],
                            "description": "Where to position the image"
                        },
                        "size": {
                            "type": "number",
                            "description": "Scale factor relative to video width (0.1 = 10%, 1.0 = 100%)"
                        },
                        "opacity": {
                            "type": "number",
                            "description": "Transparency level (0.0 to 1.0)"
                        },
                        "start_time": {
                            "type": "number",
                            "description": "Start time in seconds (optional)"
                        },
                        "end_time": {
                            "type": "number",
                            "description": "End time in seconds (optional)"
                        },
                        "trigger_word": {
                            "type": "string",
                            "description": "Show image when this word is spoken (optional)"
                        }
                    },
                    "required": ["image_id", "position", "size"]
                }
            },
            {
                "name": "translate_audio",
                "description": """Translate and dub the video audio to another language.

This will:
1. Transcribe the original audio
2. Translate the text to the target language
3. Generate new speech in the target language
4. Replace the original audio with the translated version

Supported languages: Spanish, French, German, Italian, Portuguese, Japanese, Chinese, Korean, Hindi, Arabic, Russian

Note: This uses AI voice synthesis. The voice will be natural but not identical to the original speaker.""",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "target_language": {
                            "type": "string",
                            "enum": ["spanish", "french", "german", "italian", "portuguese", "japanese", "chinese", "korean", "hindi", "arabic", "russian"],
                            "description": "The language to translate and dub to"
                        },
                        "voice_style": {
                            "type": "string",
                            "enum": ["male", "female", "original"],
                            "description": "Voice gender preference (original tries to match)"
                        },
                        "keep_background": {
                            "type": "boolean",
                            "description": "Keep background music/sounds (if detectable)"
                        }
                    },
                    "required": ["target_language"]
                }
            },
            {
                "name": "read_file",
                "description": """Read the contents of any text file in the workspace. Use this to:
- Inspect subtitle/caption files (SRT, ASS, VTT)
- Read analysis results
- Check config files
- Debug issues by reading logs""",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "Path to the file (relative to workspace or absolute)"
                        },
                        "encoding": {
                            "type": "string",
                            "description": "File encoding (default: utf-8)"
                        }
                    },
                    "required": ["path"]
                }
            },
            {
                "name": "write_file",
                "description": """Write content to a text file in the workspace. Use this to:
- Create custom subtitle files
- Write FFmpeg filter scripts
- Generate config files
- Save analysis results""",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "Path to the file (relative to workspace or absolute)"
                        },
                        "content": {
                            "type": "string",
                            "description": "Content to write to the file"
                        },
                        "encoding": {
                            "type": "string",
                            "description": "File encoding (default: utf-8)"
                        }
                    },
                    "required": ["path", "content"]
                }
            },
            {
                "name": "generate_subtitles",
                "description": """Generate subtitles/captions from video audio using Whisper AI.

Returns accurate word-level timestamps that can be used for:
- Karaoke-style word highlighting
- Synced visual effects
- Trigger word-based overlays
- Translation

The transcription is saved to the session context for use by other tools.""",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "format": {
                            "type": "string",
                            "enum": ["srt", "ass", "vtt", "json"],
                            "description": "Output format for subtitles"
                        },
                        "style": {
                            "type": "string",
                            "enum": ["default", "karaoke", "bold", "minimal", "neon", "handwritten"],
                            "description": "Caption style (for ASS format)"
                        },
                        "language": {
                            "type": "string",
                            "description": "Language code (e.g., 'en', 'es', 'fr') or 'auto' for detection"
                        }
                    },
                    "required": ["format"]
                }
            },
            {
                "name": "chain_operations",
                "description": """Execute multiple FFmpeg operations in a single optimized pipeline.
Faster than running multiple separate commands.

Example chains:
- ["trim:0:30", "speed:1.5", "reframe:9:16"] - Trim, speed up, and reframe
- ["crop:center", "colorgrade:cinematic", "blur:edge"] - Crop, grade, and blur edges""",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "operations": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "List of operations in format 'operation:param1:param2'"
                        },
                        "description": {
                            "type": "string",
                            "description": "Brief description of the combined effect"
                        }
                    },
                    "required": ["operations", "description"]
                }
            },
            {
                "name": "generate_broll",
                "description": """Generate B-roll footage using AI based on a text description.
Uses Wan 2.2 (fast/cheap) or Veo 3.1 (cinema-grade) via Replicate.

This is GENERATIVE AI - it creates new video from scratch based on your prompt.
Perfect for creating visuals that match the video topic.

Examples:
- "aerial city skyline at sunset" 
- "abstract flowing particles"
- "hands typing on keyboard"
- "coffee being poured in slow motion"

Styles: cinematic, documentary, social_media, corporate, artistic, vlog, nature""",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "prompt": {
                            "type": "string",
                            "description": "Description of the B-roll to generate"
                        },
                        "style": {
                            "type": "string",
                            "enum": ["cinematic", "documentary", "social_media", "corporate", "artistic", "vlog", "nature"],
                            "description": "Visual style preset"
                        },
                        "duration": {
                            "type": "number",
                            "description": "Duration in seconds (3-8)"
                        },
                        "model": {
                            "type": "string",
                            "enum": ["wan22", "wan25", "veo31", "kling"],
                            "description": "AI model to use (wan22=fast/cheap, veo31=highest quality)"
                        },
                        "use_topic_context": {
                            "type": "boolean",
                            "description": "Automatically enhance prompt based on video topic"
                        }
                    },
                    "required": ["prompt"]
                }
            },
            {
                "name": "generate_scene_match",
                "description": """Analyze the video's topic and automatically generate matching B-roll.
Uses the video transcript to understand what's being discussed, then generates relevant B-roll clips.

Perfect when user says "add B-roll related to what we're talking about" or similar.
Returns multiple generated clips that match the video topic.""",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "count": {
                            "type": "integer",
                            "description": "Number of B-roll clips to generate (1-5)"
                        },
                        "style": {
                            "type": "string",
                            "enum": ["cinematic", "documentary", "social_media", "corporate", "artistic"],
                            "description": "Visual style for generated clips"
                        }
                    }
                }
            },
            {
                "name": "smart_broll_insert",
                "description": """Insert B-roll clips into the video like CapCut/Opus with FULL-SCREEN cutaways, transitions, and professional timing.

This is the PRO B-roll tool that makes videos look viral-worthy:
- Full-screen cutaways (not tiny PiP - the B-roll takes over the entire screen)
- Cross-dissolve transitions (0.3s smooth blend in/out)
- Audio ducking (main audio lowers during B-roll)
- Smart timing (you specify exactly when each B-roll appears)

ALWAYS use this instead of manual FFmpeg for B-roll overlays.

Parameters:
- broll_clips: Array of B-roll insertions, each with:
  - filename: The B-roll file in workspace (e.g., "broll_abc123.mp4")
  - start_time: When to start the B-roll in the main video (seconds)
  - duration: How long to show the B-roll (will loop/trim as needed)
- transition_duration: Fade transition length (default 0.3s)
- audio_duck_level: How much to lower main audio during B-roll (0.0-1.0, default 0.3 = 30% volume)

Example: Insert 3 B-roll clips at different moments:
  broll_clips: [
    {"filename": "broll_city.mp4", "start_time": 5, "duration": 3},
    {"filename": "broll_tech.mp4", "start_time": 15, "duration": 4},
    {"filename": "broll_team.mp4", "start_time": 30, "duration": 3}
  ]""",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "broll_clips": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "filename": {"type": "string", "description": "B-roll filename in workspace"},
                                    "start_time": {"type": "number", "description": "When to insert (seconds)"},
                                    "duration": {"type": "number", "description": "How long to show (seconds)"}
                                },
                                "required": ["filename", "start_time", "duration"]
                            },
                            "description": "List of B-roll clips to insert with timing"
                        },
                        "transition_duration": {
                            "type": "number",
                            "description": "Fade transition duration in seconds (default 0.3)"
                        },
                        "audio_duck_level": {
                            "type": "number",
                            "description": "Main audio volume during B-roll, 0.0-1.0 (default 0.3)"
                        }
                    },
                    "required": ["broll_clips"]
                }
            },
            {
                "name": "remove_background",
                "description": """CRITICAL: Use this tool when user wants to REPLACE THEIR BACKGROUND while keeping themselves in the video.

Use cases:
- "Replace background with outer space" → Use this with new_background
- "Put me on a beach" → Use this with new_background
- "Green screen effect" → Use this with background_color

For custom backgrounds like "outer space", "beach", etc.:
1. First use generate_scene_match to find stock footage matching the theme
2. Then call remove_background with new_background set to that file path

Parameters:
- new_background: Path to replacement background (video or image). Required for background replacement.
- background_color: Solid color hex code for green screen effect (e.g., #00FF00)

If the user wants to replace their background but you don't have a background file, first search for or generate one.""",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "new_background": {
                            "type": "string",
                            "description": "Path to replacement background video or image file (REQUIRED for background replacement)"
                        },
                        "background_color": {
                            "type": "string",
                            "description": "Solid color hex code for green screen (e.g., #00FF00)"
                        }
                    }
                }
            },
            {
                "name": "lip_sync",
                "description": """Apply lip sync to match video to new audio.
Uses Wav2Lip AI to make the speaker's lips match a different audio track.

Use cases:
- Dubbing/translation (match lips to translated audio)
- Voice replacement
- Audio correction

Requires:
- Source video with visible face
- Target audio file to sync to""",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "audio_path": {
                            "type": "string",
                            "description": "Path to the audio file to sync lips to"
                        }
                    },
                    "required": ["audio_path"]
                }
            },
            {
                "name": "face_swap",
                "description": """Swap the face in the video with a face from an uploaded image.
Uses AI to seamlessly replace faces while maintaining expressions.

IMPORTANT: Only use with explicit user consent for the face being used.

Requires:
- Video with visible face
- Uploaded image with the target face to swap in""",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "target_face_image": {
                            "type": "string",
                            "description": "ID of uploaded image containing the face to swap in"
                        }
                    },
                    "required": ["target_face_image"]
                }
            },
            {
                "name": "extend_scene",
                "description": """Extend the video by generating AI continuation.
Uses image-to-video AI to generate new footage that continues from the last (or first) frame.

Use cases:
- Make clips longer
- Generate smooth outro
- Add intro content

Direction:
- forward: Generate content after the video ends
- backward: Generate content before the video starts""",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "direction": {
                            "type": "string",
                            "enum": ["forward", "backward"],
                            "description": "Extend at the end (forward) or beginning (backward)"
                        },
                        "duration": {
                            "type": "number",
                            "description": "Duration to extend by (3-5 seconds)"
                        },
                        "prompt": {
                            "type": "string",
                            "description": "Optional guidance for the extension (e.g., 'camera slowly zooms out')"
                        }
                    }
                }
            },
            {
                "name": "export_clip",
                "description": """Save the current edited video to your clips library.

This exports the video from the temporary workspace to your permanent clips folder so you can:
- Download it later
- Share it
- Use it in other projects

The exported clip will appear in your clips library on the dashboard.

Parameters:
- title: Optional custom title for the exported clip (defaults to original + 'AI Edited')
- quality: Export quality (high, medium, low) - affects file size""",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "title": {
                            "type": "string",
                            "description": "Custom title for the exported clip (optional)"
                        },
                        "quality": {
                            "type": "string",
                            "enum": ["high", "medium", "low"],
                            "description": "Export quality (default: high)"
                        }
                    }
                }
            },
            {
                "name": "image_to_video",
                "description": """Animate a still image into a video using AI (Luma Ray model).

This takes a static image and brings it to life with motion based on your prompt.
Great for:
- Animating photos of people (dancing, talking, waving)
- Creating dynamic content from static images
- Generating AI video content from uploaded images

The image must be uploaded first using the upload feature.

Parameters:
- image_id: The uploaded image identifier
- prompt: Description of the motion/animation you want (e.g., "person starts dancing", "waves at camera")
- duration: Video duration in seconds (default: 5, max: 10)""",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "image_id": {
                            "type": "string",
                            "description": "The uploaded image identifier to animate"
                        },
                        "prompt": {
                            "type": "string",
                            "description": "Description of the motion/animation (e.g., 'person dances joyfully', 'camera slowly zooms in')"
                        },
                        "duration": {
                            "type": "number",
                            "description": "Video duration in seconds (default: 5, max: 10)"
                        }
                    },
                    "required": ["image_id", "prompt"]
                }
            },
            {
                "name": "download_audio",
                "description": """Download audio/music from a URL (YouTube, SoundCloud, etc.) for use in the video.

Uses yt-dlp to download audio from various sources. The downloaded audio can then be 
added to your video using FFmpeg or the audio preset.

Great for:
- Adding specific songs to your video
- Downloading sound effects
- Getting audio from YouTube/SoundCloud links

Parameters:
- url: The URL of the audio/video to download audio from
- trim_duration: Optional duration in seconds to trim the audio (from start)""",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "url": {
                            "type": "string",
                            "description": "URL to download audio from (YouTube, SoundCloud, etc.)"
                        },
                        "trim_duration": {
                            "type": "number",
                            "description": "Optional: trim audio to this many seconds from start"
                        }
                    },
                    "required": ["url"]
                }
            }
        ]
    
    def create_session(self, clip_id: int, user_id: int, clip_path: str) -> AgentSession:
        """Create a new agent session for a clip."""
        session_id = str(uuid.uuid4())
        
        transcript = ""
        title = ""
        try:
            from models import Clip, Video, db
            clip = db.session.get(Clip, clip_id)
            if clip:
                transcript = clip.transcript_text or ""
                title = clip.hook_line or ""
                if clip.video_id:
                    video = db.session.get(Video, clip.video_id)
                    if video and video.title:
                        title = video.title
        except Exception as e:
            print(f"[VideoAgent] Could not load clip transcript: {e}")
        
        session = AgentSession(
            session_id=session_id,
            clip_id=clip_id,
            user_id=user_id,
            context={
                "clip_path": clip_path,
                "original_path": clip_path,
                "current_path": clip_path,
                "workspace": os.path.join(self.temp_dir, f"session_{session_id}"),
                "renders": [],
                "transcript": transcript,
                "title": title,
                "user_id": user_id,
                "clip_id": clip_id
            }
        )
        
        os.makedirs(session.context["workspace"], exist_ok=True)
        self.sessions[session_id] = session
        
        return session
    
    def get_session(self, session_id: str) -> Optional[AgentSession]:
        """Retrieve an existing session."""
        return self.sessions.get(session_id)
    
    def chat(self, session_id: str, user_message: str) -> AgentResponse:
        """
        Process a user message and execute agent actions.
        Returns the agent's response with any tool calls made.
        """
        session = self.get_session(session_id)
        if not session:
            return AgentResponse(success=False, message="", error="Session not found")
        
        session.messages.append({
            "role": "user",
            "content": user_message
        })
        
        uploaded_images = session.context.get('uploaded_images', {})
        images_info = ", ".join(uploaded_images.keys()) if uploaded_images else "None"
        
        generated_broll = session.context.get('generated_broll', [])
        broll_files = [os.path.basename(b.get('path', '')) for b in generated_broll] if generated_broll else []
        
        workspace = session.context.get('workspace', '')
        workspace_files = []
        try:
            if workspace and os.path.exists(workspace):
                workspace_files = [f for f in os.listdir(workspace) if f.endswith(('.mp4', '.mov', '.webm', '.png', '.jpg'))]
        except:
            pass
        
        context_info = f"""
Current clip (main video): {session.context.get('clip_path')}
Current working video: {session.context.get('current_path') or session.context.get('clip_path')}
Workspace directory: {workspace}
Files in workspace: {', '.join(workspace_files) if workspace_files else 'None yet'}
Generated B-roll clips: {', '.join(broll_files) if broll_files else 'None yet'}
Previous renders: {len(session.context.get('renders', []))}
Uploaded images available: {images_info}

IMPORTANT: You have full access to all files in your workspace. Use manage_files with action "list" and directory="{workspace}" to see all available files. Never ask the user where files are - you can find them yourself using manage_files. When overlaying B-roll, use execute_ffmpeg with additional_inputs parameter containing the B-roll filenames.
"""
        
        messages_for_api = []
        for msg in session.messages:
            messages_for_api.append(msg)
        
        tool_calls = []
        final_response = ""
        current_path = session.context.get("current_path")
        
        try:
            emit_agent_thinking(session_id)
            
            response = self.client.messages.create(
                model=AGENT_MODEL,
                max_tokens=4096,
                system=SYSTEM_PROMPT + "\n\n## Current Context\n" + context_info,
                tools=self.tools,
                messages=messages_for_api
            )
            
            while response.stop_reason == "tool_use":
                assistant_content = []
                tool_results = []
                
                for block in response.content:
                    if block.type == "tool_use":
                        tool_name = block.name
                        tool_input = block.input
                        tool_id = block.id
                        
                        assistant_content.append({
                            "type": "tool_use",
                            "id": tool_id,
                            "name": tool_name,
                            "input": tool_input
                        })
                        
                        emit_agent_tool_start(session_id, tool_name, tool_input)
                        
                        print(f"[Agent] Executing tool: {tool_name}")
                        result = self._execute_tool(
                            session, tool_name, tool_input, current_path or ""
                        )
                        
                        emit_agent_tool_complete(session_id, tool_name, result)
                        
                        tool_calls.append({
                            "tool": tool_name,
                            "input": tool_input,
                            "result": result
                        })
                        
                        if result.get("output_path"):
                            current_path = result["output_path"]
                            session.context["current_path"] = current_path
                            session.context["renders"].append(current_path)
                        
                        compressed_result = self._compress_tool_result(result)
                        tool_results.append({
                            "type": "tool_result",
                            "tool_use_id": tool_id,
                            "content": [{"type": "text", "text": compressed_result}]
                        })
                    elif block.type == "text":
                        assistant_content.append({
                            "type": "text",
                            "text": block.text
                        })
                        final_response += block.text
                        emit_agent_response_chunk(session_id, block.text)
                
                messages_for_api.append({"role": "assistant", "content": assistant_content})
                messages_for_api.append({"role": "user", "content": tool_results})
                
                emit_agent_thinking(session_id)
                
                response = self.client.messages.create(
                    model=AGENT_MODEL,
                    max_tokens=4096,
                    system=SYSTEM_PROMPT + "\n\n## Current Context\n" + context_info,
                    tools=self.tools,
                    messages=messages_for_api
                )
            
            for block in response.content:
                if block.type == "text":
                    final_response += block.text
                    emit_agent_response_chunk(session_id, block.text)
            
            session.messages.append({
                "role": "assistant",
                "content": final_response
            })
            
            output_path = current_path if current_path != session.context.get("original_path") else None
            
            emit_agent_response_complete(session_id, final_response, tool_calls, output_path)
            
            return AgentResponse(
                success=True,
                message=final_response,
                tool_calls=tool_calls,
                output_path=output_path
            )
            
        except Exception as e:
            print(f"[Agent] Error: {e}")
            return AgentResponse(
                success=False,
                message="",
                error=str(e)
            )
    
    def _execute_tool(self, session: AgentSession, tool_name: str, 
                      tool_input: Dict[str, Any], current_path: str) -> Dict[str, Any]:
        """Execute a tool and return the result."""
        import logging
        logger = logging.getLogger(__name__)
        logger.info(f"[_execute_tool] Dispatching tool: {tool_name}")
        print(f"[_execute_tool] Dispatching tool: {tool_name}", flush=True)
        
        try:
            if tool_name == "execute_ffmpeg":
                return self._tool_execute_ffmpeg(session, tool_input, current_path)
            elif tool_name == "analyze_video":
                return self._tool_analyze_video(session, tool_input, current_path)
            elif tool_name == "generate_video":
                return self._tool_generate_video(session, tool_input, current_path)
            elif tool_name == "apply_preset":
                return self._tool_apply_preset(session, tool_input, current_path)
            elif tool_name == "manage_files":
                return self._tool_manage_files(session, tool_input)
            elif tool_name == "search_assets":
                return self._tool_search_assets(session, tool_input)
            elif tool_name == "overlay_image":
                return self._tool_overlay_image(session, tool_input, current_path)
            elif tool_name == "translate_audio":
                return self._tool_translate_audio(session, tool_input, current_path)
            elif tool_name == "read_file":
                return self._tool_read_file(session, tool_input)
            elif tool_name == "write_file":
                return self._tool_write_file(session, tool_input)
            elif tool_name == "generate_subtitles":
                return self._tool_generate_subtitles(session, tool_input, current_path)
            elif tool_name == "chain_operations":
                return self._tool_chain_operations(session, tool_input, current_path)
            elif tool_name == "generate_broll":
                return self._tool_generate_broll(session, tool_input, current_path)
            elif tool_name == "generate_scene_match":
                return self._tool_generate_scene_match(session, tool_input, current_path)
            elif tool_name == "smart_broll_insert":
                return self._tool_smart_broll_insert(session, tool_input, current_path)
            elif tool_name == "remove_background":
                return self._tool_remove_background(session, tool_input, current_path)
            elif tool_name == "lip_sync":
                return self._tool_lip_sync(session, tool_input, current_path)
            elif tool_name == "face_swap":
                return self._tool_face_swap(session, tool_input, current_path)
            elif tool_name == "extend_scene":
                return self._tool_extend_scene(session, tool_input, current_path)
            elif tool_name == "export_clip":
                return self._tool_export_clip(session, tool_input, current_path)
            elif tool_name == "image_to_video":
                return self._tool_image_to_video(session, tool_input)
            elif tool_name == "download_audio":
                return self._tool_download_audio(session, tool_input)
            else:
                return {"success": False, "error": f"Unknown tool: {tool_name}"}
        except Exception as e:
            logger.error(f"[_execute_tool] Exception in {tool_name}: {e}")
            print(f"[_execute_tool] Exception in {tool_name}: {e}", flush=True)
            import traceback
            traceback.print_exc()
            return {"success": False, "error": str(e)}
    
    def _get_video_duration(self, video_path: str) -> float:
        """Get video duration in seconds for progress calculation."""
        try:
            probe_cmd = [
                "ffprobe", "-v", "quiet", "-print_format", "json",
                "-show_format", video_path
            ]
            result = run_ffmpeg(probe_cmd, timeout=10, context="get video duration")
            if result.returncode == 0:
                data = json.loads(result.stdout)
                return float(data.get("format", {}).get("duration", 0))
        except Exception:
            pass
        return 0
    
    def _parse_ffmpeg_progress(self, line: str, total_duration: float) -> Optional[int]:
        """Parse FFmpeg stderr line to extract progress percentage."""
        time_match = re.search(r'time=(\d+):(\d+):(\d+\.?\d*)', line)
        if time_match and total_duration > 0:
            hours = int(time_match.group(1))
            minutes = int(time_match.group(2))
            seconds = float(time_match.group(3))
            current_time = hours * 3600 + minutes * 60 + seconds
            progress = min(99, int((current_time / total_duration) * 100))
            return progress
        return None
    
    def _run_ffmpeg_with_progress(self, cmd: List[str], session: AgentSession, 
                                   tool_name: str, total_duration: float,
                                   timeout: int = 300) -> subprocess.CompletedProcess:
        """Run FFmpeg with real-time progress streaming via Socket.IO."""
        if not isinstance(cmd, list) or len(cmd) == 0:
            raise ValueError("Command must be a non-empty list")
        binary = os.path.basename(cmd[0])
        if binary not in ('ffmpeg', 'ffprobe'):
            raise ValueError(f"Binary not allowed: {binary}")
        validated_cmd = []
        for arg in cmd:
            arg_str = str(arg) if not isinstance(arg, str) else arg
            if '\x00' in arg_str:
                raise ValueError("Null byte in argument")
            validated_cmd.append(arg_str)
        
        session_id = session.session_id
        last_progress = -1
        stderr_output = []
        
        try:
            process = subprocess.Popen(  # nosec B603 - command validated above
                validated_cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1
            )
            
            import select
            import time
            start_time = time.time()
            
            while process.poll() is None:
                if time.time() - start_time > timeout:
                    process.kill()
                    raise subprocess.TimeoutExpired(validated_cmd, timeout)
                
                try:
                    ready, _, _ = select.select([process.stderr], [], [], 0.5)
                    if ready:
                        line = process.stderr.readline()
                        if line:
                            stderr_output.append(line)
                            progress = self._parse_ffmpeg_progress(line, total_duration)
                            if progress is not None and progress > last_progress:
                                last_progress = progress
                                emit_agent_tool_progress(
                                    session_id, 
                                    tool_name, 
                                    progress,
                                    f"Rendering... {progress}%"
                                )
                except Exception:
                    pass
            
            remaining_stderr = process.stderr.read()
            if remaining_stderr:
                stderr_output.append(remaining_stderr)
            
            stdout_output = process.stdout.read() if process.stdout else ""
            
            return subprocess.CompletedProcess(
                args=validated_cmd,
                returncode=process.returncode,
                stdout=stdout_output,
                stderr="".join(stderr_output)
            )
            
        except subprocess.TimeoutExpired:
            raise
        except Exception as e:
            logger.error(f"FFmpeg progress error: {e}")
            return run_ffmpeg(cmd, timeout=timeout, context="ffmpeg with progress fallback")
    
    def _tool_execute_ffmpeg(self, session: AgentSession, 
                             tool_input: Dict[str, Any], 
                             current_path: str) -> Dict[str, Any]:
        """Execute an FFmpeg command with real-time progress streaming."""
        ffmpeg_args = tool_input.get("ffmpeg_args", "")
        description = tool_input.get("description", "Processing video")
        additional_inputs = tool_input.get("additional_inputs", [])
        
        if not current_path or not os.path.exists(current_path):
            return {"success": False, "error": "Input file not found"}
        
        video_duration = self._get_video_duration(current_path)
        duration_minutes = video_duration / 60.0 if video_duration else 1.0
        
        allowed, credits_charged, message = self._check_and_charge_credits(
            session, "execute_ffmpeg", duration_minutes=duration_minutes
        )
        if not allowed:
            return {"success": False, "error": message, "credits_required": True}
        
        workspace = session.context["workspace"]
        resolved_inputs = []
        for inp in additional_inputs:
            if os.path.isabs(inp) and os.path.exists(inp):
                resolved_inputs.append(inp)
            else:
                workspace_path = os.path.join(workspace, inp)
                if os.path.exists(workspace_path):
                    resolved_inputs.append(workspace_path)
                elif os.path.exists(inp):
                    resolved_inputs.append(inp)
                else:
                    broll_path = os.path.join(workspace, "broll", inp)
                    if os.path.exists(broll_path):
                        resolved_inputs.append(broll_path)
                    else:
                        return {"success": False, "error": f"Additional input not found: {inp}. Available files in workspace: {os.listdir(workspace)}"}
        
        output_filename = f"render_{uuid.uuid4().hex[:8]}.mp4"
        output_path = os.path.join(workspace, output_filename)
        
        dangerous_patterns = [
            "rm ", "del ", "format ", "&&", "||", 
            "$(", "`", "eval ", "exec ", "http://", "https://"
        ]
        for pattern in dangerous_patterns:
            if pattern in ffmpeg_args.lower():
                return {"success": False, "error": f"Disallowed pattern in command: {pattern}"}
        
        if "|" in ffmpeg_args and "-filter" not in ffmpeg_args:
            return {"success": False, "error": "Pipe character not allowed outside of filter expressions"}
        
        cmd = ["ffmpeg", "-y", "-i", current_path]
        for inp_path in resolved_inputs:
            cmd.extend(["-i", inp_path])
        
        import shlex
        try:
            args_parts = shlex.split(ffmpeg_args)
        except ValueError:
            args_parts = ffmpeg_args.split()
        
        has_codec = any(x in args_parts for x in ["-c:v", "-vcodec", "-codec:v"])
        has_map = "-map" in args_parts
        
        cmd.extend(args_parts)
        
        if not has_codec and not has_map:
            cmd.extend(["-c:v", "libx264", "-preset", "fast", "-crf", "22"])
        if not has_map:
            cmd.extend(["-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"])
        else:
            cmd.extend(["-movflags", "+faststart"])
        cmd.append(output_path)
        
        try:
            total_duration = self._get_video_duration(current_path)
            emit_agent_tool_progress(session.session_id, "execute_ffmpeg", 0, f"Starting render... ({credits_charged:.1f} credits)")
            
            result = self._run_ffmpeg_with_progress(
                cmd, session, "execute_ffmpeg", total_duration, timeout=300
            )
            
            if result.returncode == 0 and os.path.exists(output_path):
                emit_agent_tool_progress(session.session_id, "execute_ffmpeg", 100, "Complete!")
                return {
                    "success": True,
                    "output_path": output_path,
                    "description": description,
                    "credits_charged": credits_charged
                }
            else:
                error_msg = result.stderr[:300] if result.stderr else "FFmpeg failed"
                self._refund_credits(session, credits_charged, f"FFmpeg failed: {error_msg[:50]}")
                emit_agent_tool_progress(session.session_id, "execute_ffmpeg", 0, f"Error: {error_msg[:100]}")
                return {
                    "success": False,
                    "error": error_msg,
                    "credits_refunded": credits_charged
                }
                
        except subprocess.TimeoutExpired:
            self._refund_credits(session, credits_charged, "FFmpeg timeout")
            emit_agent_tool_progress(session.session_id, "execute_ffmpeg", 0, "Timeout after 5 min")
            return {"success": False, "error": "Command timed out (5 min limit)", "credits_refunded": credits_charged}
        except Exception as e:
            self._refund_credits(session, credits_charged, f"FFmpeg error: {str(e)[:50]}")
            emit_agent_tool_progress(session.session_id, "execute_ffmpeg", 0, f"Error: {str(e)[:100]}")
            return {"success": False, "error": str(e), "credits_refunded": credits_charged}
    
    def _tool_analyze_video(self, session: AgentSession,
                            tool_input: Dict[str, Any],
                            current_path: str) -> Dict[str, Any]:
        """Analyze video content."""
        analysis_type = tool_input.get("analysis_type", "full")
        
        if not current_path or not os.path.exists(current_path):
            return {"success": False, "error": "Video file not found"}
        
        result = {"success": True}
        
        try:
            probe_cmd = [
                "ffprobe", "-v", "quiet", "-print_format", "json",
                "-show_format", "-show_streams", current_path
            ]
            probe_result = run_ffmpeg(probe_cmd, timeout=30, context="analyze video metadata")
            
            if probe_result.returncode == 0:
                probe_data = json.loads(probe_result.stdout)
                
                video_stream = None
                audio_stream = None
                for stream in probe_data.get("streams", []):
                    if stream.get("codec_type") == "video" and not video_stream:
                        video_stream = stream
                    elif stream.get("codec_type") == "audio" and not audio_stream:
                        audio_stream = stream
                
                fps_value = 30
                if video_stream:
                    fps_str = video_stream.get("r_frame_rate", "30/1")
                    try:
                        if "/" in fps_str:
                            num, denom = fps_str.split("/")
                            fps_value = float(num) / float(denom) if float(denom) != 0 else 30
                        else:
                            fps_value = float(fps_str)
                    except (ValueError, ZeroDivisionError):
                        fps_value = 30
                
                result["metadata"] = {
                    "duration": float(probe_data.get("format", {}).get("duration", 0)),
                    "size_bytes": int(probe_data.get("format", {}).get("size", 0)),
                    "width": video_stream.get("width") if video_stream else None,
                    "height": video_stream.get("height") if video_stream else None,
                    "fps": fps_value,
                    "has_audio": audio_stream is not None
                }
            
            if analysis_type in ["full", "scenes"]:
                result["scenes"] = self._detect_scenes(current_path)
            
            if analysis_type in ["full", "audio"]:
                result["audio"] = self._analyze_audio(current_path)
            
            return result
            
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    def _tool_generate_video(self, session: AgentSession,
                             tool_input: Dict[str, Any],
                             current_path: str) -> Dict[str, Any]:
        """Use Runway ML to generate video effects and transformations."""
        from services.runway_service import runway_service
        
        prompt = tool_input.get("prompt")
        model = tool_input.get("model", "gen4_turbo")
        duration = tool_input.get("duration", 5)
        
        if not prompt:
            return {"success": False, "error": "Prompt is required"}
        
        if not runway_service.is_available():
            return {"success": False, "error": "Runway API key not configured. Please add RUNWAY_API_KEY to secrets."}
        
        allowed, credits_charged, message = self._check_and_charge_credits(
            session, "generate_video", runway_model=model, runway_duration=duration
        )
        if not allowed:
            return {"success": False, "error": message, "credits_required": True}
        
        try:
            emit_agent_tool_progress(session.session_id, "generate_video", 5, f"Starting Runway ML generation... ({credits_charged:.1f} credits)")
            
            video_url = None
            if current_path and os.path.exists(current_path):
                try:
                    from services.replit_storage_service import replit_storage
                    if replit_storage.is_enabled():
                        result = replit_storage.upload_file(current_path, asset_type='temp')
                        if result.success and result.public_url:
                            video_url = result.public_url
                except Exception as upload_err:
                    logger.warning(f"Could not upload to cloud storage for Runway: {upload_err}")
            
            def progress_callback(progress, status):
                emit_agent_tool_progress(session.session_id, "generate_video", int(progress * 90) + 5, f"Generating: {status}")
            
            output_filename = f"runway_{uuid.uuid4().hex[:8]}.mp4"
            output_path = os.path.join(session.context["workspace"], output_filename)
            
            result_path = runway_service.generate_video(
                prompt=prompt,
                source_video=video_url,
                duration=duration,
                model=model,
                output_path=output_path,
                progress_callback=progress_callback
            )
            
            emit_agent_tool_progress(session.session_id, "generate_video", 100, "Generation complete!")
            
            self._record_ai_usage(session, "generate_video", duration, session.context.get("clip_id"))
            
            return {
                "success": True,
                "output_path": result_path,
                "model": model,
                "duration": duration,
                "prompt": prompt[:100],
                "credits_charged": credits_charged
            }
            
        except Exception as e:
            logger.error(f"Runway generation failed: {e}")
            self._refund_credits(session, credits_charged, f"Runway generation failed: {str(e)[:50]}")
            emit_agent_tool_progress(session.session_id, "generate_video", 0, f"Error: {str(e)[:100]}")
            return {"success": False, "error": str(e), "credits_refunded": credits_charged}
    
    def _detect_scenes(self, video_path: str) -> List[Dict[str, Any]]:
        """Detect scene changes in video."""
        try:
            cmd = [
                "ffprobe", "-v", "quiet", "-show_frames",
                "-of", "json", "-f", "lavfi",
                f"movie={video_path},select=gt(scene\\,0.3)"
            ]
            result = run_ffmpeg(cmd, timeout=60, context="detect scenes")
            
            scenes = []
            if result.returncode == 0:
                data = json.loads(result.stdout)
                for frame in data.get("frames", [])[:20]:
                    scenes.append({
                        "time": float(frame.get("pts_time", 0)),
                        "score": float(frame.get("tags", {}).get("lavfi.scene_score", 0))
                    })
            return scenes
        except:
            return []
    
    def _analyze_audio(self, video_path: str) -> Dict[str, Any]:
        """Analyze audio for beats and loudness."""
        try:
            cmd = [
                "ffprobe", "-v", "quiet", "-print_format", "json",
                "-show_entries", "frame=pts_time,lavfi.astats.Overall.Peak_level",
                "-f", "lavfi", f"amovie={video_path},astats=metadata=1:reset=1"
            ]
            return {"analyzed": True, "note": "Full beat detection available via librosa"}
        except:
            return {"analyzed": False}
    
    def _tool_apply_preset(self, session: AgentSession,
                           tool_input: Dict[str, Any],
                           current_path: str) -> Dict[str, Any]:
        """Apply a preset effect using existing services."""
        preset = tool_input.get("preset")
        params = tool_input.get("params", {})
        
        if not current_path or not os.path.exists(current_path):
            return {"success": False, "error": "Input file not found"}
        
        output_filename = f"preset_{preset}_{uuid.uuid4().hex[:8]}.mp4"
        output_path = os.path.join(session.context["workspace"], output_filename)
        
        try:
            if preset == "speed":
                speed = params.get("speed", 1.0)
                video_filter = f"setpts={1/speed}*PTS"
                
                if 0.5 <= speed <= 2.0:
                    audio_filter = f"atempo={speed}"
                elif speed < 0.5:
                    audio_filter = f"atempo=0.5,atempo={speed/0.5}"
                else:
                    audio_filter = f"atempo=2.0,atempo={speed/2.0}"
                
                cmd = [
                    "ffmpeg", "-y", "-i", current_path,
                    "-filter_complex", f"[0:v]{video_filter}[v];[0:a]{audio_filter}[a]",
                    "-map", "[v]", "-map", "[a]",
                    "-c:v", "libx264", "-preset", "fast", "-crf", "22",
                    "-c:a", "aac", "-b:a", "192k",
                    output_path
                ]
                
                result = run_ffmpeg(cmd, timeout=180, context="apply speed preset")
                if result.returncode == 0 and os.path.exists(output_path):
                    return {"success": True, "output_path": output_path}
                return {"success": False, "error": "Speed change failed"}
            
            elif preset == "reframe":
                aspect = params.get("aspect", "9:16")
                
                aspect_filters = {
                    "9:16": "crop=ih*9/16:ih,scale=1080:1920",
                    "16:9": "crop=iw:iw*9/16,scale=1920:1080",
                    "1:1": "crop=min(iw\\,ih):min(iw\\,ih),scale=1080:1080",
                    "4:5": "crop=ih*4/5:ih,scale=1080:1350"
                }
                
                vf = aspect_filters.get(aspect, aspect_filters["9:16"])
                
                cmd = [
                    "ffmpeg", "-y", "-i", current_path,
                    "-vf", vf,
                    "-c:v", "libx264", "-preset", "fast", "-crf", "22",
                    "-c:a", "copy",
                    output_path
                ]
                
                result = run_ffmpeg(cmd, timeout=120, context="apply reframe preset")
                if result.returncode == 0 and os.path.exists(output_path):
                    return {"success": True, "output_path": output_path}
                return {"success": False, "error": "Reframe failed"}
            
            elif preset == "captions":
                return {
                    "success": False, 
                    "error": "Captions require transcript. Use analyze_video first, then apply via FFmpeg."
                }
            
            else:
                return {"success": False, "error": f"Unknown preset: {preset}"}
                
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    def _tool_manage_files(self, session: AgentSession,
                           tool_input: Dict[str, Any]) -> Dict[str, Any]:
        """Manage files in workspace."""
        operation = tool_input.get("operation")
        path = tool_input.get("path", "")
        destination = tool_input.get("destination", "")
        
        workspace = session.context.get("workspace", "")
        
        if ".." in path or path.startswith("/") and not path.startswith(workspace):
            allowed_dirs = [workspace, "/tmp/frenzy", "clips/", "renders/"]
            if not any(path.startswith(d) for d in allowed_dirs):
                return {"success": False, "error": "Access denied - path outside allowed directories"}
        
        try:
            if operation == "list":
                if os.path.isdir(path):
                    files = os.listdir(path)
                    return {"success": True, "files": files[:50]}
                return {"success": False, "error": "Not a directory"}
            
            elif operation == "info":
                if os.path.exists(path):
                    stat = os.stat(path)
                    return {
                        "success": True,
                        "size": stat.st_size,
                        "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(),
                        "is_file": os.path.isfile(path)
                    }
                return {"success": False, "error": "File not found"}
            
            elif operation == "copy":
                if os.path.exists(path) and destination:
                    shutil.copy2(path, destination)
                    return {"success": True, "destination": destination}
                return {"success": False, "error": "Copy failed - check paths"}
            
            elif operation == "move":
                if os.path.exists(path) and destination:
                    shutil.move(path, destination)
                    return {"success": True, "destination": destination}
                return {"success": False, "error": "Move failed - check paths"}
            
            elif operation == "delete":
                if path.startswith(workspace) and os.path.exists(path):
                    os.remove(path)
                    return {"success": True}
                return {"success": False, "error": "Delete not allowed - can only delete workspace files"}
            
            else:
                return {"success": False, "error": f"Unknown operation: {operation}"}
                
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    def _tool_search_assets(self, session: AgentSession,
                            tool_input: Dict[str, Any]) -> Dict[str, Any]:
        """Search asset library."""
        category = tool_input.get("category")
        query = tool_input.get("query", "")
        
        try:
            if category == "overlays":
                from services.render_orchestrator import OverlayLibrary
                lib = OverlayLibrary()
                
                assets = lib.list_assets(query) if query else lib.list_all_categories()
                return {"success": True, "assets": assets}
            
            elif category == "music":
                genres = [
                    "electronic", "hiphop", "rap", "trap", "dubstep", "grime",
                    "rnb", "jazz", "house", "techno", "drill", "phonk",
                    "pop", "afrobeats", "acoustic", "orchestral", "lofi", "rock"
                ]
                
                if query:
                    matches = [g for g in genres if query.lower() in g]
                    return {"success": True, "genres": matches or genres}
                return {"success": True, "genres": genres}
            
            elif category == "fonts":
                fonts = [
                    "Space Grotesk", "Inter", "Roboto", "Montserrat", "Poppins",
                    "Bebas Neue", "Oswald", "Anton", "Impact"
                ]
                return {"success": True, "fonts": fonts}
            
            elif category == "sounds":
                sounds = ["whoosh", "impact", "transition", "notification", "success"]
                return {"success": True, "sounds": sounds}
            
            else:
                return {"success": False, "error": f"Unknown category: {category}"}
                
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    def _tool_overlay_image(self, session: AgentSession,
                            tool_input: Dict[str, Any],
                            current_path: str) -> Dict[str, Any]:
        """Overlay an image on the video."""
        image_id = tool_input.get("image_id")
        position = tool_input.get("position", "bottomright")
        size = tool_input.get("size", 0.15)
        opacity = tool_input.get("opacity", 1.0)
        start_time = tool_input.get("start_time")
        end_time = tool_input.get("end_time")
        trigger_word = tool_input.get("trigger_word")
        
        if not current_path or not os.path.exists(current_path):
            return {"success": False, "error": "Video file not found"}
        
        images = session.context.get("uploaded_images", {})
        if image_id not in images:
            return {"success": False, "error": f"Image '{image_id}' not found. Available: {list(images.keys())}"}
        
        image_path = images[image_id]
        if not os.path.exists(image_path):
            return {"success": False, "error": "Image file not found on disk"}
        
        output_filename = f"overlay_{uuid.uuid4().hex[:8]}.mp4"
        output_path = os.path.join(session.context["workspace"], output_filename)
        
        try:
            position_map = {
                "topleft": "10:10",
                "topright": "main_w-overlay_w-10:10",
                "bottomleft": "10:main_h-overlay_h-10",
                "bottomright": "main_w-overlay_w-10:main_h-overlay_h-10",
                "center": "(main_w-overlay_w)/2:(main_h-overlay_h)/2"
            }
            pos_expr = position_map.get(position, position_map["bottomright"])
            
            probe_cmd = ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_streams", current_path]
            probe_result = run_ffmpeg(probe_cmd, timeout=10, context="get video dimensions for overlay")
            video_width = 1920
            if probe_result.returncode == 0:
                probe_data = json.loads(probe_result.stdout)
                for stream in probe_data.get("streams", []):
                    if stream.get("codec_type") == "video":
                        video_width = int(stream.get("width", 1920))
                        break
            
            target_width = int(video_width * size)
            
            if trigger_word:
                transcript = session.context.get("transcript")
                if transcript and "words" in transcript:
                    word_times = []
                    for word_info in transcript["words"]:
                        if trigger_word.lower() in word_info.get("word", "").lower():
                            word_times.append((word_info["start"], word_info["end"]))
                    
                    if word_times:
                        enable_expr = " + ".join([
                            f"between(t,{st},{et+2})" for st, et in word_times
                        ])
                    else:
                        return {"success": False, "error": f"Word '{trigger_word}' not found in transcript"}
                else:
                    return {"success": False, "error": "No transcript available. Run analyze_video first."}
            elif start_time is not None and end_time is not None:
                enable_expr = f"between(t,{start_time},{end_time})"
            else:
                enable_expr = "1"
            
            if opacity < 1.0:
                filter_complex = (
                    f"[1:v]scale={target_width}:-1,format=rgba,colorchannelmixer=aa={opacity}[ovr];"
                    f"[0:v][ovr]overlay={pos_expr}:enable='{enable_expr}'[outv]"
                )
            else:
                filter_complex = (
                    f"[1:v]scale={target_width}:-1[ovr];"
                    f"[0:v][ovr]overlay={pos_expr}:enable='{enable_expr}'[outv]"
                )
            
            cmd = [
                "ffmpeg", "-y", "-i", current_path, "-i", image_path,
                "-filter_complex", filter_complex,
                "-map", "[outv]", "-map", "0:a?",
                "-c:v", "libx264", "-preset", "fast", "-crf", "22",
                "-c:a", "copy",
                output_path
            ]
            
            result = run_ffmpeg(cmd, timeout=300, context="apply image overlay")
            
            if result.returncode == 0 and os.path.exists(output_path):
                return {"success": True, "output_path": output_path}
            return {"success": False, "error": result.stderr[:500] if result.stderr else "Overlay failed"}
            
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    def _tool_translate_audio(self, session: AgentSession,
                              tool_input: Dict[str, Any],
                              current_path: str) -> Dict[str, Any]:
        """Translate and dub audio to another language."""
        import logging
        logger = logging.getLogger(__name__)
        
        target_language = tool_input.get("target_language", "spanish")
        voice_style = tool_input.get("voice_style", "original")
        keep_background = tool_input.get("keep_background", False)
        
        logger.info(f"[translate_audio] Starting translation to {target_language}")
        
        supported_languages = ["spanish", "french", "german", "italian", "portuguese", 
                               "japanese", "chinese", "korean", "hindi", "arabic", "russian"]
        if target_language.lower() not in supported_languages:
            return {"success": False, "error": f"Unsupported language: {target_language}. Supported: {', '.join(supported_languages)}"}
        
        if not current_path or not os.path.exists(current_path):
            logger.error(f"[translate_audio] Video file not found: {current_path}")
            return {"success": False, "error": "Video file not found"}
        
        elevenlabs_key = os.environ.get("ELEVENLABS_API_KEY") or os.environ.get("ELEVENS_LAB_API_KEY")
        if not elevenlabs_key:
            return {"success": False, "error": "ElevenLabs API key not configured. Please add ELEVENLABS_API_KEY to use translation/dubbing."}
        
        output_filename = f"translated_{target_language}_{uuid.uuid4().hex[:8]}.mp4"
        output_path = os.path.join(session.context["workspace"], output_filename)
        
        try:
            transcript = session.context.get("transcript")
            if not transcript:
                import openai
                temp_audio = os.path.join(session.context["workspace"], "temp_audio.wav")
                run_ffmpeg([
                    "ffmpeg", "-y", "-i", current_path,
                    "-vn", "-acodec", "pcm_s16le", "-ar", "16000", "-ac", "1",
                    temp_audio
                ], timeout=60, context="extract audio for transcription")
                
                if os.path.exists(temp_audio):
                    openai_key = os.environ.get("OPENAI_API_KEY") or os.environ.get("OpenAI_API_Key")
                    if not openai_key:
                        return {"success": False, "error": "OpenAI API key not configured for transcription"}
                    client = openai.OpenAI(api_key=openai_key)
                    with open(temp_audio, "rb") as audio_file:
                        whisper_result = client.audio.transcriptions.create(
                            model="whisper-1",
                            file=audio_file,
                            response_format="verbose_json",
                            timestamp_granularities=["word", "segment"]
                        )
                    
                    transcript = {
                        "text": whisper_result.text,
                        "segments": [{"start": s.start, "end": s.end, "text": s.text} 
                                     for s in (whisper_result.segments or [])]
                    }
                    session.context["transcript"] = transcript
                    os.remove(temp_audio)
            
            if not transcript:
                return {"success": False, "error": "Could not transcribe audio"}
            
            original_text = transcript.get("text", "")
            segments = transcript.get("segments", [])
            
            language_codes = {
                "spanish": "es", "french": "fr", "german": "de", "italian": "it",
                "portuguese": "pt", "japanese": "ja", "chinese": "zh", "korean": "ko",
                "hindi": "hi", "arabic": "ar", "russian": "ru"
            }
            lang_code = language_codes.get(target_language, "es")
            
            from anthropic import Anthropic
            anthropic_client = Anthropic()
            
            translation_prompt = f"""Translate the following text to {target_language}. 
Keep the translation natural and conversational, suitable for voiceover.
Maintain the same tone and emotion as the original.

Original text:
{original_text}

Provide only the translation, nothing else."""
            
            translation_response = anthropic_client.messages.create(
                model="claude-sonnet-4-20250514",
                max_tokens=2000,
                messages=[{"role": "user", "content": translation_prompt}]
            )
            translated_text = translation_response.content[0].text
            
            # Force the standard env var name so ElevenLabs SDK doesn't get confused
            os.environ["ELEVENLABS_API_KEY"] = elevenlabs_key
            
            from elevenlabs import ElevenLabs
            logger.info("[translate_audio] Initializing ElevenLabs client")
            eleven_client = ElevenLabs(api_key=elevenlabs_key)
            
            voice_map = {
                "male": "onwK4e9ZLuTAKqWW03F9",
                "female": "EXAVITQu4vr4xnSDxMaL",
                "original": "onwK4e9ZLuTAKqWW03F9"
            }
            voice_id = voice_map.get(voice_style, voice_map["original"])
            
            logger.info(f"[translate_audio] Generating speech with voice_id: {voice_id}")
            try:
                audio_response = eleven_client.text_to_speech.convert(
                    voice_id=voice_id,
                    text=translated_text,
                    model_id="eleven_multilingual_v2"
                )
            except Exception as tts_error:
                logger.error(f"[translate_audio] ElevenLabs TTS error: {tts_error}")
                raise
            
            translated_audio_path = os.path.join(session.context["workspace"], "translated_audio.mp3")
            with open(translated_audio_path, "wb") as f:
                for chunk in audio_response:
                    f.write(chunk)
            
            cmd = [
                "ffmpeg", "-y",
                "-i", current_path,
                "-i", translated_audio_path,
                "-map", "0:v",
                "-map", "1:a",
                "-c:v", "copy",
                "-c:a", "aac", "-b:a", "192k",
                "-shortest",
                output_path
            ]
            
            result = run_ffmpeg(cmd, timeout=120, context="merge translated audio")
            
            if result.returncode == 0 and os.path.exists(output_path):
                return {
                    "success": True, 
                    "output_path": output_path,
                    "translated_text": translated_text[:500]
                }
            return {"success": False, "error": result.stderr[:500] if result.stderr else "Audio merge failed"}
            
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    def add_uploaded_image(self, session_id: str, image_id: str, image_path: str) -> bool:
        """Add an uploaded image to a session's available images."""
        session = self.get_session(session_id)
        if not session:
            return False
        
        if "uploaded_images" not in session.context:
            session.context["uploaded_images"] = {}
        
        session.context["uploaded_images"][image_id] = image_path
        return True
    
    
    def _tool_read_file(self, session: AgentSession, 
                        tool_input: Dict[str, Any]) -> Dict[str, Any]:
        """Read a text file from the workspace."""
        path = tool_input.get("path", "")
        encoding = tool_input.get("encoding", "utf-8")
        
        if not path:
            return {"success": False, "error": "No path provided"}
        
        workspace = os.path.realpath(session.context["workspace"])
        
        if not os.path.isabs(path):
            path = os.path.join(workspace, path)
        
        real_path = os.path.realpath(path)
        
        if not real_path.startswith(workspace) and not real_path.startswith("/tmp/frenzy"):
            return {"success": False, "error": "Access denied: path outside workspace"}
        
        if not os.path.exists(real_path):
            return {"success": False, "error": f"File not found"}
        
        try:
            with open(real_path, "r", encoding=encoding) as f:
                content = f.read(100000)
            
            return {
                "success": True,
                "content": content,
                "size": os.path.getsize(real_path),
                "path": real_path
            }
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    def _tool_write_file(self, session: AgentSession, 
                         tool_input: Dict[str, Any]) -> Dict[str, Any]:
        """Write content to a text file in the workspace."""
        path = tool_input.get("path", "")
        content = tool_input.get("content", "")
        encoding = tool_input.get("encoding", "utf-8")
        
        if not path:
            return {"success": False, "error": "No path provided"}
        
        workspace = os.path.realpath(session.context["workspace"])
        
        if not os.path.isabs(path):
            path = os.path.join(workspace, path)
        
        real_path = os.path.realpath(path)
        
        if not real_path.startswith(workspace):
            return {"success": False, "error": "Access denied: can only write to workspace"}
        
        try:
            parent_dir = os.path.dirname(real_path)
            if parent_dir and not os.path.exists(parent_dir):
                os.makedirs(parent_dir, exist_ok=True)
            with open(real_path, "w", encoding=encoding) as f:
                f.write(content)
            
            return {
                "success": True,
                "path": real_path,
                "size": len(content)
            }
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    def _tool_generate_subtitles(self, session: AgentSession,
                                  tool_input: Dict[str, Any],
                                  current_path: str) -> Dict[str, Any]:
        """Generate subtitles from video audio using Whisper."""
        format_type = tool_input.get("format", "srt")
        style = tool_input.get("style", "default")
        language = tool_input.get("language", "auto")
        
        if not current_path or not os.path.exists(current_path):
            return {"success": False, "error": "Video file not found"}
        
        try:
            temp_audio = os.path.join(session.context["workspace"], "temp_audio.wav")
            run_ffmpeg([
                "ffmpeg", "-y", "-i", current_path,
                "-vn", "-acodec", "pcm_s16le", "-ar", "16000", "-ac", "1",
                temp_audio
            ], timeout=60, context="extract audio for subtitles")
            
            if not os.path.exists(temp_audio):
                return {"success": False, "error": "Failed to extract audio"}
            
            import openai
            openai_key = os.environ.get("OPENAI_API_KEY") or os.environ.get("OpenAI_API_Key")
            if not openai_key:
                return {"success": False, "error": "OpenAI API key not configured for transcription"}
            client = openai.OpenAI(api_key=openai_key)
            
            with open(temp_audio, "rb") as audio_file:
                whisper_result = client.audio.transcriptions.create(
                    model="whisper-1",
                    file=audio_file,
                    response_format="verbose_json",
                    timestamp_granularities=["word", "segment"]
                )
            
            transcript = {
                "text": whisper_result.text,
                "words": [{"word": w.word, "start": w.start, "end": w.end} 
                          for w in (whisper_result.words or [])],
                "segments": [{"start": s.start, "end": s.end, "text": s.text} 
                             for s in (whisper_result.segments or [])]
            }
            session.context["transcript"] = transcript
            
            subtitle_path = os.path.join(session.context["workspace"], f"subtitles.{format_type}")
            
            if format_type == "srt":
                self._write_srt(transcript["segments"], subtitle_path)
            elif format_type == "vtt":
                self._write_vtt(transcript["segments"], subtitle_path)
            elif format_type == "ass":
                self._write_ass(transcript["segments"], subtitle_path, style)
            elif format_type == "json":
                with open(subtitle_path, "w") as f:
                    json.dump(transcript, f, indent=2)
            
            os.remove(temp_audio)
            
            return {
                "success": True,
                "subtitle_path": subtitle_path,
                "text": transcript["text"][:500],
                "word_count": len(transcript.get("words", [])),
                "segment_count": len(transcript["segments"])
            }
            
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    def _write_srt(self, segments: List[Dict], path: str):
        """Write SRT subtitle file."""
        with open(path, "w") as f:
            for i, seg in enumerate(segments, 1):
                start = self._format_time_srt(seg["start"])
                end = self._format_time_srt(seg["end"])
                f.write(f"{i}\n{start} --> {end}\n{seg['text'].strip()}\n\n")
    
    def _write_vtt(self, segments: List[Dict], path: str):
        """Write VTT subtitle file."""
        with open(path, "w") as f:
            f.write("WEBVTT\n\n")
            for seg in segments:
                start = self._format_time_vtt(seg["start"])
                end = self._format_time_vtt(seg["end"])
                f.write(f"{start} --> {end}\n{seg['text'].strip()}\n\n")
    
    def _write_ass(self, segments: List[Dict], path: str, style: str = "default"):
        """Write ASS subtitle file with styling."""
        styles = {
            "default": "FontName=Arial,FontSize=24,PrimaryColour=&H00FFFFFF",
            "karaoke": "FontName=Arial Black,FontSize=28,PrimaryColour=&H00FFFF00,Bold=1",
            "bold": "FontName=Arial Black,FontSize=26,PrimaryColour=&H00FFFFFF,Bold=1,Outline=2",
            "minimal": "FontName=Helvetica,FontSize=20,PrimaryColour=&H00FFFFFF",
            "neon": "FontName=Arial Black,FontSize=28,PrimaryColour=&H00FF00FF,Outline=3,Shadow=2",
            "handwritten": "FontName=Comic Sans MS,FontSize=24,PrimaryColour=&H00FFFFFF"
        }
        style_def = styles.get(style, styles["default"])
        
        with open(path, "w") as f:
            f.write("[Script Info]\nScriptType: v4.00+\nPlayResX: 1920\nPlayResY: 1080\n\n")
            f.write("[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n")
            f.write(f"Style: Default,{style_def},&H00000000,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,2,0,2,10,10,40,1\n\n")
            f.write("[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
            
            for seg in segments:
                start = self._format_time_ass(seg["start"])
                end = self._format_time_ass(seg["end"])
                f.write(f"Dialogue: 0,{start},{end},Default,,0,0,0,,{seg['text'].strip()}\n")
    
    def _format_time_srt(self, seconds: float) -> str:
        """Format time for SRT."""
        h = int(seconds // 3600)
        m = int((seconds % 3600) // 60)
        s = int(seconds % 60)
        ms = int((seconds % 1) * 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
    
    def _format_time_vtt(self, seconds: float) -> str:
        """Format time for VTT."""
        h = int(seconds // 3600)
        m = int((seconds % 3600) // 60)
        s = int(seconds % 60)
        ms = int((seconds % 1) * 1000)
        return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"
    
    def _format_time_ass(self, seconds: float) -> str:
        """Format time for ASS."""
        h = int(seconds // 3600)
        m = int((seconds % 3600) // 60)
        s = seconds % 60
        return f"{h}:{m:02d}:{s:05.2f}"
    
    def _tool_chain_operations(self, session: AgentSession,
                                tool_input: Dict[str, Any],
                                current_path: str) -> Dict[str, Any]:
        """Execute a chain of video operations efficiently."""
        operations = tool_input.get("operations", [])
        description = tool_input.get("description", "Chained video operations")
        
        if not operations:
            return {"success": False, "error": "No operations provided"}
        
        if not current_path or not os.path.exists(current_path):
            return {"success": False, "error": "Input file not found"}
        
        allowed_ops = {"trim", "speed", "reframe", "colorgrade", "blur", "sharpen", "fade", "volume", "brightness"}
        allowed_aspects = {"9:16", "1:1", "16:9", "4:3", "3:4"}
        allowed_grades = {"cinematic", "warm", "cool", "vibrant", "bw"}
        
        filters = []
        audio_filters = []
        input_args = []
        
        for op in operations:
            if not isinstance(op, str):
                return {"success": False, "error": "Invalid operation format"}
            
            parts = op.split(":")
            op_name = parts[0]
            params = parts[1:] if len(parts) > 1 else []
            
            if op_name not in allowed_ops:
                return {"success": False, "error": f"Unknown operation: {op_name}"}
            
            for param in params:
                if any(c in param for c in [';', '&', '|', '$', '`', '-']):
                    return {"success": False, "error": f"Invalid characters in parameter"}
            
            if op_name == "trim":
                try:
                    start = float(params[0]) if len(params) > 0 else 0
                    end = float(params[1]) if len(params) > 1 else None
                    if start < 0 or (end and end < start):
                        return {"success": False, "error": "Invalid trim times"}
                    input_args.extend(["-ss", str(start)])
                    if end:
                        input_args.extend(["-to", str(end)])
                except (ValueError, IndexError):
                    return {"success": False, "error": "Invalid trim parameters"}
                    
            elif op_name == "speed":
                try:
                    speed = float(params[0]) if params else 1.5
                    if speed < 0.25 or speed > 4.0:
                        return {"success": False, "error": "Speed must be between 0.25 and 4.0"}
                    filters.append(f"setpts={1/speed}*PTS")
                    if 0.5 <= speed <= 2.0:
                        audio_filters.append(f"atempo={speed}")
                    elif speed < 0.5:
                        audio_filters.extend([f"atempo=0.5", f"atempo={speed/0.5}"])
                    elif speed > 2.0:
                        audio_filters.extend([f"atempo=2.0", f"atempo={speed/2.0}"])
                except ValueError:
                    return {"success": False, "error": "Invalid speed value"}
                    
            elif op_name == "reframe":
                aspect = params[0] if params else "9:16"
                if aspect not in allowed_aspects:
                    return {"success": False, "error": f"Invalid aspect ratio: {aspect}"}
                if aspect == "9:16":
                    filters.append("crop=ih*9/16:ih,scale=1080:1920")
                elif aspect == "1:1":
                    filters.append("crop=min(iw\\,ih):min(iw\\,ih),scale=1080:1080")
                elif aspect == "16:9":
                    filters.append("crop=iw:iw*9/16,scale=1920:1080")
                elif aspect == "4:3":
                    filters.append("crop=ih*4/3:ih,scale=1440:1080")
                elif aspect == "3:4":
                    filters.append("crop=ih*3/4:ih,scale=810:1080")
                    
            elif op_name == "colorgrade":
                style = params[0] if params else "cinematic"
                if style not in allowed_grades:
                    return {"success": False, "error": f"Invalid color grade: {style}"}
                if style == "cinematic":
                    filters.append("colorbalance=rs=0.1:gs=-0.1:bs=0.2,curves=preset=lighter")
                elif style == "warm":
                    filters.append("colorbalance=rs=0.2:gs=0.1:bs=-0.1")
                elif style == "cool":
                    filters.append("colorbalance=rs=-0.1:gs=0:bs=0.2")
                elif style == "vibrant":
                    filters.append("eq=saturation=1.3:contrast=1.1")
                elif style == "bw":
                    filters.append("colorchannelmixer=.3:.4:.3:0:.3:.4:.3:0:.3:.4:.3")
                    
            elif op_name == "blur":
                try:
                    amount = int(params[0]) if params else 5
                    if amount < 1 or amount > 20:
                        return {"success": False, "error": "Blur amount must be between 1 and 20"}
                    filters.append(f"boxblur={amount}:1")
                except ValueError:
                    return {"success": False, "error": "Invalid blur amount"}
                    
            elif op_name == "sharpen":
                filters.append("unsharp=5:5:1.0:5:5:0.0")
                
            elif op_name == "fade":
                try:
                    duration = float(params[0]) if params else 1.0
                    if duration < 0.1 or duration > 5.0:
                        return {"success": False, "error": "Fade duration must be between 0.1 and 5.0"}
                    filters.append(f"fade=t=in:st=0:d={duration}")
                except ValueError:
                    return {"success": False, "error": "Invalid fade duration"}
                    
            elif op_name == "volume":
                try:
                    level = float(params[0]) if params else 1.0
                    if level < 0.0 or level > 3.0:
                        return {"success": False, "error": "Volume must be between 0.0 and 3.0"}
                    audio_filters.append(f"volume={level}")
                except ValueError:
                    return {"success": False, "error": "Invalid volume level"}
                    
            elif op_name == "brightness":
                try:
                    level = float(params[0]) if params else 0.0
                    if level < -1.0 or level > 1.0:
                        return {"success": False, "error": "Brightness must be between -1.0 and 1.0"}
                    filters.append(f"eq=brightness={level}")
                except ValueError:
                    return {"success": False, "error": "Invalid brightness level"}
        
        output_filename = f"chain_{uuid.uuid4().hex[:8]}.mp4"
        output_path = os.path.join(session.context["workspace"], output_filename)
        
        vf = ",".join(filters) if filters else None
        af = ",".join(audio_filters) if audio_filters else None
        
        cmd = ["ffmpeg", "-y"]
        cmd.extend(input_args)
        cmd.extend(["-i", current_path])
        if vf:
            cmd.extend(["-vf", vf])
        if af:
            cmd.extend(["-af", af])
        cmd.extend(["-c:v", "libx264", "-preset", "fast", "-crf", "22", output_path])
        
        try:
            result = run_ffmpeg(cmd, timeout=300, context="chain operations")
            
            if result.returncode == 0 and os.path.exists(output_path):
                return {"success": True, "output_path": output_path}
            return {"success": False, "error": result.stderr[:500] if result.stderr else "Chain failed"}
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    def _tool_generate_broll(self, session: AgentSession, 
                             tool_input: Dict[str, Any],
                             current_path: str) -> Dict[str, Any]:
        """Generate B-roll footage using AI."""
        try:
            from services.generative_video_service import generative_video
            
            duration = tool_input.get("duration", 5.0)
            
            allowed, message = self._check_ai_quota(session, "generate_broll", duration)
            if not allowed:
                return {"success": False, "error": message, "quota_exceeded": True}
            
            prompt = tool_input.get("prompt", "")
            style = tool_input.get("style", "cinematic")
            model = tool_input.get("model", "wan22")
            use_topic = tool_input.get("use_topic_context", False)
            
            topic_context = None
            if use_topic and "transcript" in session.context:
                topic_context = generative_video.analyze_video_topic(
                    session.context.get("transcript", ""),
                    session.context.get("title", "")
                )
            
            emit_agent_tool_progress(session.session_id, "generate_broll", 5)
            
            def progress_cb(pct, status):
                emit_agent_tool_progress(session.session_id, "generate_broll", pct, status)
            
            result = generative_video.generate_broll(
                prompt=prompt,
                duration=duration,
                style=style,
                model=model,
                topic_context=topic_context,
                progress_callback=progress_cb
            )
            
            emit_agent_tool_progress(session.session_id, "generate_broll", 100, "complete")
            
            if result.success:
                self._record_ai_usage(session, "generate_broll", duration, session.context.get("clip_id"))
                
                output_dest = os.path.join(session.context["workspace"], 
                                          os.path.basename(result.output_path))
                shutil.copy(result.output_path, output_dest)
                
                session.context.setdefault("generated_broll", []).append({
                    "path": output_dest,
                    "prompt": prompt,
                    "model": result.model_used
                })
                
                return {
                    "success": True,
                    "output_path": output_dest,
                    "message": f"Generated {duration}s B-roll: '{prompt}' using {result.model_used}",
                    "model": result.model_used
                }
            else:
                return {"success": False, "error": result.error}
                
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    def _tool_generate_scene_match(self, session: AgentSession,
                                   tool_input: Dict[str, Any],
                                   current_path: str) -> Dict[str, Any]:
        """Find stock footage that matches the video's TOPIC using Pexels API + GPT keyword extraction."""
        try:
            from services.stock_footage_service import stock_footage_service, extract_broll_keywords
            
            count = min(tool_input.get("count", 3), 5)
            
            transcript = session.context.get("transcript", "")
            title = session.context.get("title", "")
            
            emit_agent_tool_progress(session.session_id, "generate_scene_match", 10, "Analyzing video topic...")
            
            keywords = extract_broll_keywords(transcript, topic=title, max_keywords=count)
            
            if not keywords:
                return {"success": False, "error": "Could not extract topic keywords from transcript"}
            
            emit_agent_tool_progress(session.session_id, "generate_scene_match", 30, f"Searching stock footage for: {', '.join(keywords[:2])}...")
            
            workspace = session.context["workspace"]
            broll_dir = os.path.join(workspace, "broll")
            os.makedirs(broll_dir, exist_ok=True)
            
            downloaded_clips = []
            total_keywords = len(keywords)
            
            for i, keyword in enumerate(keywords):
                progress = 30 + int((i / total_keywords) * 60)
                emit_agent_tool_progress(session.session_id, "generate_scene_match", progress, f"Downloading: {keyword}...")
                
                results = stock_footage_service.search_and_download(
                    query=keyword,
                    output_dir=broll_dir,
                    max_videos=1,
                    min_duration=3
                )
                
                for clip in results:
                    downloaded_clips.append({
                        "path": clip["path"],
                        "filename": clip["filename"],
                        "keyword": keyword,
                        "duration": clip["duration"]
                    })
                
                if len(downloaded_clips) >= count:
                    break
            
            emit_agent_tool_progress(session.session_id, "generate_scene_match", 100, "Stock footage ready!")
            
            if downloaded_clips:
                session.context.setdefault("generated_broll", []).extend([
                    {"path": c["path"], "prompt": c["keyword"]} for c in downloaded_clips
                ])
                
                clip_summary = ", ".join([f"'{c['keyword']}' ({c['duration']}s)" for c in downloaded_clips])
                
                return {
                    "success": True,
                    "clips": downloaded_clips,
                    "keywords_used": keywords,
                    "message": f"Found {len(downloaded_clips)} stock footage clips matching video topic: {clip_summary}"
                }
            else:
                return {"success": False, "error": f"No stock footage found for keywords: {keywords}"}
                
        except Exception as e:
            logger.error(f"Scene match error: {e}")
            import traceback
            traceback.print_exc()
            return {"success": False, "error": str(e)}
    
    def _tool_smart_broll_insert(self, session: AgentSession,
                                  tool_input: Dict[str, Any],
                                  current_path: str) -> Dict[str, Any]:
        """Insert B-roll with full-screen cutaways (segment replacement) and audio ducking like CapCut/Opus."""
        try:
            broll_clips = tool_input.get("broll_clips", [])
            audio_duck_level = tool_input.get("audio_duck_level", 0.3)
            
            if not broll_clips:
                return {"success": False, "error": "No B-roll clips specified"}
            
            workspace = session.context["workspace"]
            
            emit_agent_tool_progress(session.session_id, "smart_broll_insert", 5, "Preparing B-roll timeline...")
            
            resolved_broll = []
            for i, clip in enumerate(broll_clips):
                filename = clip.get("filename", "")
                start_time = float(clip.get("start_time", 0))
                duration = float(clip.get("duration", 3))
                
                broll_path = None
                if os.path.isabs(filename) and os.path.exists(filename):
                    broll_path = filename
                else:
                    for check_path in [
                        os.path.join(workspace, filename),
                        filename,
                        os.path.join(workspace, "broll", filename)
                    ]:
                        if os.path.exists(check_path):
                            broll_path = check_path
                            break
                
                if not broll_path:
                    return {"success": False, "error": f"B-roll file not found: {filename}"}
                
                resolved_broll.append({
                    "path": broll_path,
                    "start": start_time,
                    "duration": duration,
                    "index": i + 1
                })
            
            resolved_broll.sort(key=lambda x: x["start"])
            
            emit_agent_tool_progress(session.session_id, "smart_broll_insert", 15, "Building timeline...")
            
            main_duration = self._get_video_duration(current_path)
            if main_duration <= 0:
                main_duration = 60
            
            probe_cmd = ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_streams", current_path]
            probe_result = run_ffmpeg(probe_cmd, timeout=10, context="get video dimensions for broll insert")
            main_width, main_height = 1280, 720
            if probe_result.returncode == 0:
                probe_data = json.loads(probe_result.stdout)
                for stream in probe_data.get("streams", []):
                    if stream.get("codec_type") == "video":
                        main_width = stream.get("width", 1280)
                        main_height = stream.get("height", 720)
                        break
            
            input_args = ["-i", current_path]
            for broll in resolved_broll:
                input_args.extend(["-i", broll["path"]])
            
            video_segments = []
            audio_segments = []
            prev_end = 0.0
            segment_idx = 0
            
            for i, broll in enumerate(resolved_broll):
                broll_input_idx = i + 1
                start = broll["start"]
                dur = broll["duration"]
                end = start + dur
                
                if start > prev_end:
                    video_segments.append(f"[0:v]trim={prev_end}:{start},setpts=PTS-STARTPTS[v{segment_idx}]")
                    audio_segments.append(f"[0:a]atrim={prev_end}:{start},asetpts=PTS-STARTPTS[a{segment_idx}]")
                    segment_idx += 1
                
                video_segments.append(
                    f"[{broll_input_idx}:v]scale={main_width}:{main_height}:force_original_aspect_ratio=decrease,"
                    f"pad={main_width}:{main_height}:(ow-iw)/2:(oh-ih)/2,setsar=1,"
                    f"trim=0:{dur},setpts=PTS-STARTPTS[v{segment_idx}]"
                )
                audio_segments.append(f"[0:a]atrim={start}:{end},asetpts=PTS-STARTPTS,volume={audio_duck_level}[a{segment_idx}]")
                segment_idx += 1
                
                prev_end = end
            
            if prev_end < main_duration:
                video_segments.append(f"[0:v]trim={prev_end}:{main_duration},setpts=PTS-STARTPTS[v{segment_idx}]")
                audio_segments.append(f"[0:a]atrim={prev_end}:{main_duration},asetpts=PTS-STARTPTS[a{segment_idx}]")
                segment_idx += 1
            
            v_concat_inputs = "".join([f"[v{i}]" for i in range(segment_idx)])
            a_concat_inputs = "".join([f"[a{i}]" for i in range(segment_idx)])
            
            filter_parts = video_segments + audio_segments
            filter_parts.append(f"{v_concat_inputs}concat=n={segment_idx}:v=1:a=0[vout]")
            filter_parts.append(f"{a_concat_inputs}concat=n={segment_idx}:v=0:a=1[aout]")
            
            filter_complex = ";".join(filter_parts)
            
            output_filename = f"broll_composite_{uuid.uuid4().hex[:8]}.mp4"
            output_path = os.path.join(workspace, output_filename)
            
            emit_agent_tool_progress(session.session_id, "smart_broll_insert", 25, "Rendering cutaways...")
            
            cmd = ["ffmpeg", "-y"]
            cmd.extend(input_args)
            cmd.extend([
                "-filter_complex", filter_complex,
                "-map", "[vout]",
                "-map", "[aout]",
                "-c:v", "libx264", "-preset", "fast", "-crf", "22",
                "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart",
                output_path
            ])
            
            result = self._run_ffmpeg_with_progress(
                cmd, session, "smart_broll_insert", main_duration, timeout=300
            )
            
            if result.returncode == 0 and os.path.exists(output_path):
                emit_agent_tool_progress(session.session_id, "smart_broll_insert", 100, "Complete!")
                
                broll_summary = ", ".join([f"{b['duration']:.1f}s at {b['start']:.1f}s" for b in resolved_broll])
                
                return {
                    "success": True,
                    "output_path": output_path,
                    "message": f"Inserted {len(resolved_broll)} B-roll cutaways with audio ducking: {broll_summary}"
                }
            else:
                error_msg = result.stderr[:500] if result.stderr else "FFmpeg rendering failed"
                emit_agent_tool_progress(session.session_id, "smart_broll_insert", 0, f"Error: {error_msg[:100]}")
                return {"success": False, "error": error_msg}
                
        except Exception as e:
            logger.error(f"Smart B-roll insert error: {e}")
            import traceback
            traceback.print_exc()
            return {"success": False, "error": str(e)}
    
    def _tool_remove_background(self, session: AgentSession,
                                tool_input: Dict[str, Any],
                                current_path: str) -> Dict[str, Any]:
        """Remove background from video."""
        try:
            from services.generative_video_service import generative_video
            
            video_duration = self._get_video_duration(current_path) or 30
            allowed, message = self._check_ai_quota(session, "remove_background", video_duration)
            if not allowed:
                return {"success": False, "error": message, "quota_exceeded": True}
            
            new_background = tool_input.get("new_background")
            background_color = tool_input.get("background_color", "#00FF00")
            
            emit_agent_tool_progress(session.session_id, "remove_background", 5, "Initializing")
            
            def progress_cb(pct, status):
                emit_agent_tool_progress(session.session_id, "remove_background", pct, status)
            
            result = generative_video.remove_background(
                video_path=current_path,
                new_background=new_background,
                background_color=background_color,
                progress_callback=progress_cb
            )
            
            emit_agent_tool_progress(session.session_id, "remove_background", 100, "Complete")
            
            if result.success:
                self._record_ai_usage(session, "remove_background", video_duration, session.context.get("clip_id"))
                output_dest = os.path.join(session.context["workspace"], 
                                          os.path.basename(result.output_path))
                shutil.copy(result.output_path, output_dest)
                
                return {
                    "success": True,
                    "output_path": output_dest,
                    "message": "Background removed" + (" and replaced" if new_background else "")
                }
            else:
                return {"success": False, "error": result.error}
                
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    def _tool_lip_sync(self, session: AgentSession,
                       tool_input: Dict[str, Any],
                       current_path: str) -> Dict[str, Any]:
        """Apply lip sync to match audio."""
        try:
            from services.generative_video_service import generative_video
            
            video_duration = self._get_video_duration(current_path) or 30
            allowed, message = self._check_ai_quota(session, "lip_sync", video_duration)
            if not allowed:
                return {"success": False, "error": message, "quota_exceeded": True}
            
            audio_path = tool_input.get("audio_path", "")
            
            if not audio_path:
                return {"success": False, "error": "audio_path is required"}
            
            if not os.path.isabs(audio_path):
                audio_path = os.path.join(session.context["workspace"], audio_path)
            
            if not os.path.exists(audio_path):
                return {"success": False, "error": f"Audio file not found: {audio_path}"}
            
            emit_agent_tool_progress(session.session_id, "lip_sync", 5, "Initializing")
            
            def progress_cb(pct, status):
                emit_agent_tool_progress(session.session_id, "lip_sync", pct, status)
            
            result = generative_video.apply_lip_sync(
                video_path=current_path,
                audio_path=audio_path,
                progress_callback=progress_cb
            )
            
            emit_agent_tool_progress(session.session_id, "lip_sync", 100, "Complete")
            
            if result.success:
                self._record_ai_usage(session, "lip_sync", video_duration, session.context.get("clip_id"))
                output_dest = os.path.join(session.context["workspace"], 
                                          os.path.basename(result.output_path))
                shutil.copy(result.output_path, output_dest)
                
                return {
                    "success": True,
                    "output_path": output_dest,
                    "message": "Lip sync applied successfully"
                }
            else:
                return {"success": False, "error": result.error}
                
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    def _tool_face_swap(self, session: AgentSession,
                        tool_input: Dict[str, Any],
                        current_path: str) -> Dict[str, Any]:
        """Swap face in video with uploaded image."""
        try:
            from services.generative_video_service import generative_video
            
            video_duration = self._get_video_duration(current_path) or 30
            allowed, message = self._check_ai_quota(session, "face_swap", video_duration)
            if not allowed:
                return {"success": False, "error": message, "quota_exceeded": True}
            
            target_face_id = tool_input.get("target_face_image", "")
            
            if not target_face_id:
                return {"success": False, "error": "target_face_image is required"}
            
            uploaded_images = session.context.get("uploaded_images", {})
            target_face_path = uploaded_images.get(target_face_id)
            
            if not target_face_path:
                return {
                    "success": False, 
                    "error": f"Image '{target_face_id}' not found. Available: {list(uploaded_images.keys())}"
                }
            
            emit_agent_tool_progress(session.session_id, "face_swap", 5, "Initializing")
            
            def progress_cb(pct, status="processing"):
                emit_agent_tool_progress(session.session_id, "face_swap", pct, status)
            
            result = generative_video.face_swap(
                source_video=current_path,
                target_face_image=target_face_path,
                progress_callback=progress_cb
            )
            
            emit_agent_tool_progress(session.session_id, "face_swap", 100, "Complete")
            
            if result.success:
                self._record_ai_usage(session, "face_swap", video_duration, session.context.get("clip_id"))
                output_dest = os.path.join(session.context["workspace"], 
                                          os.path.basename(result.output_path))
                shutil.copy(result.output_path, output_dest)
                
                return {
                    "success": True,
                    "output_path": output_dest,
                    "message": "Face swap applied successfully"
                }
            else:
                return {"success": False, "error": result.error}
                
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    def _tool_extend_scene(self, session: AgentSession,
                           tool_input: Dict[str, Any],
                           current_path: str) -> Dict[str, Any]:
        """Extend scene by generating AI continuation."""
        try:
            from services.generative_video_service import generative_video
            
            direction = tool_input.get("direction", "forward")
            duration = min(tool_input.get("duration", 3.0), 5.0)
            prompt = tool_input.get("prompt", "")
            
            allowed, message = self._check_ai_quota(session, "extend_scene", duration)
            if not allowed:
                return {"success": False, "error": message, "quota_exceeded": True}
            
            emit_agent_tool_progress(session.session_id, "extend_scene", 10)
            
            result = generative_video.extend_scene(
                video_path=current_path,
                direction=direction,
                duration=duration,
                prompt=prompt
            )
            
            emit_agent_tool_progress(session.session_id, "extend_scene", 100)
            
            if result.success:
                self._record_ai_usage(session, "extend_scene", duration, session.context.get("clip_id"))
                output_dest = os.path.join(session.context["workspace"], 
                                          os.path.basename(result.output_path))
                shutil.copy(result.output_path, output_dest)
                
                return {
                    "success": True,
                    "output_path": output_dest,
                    "message": f"Scene extended {direction} by {duration}s"
                }
            else:
                return {"success": False, "error": result.error}
                
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    def _tool_export_clip(self, session: AgentSession,
                          tool_input: Dict[str, Any],
                          current_path: str) -> Dict[str, Any]:
        """Export the current edited video to the user's clips library."""
        try:
            from models import db, Clip, Video
            from flask import current_app
            
            title = tool_input.get("title", "")
            quality = tool_input.get("quality", "high")
            
            emit_agent_tool_progress(session.session_id, "export_clip", 10, "Preparing export...")
            
            if not os.path.exists(current_path):
                return {"success": False, "error": "No video to export. Please apply some edits first."}
            
            original_clip = Clip.query.get(session.clip_id)
            if not original_clip:
                return {"success": False, "error": "Original clip not found"}
            
            video = Video.query.get(original_clip.video_id)
            video_folder = f"video_{original_clip.video_id}"
            
            safe_title = title or f"{original_clip.title}_AI_Edited"
            safe_title = re.sub(r'[^\w\s-]', '', safe_title).strip()[:80]
            
            export_filename = f"ai_export_{uuid.uuid4().hex[:8]}.mp4"
            
            export_dir = os.path.join("clips", "renders", video_folder)
            os.makedirs(export_dir, exist_ok=True)
            export_path = os.path.join(export_dir, export_filename)
            
            emit_agent_tool_progress(session.session_id, "export_clip", 30, "Encoding video...")
            
            quality_settings = {
                "high": "-c:v libx264 -preset slow -crf 18 -c:a aac -b:a 192k",
                "medium": "-c:v libx264 -preset medium -crf 23 -c:a aac -b:a 128k",
                "low": "-c:v libx264 -preset fast -crf 28 -c:a aac -b:a 96k"
            }
            
            ffmpeg_cmd = [
                "ffmpeg", "-y", "-i", current_path,
                *quality_settings.get(quality, quality_settings["high"]).split(),
                export_path
            ]
            
            result = run_ffmpeg(ffmpeg_cmd, timeout=300, context="export clip encoding")
            
            if result.returncode != 0:
                shutil.copy(current_path, export_path)
            
            emit_agent_tool_progress(session.session_id, "export_clip", 70, "Creating clip entry...")
            
            probe_cmd = ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", export_path]
            probe_result = run_ffmpeg(probe_cmd, timeout=30, context="get exported clip duration")
            duration = 0
            if probe_result.returncode == 0:
                try:
                    probe_data = json.loads(probe_result.stdout)
                    duration = float(probe_data.get("format", {}).get("duration", 0))
                except:
                    pass
            
            from sqlalchemy import func
            max_clip_num = db.session.query(func.max(Clip.clip_number)).filter(
                Clip.video_id == original_clip.video_id
            ).scalar() or 0
            
            new_clip = Clip(
                video_id=original_clip.video_id,
                clip_number=max_clip_num + 1,
                title=safe_title,
                start_time=0,
                end_time=duration,
                duration=duration,
                file_path=export_path,
                status="completed",
                hook_score=getattr(original_clip, 'hook_score', None),
                aspect_ratio=getattr(original_clip, 'aspect_ratio', '9:16')
            )
            
            db.session.add(new_clip)
            db.session.commit()
            
            emit_agent_tool_progress(session.session_id, "export_clip", 100, "Export complete!")
            
            return {
                "success": True,
                "output_path": export_path,
                "clip_id": new_clip.id,
                "message": f"Video exported successfully as '{safe_title}'. It's now available in your clips library (Clip #{new_clip.id})."
            }
            
        except Exception as e:
            logger.error(f"Export clip error: {e}")
            return {"success": False, "error": str(e)}
    
    def _tool_image_to_video(self, session: AgentSession,
                             tool_input: Dict[str, Any]) -> Dict[str, Any]:
        """Animate a still image into a video using AI."""
        try:
            import replicate
            import requests
            
            image_id = tool_input.get("image_id", "")
            prompt = tool_input.get("prompt", "")
            duration = min(tool_input.get("duration", 5), 10)
            
            if not image_id:
                return {"success": False, "error": "image_id is required"}
            if not prompt:
                return {"success": False, "error": "prompt is required"}
            
            uploaded_images = session.context.get("uploaded_images", {})
            image_path = uploaded_images.get(image_id)
            
            if not image_path:
                return {
                    "success": False,
                    "error": f"Image '{image_id}' not found. Available: {list(uploaded_images.keys())}"
                }
            
            allowed, message = self._check_ai_quota(session, "image_to_video", duration)
            if not allowed:
                return {"success": False, "error": message, "quota_exceeded": True}
            
            emit_agent_tool_progress(session.session_id, "image_to_video", 5, "Uploading image...")
            
            with open(image_path, 'rb') as f:
                response = requests.post(
                    'https://catbox.moe/user/api.php',
                    data={'reqtype': 'fileupload'},
                    files={'fileToUpload': ('image.jpg', f, 'image/jpeg')}
                )
                image_url = response.text.strip()
            
            emit_agent_tool_progress(session.session_id, "image_to_video", 15, "Starting AI generation...")
            
            prediction = replicate.predictions.create(
                model='luma/ray',
                input={
                    'image_url': image_url,
                    'prompt': prompt
                }
            )
            
            import time
            while prediction.status in ['starting', 'processing']:
                time.sleep(5)
                prediction = replicate.predictions.get(prediction.id)
                progress = 20 + min(70, prediction.status == 'processing' and 50 or 0)
                emit_agent_tool_progress(session.session_id, "image_to_video", progress, f"Processing... ({prediction.status})")
            
            if prediction.status != 'succeeded' or not prediction.output:
                return {"success": False, "error": f"Generation failed: {prediction.error or prediction.status}"}
            
            emit_agent_tool_progress(session.session_id, "image_to_video", 90, "Downloading result...")
            
            video_url = str(prediction.output)
            output_filename = f"i2v_{uuid.uuid4().hex[:8]}.mp4"
            output_path = os.path.join(session.context["workspace"], output_filename)
            
            r = requests.get(video_url)
            with open(output_path, 'wb') as f:
                f.write(r.content)
            
            self._record_ai_usage(session, "image_to_video", duration, session.context.get("clip_id"))
            
            emit_agent_tool_progress(session.session_id, "image_to_video", 100, "Complete!")
            
            return {
                "success": True,
                "output_path": output_path,
                "message": f"Image animated successfully. Video saved as {output_filename}"
            }
            
        except Exception as e:
            logger.error(f"Image to video error: {e}")
            return {"success": False, "error": str(e)}
    
    def _tool_download_audio(self, session: AgentSession,
                             tool_input: Dict[str, Any]) -> Dict[str, Any]:
        """Download audio from a URL using yt-dlp."""
        try:
            url = tool_input.get("url", "")
            trim_duration = tool_input.get("trim_duration")
            
            if not url:
                return {"success": False, "error": "url is required"}
            
            emit_agent_tool_progress(session.session_id, "download_audio", 10, "Downloading audio...")
            
            output_filename = f"audio_{uuid.uuid4().hex[:8]}"
            output_template = os.path.join(session.context["workspace"], output_filename)
            
            cmd = [
                "yt-dlp",
                "--extract-audio",
                "--audio-format", "mp3",
                "-o", f"{output_template}.%(ext)s",
                url
            ]
            
            result = safe_subprocess_run(cmd, timeout=120, audit_tag="download audio from url")
            
            if result.returncode != 0:
                return {"success": False, "error": f"Download failed: {result.stderr[:500]}"}
            
            audio_path = f"{output_template}.mp3"
            if not os.path.exists(audio_path):
                for ext in ['m4a', 'wav', 'ogg', 'webm']:
                    alt_path = f"{output_template}.{ext}"
                    if os.path.exists(alt_path):
                        audio_path = alt_path
                        break
            
            if not os.path.exists(audio_path):
                return {"success": False, "error": "Audio file not found after download"}
            
            emit_agent_tool_progress(session.session_id, "download_audio", 70, "Processing audio...")
            
            if trim_duration:
                trimmed_path = f"{output_template}_trimmed.mp3"
                trim_cmd = [
                    "ffmpeg", "-y", "-i", audio_path,
                    "-t", str(trim_duration),
                    "-c:a", "libmp3lame", "-q:a", "2",
                    trimmed_path
                ]
                trim_result = run_ffmpeg(trim_cmd, timeout=60, context="trim downloaded audio")
                if trim_result.returncode == 0:
                    os.remove(audio_path)
                    audio_path = trimmed_path
            
            emit_agent_tool_progress(session.session_id, "download_audio", 100, "Complete!")
            
            final_filename = os.path.basename(audio_path)
            return {
                "success": True,
                "output_path": audio_path,
                "filename": final_filename,
                "message": f"Audio downloaded successfully as {final_filename}. You can now use FFmpeg to add it to your video."
            }
            
        except subprocess.TimeoutExpired:
            return {"success": False, "error": "Download timed out (>2 minutes)"}
        except Exception as e:
            logger.error(f"Download audio error: {e}")
            return {"success": False, "error": str(e)}
    
    def cleanup_session(self, session_id: str):
        """Clean up a session's workspace."""
        session = self.sessions.get(session_id)
        if session:
            workspace = session.context.get("workspace")
            if workspace and os.path.exists(workspace):
                shutil.rmtree(workspace, ignore_errors=True)
            del self.sessions[session_id]


video_agent = VideoAgentService()
