#!/usr/bin/env python3
"""
Frenzy X (Twitter) Capture Bot
Monitors and captures viral content from X for processing
"""

import os
import sys
import json
import time
import logging
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

class XCaptureBot:
    def __init__(self):
        self.watched_accounts = []
        self.captured_tweets = set()
        self.capture_queue = []
    
    def add_account(self, username, min_engagement=1000, content_type='videos'):
        """Add an X account to watch for viral content"""
        account = {
            'username': username,
            'min_engagement': min_engagement,
            'content_type': content_type,
            'added_at': datetime.utcnow().isoformat()
        }
        self.watched_accounts.append(account)
        logger.info(f"Added @{username} to watch list (min engagement: {min_engagement})")
        return account
    
    def check_account(self, account):
        """Check an account for new viral content"""
        from twitter_service import get_user_videos, get_viral_tweets
        
        username = account['username']
        min_engagement = account['min_engagement']
        content_type = account['content_type']
        
        try:
            if content_type == 'videos':
                result = get_user_videos(username, limit=10)
            else:
                result = get_viral_tweets(username, limit=10)
            
            if result.get('error'):
                logger.error(f"Error checking @{username}: {result['error']}")
                return []
            
            tweets = result.get('tweets', [])
            new_captures = []
            
            for tweet in tweets:
                tweet_id = tweet.get('id')
                if tweet_id in self.captured_tweets:
                    continue
                
                engagement = (
                    tweet.get('likeCount', 0) +
                    tweet.get('retweetCount', 0) * 2 +
                    tweet.get('replyCount', 0)
                )
                
                if engagement >= min_engagement:
                    capture = {
                        'tweet_id': tweet_id,
                        'username': username,
                        'text': tweet.get('text', '')[:200],
                        'engagement': engagement,
                        'media_url': tweet.get('media', [{}])[0].get('url') if tweet.get('media') else None,
                        'captured_at': datetime.utcnow().isoformat()
                    }
                    
                    new_captures.append(capture)
                    self.captured_tweets.add(tweet_id)
                    self.capture_queue.append(capture)
                    logger.info(f"Captured viral tweet from @{username}: {engagement} engagement")
            
            return new_captures
        
        except Exception as e:
            logger.error(f"Failed to check @{username}: {e}")
            return []
    
    def process_captures(self):
        """Process captured content for clip generation"""
        from twitter_service import capture_tweet_video
        
        processed = []
        
        for capture in self.capture_queue:
            tweet_id = capture['tweet_id']
            media_url = capture.get('media_url')
            
            if not media_url:
                logger.warning(f"No media URL for tweet {tweet_id}")
                continue
            
            try:
                result = capture_tweet_video(media_url, tweet_id)
                
                if result.get('success'):
                    capture['video_path'] = result.get('file_path')
                    capture['status'] = 'downloaded'
                    processed.append(capture)
                    logger.info(f"Downloaded video for tweet {tweet_id}")
                else:
                    capture['status'] = 'failed'
                    capture['error'] = result.get('error')
            
            except Exception as e:
                capture['status'] = 'failed'
                capture['error'] = str(e)
                logger.error(f"Failed to capture tweet {tweet_id}: {e}")
        
        self.capture_queue = [c for c in self.capture_queue if c.get('status') != 'downloaded']
        
        return processed
    
    def run_bot(self, check_interval=300):
        """Run the capture bot loop"""
        logger.info("Starting Frenzy X Capture Bot")
        logger.info(f"Watching {len(self.watched_accounts)} accounts")
        logger.info(f"Check interval: {check_interval} seconds")
        
        while True:
            for account in self.watched_accounts:
                self.check_account(account)
            
            if self.capture_queue:
                self.process_captures()
            
            time.sleep(check_interval)
    
    def save_state(self, filepath='x_capture_state.json'):
        """Save bot state to file"""
        state = {
            'watched_accounts': self.watched_accounts,
            'captured_tweets': list(self.captured_tweets),
            'capture_queue': self.capture_queue,
            'saved_at': datetime.utcnow().isoformat()
        }
        with open(filepath, 'w') as f:
            json.dump(state, f, indent=2)
    
    def load_state(self, filepath='x_capture_state.json'):
        """Load bot state from file"""
        if os.path.exists(filepath):
            with open(filepath, 'r') as f:
                state = json.load(f)
                self.watched_accounts = state.get('watched_accounts', [])
                self.captured_tweets = set(state.get('captured_tweets', []))
                self.capture_queue = state.get('capture_queue', [])
                logger.info(f"Loaded state: {len(self.watched_accounts)} accounts, {len(self.captured_tweets)} tweets")


if __name__ == '__main__':
    bot = XCaptureBot()
    bot.load_state()
    
    if not bot.watched_accounts:
        bot.add_account('WhistlinDiesel', min_engagement=5000)
        bot.add_account('MrBeast', min_engagement=10000)
        bot.add_account('LoganPaul', min_engagement=5000)
    
    try:
        bot.run_bot()
    except KeyboardInterrupt:
        logger.info("Bot stopped")
        bot.save_state()
