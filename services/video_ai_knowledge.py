"""
Video AI Knowledge Base - Runway ML API Specifications and Agent Training Data

This module contains comprehensive knowledge for the Video AI agent including:
- Complete Runway ML model specifications
- API endpoint details with parameters
- Pricing information
- Few-shot examples for common tasks
- Decision trees for tool selection
"""

RUNWAY_MODELS = {
    "gen4_turbo": {
        "name": "Gen-4 Turbo",
        "description": "Fast image-to-video generation with good quality",
        "input": "Image",
        "output": "Video",
        "pricing_credits_per_sec": 5,
        "pricing_usd_per_sec": 0.05,
        "endpoint": "/v1/image_to_video",
        "supported_ratios": ["1280:720", "720:1280", "1584:672", "672:1584", "1104:832", "832:1104", "960:960"],
        "duration_range": [2, 10],
        "use_cases": [
            "Animate still images",
            "Add motion to photos",
            "Create video from artwork",
            "Product animations"
        ],
        "best_for": "Quick image animation, when you have a starting image"
    },
    "gen4_aleph": {
        "name": "Gen-4 Aleph",
        "description": "Premium Hollywood-quality video-to-video transformation",
        "input": "Video + Text/Image",
        "output": "Video",
        "pricing_credits_per_sec": 15,
        "pricing_usd_per_sec": 0.15,
        "endpoint": "/v1/video_to_video",
        "supported_ratios": ["1280:720", "720:1280", "1584:672", "1104:832", "832:1104", "848:480", "480:848", "960:960", "640:480"],
        "use_cases": [
            "Style transfer on existing video",
            "Transform video aesthetics",
            "Apply artistic styles to footage",
            "Cinematic color grading"
        ],
        "best_for": "Style transfer on existing video - when you want to change the LOOK of a video"
    },
    "veo3.1": {
        "name": "Veo 3.1",
        "description": "Cinema-grade text-to-video with audio generation",
        "input": "Text or Image",
        "output": "Video with Audio",
        "pricing_credits_per_sec": 40,
        "pricing_usd_per_sec": 0.40,
        "endpoint": "/v1/text_to_video",
        "supported_ratios": ["1280:720", "720:1280", "1920:1080", "1080:1920"],
        "duration_options": [4, 6, 8],
        "has_audio": True,
        "use_cases": [
            "Generate entirely new video from text description",
            "Create B-roll footage",
            "Generate establishing shots",
            "Create visual content from scratch"
        ],
        "best_for": "Creating NEW video content from scratch with text prompts"
    },
    "veo3.1_fast": {
        "name": "Veo 3.1 Fast",
        "description": "Faster version of Veo 3.1 at lower cost",
        "input": "Text or Image",
        "output": "Video with Audio",
        "pricing_credits_per_sec": 15,
        "pricing_usd_per_sec": 0.15,
        "endpoint": "/v1/text_to_video",
        "supported_ratios": ["1280:720", "720:1280", "1920:1080", "1080:1920"],
        "duration_options": [4, 6, 8],
        "has_audio": True,
        "use_cases": [
            "Quick text-to-video generation",
            "Draft video content",
            "Rapid prototyping"
        ],
        "best_for": "Faster, cheaper text-to-video generation"
    },
    "upscale_v1": {
        "name": "Video Upscale",
        "description": "4X video upscaling up to 4096px",
        "input": "Video",
        "output": "Video (higher resolution)",
        "pricing_credits_per_sec": 2,
        "pricing_usd_per_sec": 0.02,
        "endpoint": "/v1/video_upscale",
        "max_resolution": 4096,
        "use_cases": [
            "Upscale low-resolution footage",
            "Enhance video quality",
            "Prepare for large screens"
        ],
        "best_for": "Making video higher resolution"
    },
    "act_two": {
        "name": "Act Two (Character Performance)",
        "description": "Character performance and animation",
        "input": "Image or Video",
        "output": "Video",
        "pricing_credits_per_sec": 5,
        "pricing_usd_per_sec": 0.05,
        "endpoint": "/v1/character_performance",
        "use_cases": [
            "Character animation",
            "Performance capture",
            "Animated storytelling"
        ],
        "best_for": "Character-driven video generation"
    },
    "gen4_image": {
        "name": "Gen-4 Image",
        "description": "Text/image to image generation with style references",
        "input": "Text + Image References",
        "output": "Image",
        "pricing_720p": 5,
        "pricing_1080p": 8,
        "endpoint": "/v1/text_to_image",
        "supported_ratios": ["1024:1024", "1080:1080", "1168:880", "1360:768", "1440:1080", "1080:1440", "1808:768", "1920:1080", "1080:1920", "2112:912", "1280:720", "720:1280"],
        "use_cases": [
            "Generate background images",
            "Create style references",
            "Generate thumbnails",
            "Create overlay graphics"
        ],
        "best_for": "Creating images that can be used as backgrounds or references",
        "agent_note": "NOT EXPOSED in agent tools - use generate_scene_match for backgrounds"
    },
    "gen4_image_turbo": {
        "name": "Gen-4 Image Turbo",
        "description": "Fast image generation at fixed cost",
        "input": "Text + Image References",
        "output": "Image",
        "pricing_per_image": 2,
        "endpoint": "/v1/text_to_image",
        "use_cases": [
            "Quick image generation",
            "Rapid prototyping",
            "Batch image creation"
        ],
        "best_for": "Fast, cheap image generation",
        "agent_note": "NOT EXPOSED in agent tools - use generate_scene_match for backgrounds"
    }
}

