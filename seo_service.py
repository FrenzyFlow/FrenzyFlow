"""
Frenzy SEO Automation Service
Handles programmatic SEO, meta optimization, sitemap generation, and content automation
"""

import os
import json
import logging
from datetime import datetime, timedelta
from typing import List, Dict, Optional, Tuple
from flask import url_for

logger = logging.getLogger(__name__)

# Long-tail keyword templates for programmatic SEO
KEYWORD_TEMPLATES = [
    # Creator-focused
    {"pattern": "clip {creator} podcast", "intent": "clip_creator", "category": "podcasts"},
    {"pattern": "best {creator} moments", "intent": "highlights", "category": "entertainment"},
    {"pattern": "{creator} funny clips", "intent": "entertainment", "category": "comedy"},
    {"pattern": "{creator} interview highlights", "intent": "highlights", "category": "interviews"},
    
    # Platform-focused
    {"pattern": "turn youtube videos into shorts", "intent": "convert", "category": "youtube"},
    {"pattern": "tiktok video clipper", "intent": "clip", "category": "tiktok"},
    {"pattern": "instagram reels maker", "intent": "create", "category": "instagram"},
    {"pattern": "youtube shorts generator", "intent": "create", "category": "youtube"},
    {"pattern": "podcast to tiktok clips", "intent": "convert", "category": "podcasts"},
    
    # Feature-focused
    {"pattern": "ai video caption generator", "intent": "captions", "category": "features"},
    {"pattern": "automatic video subtitles", "intent": "captions", "category": "features"},
    {"pattern": "ai voiceover generator", "intent": "voiceover", "category": "features"},
    {"pattern": "viral clip finder ai", "intent": "viral", "category": "features"},
    {"pattern": "auto reframe video for tiktok", "intent": "reframe", "category": "features"},
    {"pattern": "beat sync video editor", "intent": "effects", "category": "features"},
    {"pattern": "ai video effects generator", "intent": "effects", "category": "features"},
    
    # Niche-focused
    {"pattern": "gaming clip editor", "intent": "niche", "category": "gaming"},
    {"pattern": "sports highlights maker", "intent": "niche", "category": "sports"},
    {"pattern": "music video clipper", "intent": "niche", "category": "music"},
    {"pattern": "educational video shorts", "intent": "niche", "category": "education"},
    {"pattern": "fitness content creator tools", "intent": "niche", "category": "fitness"},
    
    # Use-case focused
    {"pattern": "how to go viral on tiktok", "intent": "guide", "category": "guides"},
    {"pattern": "best time to post shorts", "intent": "guide", "category": "guides"},
    {"pattern": "how to make viral clips", "intent": "guide", "category": "guides"},
    {"pattern": "repurpose long videos for social media", "intent": "guide", "category": "guides"},
]

# Popular creators/niches for dynamic page generation
POPULAR_CREATORS = [
    "joe rogan", "lex fridman", "andrew huberman", "jordan peterson", 
    "tim ferriss", "gary vee", "alex hormozi", "mr beast", "logan paul",
    "ksi", "pewdiepie", "markiplier", "ninja", "xqc", "pokimane"
]

POPULAR_NICHES = [
    "podcasts", "gaming", "fitness", "crypto", "tech", "comedy", 
    "sports", "music", "education", "business", "motivation", "news"
]


