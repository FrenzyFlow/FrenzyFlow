import os
import sys
from yt_dlp import YoutubeDL
from video_analyzer import analyze_video, analyze_directory


def download_twitter_video(url, output_dir="downloads"):
    """Download a video from Twitter or other supported platforms."""
    if not os.path.exists(output_dir):
        os.makedirs(output_dir)

    ydl_opts = {
        'outtmpl': f'{output_dir}/%(title)s.%(ext)s',
        'quiet': False,
        'noplaylist': True,
        'merge_output_format': 'mp4',
    }

    try:
        with YoutubeDL(ydl_opts) as ydl:
            print(f"📥 Downloading video from: {url}")
            info = ydl.extract_info(url, download=True)
            filename = ydl.prepare_filename(info)
            print(f"✅ Download complete: {filename}")
            return filename
    except Exception as e:
        print(f"❌ Failed to download: {e}")
        return None


def print_usage():
    """Print usage instructions."""
    print("\n" + "="*60)
    print("🎥 Universal Video Downloader & Analyzer")
    print("   Supports 1,800+ websites via yt-dlp")
    print("="*60)
    print("\nUsage:")
    print("  python main.py download <url>           - Download a video")
    print("  python main.py analyze <video_file>     - Analyze a specific video")
    print("  python main.py analyze-all              - Analyze all downloaded videos")
    print("\nExamples:")
    print("  python main.py download https://twitter.com/user/status/123")
    print("  python main.py analyze downloads/video.mp4")
    print("  python main.py analyze-all")
    print("="*60 + "\n")


def main():
    """Main entry point for the application."""
    if len(sys.argv) < 2:
        print_usage()
        sys.exit(1)
    
    command = sys.argv[1].lower()
    
    if command == "download":
        if len(sys.argv) < 3:
            print("❌ Error: Please provide a URL to download")
            print("Usage: python main.py download <url>")
            sys.exit(1)
        
        url = sys.argv[2]
        output_dir = sys.argv[3] if len(sys.argv) > 3 else "downloads"
        
        print("\n🎬 Starting download...\n")
        downloaded_file = download_twitter_video(url, output_dir)
        
        if downloaded_file:
            print("\n✅ Download successful!")
            print(f"📁 File saved: {downloaded_file}")
            
            # Ask if user wants to analyze
            print("\n💡 Tip: You can analyze this video with:")
            print(f"   python main.py analyze \"{downloaded_file}\"")
    
    elif command == "analyze":
        if len(sys.argv) < 3:
            print("❌ Error: Please provide a video file to analyze")
            print("Usage: python main.py analyze <video_file>")
            sys.exit(1)
        
        video_file = sys.argv[2]
        analyze_video(video_file, extract_frames=True, num_frames=10)
    
    elif command == "analyze-all":
        download_dir = sys.argv[2] if len(sys.argv) > 2 else "downloads"
        print(f"\n🔍 Analyzing all videos in '{download_dir}' directory...\n")
        analyze_directory(download_dir, extract_frames=True)
    
    elif command in ["help", "--help", "-h"]:
        print_usage()
    
    else:
        print(f"❌ Unknown command: {command}")
        print_usage()
        sys.exit(1)


if __name__ == "__main__":
    main()
