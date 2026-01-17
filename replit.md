# Frenzy - AI Video Clipping Platform

## Overview

Frenzy is a full-stack AI-powered video clipping platform that transforms long-form content into viral-ready clips for TikTok, YouTube Shorts, and Instagram Reels. The platform uses GPT-4o to analyze transcripts, detect viral moments, score content, and automatically generate clips with captions, music, and effects.

**Core value proposition**: Automate the time-consuming process of finding the best moments in long videos and formatting them for short-form social platforms.

## User Preferences

Preferred communication style: Simple, everyday language.

## System Architecture

### Backend Stack
- **Framework**: Python 3.11 + Flask with Jinja2 templating
- **Database**: PostgreSQL (via Neon) with SQLAlchemy ORM and Flask-Migrate
- **Caching**: Redis (via Upstash) for session data and rate limiting
- **Background Jobs**: RQ (Redis Queue) for async clip generation
- **Real-time**: Flask-SocketIO with Eventlet for WebSocket connections
- **Server**: Gunicorn with Eventlet workers for production

### Authentication System
Multi-provider authentication supporting:
- Email/password with optional 2FA (TOTP)
- Magic.link passwordless auth
- Google OAuth
- Wallet-based auth (Solana)

### Video Processing Pipeline
1. **Ingestion**: yt-dlp for URL downloads, direct file uploads
2. **Transcription**: Whisper-powered transcription with speaker detection
3. **Analysis**: GPT-4o identifies hooks, punchlines, viral moments
4. **Scoring**: AI-based virality grading with factor breakdown
5. **Rendering**: FFmpeg + OpenCV for clip generation with effects
6. **Face Tracking**: MediaPipe for auto-reframe to 9:16

### Credit System
- Users have credit limits based on subscription tier (free/starter/pro/business/enterprise)
- Credits consumed per minute of video processed
- Separate avatar minutes balance for live AI features
- Budget service provides pre-authorization and checkpoint billing

### Key Design Patterns
- **Kill Switches**: Environment-variable-based emergency controls (KILL_GENERATION, KILL_BILLING, etc.) that can disable features without code deploys
- **Feature Flags**: Tier-gated and beta feature rollout system
- **Rate Limiting**: In-memory and Redis-backed rate limiting for API protection
- **Pipeline Recovery**: Atomic commits, checkpoint resume, and orphan recovery for interrupted jobs
- **Lazy Loading**: Heavy modules (cv2, mediapipe) loaded on-demand to reduce startup time

### Live Studio Features
- Multi-destination RTMP streaming (YouTube, Twitch, etc.)
- Scene management with layout presets
- AI avatar agents with RAG-based conversation
- Real-time captions and overlays

## External Dependencies

### AI Services
- **OpenAI GPT-4o**: Transcript analysis, viral moment detection, content generation
- **ElevenLabs**: Text-to-speech, voice cloning, sound effects
- **Replicate**: Wan 2.2 Animate for avatar animation

### Payment & Auth
- **Stripe**: Subscription billing, payment processing
- **Magic.link**: Passwordless authentication
- **Google OAuth**: Social login

### Infrastructure
- **PostgreSQL (Neon)**: Primary database
- **Redis (Upstash)**: Caching, job queue, rate limiting
- **Helius**: Solana RPC for on-chain verification
- **Resend**: Transactional email delivery

### Media Processing
- **FFmpeg**: Video encoding, clip rendering, format conversion
- **OpenCV**: Frame extraction, image processing
- **MediaPipe**: Face detection and tracking for auto-reframe
- **yt-dlp**: Video downloading from 1,800+ sites

### Environment Variables Required
The application expects these key environment variables:
- `DATABASE_URL`: PostgreSQL connection string
- `REDIS_URL`: Redis connection for caching and queues
- `SESSION_SECRET`: Flask session encryption key
- `OPENAI_API_KEY`: For GPT-4o access
- `STRIPE_SECRET_KEY`, `STRIPE_PUBLISHABLE_KEY`: Payment processing
- `MAGIC_SECRET_KEY`, `MAGIC_PUBLISHABLE_KEY`: Passwordless auth
- `ELEVENS_LAB_API_KEY`: Voice synthesis
- `REPLICATE_API_TOKEN`: Avatar animation
- `HELIUS_API_KEY`: Solana RPC access