class SEOService:
    """Handles all SEO automation for Frenzy"""
    
    def __init__(self, db=None):
        self.db = db
    
    def generate_programmatic_pages(self) -> List[Dict]:
        """Generate list of programmatic SEO page configs"""
        pages = []
        
        # Static keyword pages
        for template in KEYWORD_TEMPLATES:
            if "{creator}" not in template["pattern"] and "{niche}" not in template["pattern"]:
                slug = template["pattern"].replace(" ", "-").lower()
                pages.append({
                    "slug": slug,
                    "title": template["pattern"].title(),
                    "meta_title": f"{template['pattern'].title()} | Frenzy AI Video Editor",
                    "meta_description": self._generate_meta_description(template["pattern"], template["intent"]),
                    "category": template["category"],
                    "intent": template["intent"],
                    "h1": template["pattern"].title(),
                    "type": "keyword"
                })
        
        # Creator-specific pages
        for creator in POPULAR_CREATORS:
            for template in KEYWORD_TEMPLATES:
                if "{creator}" in template["pattern"]:
                    keyword = template["pattern"].replace("{creator}", creator)
                    slug = keyword.replace(" ", "-").lower()
                    pages.append({
                        "slug": slug,
                        "title": keyword.title(),
                        "meta_title": f"{keyword.title()} | Frenzy",
                        "meta_description": self._generate_meta_description(keyword, template["intent"], creator),
                        "category": template["category"],
                        "intent": template["intent"],
                        "creator": creator,
                        "h1": keyword.title(),
                        "type": "creator"
                    })
        
        # Niche-specific pages
        for niche in POPULAR_NICHES:
            pages.append({
                "slug": f"{niche}-video-clipper",
                "title": f"{niche.title()} Video Clipper",
                "meta_title": f"Best {niche.title()} Video Clipper | Frenzy AI",
                "meta_description": f"Create viral {niche} clips with Frenzy AI. Auto-detect highlights, add captions, and export for TikTok, YouTube Shorts & Instagram Reels.",
                "category": niche,
                "intent": "niche",
                "h1": f"AI-Powered {niche.title()} Video Clipper",
                "type": "niche"
            })
        
        return pages
    
    def _generate_meta_description(self, keyword: str, intent: str, creator: str = None) -> str:
        """Generate SEO-optimized meta description"""
        base_descriptions = {
            "clip_creator": f"Watch and create the best clips from {creator or 'your favorite creators'}. Frenzy AI automatically finds viral moments and adds captions.",
            "highlights": f"Never miss the best moments. Frenzy AI extracts highlights from {creator + ' videos' if creator else 'long-form content'} instantly.",
            "entertainment": "Turn hours of content into viral clips. AI-powered editing, auto-captions, and one-click export to all platforms.",
            "convert": "Transform long videos into short-form content. Frenzy AI handles clipping, captions, and formatting automatically.",
            "clip": "Professional video clipping made easy. AI finds the best moments, adds captions, and optimizes for every platform.",
            "create": "Create viral short-form videos in minutes. AI-powered editing with auto-captions, effects, and platform optimization.",
            "captions": "Add professional captions to any video instantly. 12 caption styles, word-by-word highlighting, multiple languages.",
            "voiceover": "Generate natural AI voiceovers for your videos. Clone voices, transform audio, and add professional narration.",
            "viral": "Find viral-worthy moments in any video. Frenzy AI scores clips for virality and suggests the best hooks.",
            "reframe": "Auto-reframe videos for TikTok, Reels & Shorts. Smart face tracking keeps subjects centered perfectly.",
            "effects": "Add Hollywood-quality VFX to your clips. Beat-synced effects, motion graphics, and cinematic filters.",
            "niche": f"The best video clipper for {creator or 'content creators'}. AI-powered editing, auto-captions, and viral optimization.",
            "guide": "Learn how to create viral content with AI. Expert tips, tutorials, and the best tools for short-form video."
        }
        return base_descriptions.get(intent, "Create viral video clips with Frenzy AI. Auto-detect highlights, add captions, and export everywhere.")
    
    def generate_schema_markup(self, page_type: str, data: Dict) -> Dict:
        """Generate JSON-LD schema markup for different page types"""
        base_schema = {
            "@context": "https://schema.org",
        }
        
        if page_type == "software":
            return {
                **base_schema,
                "@type": "SoftwareApplication",
                "name": "Frenzy",
                "applicationCategory": "MultimediaApplication",
                "operatingSystem": "Web",
                "url": "https://frenzyflow.app",
                "description": "AI-powered video clipping platform for creating viral TikTok, YouTube Shorts, and Instagram Reels",
                "offers": {
                    "@type": "AggregateOffer",
                    "lowPrice": "0",
                    "highPrice": "79",
                    "priceCurrency": "USD",
                    "offerCount": "4"
                },
                "aggregateRating": {
                    "@type": "AggregateRating",
                    "ratingValue": "4.8",
                    "ratingCount": "1250"
                }
            }
        
        elif page_type == "video":
            return {
                **base_schema,
                "@type": "VideoObject",
                "name": data.get("title", "Frenzy Clip"),
                "description": data.get("description", "Created with Frenzy AI"),
                "thumbnailUrl": data.get("thumbnail_url", ""),
                "uploadDate": data.get("created_at", datetime.utcnow().isoformat()),
                "duration": f"PT{data.get('duration', 60)}S",
                "contentUrl": data.get("video_url", ""),
                "embedUrl": data.get("embed_url", ""),
                "creator": {
                    "@type": "Person",
                    "name": data.get("creator_name", "Frenzy User")
                }
            }
        
        elif page_type == "howto":
            return {
                **base_schema,
                "@type": "HowTo",
                "name": data.get("title", "How to Create Viral Clips"),
                "description": data.get("description", ""),
                "step": data.get("steps", []),
                "tool": {
                    "@type": "HowToTool",
                    "name": "Frenzy AI"
                }
            }
        
        elif page_type == "faq":
            return {
                **base_schema,
                "@type": "FAQPage",
                "mainEntity": [
                    {
                        "@type": "Question",
                        "name": q["question"],
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": q["answer"]
                        }
                    } for q in data.get("questions", [])
                ]
            }
        
        elif page_type == "organization":
            return {
                **base_schema,
                "@type": "Organization",
                "name": "Frenzy",
                "url": "https://frenzyflow.app",
                "logo": "https://frenzyflow.app/static/images/frenzy-logo-transparent.png",
                "sameAs": [
                    "https://twitter.com/frenzyflow",
                    "https://instagram.com/frenzyflow"
                ]
            }
        
        return base_schema
    
    def generate_sitemap_entries(self, base_url: str = "https://frenzyflow.app") -> List[Dict]:
        """Generate sitemap entries for all SEO pages"""
        entries = []
        now = datetime.utcnow().strftime("%Y-%m-%d")
        
        # Static pages
        static_pages = [
            {"loc": "/", "priority": "1.0", "changefreq": "daily"},
            {"loc": "/pricing", "priority": "0.9", "changefreq": "weekly"},
            {"loc": "/features", "priority": "0.9", "changefreq": "weekly"},
            {"loc": "/showcase", "priority": "0.8", "changefreq": "daily"},
            {"loc": "/tools", "priority": "0.8", "changefreq": "weekly"},
        ]
        
        for page in static_pages:
            entries.append({
                "loc": f"{base_url}{page['loc']}",
                "lastmod": now,
                "changefreq": page["changefreq"],
                "priority": page["priority"]
            })
        
        # Programmatic SEO pages
        for page in self.generate_programmatic_pages():
            entries.append({
                "loc": f"{base_url}/tools/{page['slug']}",
                "lastmod": now,
                "changefreq": "weekly",
                "priority": "0.7"
            })
        
        # Comparison pages
        competitors = ["opus", "descript", "kapwing", "veed", "canva", "clipchamp", "invideo"]
        for comp in competitors:
            entries.append({
                "loc": f"{base_url}/compare/frenzy-vs-{comp}",
                "lastmod": now,
                "changefreq": "monthly",
                "priority": "0.6"
            })
        
        return entries
    
    def generate_robots_txt(self, base_url: str = "https://frenzyflow.app") -> str:
        """Generate robots.txt content"""
        return f"""User-agent: *
Allow: /
Allow: /tools/
Allow: /showcase/
Allow: /compare/
Disallow: /api/
Disallow: /admin/
Disallow: /uploads/
Disallow: /dashboard

Sitemap: {base_url}/sitemap.xml
"""
    
    def get_comparison_data(self, competitor: str) -> Dict:
        """Get comparison data for vs pages"""
        competitors = {
            "opus": {
                "name": "Opus Clip",
                "tagline": "AI Video Clipping",
                "price": "$15-99/mo",
                "pros": ["Good AI detection", "Simple interface"],
                "cons": ["Limited effects", "No beat sync", "Basic captions"],
                "frenzy_advantages": ["12 caption styles", "Frenzy Mode beat sync", "AI VFX effects", "Voice cloning"]
            },
            "descript": {
                "name": "Descript",
                "tagline": "Audio/Video Editor",
                "price": "$12-24/mo",
                "pros": ["Text-based editing", "Good transcription"],
                "cons": ["Complex interface", "No viral detection", "No auto-reframe"],
                "frenzy_advantages": ["AI viral detection", "Auto-reframe", "One-click shorts", "Beat-synced effects"]
            },
            "kapwing": {
                "name": "Kapwing",
                "tagline": "Online Video Editor",
                "price": "$16-50/mo",
                "pros": ["Easy to use", "Good templates"],
                "cons": ["Manual clipping", "No AI detection", "Limited effects"],
                "frenzy_advantages": ["AI-powered clipping", "Virality scoring", "Hollywood VFX", "AI voiceovers"]
            },
            "veed": {
                "name": "VEED.io",
                "tagline": "Online Video Editor",
                "price": "$18-59/mo",
                "pros": ["Clean interface", "Good subtitles"],
                "cons": ["No AI viral detection", "Manual editing", "Limited automation"],
                "frenzy_advantages": ["Automatic viral moments", "AI music generation", "Smart auto-reframe", "Frenzy Mode"]
            },
            "canva": {
                "name": "Canva Video",
                "tagline": "Design Platform",
                "price": "$12.99/mo",
                "pros": ["Great templates", "Easy design"],
                "cons": ["Basic video editing", "No AI clipping", "No auto-captions"],
                "frenzy_advantages": ["AI clip extraction", "Professional captions", "Viral scoring", "Platform optimization"]
            },
            "clipchamp": {
                "name": "Clipchamp",
                "tagline": "Microsoft Video Editor",
                "price": "Free-$12/mo",
                "pros": ["Free tier", "Microsoft integration"],
                "cons": ["Basic features", "No AI", "Manual everything"],
                "frenzy_advantages": ["AI automation", "Viral detection", "Pro effects", "Voice features"]
            },
            "invideo": {
                "name": "InVideo",
                "tagline": "Video Creation Platform",
                "price": "$15-30/mo",
                "pros": ["Good templates", "Stock media"],
                "cons": ["Template-focused", "No AI clipping", "Limited customization"],
                "frenzy_advantages": ["AI-first approach", "Custom effects", "Beat sync", "Voice cloning"]
            }
        }
        return competitors.get(competitor.lower(), {})