TOOL_DECISION_TREE = """
## Video AI Tool Selection Decision Tree

When a user requests a video edit, follow this decision tree:

### Step 1: Classify the Intent

1. **BACKGROUND REPLACEMENT** - User wants to keep themselves/subject but change background
   - Keywords: "replace background", "change background", "put me in", "green screen", "behind me"
   - Action: Use `remove_background` tool (NOT generate_video)
   
2. **STYLE TRANSFER** - User wants to change the visual style of their entire video
   - Keywords: "make it look like", "anime style", "cyberpunk", "film noir", "cinematic"
   - Action: Use `generate_video` with gen4_aleph model and video input

3. **NEW VIDEO GENERATION** - User wants to create entirely new video content
   - Keywords: "create a video of", "generate video", "make a video showing"
   - Action: Use `generate_video` with veo3.1 model (text-to-video)

4. **IMAGE ANIMATION** - User wants to animate a still image
   - Keywords: "animate this image", "make this picture move"
   - Action: Use `generate_video` with gen4_turbo model (image-to-video)

5. **BASIC EDITS** - Simple operations like trim, combine, format
   - Keywords: "trim", "cut", "combine", "merge", "convert"
   - Action: Use `execute_ffmpeg`

6. **CAPTIONS/SUBTITLES** - Add text overlays
   - Keywords: "add captions", "subtitles", "text overlay"
   - Action: Use `apply_preset` with caption preset

7. **AUDIO OPERATIONS** - Music, sound effects, dubbing
   - Keywords: "add music", "translate", "dub", "audio"
   - Action: Use `apply_preset` for music, `translate_audio` for dubbing

### Step 2: For Background Replacement (Most Commonly Confused)

If user says ANY of these, use `remove_background`:
- "Replace my background with..."
- "Change the background to..."
- "Put me in outer space/on a beach/in a studio"
- "Make it look like I'm in..."
- "Remove the background and add..."

DO NOT use generate_video for background replacement! That creates NEW video.

For background replacement:
1. First, obtain the background (search stock footage, generate image, or use user-provided)
2. Then call remove_background with new_background parameter
3. The AI will segment the person and composite them onto the new background
"""

