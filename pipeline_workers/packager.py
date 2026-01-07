"""
Packager - LLM-Powered Metadata Generation

This is where the LLM finally gets used - AFTER ranking is complete.
Generates:
- Titles optimized for each platform
- Descriptions with hooks
- B-roll search prompts
- Hashtags
- Lower thirds text
- Hook text overlays

The LLM does what it's best at: creative text generation.
"""

import os
import json
from pathlib import Path
from typing import List, Optional, Dict, Any, Callable
import openai

from .data_contracts import CandidatesScoredJSON, ClipCandidateJSON


PLATFORM_GUIDELINES = {
    "tiktok": {
        "title_max_length": 50,
        "description_style": "casual, emoji-friendly, trending",
        "hashtag_count": 5,
        "hook_style": "provocative question or bold statement"
    },
    "reels": {
        "title_max_length": 60,
        "description_style": "engaging, visual-focused",
        "hashtag_count": 8,
        "hook_style": "curiosity gap or visual promise"
    },
    "shorts": {
        "title_max_length": 70,
        "description_style": "informative, SEO-friendly",
        "hashtag_count": 3,
        "hook_style": "clear value proposition"
    },
    "youtube": {
        "title_max_length": 80,
        "description_style": "detailed, keyword-rich",
        "hashtag_count": 5,
        "hook_style": "compelling benefit or story hook"
    }
}