class EmbedWidgetService:
    """Handles embed widget generation for viral backlinks"""
    
    def generate_embed_code(self, clip_id: str, style: str = "default", verified_public: bool = False) -> Dict:
        """Generate embeddable player code for a clip
        
        Security: Only generates embed codes when verified_public=True, indicating
        the caller has already verified this is a public CommunityShowcase item.
        External callers MUST verify public status before calling this method.
        """
        if not verified_public:
            return {"error": "Embed codes only available for verified public content"}
        
        base_url = "https://frenzyflow.app"
        
        embed_styles = {
            "default": {
                "width": "100%",
                "max_width": "400px",
                "border_radius": "12px",
                "badge_position": "bottom-right"
            },
            "minimal": {
                "width": "100%",
                "max_width": "320px",
                "border_radius": "8px",
                "badge_position": "bottom-right"
            },
            "full": {
                "width": "100%",
                "max_width": "600px",
                "border_radius": "16px",
                "badge_position": "bottom-center"
            }
        }
        
        style_config = embed_styles.get(style, embed_styles["default"])
        
        iframe_code = f'''<iframe 
  src="{base_url}/embed/{clip_id}" 
  width="{style_config['width']}" 
  style="max-width: {style_config['max_width']}; aspect-ratio: 9/16; border: none; border-radius: {style_config['border_radius']};"
  allowfullscreen>
</iframe>'''
        
        html_code = f'''<div style="position: relative; max-width: {style_config['max_width']};">
  <video 
    src="{base_url}/embed/{clip_id}/video" 
    controls 
    playsinline
    style="width: 100%; border-radius: {style_config['border_radius']};">
  </video>
  <a href="{base_url}?ref=embed" target="_blank" 
     style="position: absolute; {style_config['badge_position'].replace('-', ': 8px; ')}: 8px; 
            background: linear-gradient(135deg, #00D4FF, #FF0080); 
            color: white; padding: 4px 10px; border-radius: 20px; 
            font-size: 11px; font-weight: 600; text-decoration: none;
            font-family: -apple-system, BlinkMacSystemFont, sans-serif;">
    Made with Frenzy
  </a>
</div>'''
        
        wordpress_shortcode = f'[frenzy_clip id="{clip_id}"]'
        
        notion_embed = f'{base_url}/embed/{clip_id}'
        
        return {
            "iframe": iframe_code,
            "html": html_code,
            "wordpress": wordpress_shortcode,
            "notion": notion_embed,
            "direct_link": f"{base_url}/clip/{clip_id}",
            "style": style_config
        }
    
    def generate_badge_code(self) -> Dict:
        """Generate 'Made with Frenzy' badge for websites"""
        base_url = "https://frenzyflow.app"
        
        return {
            "html": f'''<a href="{base_url}?ref=badge" target="_blank">
  <img src="{base_url}/static/images/made-with-frenzy-badge.png" 
       alt="Made with Frenzy" 
       style="height: 32px;">
</a>''',
            "markdown": f'[![Made with Frenzy]({base_url}/static/images/made-with-frenzy-badge.png)]({base_url}?ref=badge)',
            "bbcode": f'[url={base_url}?ref=badge][img]{base_url}/static/images/made-with-frenzy-badge.png[/img][/url]'
        }


