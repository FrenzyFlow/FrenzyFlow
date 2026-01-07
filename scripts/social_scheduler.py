"""
Frenzy Social Proof Automation Scheduler
Automatically posts top-performing clips to social media platforms
"""

import os
import sys
import json
import logging
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from flask import Flask
from seo_service import SocialProofService

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def get_weekly_top_clips(db, limit=5):
    """Get the top performing clips from the past week"""
    from models import CommunityShowcase
    
    cutoff = datetime.utcnow() - timedelta(days=7)
    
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
        "views": clip.view_count or 0,
        "likes": getattr(clip, 'like_count', 0) or 0,
        "thumbnail": clip.thumbnail_url,
        "url": f"https://frenzyflow.app/showcase/{clip.id}"
    } for clip in top_clips]


def generate_weekly_digest(clips):
    """Generate a weekly digest email/post content"""
    if not clips:
        return None
    
    total_views = sum(c.get('views', 0) for c in clips)
    
    digest = f"""
Weekly Frenzy Digest

This week's viral hits on Frenzy:

"""
    for i, clip in enumerate(clips[:5], 1):
        digest += f"{i}. {clip['title']} - {clip['views']:,} views\n"
        digest += f"   {clip['url']}\n\n"
    
    digest += f"""
Total views this week: {total_views:,}

Create your own viral clips at https://frenzyflow.app
"""
    return digest


def generate_social_posts(clips, platform='twitter'):
    """Generate social media posts for top clips"""
    service = SocialProofService()
    posts = []
    
    for clip in clips[:3]:
        post = service.generate_social_post(clip, platform)
        posts.append({
            'clip': clip,
            'content': post,
            'platform': platform
        })
    
    return posts


def save_scheduled_posts(posts, output_file='scheduled_posts.json'):
    """Save generated posts to a file for manual review/posting"""
    output_path = os.path.join(os.path.dirname(__file__), output_file)
    
    data = {
        'generated_at': datetime.utcnow().isoformat(),
        'posts': posts
    }
    
    with open(output_path, 'w') as f:
        json.dump(data, f, indent=2, default=str)
    
    logger.info(f"Saved {len(posts)} scheduled posts to {output_path}")
    return output_path


def run_social_scheduler():
    """Main scheduler function - run this weekly via cron"""
    from app import app, db
    
    with app.app_context():
        logger.info("Starting social proof scheduler...")
        
        top_clips = get_weekly_top_clips(db, limit=5)
        
        if not top_clips:
            logger.info("No clips to promote this week")
            return
        
        logger.info(f"Found {len(top_clips)} top clips")
        
        all_posts = []
        
        twitter_posts = generate_social_posts(top_clips, 'twitter')
        all_posts.extend(twitter_posts)
        
        linkedin_posts = generate_social_posts(top_clips, 'linkedin')
        all_posts.extend(linkedin_posts)
        
        digest = generate_weekly_digest(top_clips)
        if digest:
            all_posts.append({
                'type': 'digest',
                'content': digest,
                'platform': 'email'
            })
        
        output_path = save_scheduled_posts(all_posts)
        
        logger.info(f"Generated {len(all_posts)} posts for review")
        logger.info(f"Review and post manually from: {output_path}")
        
        return all_posts


if __name__ == '__main__':
    run_social_scheduler()