FEW_SHOT_EXAMPLES = [
    {
        "user_request": "Replace my background with outer space",
        "correct_reasoning": "The user wants to keep themselves in the video but change what's behind them. This is BACKGROUND REPLACEMENT, not video generation.",
        "correct_tool": "remove_background",
        "correct_workflow": [
            "1. First, I need a space background. I'll search for stock footage of outer space.",
            "2. Use generate_scene_match('outer space galaxy stars nebula') to find professional stock footage.",
            "3. Call remove_background with the video and new_background set to the downloaded footage.",
            "4. The AI will segment the person and composite them onto the space background."
        ],
        "incorrect_approach": "Using generate_video to create a space video - this would generate NEW video of space, losing the user entirely!"
    },
    {
        "user_request": "Make this video look like anime",
        "correct_reasoning": "The user wants to transform the visual STYLE of their existing video. This is STYLE TRANSFER.",
        "correct_tool": "generate_video",
        "correct_model": "gen4_aleph",
        "correct_workflow": [
            "1. Use gen4_aleph model for video-to-video transformation",
            "2. Provide the user's video as input",
            "3. Use prompt: 'Transform to anime style with bold outlines, vibrant colors, and animated aesthetic'"
        ]
    },
    {
        "user_request": "Create a video of a sunset over the ocean",
        "correct_reasoning": "The user wants entirely NEW video content. This is VIDEO GENERATION.",
        "correct_tool": "generate_video",
        "correct_model": "veo3.1",
        "correct_workflow": [
            "1. Use veo3.1 for text-to-video (best quality for new content)",
            "2. Craft detailed prompt: 'Cinematic sunset over calm ocean waves, golden hour lighting, gentle waves, peaceful atmosphere'",
            "3. Choose 6-8 second duration for establishing shot"
        ]
    },
    {
        "user_request": "Add captions to my video",
        "correct_reasoning": "The user wants text overlays. This is a CAPTION operation.",
        "correct_tool": "apply_preset",
        "correct_workflow": [
            "1. First, generate subtitles using generate_subtitles tool for accurate transcription",
            "2. Apply caption preset with desired style (karaoke, minimal, bold, etc.)"
        ]
    },
    {
        "user_request": "Put me on a beach",
        "correct_reasoning": "The user wants to keep themselves but change the background to a beach. This is BACKGROUND REPLACEMENT.",
        "correct_tool": "remove_background",
        "correct_workflow": [
            "1. Search for or generate a beach background (stock footage or generate image)",
            "2. Call remove_background with user's video and new_background = beach footage",
            "3. AI segments the person and composites onto beach background"
        ]
    },
    {
        "user_request": "Add cinematic color grading",
        "correct_reasoning": "The user wants to enhance the visual look of their video. This could use either FFmpeg filters or Runway style transfer.",
        "correct_tool": "generate_video OR execute_ffmpeg",
        "correct_workflow": [
            "For subtle grading: Use execute_ffmpeg with color correction filters",
            "For dramatic transformation: Use generate_video with gen4_aleph and prompt describing the desired cinematic look"
        ]
    },
    {
        "user_request": "Translate the audio to Spanish",
        "correct_reasoning": "The user wants audio translation/dubbing. This is TRANSLATION.",
        "correct_tool": "translate_audio",
        "correct_workflow": [
            "1. Use translate_audio tool with target_language='Spanish'",
            "2. The system will transcribe, translate, and generate dubbed audio"
        ]
    },
    {
        "user_request": "Make my video 4K",
        "correct_reasoning": "The user wants higher resolution. This is UPSCALING.",
        "correct_tool": "generate_video (upscale)",
        "correct_model": "upscale_v1",
        "correct_workflow": [
            "1. Use upscale capability to enhance video to 4K resolution"
        ]
    }
]

