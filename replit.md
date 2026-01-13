# Frenzy - Go Viral with AI

## Overview
Frenzy is an AI-powered video clipping platform that transforms long-form content into viral social media clips (TikTok, YouTube Shorts, Instagram Reels). It features a glassmorphism UI, a universal video downloader, and an AI clip generator utilizing Whisper for transcription and GPT-4o for identifying viral moments. Key capabilities include natural language topic search, filler word removal, AI voiceovers via ElevenLabs, and direct video uploads. The platform's core ambition is to be a robust AI clip generation tool, with future plans for a StreamYard-style live studio.

## User Preferences
- Preferred communication style: Simple, everyday language
- UI Style: Bold, kinetic, premium design with cyan/pink gradients and glow effects
- Brand Name: **Frenzy**
- No fake data, mockups, or non-functioning features - all features must work
- **Frontend First**: Users are frontend-heavy. UI bugs degrade the product more than backend bugs.

## Frontend QA Checklist (MANDATORY before completing UI tasks)
Every UI change must pass these checks:

### Visual Verification
- [ ] Screenshot the component/page after changes
- [ ] Check spacing, padding, margins match design intent
- [ ] Verify colors match brand tokens (#00D4FF cyan, #FF0080 pink)
- [ ] Test at multiple viewport sizes (mobile 360px, tablet 768px, desktop 1440px)
- [ ] Confirm text is readable and not cut off

### Interaction States
- [ ] Test hover states on buttons/links
- [ ] Test focus states for keyboard navigation
- [ ] Test disabled states where applicable
- [ ] Verify click/tap targets are large enough (44px minimum)

### Functional Testing
- [ ] Click through the actual user flow
- [ ] Test error states and edge cases
- [ ] Verify loading states work correctly
- [ ] Test on slow connections (throttle network in devtools)

### Positioning & Layout
- [ ] Elements don't overlap or cover other controls
- [ ] Modals/popups/widgets don't block important UI
- [ ] Scroll behavior works as expected
- [ ] Fixed/absolute positioned elements stay in place

### Regression Check
- [ ] Adjacent features still work after changes
- [ ] No console errors related to the change
- [ ] Performance not degraded (no layout shifts)

## System Architecture
The platform uses a Flask REST API backend and a responsive HTML/CSS/JS frontend, designed with a premium "Frenzy" aesthetic.

### UI/UX Design
- **Primary Colors**: Cyan #00D4FF, Hot Pink #FF0080
- **Background**: Deep navy #0a0a14 with animated gradient orbs
- **Typography**: Space Grotesk (display), Inter (body)
- **Elements**: Glassmorphism panels, sidebar navigation, micro-animations, hover effects, and a responsive mobile-first design.

### Technical Implementations
**AI Clip Generation Pipeline (Opus/CapCut-style Multi-Stage):**
This pipeline has three layers:
1.  **Perception**: Audio/scene/filler detection and signal orchestration.
2.  **Understanding**: Semantic chunking, concept labeling, B-roll slot detection.
3.  **Decision**: Candidate generation, LBC-style classification, and a deterministic ranking formula based on virality factors.

**Key Features:**
-   **Smart Auto-Reframe**: Uses `MediaPipeFaceTracker` for accurate face detection and motion-aware cropping.
-   **Caption Style Templates**: 12 modern styles with ASS subtitle format support and word-by-word highlighting.
-   **Learned Ranking System**: Adapts clip scoring based on user feedback.
-   **Hook/Punchline Detection**: Identifies 7 hook and 7 punchline types with signal-based scoring.
-   **Virality Explainer**: Provides a grade system, factor breakdown, and recommendations.
-   **Automatic Footage Type Detection**: Classifies video content into 8 types.
-   **Rendering & Packaging**: Uses FFmpeg for trimming, aspect ratio conversion, subtitles, loudness normalization, and LLMs for titles/descriptions/hashtags.
-   **Frenzy Mode**: Beat-synced effects (zoom pulses, flash, color boost) using Librosa for audio analysis and FFmpeg for per-frame effects.
-   **Speed Control**: Pitch-preserved slow-motion and fast-forward.
-   **AI Background Music**: Integration with MusicGen/Replicate for 18 genres and 9 moods.
-   **Music Library**: User-specific library for downloaded audio tracks.
-   **Runway ML VFX System**: Hollywood-quality AI-powered video generation and effects via `RunwayService`:
    - **Supported Models**: Gen-4 Turbo ($0.05/sec), Gen-4 Aleph ($0.15/sec), Veo 3.1 ($0.40/sec)
    - **Prompt-Based Effects**: Natural language video generation and transformation
    - **Text-to-Video**: Generate new footage from text descriptions
    - **Image-to-Video**: Animate static images with AI
    - **Video Extension**: AI-generated scene continuation
    - Replaces deprecated FFmpeg-based VFX services (smart_vfx, anime_style, frenzy_effects)
-   **GPT-4 Vision Frame Analysis**: Scores visual engagement, quality, and dynamics for improved clip selection.
-   **Advanced Features**: Trend Awareness (GPT-4o), Content Moderation (GPT-4o Vision), Natural Language Topic Search, filler word removal, and virality scoring.
-   **Community Showcase**: Gallery for shared user content with metadata, likes, and filtering.
-   **Non-Destructive Editing System**: Canva-style `EditStackService` for managing parameterized edit operations with preview and rendering capabilities.
-   **AI Video Agent**: Integrates Claude (Anthropic) via tool calling for a conversational editing interface. Provides secure tools for FFmpeg execution, video analysis, preset application, file management, asset search, image overlays, audio translation, and subtitle generation. Features a two-pane UI with real-time progress streaming via Socket.IO.
-   **Stock Footage B-Roll System (Opus Clip-style)**: Topic-aware B-roll via `StockFootageService`:
    - **Semantic Keyword Extraction**: GPT analyzes transcript to extract topic keywords (not visual elements)
    - **Pexels API Integration**: Professional HD stock footage matching video topic
    - **Smart Cutaway Insert**: Full-screen B-roll replacement with audio ducking using FFmpeg concat filter
    - Example: Podcast about "venture studios" → keywords "venture studio model", "product development" → matching business/startup footage
-   **Generative AI Video Suite**: Additional generative capabilities via `GenerativeVideoService`:
    - **AI B-Roll Generation**: Text-to-video using Wan 2.2/2.5, Veo 3.1, Kling 2.1 via Replicate (for custom visuals)
    - **Background Removal/Replacement**: AI segmentation for green-screen or environment swap
    - **Lip Sync**: Wav2Lip integration to match lips to new audio (dubbing/translation)
    - **Face Swap**: VModel API for fast video face swap (~2min vs 4.5hrs) with Replicate fallback. Uses `VModelClient` with catbox.moe temp uploads
    - **Scene Extension**: Generate AI continuation at start/end of clips

### Cloud Storage (Cloudflare R2)
Scalable object storage with free egress for videos and clips:
-   **R2StorageService**: Upload, download, presigned URLs via boto3 S3-compatible API
-   **MediaAsset Model**: Tracks cloud-stored files with storage keys, URLs, and metadata
-   **Helper Utilities**: `persist_asset()`, `ensure_local_source()`, `get_download_url()` in `services/cloud_storage_helpers.py`
-   **Presigned Uploads**: `/api/upload/presigned` endpoint for direct browser-to-cloud uploads (bypasses server for large files)
-   **Hybrid Processing**: Local validation/processing → R2 storage → presigned URL delivery

Environment Variables:
- `R2_ACCOUNT_ID`: Cloudflare account ID
- `R2_ACCESS_KEY_ID`: R2 API access key
- `R2_SECRET_ACCESS_KEY`: R2 API secret key
- `R2_BUCKET_NAME`: R2 bucket name (default: frenzy-media)

### Video Ingestion System
Managed by `IngestManager` for filename sanitization, validation, preflight checks, retry mechanisms, and user-friendly error propagation.

### URL Download System
Universal video downloader supporting 1000+ platforms via yt-dlp:

**Download Sequence:**
1. User submits URL → `POST /api/download` creates Video record (status='pending') and DownloadJob
2. Background thread (`download_video_task`) starts with yt-dlp
3. Progress updates via SSE (`/api/jobs/<job_id>/events`) or polling (`/api/progress/<video_id>`)
4. Frontend shows real-time progress bar with speed/ETA via `startJobEventStream()`
5. On completion: Video status → 'ready', thumbnail generated, cache invalidated
6. `job.done` event triggers frontend `loadVideos(0, true)` to refresh video grid

**Real-time Updates:**
- SSE events: `job.progress`, `job.done`, `job.error`, `video.status`
- Cache invalidation on completion ensures immediate UI refresh
- Fallback polling every 1s if SSE unavailable

**Supported Platforms:** YouTube (with proxy), TikTok, Instagram, Twitter/X, Facebook, Reddit, Vimeo, Twitch, and 1000+ others via yt-dlp.

### Pipeline Recovery System
Ensures production-grade fault tolerance with atomic commits, checkpoint resume, orphan recovery, and auto-recovery on errors.

### System Design Choices
-   **Content Ownership Policy**: User content remains permanently available.
-   **QA Standard**: Strict pre/post-deployment checklists.
-   **Credit Model**: 1 credit = 1 minute of video processing.

### Security & Observability
-   **CSRF Protection**: Flask-SeaSurf enforces CSRF tokens on all POST/PUT/PATCH/DELETE requests. Frontend templates use `secureFetch()` or `apiFetch()` wrappers that automatically inject `X-CSRFToken` headers from the `_csrf_token` cookie. Only Stripe webhooks and error logging endpoints are exempt.
-   **Rate Limiting**: In-memory rate limiter.
-   **Correlation IDs**: `X-Correlation-ID` for tracing.
-   **Request Timing**: `X-Response-Time` header.
-   **Error Logging**: Frontend error logging with context.

### Elite Performance Modules
Includes caching, parallel rendering, deferred module loading, webhook retry, metrics collection, asset optimization, and optimized DB indexing.

### Frontend Performance
Features lazy image loading, prefetching, performance metrics, skeleton loading, and `Save-Data` detection.

### Progressive Web App (PWA)
Includes manifest, service worker for offline caching, mobile-first CSS, bottom navigation with haptic feedback, PWA install banner, offline page, and mobile optimizations.

### Payment Notification System
Utilizes email and in-app notifications for payment statuses, low credits, and subscription events, integrated with Stripe webhooks.

## External Dependencies

### Core Libraries
-   **yt-dlp**: Universal video downloading.
-   **OpenCV (cv2)**: Video processing, face detection.
-   **NumPy**: Numerical operations.
-   **OpenAI**: Whisper transcription, GPT-4o analysis and moderation.
-   **FFmpeg**: Audio extraction, video encoding, subtitle burning.

### Authentication
-   **Magic.link**: Passwordless authentication.
-   **Google OAuth**: Traditional OAuth login.
-   **Email/Password**: Standard authentication with bcrypt.
-   **Flask-Login**: Session management.

### Payments
-   **Stripe**: Credit card payments for subscriptions.
-   **$FRENZY Token (Solana)**: Native SPL token for subscription payments.
-   **Token Wallet System**: User deposit/withdrawal system integrated with Solana.
-   **Helius RPC Integration**: On-chain verification of Solana token deposits.

### Database
-   **PostgreSQL**: Stores metadata, analysis, clips, and user data via Flask-SQLAlchemy.
-   **Alembic/Flask-Migrate**: Production-ready database migrations.

### Service Modules
-   **ElevenLabs**: TTS, voice cloning.
-   **twitterapi.io**: X (Twitter) content capture.
-   **Resend/SendGrid**: Transactional email.
-   **Replicate API**: Generative video suite including:
    - Wan 2.2/2.5 (text-to-video, image-to-video)
    - Google Veo 3.1 (cinema-grade with audio)
    - Kling 2.1 (dynamics, lip-sync)
    - rembg (background removal)
    - Wav2Lip (lip sync)
    - Face swap models
-   **Solana Web3.js**: SPL token verification, wallet connections.