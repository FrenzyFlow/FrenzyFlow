import os
import requests
import logging
from typing import List, Dict, Any, Optional
import json

logger = logging.getLogger(__name__)

class StockFootageService:
    """Service for searching and downloading stock footage from Pexels API."""
    
    def __init__(self):
        self.api_key = os.environ.get('PEXEL_API')
        self.base_url = "https://api.pexels.com"
        
    def search_videos(self, query: str, per_page: int = 5, orientation: str = "landscape") -> List[Dict[str, Any]]:
        """
        Search for stock videos on Pexels.
        
        Args:
            query: Search keywords (e.g., "startup team meeting", "technology innovation")
            per_page: Number of results to return (max 80)
            orientation: "landscape", "portrait", or "square"
            
        Returns:
            List of video results with download URLs
        """
        if not self.api_key:
            logger.error("PEXEL_API key not configured")
            return []
            
        try:
            headers = {"Authorization": self.api_key}
            params = {
                "query": query,
                "per_page": min(per_page, 80),
                "orientation": orientation
            }
            
            response = requests.get(
                f"{self.base_url}/videos/search",
                headers=headers,
                params=params,
                timeout=30
            )
            
            if response.status_code != 200:
                logger.error(f"Pexels API error: {response.status_code} - {response.text}")
                return []
                
            data = response.json()
            videos = data.get("videos", [])
            
            results = []
            for video in videos:
                video_files = video.get("video_files", [])
                best_file = self._get_best_quality_file(video_files)
                
                if best_file:
                    results.append({
                        "id": video.get("id"),
                        "url": video.get("url"),
                        "duration": video.get("duration"),
                        "width": best_file.get("width"),
                        "height": best_file.get("height"),
                        "download_url": best_file.get("link"),
                        "quality": best_file.get("quality"),
                        "file_type": best_file.get("file_type"),
                        "image": video.get("image"),
                    })
                    
            logger.info(f"Found {len(results)} stock videos for query: {query}")
            return results
            
        except Exception as e:
            logger.error(f"Stock footage search error: {e}")
            return []
    
    def _get_best_quality_file(self, video_files: List[Dict]) -> Optional[Dict]:
        """Get the best quality video file (prefer HD, not 4K to save bandwidth)."""
        if not video_files:
            return None
            
        quality_priority = ["hd", "sd", "hls"]
        
        for quality in quality_priority:
            for vf in video_files:
                if vf.get("quality") == quality and vf.get("file_type") == "video/mp4":
                    return vf
                    
        for vf in video_files:
            if vf.get("file_type") == "video/mp4":
                return vf
                
        return video_files[0] if video_files else None
    
    def download_video(self, download_url: str, output_path: str) -> bool:
        """
        Download a stock video to local path.
        
        Args:
            download_url: Direct download URL from Pexels
            output_path: Local file path to save video
            
        Returns:
            True if successful, False otherwise
        """
        try:
            response = requests.get(download_url, stream=True, timeout=120)
            
            if response.status_code != 200:
                logger.error(f"Download failed: {response.status_code}")
                return False
                
            os.makedirs(os.path.dirname(output_path), exist_ok=True)
            
            with open(output_path, 'wb') as f:
                for chunk in response.iter_content(chunk_size=8192):
                    f.write(chunk)
                    
            logger.info(f"Downloaded stock video to: {output_path}")
            return True
            
        except Exception as e:
            logger.error(f"Download error: {e}")
            return False
    
    def search_and_download(self, query: str, output_dir: str, 
                           max_videos: int = 3, min_duration: int = 3) -> List[Dict[str, Any]]:
        """
        Search for videos and download the best matches.
        
        Args:
            query: Search keywords
            output_dir: Directory to save downloaded videos
            max_videos: Maximum number of videos to download
            min_duration: Minimum video duration in seconds
            
        Returns:
            List of downloaded video info with local paths
        """
        videos = self.search_videos(query, per_page=10)
        
        videos = [v for v in videos if v.get("duration", 0) >= min_duration]
        
        downloaded = []
        for i, video in enumerate(videos[:max_videos]):
            filename = f"stock_{video['id']}.mp4"
            output_path = os.path.join(output_dir, filename)
            
            if self.download_video(video["download_url"], output_path):
                downloaded.append({
                    "path": output_path,
                    "filename": filename,
                    "duration": video["duration"],
                    "query": query,
                    "pexels_id": video["id"],
                    "width": video.get("width"),
                    "height": video.get("height")
                })
                
        return downloaded


def extract_broll_keywords(transcript: str, topic: str = None, max_keywords: int = 5) -> List[str]:
    """
    Extract semantic B-roll keywords from transcript using GPT.
    
    This extracts TOPIC keywords (what the video is ABOUT), not visual keywords
    (what you see on screen). For a podcast about startups, this returns
    ["startup team", "business meeting", "product development"] not ["microphone", "headphones"].
    
    Args:
        transcript: Video transcript text
        topic: Optional topic/title of the video
        max_keywords: Maximum number of keyword phrases to extract
        
    Returns:
        List of search-friendly keyword phrases for stock footage
    """
    from openai import OpenAI
    
    client = OpenAI(api_key=os.environ.get('OpenAI_API_Key'))
    
    topic_context = f"Video topic: {topic}\n\n" if topic else ""
    
    prompt = f"""Analyze this video transcript and extract {max_keywords} keyword phrases that describe what the video is ABOUT (the topic/subject matter), NOT what you see on screen.

{topic_context}Transcript excerpt:
{transcript[:3000]}

Return {max_keywords} short search-friendly phrases (2-4 words each) that would find relevant B-roll stock footage matching the video's TOPIC and MEANING.

For example:
- If the video discusses startups, return: "startup team meeting", "business innovation", "tech entrepreneur"
- If discussing travel, return: "airplane travel", "hotel lobby", "city exploration"
- If discussing cooking, return: "kitchen preparation", "fresh ingredients", "chef cooking"

Do NOT return phrases describing the physical setup (microphone, camera, studio, etc.)

Return ONLY a JSON array of strings, no explanation:
["phrase 1", "phrase 2", "phrase 3"]"""

    try:
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=200
        )
        
        content = response.choices[0].message.content.strip()
        
        if content.startswith("```"):
            content = content.split("```")[1]
            if content.startswith("json"):
                content = content[4:]
        content = content.strip()
        
        keywords = json.loads(content)
        
        if isinstance(keywords, list) and all(isinstance(k, str) for k in keywords):
            logger.info(f"Extracted B-roll keywords: {keywords}")
            return keywords[:max_keywords]
            
    except Exception as e:
        logger.error(f"Keyword extraction error: {e}")
        
    return []


stock_footage_service = StockFootageService()