API_ENDPOINTS = {
    "image_to_video": {
        "url": "/v1/image_to_video",
        "method": "POST",
        "models": ["gen4_turbo", "veo3.1", "gen3a_turbo", "veo3.1_fast", "veo3"],
        "required_params": ["model", "promptImage", "ratio"],
        "optional_params": ["promptText", "duration", "seed", "contentModeration"],
        "ratio_formats": {
            "gen4_turbo": ["1280:720", "720:1280", "1104:832", "832:1104", "960:960", "1584:672"],
            "veo3.1": ["1280:720", "720:1280", "1920:1080", "1080:1920"]
        }
    },
    "video_to_video": {
        "url": "/v1/video_to_video",
        "method": "POST",
        "models": ["gen4_aleph"],
        "required_params": ["model", "videoUri", "promptText", "ratio"],
        "optional_params": ["seed", "references", "contentModeration"],
        "note": "ONLY gen4_aleph is supported for video-to-video"
    },
    "text_to_video": {
        "url": "/v1/text_to_video",
        "method": "POST",
        "models": ["veo3.1", "veo3.1_fast", "veo3"],
        "required_params": ["model", "promptText", "ratio"],
        "optional_params": ["audio", "duration"],
        "duration_options": [4, 6, 8],
        "note": "For generating NEW video from text only - no image input"
    },
    "text_to_image": {
        "url": "/v1/text_to_image",
        "method": "POST",
        "models": ["gen4_image", "gen4_image_turbo", "gemini_2.5_flash"],
        "required_params": ["model", "promptText", "ratio"],
        "optional_params": ["referenceImages", "seed", "contentModeration"],
        "note": "NOT EXPOSED in agent tools - use generate_scene_match for background assets instead"
    },
    "video_upscale": {
        "url": "/v1/video_upscale",
        "method": "POST",
        "required_params": ["videoUri"],
        "note": "4X upscaling, max 4096px per side"
    },
    "task_status": {
        "url": "/v1/tasks/{task_id}",
        "method": "GET",
        "note": "Poll for task completion. Status: PENDING, RUNNING, SUCCEEDED, FAILED"
    }
}

INPUT_CONSTRAINTS = {
    "image_url_max_size_mb": 16,
    "image_data_uri_max_size_mb": 5,
    "video_url_max_size_mb": 32,
    "video_data_uri_max_size_mb": 16,
    "url_max_length_chars": 2048,
    "supported_image_formats": ["image/jpeg", "image/jpg", "image/png", "image/webp"],
    "supported_video_formats": ["video/mp4", "video/quicktime", "video/x-matroska", "video/webm"],
    "min_reference_image_size": "640x640px",
    "max_reference_image_size": "4K"
}

ERROR_HANDLING = {
    "401": "Authentication failed - check RUNWAY_API_KEY",
    "404": "Endpoint not found - verify API endpoint URL",
    "429": "Rate limit exceeded - wait and retry",
    "400": "Invalid request - check parameters match API spec",
    "500": "Server error - retry with exponential backoff"
}

def get_model_for_task(task_type: str) -> dict:
    """Get the recommended model for a given task type."""
    recommendations = {
        "background_replacement": {
            "tool": "remove_background",
            "runway_model": None,
            "note": "Use remove_background tool, NOT Runway"
        },
        "style_transfer": {
            "tool": "generate_video",
            "runway_model": "gen4_aleph",
            "note": "Use video_to_video endpoint"
        },
        "text_to_video": {
            "tool": "generate_video",
            "runway_model": "veo3.1",
            "note": "Use text_to_video endpoint"
        },
        "image_animation": {
            "tool": "generate_video",
            "runway_model": "gen4_turbo",
            "note": "Use image_to_video endpoint"
        },
        "upscale": {
            "tool": "generate_video",
            "runway_model": "upscale_v1",
            "note": "Use video_upscale endpoint"
        },
        "background_acquisition": {
            "tool": "generate_scene_match",
            "runway_model": None,
            "note": "Search for stock footage to use as background"
        }
    }
    return recommendations.get(task_type, {"note": "Unknown task type"})

def get_decision_tree() -> str:
    """Return the decision tree for agent training."""
    return TOOL_DECISION_TREE

def get_few_shot_examples() -> list:
    """Return few-shot examples for agent training."""
    return FEW_SHOT_EXAMPLES

def get_model_spec(model_name: str) -> dict:
    """Get detailed specifications for a Runway model."""
    return RUNWAY_MODELS.get(model_name, {})

def get_all_models() -> dict:
    """Get all Runway model specifications."""
    return RUNWAY_MODELS
