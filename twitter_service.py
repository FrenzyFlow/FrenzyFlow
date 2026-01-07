import os
import requests
import json
from datetime import datetime

TWITTER_API_KEY = os.environ.get('TWITTER_API_KEY')
TWITTER_API_BASE = "https://api.twitterapi.io"

def get_headers():
    """Get API headers"""
    return {
        "X-API-Key": TWITTER_API_KEY,
        "Content-Type": "application/json"
    }

def get_user_info(username):
    """Get Twitter user profile info"""
    if not TWITTER_API_KEY:
        return {"error": "Twitter API key not configured. Add TWITTER_API_KEY to your secrets."}
    
    try:
        url = f"{TWITTER_API_BASE}/twitter/user/info"
        params = {"userName": username.replace("@", "")}
        response = requests.get(url, headers=get_headers(), params=params)
        
        if response.status_code == 200:
            return response.json()
        else:
            return {"error": f"API error: {response.status_code} - {response.text}"}
    except Exception as e:
        return {"error": str(e)}

def get_user_tweets(username, limit=20):
    """Get user's latest tweets"""
    if not TWITTER_API_KEY:
        return {"error": "Twitter API key not configured. Add TWITTER_API_KEY to your secrets."}
    
    try:
        url = f"{TWITTER_API_BASE}/twitter/user/last_tweets"
        params = {"userName": username.replace("@", "")}
        response = requests.get(url, headers=get_headers(), params=params)
        
        if response.status_code == 200:
            data = response.json()
            tweets = data.get("tweets", [])[:limit]
            
            processed_tweets = []
            for tweet in tweets:
                if tweet.get("type") == "tweet":
                    has_video = False
                    video_url = None
                    
                    if tweet.get("extendedEntities"):
                        media = tweet.get("extendedEntities", {}).get("media", [])
                        for m in media:
                            if m.get("type") == "video":
                                has_video = True
                                variants = m.get("videoInfo", {}).get("variants", [])
                                mp4_variants = [v for v in variants if v.get("contentType") == "video/mp4"]
                                if mp4_variants:
                                    video_url = max(mp4_variants, key=lambda x: x.get("bitrate", 0)).get("url")
                    
                    processed_tweets.append({
                        "id": tweet.get("id"),
                        "text": tweet.get("text"),
                        "url": tweet.get("url"),
                        "created_at": tweet.get("createdAt"),
                        "like_count": tweet.get("likeCount", 0),
                        "retweet_count": tweet.get("retweetCount", 0),
                        "reply_count": tweet.get("replyCount", 0),
                        "view_count": tweet.get("viewCount", 0),
                        "has_video": has_video,
                        "video_url": video_url,
                        "author": {
                            "username": tweet.get("author", {}).get("userName"),
                            "name": tweet.get("author", {}).get("name"),
                            "profile_picture": tweet.get("author", {}).get("profilePicture"),
                            "verified": tweet.get("author", {}).get("isBlueVerified", False)
                        }
                    })
            
            return {"tweets": processed_tweets, "count": len(processed_tweets)}
        else:
            return {"error": f"API error: {response.status_code} - {response.text}"}
    except Exception as e:
        return {"error": str(e)}

def search_tweets(query, query_type="Latest", limit=20):
    """Search for tweets"""
    if not TWITTER_API_KEY:
        return {"error": "Twitter API key not configured. Add TWITTER_API_KEY to your secrets."}
    
    try:
        url = f"{TWITTER_API_BASE}/twitter/tweet/advanced_search"
        params = {
            "query": query,
            "queryType": query_type
        }
        response = requests.get(url, headers=get_headers(), params=params)
        
        if response.status_code == 200:
            data = response.json()
            tweets = data.get("tweets", [])[:limit]
            
            processed = []
            for tweet in tweets:
                has_video = False
                video_url = None
                
                if tweet.get("extendedEntities"):
                    media = tweet.get("extendedEntities", {}).get("media", [])
                    for m in media:
                        if m.get("type") == "video":
                            has_video = True
                            variants = m.get("videoInfo", {}).get("variants", [])
                            mp4_variants = [v for v in variants if v.get("contentType") == "video/mp4"]
                            if mp4_variants:
                                video_url = max(mp4_variants, key=lambda x: x.get("bitrate", 0)).get("url")
                
                processed.append({
                    "id": tweet.get("id"),
                    "text": tweet.get("text"),
                    "url": tweet.get("url"),
                    "created_at": tweet.get("createdAt"),
                    "like_count": tweet.get("likeCount", 0),
                    "retweet_count": tweet.get("retweetCount", 0),
                    "view_count": tweet.get("viewCount", 0),
                    "has_video": has_video,
                    "video_url": video_url,
                    "author": {
                        "username": tweet.get("author", {}).get("userName"),
                        "name": tweet.get("author", {}).get("name"),
                        "profile_picture": tweet.get("author", {}).get("profilePicture")
                    }
                })
            
            return {"tweets": processed, "count": len(processed)}
        else:
            return {"error": f"API error: {response.status_code}"}
    except Exception as e:
        return {"error": str(e)}

def get_viral_tweets(username, min_likes=1000, limit=10):
    """Get a user's most viral tweets (high engagement)"""
    result = get_user_tweets(username, limit=50)
    
    if "error" in result:
        return result
    
    tweets = result.get("tweets", [])
    
    viral_tweets = sorted(
        [t for t in tweets if t.get("like_count", 0) >= min_likes or t.get("view_count", 0) >= 10000],
        key=lambda x: x.get("view_count", 0) + x.get("like_count", 0) * 10,
        reverse=True
    )[:limit]
    
    return {"tweets": viral_tweets, "count": len(viral_tweets)}

def get_video_tweets(username, limit=10):
    """Get tweets with videos from a user"""
    result = get_user_tweets(username, limit=50)
    
    if "error" in result:
        return result
    
    tweets = result.get("tweets", [])
    video_tweets = [t for t in tweets if t.get("has_video")][:limit]
    
    return {"tweets": video_tweets, "count": len(video_tweets)}
