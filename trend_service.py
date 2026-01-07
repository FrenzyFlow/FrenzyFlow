"""
Trend Service for Frenzy - Phase 3: Trend Awareness

Provides trend data and matching capabilities for viral scoring.
Tracks current social media trends across TikTok, Reels, YouTube Shorts.
"""

import os
import json
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple
from openai import OpenAI


class TrendCategory:
    """Categories of viral trends"""
    TOPIC = "topic"           # Subject matter trends (AI, crypto, fitness)
    FORMAT = "format"         # Content format trends (storytime, POV, tutorial)
    HOOK = "hook"             # Opening hook styles (controversial take, question)
    AUDIO = "audio"           # Sound/music trends
    HASHTAG = "hashtag"       # Trending hashtags
    CHALLENGE = "challenge"   # Viral challenges
    AESTHETIC = "aesthetic"   # Visual style trends


class TrendService:
    """Service for managing and matching social media trends."""
    
    def __init__(self):
        api_key = os.environ.get('OpenAI_API_Key')
        if not api_key:
            raise ValueError("OpenAI_API_Key not found")
        self.client = OpenAI(api_key=api_key)
        self.trends_cache = {}
        self.cache_expiry = None
        self.cache_duration = timedelta(hours=24)
    
    def get_current_trends(self, platform: str = "all", force_refresh: bool = False) -> Dict:
        """Get current trending topics, formats, and styles for short-form video.
        
        Uses GPT-4o's training data knowledge of viral content patterns.
        In production, could be augmented with real-time API data.
        """
        cache_key = f"trends_{platform}"
        
        if not force_refresh and self.cache_expiry and datetime.now() < self.cache_expiry:
            if cache_key in self.trends_cache:
                return self.trends_cache[cache_key]
        
        prompt = f"""You are an expert social media trend analyst specializing in viral short-form video content.

Based on your knowledge of current viral content patterns on TikTok, Instagram Reels, and YouTube Shorts, provide a comprehensive trend report.

Return a JSON object with these categories:

{{
    "trending_topics": [
        {{"name": "topic name", "relevance": 0.0-1.0, "platforms": ["tiktok", "reels", "shorts"], "description": "why it's trending"}},
        ...
    ],
    "trending_formats": [
        {{"name": "format type", "relevance": 0.0-1.0, "description": "what makes this format work", "example": "brief example"}},
        ...
    ],
    "hook_styles": [
        {{"name": "hook type", "relevance": 0.0-1.0, "template": "hook template", "why_works": "psychological reason"}},
        ...
    ],
    "content_themes": [
        {{"theme": "theme name", "relevance": 0.0-1.0, "audience": "target demographic"}},
        ...
    ],
    "evergreen_patterns": [
        {{"pattern": "pattern name", "relevance": 0.0-1.0, "description": "why this always works"}},
        ...
    ],
    "platform_specific": {{
        "tiktok": {{"unique_trends": ["trend1", "trend2"], "algorithm_favors": "what TikTok algo likes"}},
        "reels": {{"unique_trends": ["trend1", "trend2"], "algorithm_favors": "what Reels algo likes"}},
        "shorts": {{"unique_trends": ["trend1", "trend2"], "algorithm_favors": "what Shorts algo likes"}}
    }},
    "generated_at": "ISO timestamp",
    "confidence": 0.0-1.0
}}

Include 8-12 items per category. Focus on patterns that drive engagement and virality.
Return ONLY valid JSON."""

        try:
            response = self.client.chat.completions.create(
                model="gpt-4o",
                messages=[{"role": "user", "content": prompt}],
                temperature=0.7,
                max_tokens=3000
            )
            
            result_text = response.choices[0].message.content.strip()
            if result_text.startswith("```"):
                result_text = result_text.split("```")[1]
                if result_text.startswith("json"):
                    result_text = result_text[4:]
            result_text = result_text.strip()
            
            trends = json.loads(result_text)
            trends["generated_at"] = datetime.now().isoformat()
            
            self.trends_cache[cache_key] = trends
            self.cache_expiry = datetime.now() + self.cache_duration
            
            return trends
            
        except Exception as e:
            print(f"Failed to fetch trends: {e}")
            return self._get_fallback_trends()
    
    def _get_fallback_trends(self) -> Dict:
        """Return fallback trends if API fails."""
        return {
            "trending_topics": [
                {"name": "AI and technology", "relevance": 0.9, "platforms": ["all"], "description": "AI tools, ChatGPT, automation"},
                {"name": "Personal finance", "relevance": 0.85, "platforms": ["all"], "description": "Money tips, investing, side hustles"},
                {"name": "Self-improvement", "relevance": 0.85, "platforms": ["all"], "description": "Productivity, habits, mindset"},
                {"name": "Behind-the-scenes", "relevance": 0.8, "platforms": ["all"], "description": "Day in the life, process reveals"},
                {"name": "Hot takes", "relevance": 0.8, "platforms": ["tiktok"], "description": "Controversial opinions, debates"},
            ],
            "trending_formats": [
                {"name": "Storytime", "relevance": 0.9, "description": "Personal narrative with hook", "example": "The time I..."},
                {"name": "Tutorial/How-to", "relevance": 0.85, "description": "Step-by-step educational", "example": "How to X in 60 seconds"},
                {"name": "POV", "relevance": 0.8, "description": "First-person perspective scenarios", "example": "POV: You're a..."},
                {"name": "Listicle", "relevance": 0.8, "description": "Numbered tips or items", "example": "5 things you didn't know..."},
                {"name": "Before/After", "relevance": 0.75, "description": "Transformation content", "example": "Watch this transformation"},
            ],
            "hook_styles": [
                {"name": "Controversial statement", "relevance": 0.9, "template": "Nobody wants to hear this, but...", "why_works": "Creates curiosity and debate"},
                {"name": "Direct question", "relevance": 0.85, "template": "Did you know that...?", "why_works": "Engages viewer directly"},
                {"name": "Bold claim", "relevance": 0.85, "template": "I made $X doing Y", "why_works": "Promise of value"},
                {"name": "Relatable pain point", "relevance": 0.8, "template": "If you struggle with X...", "why_works": "Immediate connection"},
                {"name": "Pattern interrupt", "relevance": 0.8, "template": "Stop scrolling if...", "why_works": "Breaks scroll behavior"},
            ],
            "content_themes": [
                {"theme": "Authenticity", "relevance": 0.9, "audience": "Gen Z, Millennials"},
                {"theme": "Educational entertainment", "relevance": 0.85, "audience": "All ages"},
                {"theme": "Aspirational lifestyle", "relevance": 0.8, "audience": "18-35"},
                {"theme": "Humor and relatability", "relevance": 0.85, "audience": "All ages"},
            ],
            "evergreen_patterns": [
                {"pattern": "Curiosity gap", "relevance": 0.95, "description": "Promise value, delay reveal"},
                {"pattern": "Social proof", "relevance": 0.9, "description": "Results, testimonials, numbers"},
                {"pattern": "Emotional trigger", "relevance": 0.9, "description": "Joy, surprise, anger, fear"},
                {"pattern": "FOMO", "relevance": 0.85, "description": "Limited time, exclusive info"},
            ],
            "platform_specific": {
                "tiktok": {"unique_trends": ["duets", "stitches", "trending sounds"], "algorithm_favors": "completion rate, shares, saves"},
                "reels": {"unique_trends": ["aesthetic edits", "lifestyle content"], "algorithm_favors": "saves, shares, watch time"},
                "shorts": {"unique_trends": ["educational content", "reaction videos"], "algorithm_favors": "CTR, watch time, engagement"}
            },
            "generated_at": datetime.now().isoformat(),
            "confidence": 0.7
        }
    
    def analyze_trend_alignment(self, clip_text: str, clip_topic: str = None, 
                                 trends: Dict = None) -> Dict:
        """Analyze how well a clip aligns with current trends.
        
        Returns trend alignment scores and specific matches.
        """
        if trends is None:
            trends = self.get_current_trends()
        
        prompt = f"""Analyze this video clip content for trend alignment.

CLIP TRANSCRIPT:
"{clip_text[:1500]}"

{f'DETECTED TOPIC: {clip_topic}' if clip_topic else ''}

CURRENT TRENDS DATA:
{json.dumps(trends, indent=2)[:3000]}

Analyze how well this clip aligns with current viral trends. Return JSON:

{{
    "trend_score": 0.0-1.0,  // Overall trend alignment score
    "topic_matches": [
        {{"trend": "trend name", "match_strength": 0.0-1.0, "reason": "why it matches"}}
    ],
    "format_matches": [
        {{"format": "format name", "match_strength": 0.0-1.0, "reason": "how clip uses this format"}}
    ],
    "hook_analysis": {{
        "detected_hook_style": "hook type used",
        "hook_effectiveness": 0.0-1.0,
        "improvement_suggestion": "how to strengthen hook"
    }},
    "platform_fit": {{
        "best_platform": "tiktok/reels/shorts",
        "platform_score": 0.0-1.0,
        "reasoning": "why this platform"
    }},
    "trend_opportunities": [
        "suggestion for better trend alignment"
    ],
    "viral_boosters": [
        "specific elements that could increase virality"
    ]
}}

Return ONLY valid JSON."""

        try:
            response = self.client.chat.completions.create(
                model="gpt-4o",
                messages=[{"role": "user", "content": prompt}],
                temperature=0.5,
                max_tokens=1000
            )
            
            result_text = response.choices[0].message.content.strip()
            if result_text.startswith("```"):
                result_text = result_text.split("```")[1]
                if result_text.startswith("json"):
                    result_text = result_text[4:]
            result_text = result_text.strip()
            
            analysis = json.loads(result_text)
            
            trend_score = float(analysis.get('trend_score', 0.5))
            analysis['trend_score'] = max(0.0, min(1.0, trend_score))
            
            return analysis
            
        except Exception as e:
            print(f"Trend analysis failed: {e}")
            return {
                'trend_score': 0.5,
                'topic_matches': [],
                'format_matches': [],
                'hook_analysis': {'detected_hook_style': 'unknown', 'hook_effectiveness': 0.5},
                'platform_fit': {'best_platform': 'all', 'platform_score': 0.5},
                'trend_opportunities': [],
                'viral_boosters': [],
                'error': str(e)
            }
    
    def get_enhanced_trend_score(self, clip_text: str, base_trend_score: float = 0.5) -> Tuple[float, Dict]:
        """Get an enhanced trend score with detailed analysis.
        
        Returns (enhanced_trend_score, trend_analysis_details)
        """
        analysis = self.analyze_trend_alignment(clip_text)
        
        api_trend_score = analysis.get('trend_score', 0.5)
        enhanced_score = (base_trend_score * 0.3) + (api_trend_score * 0.7)
        enhanced_score = max(0.0, min(1.0, enhanced_score))
        
        return enhanced_score, analysis
    
    def get_trend_summary(self) -> str:
        """Get a human-readable summary of current trends."""
        trends = self.get_current_trends()
        
        summary_parts = ["Current Viral Trends Summary:\n"]
        
        if trends.get('trending_topics'):
            top_topics = sorted(trends['trending_topics'], 
                               key=lambda x: x.get('relevance', 0), reverse=True)[:5]
            summary_parts.append("Top Topics: " + ", ".join([t['name'] for t in top_topics]))
        
        if trends.get('trending_formats'):
            top_formats = sorted(trends['trending_formats'],
                                key=lambda x: x.get('relevance', 0), reverse=True)[:3]
            summary_parts.append("Hot Formats: " + ", ".join([f['name'] for f in top_formats]))
        
        if trends.get('hook_styles'):
            top_hooks = sorted(trends['hook_styles'],
                              key=lambda x: x.get('relevance', 0), reverse=True)[:3]
            summary_parts.append("Effective Hooks: " + ", ".join([h['name'] for h in top_hooks]))
        
        return "\n".join(summary_parts)


trend_service = TrendService()


def get_trend_enhanced_score(clip_text: str, base_trend_score: float = 0.5) -> Tuple[float, Dict]:
    """Convenience function to get trend-enhanced score."""
    return trend_service.get_enhanced_trend_score(clip_text, base_trend_score)


def get_current_trends() -> Dict:
    """Convenience function to get current trends."""
    return trend_service.get_current_trends()
