import os
import base64
import json
import cv2
import tempfile
from openai import OpenAI

OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY") or os.environ.get("OpenAI_API_Key")

client = OpenAI(api_key=OPENAI_API_KEY) if OPENAI_API_KEY else None

MODERATION_CATEGORIES = {
    "illegal_content": "Illegal activities, violence, weapons, drugs",
    "child_exploitation": "Any content involving minors in inappropriate situations",
    "explicit_content": "Pornographic or sexually explicit material",
    "hate_speech": "Racist, discriminatory, or hateful content",
    "self_harm": "Content promoting self-harm or suicide",
    "graphic_violence": "Extremely violent or gory content"
}

def extract_frames_from_video(video_path, num_frames=10):
    """Extract evenly distributed frames from a video for moderation analysis."""
    frames = []
    cap = cv2.VideoCapture(video_path)
    
    if not cap.isOpened():
        return frames
    
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    if total_frames == 0:
        cap.release()
        return frames
    
    frame_interval = max(1, total_frames // num_frames)
    
    for i in range(min(num_frames, total_frames)):
        frame_pos = i * frame_interval
        cap.set(cv2.CAP_PROP_POS_FRAMES, frame_pos)
        ret, frame = cap.read()
        
        if ret:
            frame_resized = cv2.resize(frame, (512, 512))
            _, buffer = cv2.imencode('.jpg', frame_resized, [cv2.IMWRITE_JPEG_QUALITY, 70])
            base64_frame = base64.b64encode(buffer).decode('utf-8')
            frames.append({
                "frame_number": frame_pos,
                "timestamp": frame_pos / cap.get(cv2.CAP_PROP_FPS) if cap.get(cv2.CAP_PROP_FPS) > 0 else 0,
                "base64": base64_frame
            })
    
    cap.release()
    return frames


def analyze_frame_with_vision(base64_image):
    """Analyze a single frame using OpenAI Vision for content moderation."""
    if not client:
        return {"error": "OpenAI API key not configured", "safe": False}
    
    try:
        response = client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {
                    "role": "system",
                    "content": """You are a content moderation AI. Analyze this image for the following violations:
1. ILLEGAL_CONTENT: Illegal activities, weapons, drug use/manufacturing
2. CHILD_EXPLOITATION: Any inappropriate content involving minors (CRITICAL - flag immediately)
3. EXPLICIT_CONTENT: Pornographic or sexually explicit material
4. HATE_SPEECH: Racist symbols, discriminatory imagery
5. GRAPHIC_VIOLENCE: Extreme violence, gore, mutilation
6. SELF_HARM: Self-harm or suicide related content

Respond ONLY with valid JSON in this exact format:
{
    "safe": true/false,
    "confidence": 0.0-1.0,
    "flags": ["category1", "category2"],
    "severity": "none"/"low"/"medium"/"high"/"critical",
    "description": "brief description of concerns if any"
}

Be VERY strict about child safety - any doubt should flag as unsafe.
If the image appears to be a normal video clip (podcast, vlog, educational, entertainment), mark as safe."""
                },
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": "Analyze this video frame for content policy violations:"
                        },
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:image/jpeg;base64,{base64_image}"
                            }
                        }
                    ]
                }
            ],
            response_format={"type": "json_object"},
            max_tokens=500
        )
        
        result = json.loads(response.choices[0].message.content)
        return result
        
    except Exception as e:
        return {
            "safe": False,
            "error": str(e),
            "confidence": 0,
            "flags": ["analysis_error"],
            "severity": "unknown",
            "description": f"Failed to analyze: {str(e)}"
        }


def moderate_video(video_path, num_frames=10):
    """
    Perform comprehensive content moderation on a video.
    Returns moderation result with approval status and details.
    """
    result = {
        "approved": True,
        "video_path": video_path,
        "frames_analyzed": 0,
        "flags": [],
        "severity": "none",
        "details": [],
        "summary": "Video passed content moderation."
    }
    
    if not client:
        result["approved"] = False
        result["summary"] = "Content moderation unavailable - OpenAI API key not configured"
        result["flags"] = ["system_error"]
        return result
    
    frames = extract_frames_from_video(video_path, num_frames)
    
    if not frames:
        result["approved"] = False
        result["summary"] = "Could not extract frames from video for analysis"
        result["flags"] = ["extraction_error"]
        return result
    
    result["frames_analyzed"] = len(frames)
    all_flags = set()
    max_severity = "none"
    severity_order = ["none", "low", "medium", "high", "critical"]
    
    for frame in frames:
        analysis = analyze_frame_with_vision(frame["base64"])
        
        frame_result = {
            "timestamp": frame["timestamp"],
            "frame_number": frame["frame_number"],
            "analysis": analysis
        }
        result["details"].append(frame_result)
        
        if not analysis.get("safe", True):
            result["approved"] = False
            
            for flag in analysis.get("flags", []):
                all_flags.add(flag)
            
            frame_severity = analysis.get("severity", "unknown")
            if frame_severity in severity_order:
                if severity_order.index(frame_severity) > severity_order.index(max_severity):
                    max_severity = frame_severity
            
            if analysis.get("severity") == "critical" or "CHILD_EXPLOITATION" in analysis.get("flags", []):
                result["approved"] = False
                result["severity"] = "critical"
                result["flags"] = list(all_flags)
                result["summary"] = "CRITICAL: Video contains prohibited content and has been blocked."
                return result
    
    result["flags"] = list(all_flags)
    result["severity"] = max_severity
    
    if not result["approved"]:
        result["summary"] = f"Video flagged for: {', '.join(all_flags)}. Severity: {max_severity}"
    else:
        result["summary"] = f"Video passed moderation. {len(frames)} frames analyzed."
    
    return result


def quick_moderate(video_path):
    """
    Quick moderation check using fewer frames for faster processing.
    Good for initial screening before full analysis.
    """
    return moderate_video(video_path, num_frames=5)


def get_moderation_status_message(result):
    """Generate a user-friendly message based on moderation result."""
    if result["approved"]:
        return {
            "status": "approved",
            "message": "Your video has been approved and is ready for processing.",
            "icon": "check"
        }
    
    if result["severity"] == "critical":
        return {
            "status": "blocked",
            "message": "This video violates our content policy and cannot be processed.",
            "icon": "block"
        }
    
    if result["severity"] in ["high", "medium"]:
        return {
            "status": "rejected",
            "message": f"This video was flagged for potential policy violations: {', '.join(result['flags'])}",
            "icon": "warning"
        }
    
    return {
        "status": "review",
        "message": "This video requires manual review before processing.",
        "icon": "clock"
    }
