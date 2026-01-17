<p align="center">
  <img src="static/images/frenzy-logo-transparent.png" alt="Frenzy Logo" width="280"/>
</p>

<h1 align="center">Frenzy - Go Viral with AI</h1>

<p align="center">
  <strong>AI-powered video clipping platform that transforms long-form content into viral social media clips</strong>
</p>

<p align="center">
  TikTok • YouTube Shorts • Instagram Reels
</p>

<p align="center">
  <a href="https://frenzyflow.app">🌐 Live Demo</a> •
  <a href="#features">✨ Features</a> •
  <a href="#getting-started">🚀 Getting Started</a> •
  <a href="#frenzy-token">💎 $FRENZY Token</a>
</p>

---

## What is Frenzy?

Frenzy is a full-stack AI video clipping platform built for content creators, streamers, and marketers. Upload any long-form video and our AI identifies the most viral moments, generating clips optimized for short-form platforms.

**The Problem**: Creating viral short-form content from long videos is time-consuming. Creators spend hours scrubbing through footage to find the best moments.

**The Solution**: Frenzy uses GPT-4o to analyze transcripts, detect hooks and punchlines, score virality potential, and automatically generate clips with captions, music, and effects.

---

## Features

### Core AI Pipeline
- **Smart Transcription** - Whisper-powered transcription with speaker detection
- **Viral Moment Detection** - GPT-4o identifies hooks, punchlines, and engagement peaks
- **Virality Scoring** - Each clip gets a grade with detailed factor breakdown
- **Auto-Reframe** - MediaPipe face tracking for perfect 9:16 cropping
- **Natural Language Search** - Find clips by topic using plain English

### Video Effects & Editing
- **12 Caption Styles** - Word-by-word highlighting with modern templates
- **Frenzy Mode** - Beat-synced zoom pulses, flash effects, color boosts
- **AI Background Music** - 18 genres, 9 moods via MusicGen
- **Speed Control** - Pitch-preserved slow-mo and fast-forward
- **Filler Word Removal** - Automatic "um", "uh" detection and removal

### Generative AI Suite
- **Runway ML Integration** - Gen-4 Turbo, Gen-4 Aleph, Veo 3.1 for Hollywood-quality effects
- **AI B-Roll Generation** - Text-to-video for custom visuals
- **Stock Footage B-Roll** - Pexels integration for topic-aware cutaways
- **Face Swap** - VModel API integration
- **Lip Sync** - Wav2Lip for dubbing/translation
- **Background Removal** - AI segmentation for green-screen effects

### Platform Features
- **Universal Downloader** - 1000+ platforms via yt-dlp (YouTube, TikTok, Twitter, etc.)
- **AI Voiceovers** - ElevenLabs TTS and 70+ voices, plus voice cloning
- **Manual Clip Editor** - Full-featured editor with caption styling and export
- **Community Showcase** - Share and discover viral clips
- **Credit System** - Usage-based with subscription tiers

---

## Tech Stack

| Category | Technologies |
|----------|-------------|
| **Backend** | Python, Flask, PostgreSQL, Redis, RQ |
| **AI/ML** | OpenAI GPT-4o, Whisper, ElevenLabs, Runway ML, Replicate |
| **Video** | FFmpeg, OpenCV, MediaPipe, Librosa |
| **Storage** | Cloudflare R2 |
| **Auth** | Magic.link, Google OAuth, Email/Password |
| **Payments** | Stripe, Solana SPL Token |
| **Email** | Resend |

---

## Getting Started

See [OPEN_SOURCE_SETUP.md](OPEN_SOURCE_SETUP.md) for detailed setup instructions.

### Quick Start

```bash
# Clone the repo
git clone https://github.com/Jermaine-Anugwom/frenzyflow.git
cd frenzyflow

# Install dependencies
pip install -r requirements.txt

# Set up environment variables (copy and edit)
cp .env.example .env

# Run database migrations
flask db upgrade

# Start the app
python run.py
```

The app runs on port 5000.

---

## Subscription Tiers

| Plan | Price | Credits | Features |
|------|-------|---------|----------|
| **Free** | $0 | 60 min/mo | Basic clips, watermark |
| **Starter** | $15/mo | 150 min/mo | No watermark, all formats, AI voiceover |
| **Pro** | $29/mo | 500 min/mo | Priority processing, voice cloning |
| **Business** | $79/mo | 2000 min/mo | White-label, team seats, priority support |

*Pay with $FRENZY token for 20% discount on all paid plans*

---

## $FRENZY Token

<p align="center">
  <img src="https://img.shields.io/badge/COMING%20SOON-Solana-9945FF?style=for-the-badge&logo=solana" alt="Coming Soon on Solana"/>
</p>

The **$FRENZY** token is launching soon on Solana! Token holders will unlock:

| Benefit | Description |
|---------|-------------|
| 💳 **Pay with $FRENZY** | 20% discount on all subscriptions |
| 🗳️ **Governance** | Vote on new features and platform direction |
| 🎁 **Creator Rewards** | Earn tokens for viral content in the showcase |
| 📈 **Staking Benefits** | Stake for bonus credits and early feature access |

**Launch Platform**: BagsApp

*Follow [@FrenzyFlow](https://twitter.com/frenzyflow) for token launch announcements!*

---

## Project Structure

```
frenzy/
├── routes.py              # Flask API routes
├── models.py              # Database models (SQLAlchemy)
├── run.py                 # Application entry point
├── services/
│   ├── clip_generator.py  # AI clip generation pipeline
│   ├── generative_video_service.py  # Runway ML, Replicate
│   ├── runway_service.py  # Runway ML API
│   └── ...
├── templates/
│   ├── index.html         # Main dashboard
│   ├── editor.html        # Manual clip editor
│   └── ...
└── static/
    ├── images/            # Logos, assets
    └── ...
```

---

## Environment Variables

See [.env.example](.env.example) for the full list. Key variables:

- `DATABASE_URL` - PostgreSQL connection string
- `OPENAI_API_KEY` - For Whisper and GPT-4o
- `ELEVENLABS_API_KEY` - For AI voiceovers
- `STRIPE_SECRET_KEY` - For payments
- `R2_*` - Cloudflare R2 storage credentials
- `RUNWAY_API_KEY` - For generative video effects

---

## Contributing

Contributions welcome! Please read our contributing guidelines and submit PRs.

---

## License

MIT License - see [LICENSE](LICENSE) for details.

---

<p align="center">
  <strong>Frenzy</strong> - Turn long videos into viral clips, 10x faster than manual editing.
</p>

<p align="center">
  Built with 💜 by the Frenzy team
</p>
