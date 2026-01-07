# Frenzy - Go Viral with AI + Live Studio

Frenzy is an AI-powered video clipping platform that transforms long-form content into viral-ready clips for TikTok, YouTube Shorts, and Instagram Reels. Features a premium glassmorphism UI, universal video downloader, AI clip generator, and Live Studio for streaming.

**Web3 Ready**: Coming soon - pay with $FRENZY token on Solana or traditional credit cards via Stripe. Magic.link powered authentication for seamless Web2/Web3 onboarding.

## Quick Start

1. Open the app in your browser
2. Sign up or log in
3. **Dashboard**: Upload videos or paste URLs to generate viral clips
4. **Live Studio**: Record and stream with real-time AI clip detection

## Features

### AI Clip Generator
- **Universal Video Downloader**: 1,800+ platforms via yt-dlp (YouTube, Twitter, TikTok, Instagram, etc.)
- **Direct Video Upload**: Upload your own videos (up to 10GB)
- **Whisper Transcription**: Accurate speech-to-text in 20+ languages
- **GPT-4o Viral Detection**: AI finds the most engaging moments
- **Animated Captions**: Word-by-word styled captions
- **Multi-Format Export**: 9:16 (Shorts), 16:9 (YouTube), 1:1 (Instagram)
- **Face-Tracking Reframe**: Smart cropping for vertical formats
- **Filler Word Removal**: Cleaner, tighter clips

### Live Studio (Coming Soon)
StreamYard-style live streaming with:
- **WebRTC Capture**: Camera and screen sharing
- **Local Recording**: High-quality recording to browser
- **AI Clip Detection**: Automatic "hype moment" detection
- **Session Management**: Create, start, end sessions with credit tracking
- **Clip Markers**: Tag exciting moments during recording
- **Real-time Credits**: Per-minute burn rate with warning banners

### AI Voice Studio
- **70+ AI Voices**: ElevenLabs integration
- **Voice Cloning**: Clone your own voice
- **Voiceover Generation**: Add AI narration to clips

### Dashboard Features
- **Video Library**: Manage all uploaded/downloaded videos
- **Clips Gallery**: Browse and edit generated clips
- **Analytics**: Track usage and performance
- **Credit System**: Usage-based with subscription tiers

## Subscription Tiers

| Plan | Price (Stripe) | Price ($FRENZY) | Credits | Features |
|------|----------------|-----------------|---------|----------|
| Free | $0 | Free | 60 min/mo | Basic clips, watermark, 9:16 only |
| Starter | $15/mo | 20% off | 150 min/mo | No watermark, all aspect ratios, AI voiceover |
| Pro | $29/mo | 20% off | 500 min/mo | Priority processing, voice cloning, 2 team seats |
| Business | $79/mo | 20% off | 2000 min/mo | 10 team seats, white-label exports, priority support |

*Coming soon: Pay with $FRENZY token on Solana for 20% discount on all paid plans*

## Tech Stack

- **Backend**: Flask, Python 3.11
- **Database**: PostgreSQL (Neon)
- **AI**: OpenAI Whisper, GPT-4o, ElevenLabs
- **Video Processing**: FFmpeg, OpenCV
- **Authentication**: Magic.link (passwordless email), Google OAuth, Email/Password
- **Payments**: Stripe ($FRENZY Token on Solana coming soon)
- **Email**: Resend
- **Web3** (Roadmap): Solana Web3.js for wallet connections and token payments

## Project Structure

```
frenzy/
├── routes.py              # Flask API routes
├── models.py              # Database models (SQLAlchemy)
├── session_service.py     # Live Studio session management
├── budget_service.py      # Credit burn service
├── stream_nodes.py        # Stream graph node definitions
├── clip_generator.py      # AI clip generation pipeline
├── templates/
│   ├── index.html         # Main dashboard + landing page
│   ├── live_studio.html   # Live Studio interface
│   ├── editor.html        # Clip editor
│   └── ...
├── static/
│   ├── demo-videos/       # Optimized landing page videos
│   └── ...
└── run.py                 # Application entry point
```

## Live Studio Architecture

**Session Lifecycle:**
1. `POST /api/sessions` - Create draft session
2. `POST /api/sessions/<id>/start` - Start recording (draft → running)
3. `POST /api/sessions/<id>/heartbeat` - Credit burn + health (every 60s)
4. `POST /api/sessions/<id>/markers` - Create clip markers
5. `POST /api/sessions/<id>/end` - End session (running → ended)

**Credit Burn Formula (per minute):**
```
burn = 1.0 (base) + captions(0.5) + multistream(0.2/dest) + ring_buffer(0.3) + recording(0.1)
```

## Recent Updates

### December 2025
- **Release Gates Complete**: All UI/UX, Frontend, Backend, and Security gates passed
- **Rate Limiting**: Protects sensitive API endpoints from abuse (429 + Retry-After)
- **Correlation IDs**: X-Correlation-ID header for request tracing
- **Accessibility**: Skip links, focus indicators, reduced motion support
- **Error Handling**: Global error boundary with backend logging
- **Live Studio**: Architecture designed for full session management with credit tracking
- **Payment Notifications**: Email alerts and in-app banners for billing events
- **Video Optimization**: Landing page videos trimmed to 15-second loops
- **Poster Images**: Instant visual display while videos load
- **Performance**: 40% reduction in landing page video payload

## Documentation

All release documentation is available in the `docs/` folder:

| Document | Purpose |
|----------|---------|
| `RELEASE_GATES.md` | Complete release gate checklist and status |
| `SECURITY.md` | Threat model, security controls, incident response |
| `RUNBOOK.md` | Operational procedures, troubleshooting, monitoring |
| `RELEASE_CHECKLIST.md` | Pre-release verification and deployment steps |
| `DEPLOYMENT.md` | Deployment configuration and scaling |
| `ACCESSIBILITY.md` | WCAG compliance and accessibility guidelines |
| `FEATURE_FLAGS.md` | Feature flag configuration and rollout strategy |

## Development

```bash
# Run the application
python run.py

# The app runs on port 5000
# Access at: https://your-repl-url.replit.dev
```

## Environment Variables

Required secrets (configured in Replit):
- `DATABASE_URL` - PostgreSQL connection string
- `REPLICATE_API_TOKEN` - For avatar animation
- OpenAI, Stripe, Resend keys (via Replit integrations)

## License

Proprietary - All rights reserved.

---

**Frenzy** - Turn long videos into viral clips, 10x faster than manual editing.