class SocialProofService:
    """Handles automated social proof and content syndication"""
    
    def __init__(self, db=None):
        self.db = db
    
    def get_top_clips_for_sharing(self, limit: int = 5, timeframe_days: int = 7) -> List[Dict]:
        """Get top performing clips for social sharing"""
        if not self.db:
            return []
        
        try:
            from models import CommunityShowcase
            cutoff = datetime.utcnow() - timedelta(days=timeframe_days)
            
            top_clips = CommunityShowcase.query.filter(
                CommunityShowcase.created_at >= cutoff,
                CommunityShowcase.is_featured == True
            ).order_by(
                CommunityShowcase.view_count.desc()
            ).limit(limit).all()
            
            return [{
                "id": clip.id,
                "title": clip.title,
                "description": clip.description,
                "views": clip.view_count,
                "likes": clip.like_count if hasattr(clip, 'like_count') else 0,
                "thumbnail": clip.thumbnail_url,
                "url": f"https://frenzyflow.app/showcase/{clip.id}"
            } for clip in top_clips]
        except Exception as e:
            logger.error(f"Error getting top clips: {e}")
            return []
    
    def generate_social_post(self, clip_data: Dict, platform: str = "twitter") -> str:
        """Generate platform-specific social media post"""
        templates = {
            "twitter": f"""🔥 This week's viral moment on Frenzy:

"{clip_data.get('title', 'Amazing Clip')}"

👀 {clip_data.get('views', 0):,} views and counting

Create your own viral clips with AI ⚡
{clip_data.get('url', 'https://frenzyflow.app')}

#ContentCreator #VideoEditing #AI""",
            
            "linkedin": f"""📈 Content creators are going viral with AI-powered editing

One of our users just hit {clip_data.get('views', 0):,} views with this clip: "{clip_data.get('title', 'Amazing Content')}"

The secret? AI that finds the most engaging moments automatically.

Try Frenzy free: {clip_data.get('url', 'https://frenzyflow.app')}

#ContentMarketing #VideoMarketing #AITools #CreatorEconomy""",

            "instagram": f"""This creator went viral using AI 🤯

📊 {clip_data.get('views', 0):,} views
🎬 Made with Frenzy AI

The future of content creation is here.
Link in bio to try free ⚡

#viral #contentcreator #videoediting #ai #reels #tiktok #shorts"""
        }
        
        return templates.get(platform, templates["twitter"])
    
    def generate_testimonial_widget_data(self) -> List[Dict]:
        """Generate data for social proof ticker/widget"""
        return [
            {"text": "Just hit 1M views on my first Frenzy clip!", "author": "Creator", "platform": "TikTok"},
            {"text": "The AI found moments I would have missed", "author": "Podcaster", "platform": "YouTube"},
            {"text": "Saved 10+ hours/week on editing", "author": "Agency", "platform": "Instagram"},
            {"text": "Best caption styles I've ever used", "author": "Influencer", "platform": "Reels"},
            {"text": "Frenzy Mode is insane for music content", "author": "DJ", "platform": "TikTok"},
        ]


# Directory submission tracking
DIRECTORY_SUBMISSIONS = [
    {"name": "Product Hunt", "url": "https://producthunt.com", "status": "pending", "priority": "high"},
    {"name": "Futurepedia", "url": "https://futurepedia.io", "status": "pending", "priority": "high"},
    {"name": "There's An AI For That", "url": "https://theresanaiforthat.com", "status": "pending", "priority": "high"},
    {"name": "TopAI.tools", "url": "https://topai.tools", "status": "pending", "priority": "medium"},
    {"name": "AI Tool Hunt", "url": "https://aitoolhunt.com", "status": "pending", "priority": "medium"},
    {"name": "OpenTools", "url": "https://opentools.ai", "status": "pending", "priority": "medium"},
    {"name": "AlternativeTo", "url": "https://alternativeto.net", "status": "pending", "priority": "high"},
    {"name": "G2", "url": "https://g2.com", "status": "pending", "priority": "high"},
    {"name": "Capterra", "url": "https://capterra.com", "status": "pending", "priority": "medium"},
    {"name": "SaaSHub", "url": "https://saashub.com", "status": "pending", "priority": "medium"},
]