class Packager:
    """
    LLM-powered packaging for final clips.
    
    Generates platform-optimized metadata after ranking is complete.
    This is the only place LLMs are used for creative generation.
    """
    
    def __init__(self, artifacts_dir: str):
        self.artifacts_dir = artifacts_dir
        
    def run(self,
            candidates: Optional[CandidatesScoredJSON] = None,
            target_platforms: Optional[List[str]] = None,
            progress_callback: Optional[Callable[[str, int], None]] = None) -> List[Dict[str, Any]]:
        """
        Generate packaging metadata for ranked clips.
        
        Args:
            candidates: Pre-loaded scored candidates
            target_platforms: Platforms to generate for (default: all)
            progress_callback: Progress callback(stage, percent)
        
        Returns:
            List of packaged clip metadata dicts
        """
        
        def update_progress(stage: str, percent: int):
            if progress_callback:
                progress_callback(stage, percent)
            print(f"  [{stage}] {percent}%")
        
        print(f"\n{'='*60}")
        print("Packager: LLM Metadata Generation")
        print(f"{'='*60}\n")
        
        if candidates is None:
            scored_path = os.path.join(self.artifacts_dir, "candidates_scored.json")
            candidates = CandidatesScoredJSON.load(scored_path)
        
        if target_platforms is None:
            target_platforms = list(PLATFORM_GUIDELINES.keys())
        
        packages = []
        
        for i, candidate in enumerate(candidates.candidates):
            update_progress("Packaging", int((i / len(candidates.candidates)) * 100))
            
            package = self._package_clip(candidate, target_platforms)
            packages.append(package)
        
        update_progress("Packaging", 100)
        
        output_path = os.path.join(self.artifacts_dir, "packages.json")
        with open(output_path, 'w') as f:
            json.dump({"packages": packages}, f, indent=2)
        
        print(f"\nGenerated {len(packages)} packages to: {output_path}")
        
        return packages
    
    def _package_clip(self, 
                      candidate: ClipCandidateJSON,
                      platforms: List[str]) -> Dict[str, Any]:
        """Generate packaging for a single clip."""
        
        platform = candidate.labels.platform_fit or "shorts"
        if platform not in platforms:
            platform = platforms[0]
        
        guidelines = PLATFORM_GUIDELINES.get(platform, PLATFORM_GUIDELINES["shorts"])
        
        try:
            metadata = self._generate_metadata(candidate, platform, guidelines)
        except Exception as e:
            print(f"    Warning: LLM packaging failed: {e}")
            metadata = self._fallback_metadata(candidate, platform)
        
        broll_prompts = self._generate_broll_prompts(candidate)
        
        return {
            "candidate_id": candidate.candidate_id,
            "rank": candidate.rank,
            "start": candidate.start,
            "end": candidate.end,
            "duration": candidate.duration,
            "final_score": candidate.final_score,
            "platform": platform,
            "title": metadata.get("title", ""),
            "description": metadata.get("description", ""),
            "hook_text": metadata.get("hook_text", ""),
            "hashtags": metadata.get("hashtags", []),
            "lower_third": metadata.get("lower_third", ""),
            "broll_prompts": broll_prompts,
            "cta": metadata.get("cta", "")
        }
    
    def _generate_metadata(self,
                           candidate: ClipCandidateJSON,
                           platform: str,
                           guidelines: Dict[str, Any]) -> Dict[str, Any]:
        """Use LLM to generate platform-optimized metadata."""
        
        transcript = candidate.transcript[:800] if candidate.transcript else "[no transcript]"
        
        prompt = f"""Generate viral content metadata for this video clip.

TRANSCRIPT:
"{transcript}"

PLATFORM: {platform}
CLIP DURATION: {candidate.duration:.1f}s
EMOTION: {candidate.labels.emotion or "neutral"}
CONTENT TYPE: {candidate.labels.content_type or "general"}

GUIDELINES:
- Title: Max {guidelines['title_max_length']} chars, {guidelines['description_style']}
- Description: {guidelines['description_style']}
- Hook: {guidelines['hook_style']}
- Hashtags: Exactly {guidelines['hashtag_count']} relevant tags

Generate:
1. title: Catchy, platform-appropriate title
2. description: Engaging description (2-3 sentences)
3. hook_text: Text overlay for first 3 seconds (max 10 words)
4. hashtags: Array of {guidelines['hashtag_count']} hashtags without # symbol
5. lower_third: Name/title card text (max 30 chars)
6. cta: Call to action (follow, like, share, etc.)

Respond in JSON format."""
        
        api_key = os.environ.get('OpenAI_API_Key')
        if not api_key:
            raise ValueError("OpenAI_API_Key not found")
        client = openai.OpenAI(api_key=api_key)
        response = client.chat.completions.create(
            model="gpt-4o",
            messages=[{"role": "user", "content": prompt}],
            response_format={"type": "json_object"},
            max_tokens=400,
            temperature=0.7
        )
        
        result = json.loads(response.choices[0].message.content)
        
        if "hashtags" in result and isinstance(result["hashtags"], list):
            result["hashtags"] = [tag.lstrip("#") for tag in result["hashtags"]]
        
        return result
    
    def _fallback_metadata(self, 
                           candidate: ClipCandidateJSON,
                           platform: str) -> Dict[str, Any]:
        """Generate fallback metadata when LLM fails."""
        
        words = candidate.transcript.split()[:10] if candidate.transcript else ["Clip"]
        title = " ".join(words)[:50] + "..."
        
        return {
            "title": title,
            "description": f"Check out this {candidate.duration:.0f} second clip!",
            "hook_text": "Watch this",
            "hashtags": ["viral", "trending", "fyp", "foryou", "content"],
            "lower_third": "Video Clip",
            "cta": "Follow for more!"
        }
    
    def _generate_broll_prompts(self, candidate: ClipCandidateJSON) -> List[Dict[str, Any]]:
        """Generate b-roll search prompts based on transcript content."""
        
        if not candidate.transcript:
            return []
        
        broll_prompts = []
        text = candidate.transcript.lower()
        
        trigger_patterns = [
            ("for example", "example footage or demonstration"),
            ("look at this", "visual demonstration"),
            ("the data shows", "data visualization or chart"),
            ("studies show", "research graphics or statistics"),
            ("step one", "step-by-step demonstration"),
            ("the problem is", "problem illustration"),
            ("imagine", "conceptual visualization"),
            ("millions of", "scale visualization"),
            ("in the future", "futuristic imagery"),
            ("back in the day", "historical footage"),
        ]
        
        for trigger, prompt in trigger_patterns:
            if trigger in text:
                broll_prompts.append({
                    "trigger": trigger,
                    "search_query": prompt,
                    "duration": 2.0,
                    "placement": "overlay"
                })
        
        return broll_prompts


def run_packager(artifacts_dir: str,
                 platforms: Optional[List[str]] = None) -> Dict[str, Any]:
    """Convenience function to run the packager."""
    packager = Packager(artifacts_dir)
    packages = packager.run(target_platforms=platforms)
    
    return {
        "packages_path": os.path.join(artifacts_dir, "packages.json"),
        "total_packages": len(packages),
        "platforms": list(set(p["platform"] for p in packages))
    }
