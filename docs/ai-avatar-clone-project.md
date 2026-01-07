# AI Avatar Clone System
## Project Overview

Build an AI avatar system that allows users to:
1. Clone their appearance and voice
2. Generate talking head videos on-demand
3. Use best-in-class AI models (Sora, Veo, ElevenLabs voice)
4. Optionally stream live with their AI avatar
5. Simple architecture with minimal infrastructure

---

## Primary Approach: ElevenLabs All-in-One Platform

ElevenLabs launched **Image & Video (Beta)** in November 2025, integrating the best AI models into one platform. This dramatically simplifies our architecture.

### What ElevenLabs Provides

| Feature | Models/Tech | Quality |
|---------|-------------|---------|
| Video Generation | OpenAI Sora 2 Pro, Google Veo 3.1, Kling 2.5 | Best-in-class |
| Image Generation | Nanobanana, Flux Kontext, GPT Image | Production-ready |
| Voice Cloning | ElevenLabs native | Industry-leading |
| Lip-Sync | OmniHuman 1.5, Veed LipSync | Realistic |
| Music/SFX | ElevenMusic, Text-to-SFX | Professional |
| Studio Editor | Timeline, captions, collaboration | Full editing |

### Why This Approach

**Before (Complex):** 5+ separate tools, GPU workers, self-hosted ML
**Now (Simple):** Single API, ElevenLabs handles all compute

---

## System Architecture (Simplified)

```
┌─────────────────────────────────────────────────────────────────┐
│                         USER INTERFACE                          │
│                    (React + Tailwind Frontend)                  │
│  ┌─────────────────────────────────────────────────────────┐    │
│  │ Avatar Setup │ Voice Clone │ Video Generator │ Library  │    │
│  └─────────────────────────────────────────────────────────┘    │
└─────────────────────────────────────────────────────────────────┘
                                │
                                ▼
┌─────────────────────────────────────────────────────────────────┐
│                    FLASK API (Replit Backend)                   │
│  ┌─────────────┬─────────────┬─────────────┬─────────────────┐  │
│  │ User Mgmt   │ Voice API   │ Video API   │ Project Mgmt    │  │
│  └─────────────┴─────────────┴─────────────┴─────────────────┘  │
│  ┌─────────────────────────────────────────────────────────┐    │
│  │ Consent Verification │ Job Tracking │ Content Library   │    │
│  └─────────────────────────────────────────────────────────┘    │
└─────────────────────────────────────────────────────────────────┘
          │                     │                     │
          ▼                     ▼                     ▼
┌─────────────────┐  ┌─────────────────┐  ┌─────────────────────┐
│   PostgreSQL    │  │     Redis       │  │  Object Storage     │
│                 │  │                 │  │                     │
│ - Users         │  │ - Job Queue     │  │ - User assets       │
│ - Projects      │  │ - Session cache │  │ - Generated videos  │
│ - Voice clones  │  │                 │  │ - Reference images  │
│ - Videos        │  │                 │  │                     │
└─────────────────┘  └─────────────────┘  └─────────────────────┘
                                │
                    ElevenLabs API (handles all ML)
                                │
                                ▼
┌─────────────────────────────────────────────────────────────────┐
│                    ELEVENLABS PLATFORM                          │
│  ┌─────────────┬─────────────┬─────────────┬─────────────────┐  │
│  │ Sora 2 Pro  │ Voice Clone │ OmniHuman   │ Studio 3.0      │  │
│  │ Veo 3.1     │ v3 Model    │ Lip-Sync    │ Timeline        │  │
│  │ Kling 2.5   │ 70+ langs   │             │ Captions        │  │
│  └─────────────┴─────────────┴─────────────┴─────────────────┘  │
└─────────────────────────────────────────────────────────────────┘
```

---

## Technology Stack

### Backend (Replit)

| Component | Technology | Purpose |
|-----------|------------|---------|
| Backend API | Python Flask | Orchestration, user management |
| Database | PostgreSQL | User data, projects, tracking |
| Job Queue | Redis + RQ | Async job handling |
| Auth | Replit Auth | User authentication |
| Storage | Object Storage | User uploads, generated content |

### AI Services (ElevenLabs API)

| Feature | API Endpoint | Purpose |
|---------|--------------|---------|
| Voice Cloning | `/v1/voice-clones` | Create voice from audio sample |
| Text-to-Speech | `/v1/text-to-speech` | Generate speech with cloned voice |
| Video Generation | `/v1/video` | Sora/Veo/Kling video creation |
| Lip-Sync | `/v1/lip-sync` | OmniHuman facial animation |
| Image Generation | `/v1/image` | Reference images, thumbnails |

### Frontend

| Component | Technology |
|-----------|------------|
| Framework | React 18 |
| Styling | Tailwind CSS |
| State | React Query |
| Routing | React Router |

---

## Core Workflow

### 1. Voice Cloning
```
User uploads 30-60s audio → ElevenLabs API → Voice ID stored
```

### 2. Avatar Setup
```
User uploads reference photo → Stored for lip-sync → OmniHuman model
```

### 3. Video Generation
```
User enters script → Voice synthesis → Video generation → Lip-sync → Final video
```

### 4. Full Pipeline
```python
# Simplified workflow
def generate_avatar_video(user_id, script, voice_id, reference_image):
    # 1. Generate speech with cloned voice
    audio = elevenlabs.text_to_speech(
        text=script,
        voice_id=voice_id,
        model_id="eleven_v3"
    )
    
    # 2. Generate video with lip-sync
    video = elevenlabs.generate_video(
        audio=audio,
        reference_image=reference_image,
        model="omnihuman_1.5"
    )
    
    # 3. Store and return
    video_url = storage.upload(video)
    save_to_database(user_id, video_url)
    
    return video_url
```

---

## Database Schema

```sql
-- Users table
CREATE TABLE users (
    id SERIAL PRIMARY KEY,
    email VARCHAR(255) UNIQUE NOT NULL,
    elevenlabs_api_key_encrypted TEXT,
    consent_agreed_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT NOW()
);

-- Voice clones table
CREATE TABLE voice_clones (
    id SERIAL PRIMARY KEY,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    name VARCHAR(255),
    elevenlabs_voice_id VARCHAR(255),
    sample_audio_path VARCHAR(512),
    status VARCHAR(50) DEFAULT 'pending',
    created_at TIMESTAMP DEFAULT NOW()
);

-- Avatar profiles table
CREATE TABLE avatar_profiles (
    id SERIAL PRIMARY KEY,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    name VARCHAR(255),
    reference_image_path VARCHAR(512),
    voice_clone_id INTEGER REFERENCES voice_clones(id),
    created_at TIMESTAMP DEFAULT NOW()
);

-- Generated videos table
CREATE TABLE generated_videos (
    id SERIAL PRIMARY KEY,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    avatar_profile_id INTEGER REFERENCES avatar_profiles(id),
    input_script TEXT,
    video_model VARCHAR(50),
    output_path VARCHAR(512),
    duration_seconds FLOAT,
    elevenlabs_job_id VARCHAR(255),
    credits_used INTEGER,
    status VARCHAR(50) DEFAULT 'pending',
    error_message TEXT,
    created_at TIMESTAMP DEFAULT NOW()
);

-- Consent log table
CREATE TABLE consent_logs (
    id SERIAL PRIMARY KEY,
    user_id INTEGER REFERENCES users(id),
    consent_type VARCHAR(50),
    ip_address VARCHAR(45),
    agreed_at TIMESTAMP DEFAULT NOW()
);
```

---

## Build Phases

### Phase 1: Core Infrastructure (Week 1)
- [ ] Set up Replit project with Flask backend
- [ ] Configure PostgreSQL database
- [ ] Set up Redis for job queue
- [ ] Implement Replit Auth
- [ ] Set up object storage for uploads
- [ ] Integrate ElevenLabs API client

### Phase 2: Voice Cloning (Week 1-2)
- [ ] Build audio upload interface
- [ ] Implement consent verification flow
- [ ] Integrate ElevenLabs voice cloning API
- [ ] Store voice clone references
- [ ] Add voice preview/testing

### Phase 3: Avatar Setup (Week 2)
- [ ] Build reference image upload
- [ ] Create avatar profile management
- [ ] Link voice clones to avatar profiles
- [ ] Add avatar preview functionality

### Phase 4: Video Generation (Week 2-3)
- [ ] Build script input interface
- [ ] Integrate ElevenLabs video API (Sora/Veo/Kling options)
- [ ] Add lip-sync with OmniHuman
- [ ] Implement job tracking and progress
- [ ] Create video library with download

### Phase 5: Frontend Polish (Week 3-4)
- [ ] Dashboard with project management
- [ ] Generation wizard (step-by-step)
- [ ] Video library with preview
- [ ] Settings and preferences
- [ ] Usage tracking and credits display

---

## ElevenLabs API Integration

### Voice Cloning
```python
from elevenlabs import ElevenLabs

client = ElevenLabs(api_key="YOUR_API_KEY")

# Clone voice from audio file
voice = client.voices.clone(
    name="User Voice Clone",
    files=["sample.mp3"],
    description="Cloned voice for avatar"
)

voice_id = voice.voice_id  # Store this
```

### Text-to-Speech with Cloned Voice
```python
audio = client.text_to_speech.convert(
    voice_id=voice_id,
    text="Hello, this is my AI clone speaking.",
    model_id="eleven_v3",
    output_format="mp3_44100_128"
)
```

### Video Generation with Lip-Sync
```python
# Generate video from reference image + audio
video = client.video.generate(
    model="omnihuman_1.5",
    reference_image="path/to/photo.jpg",
    audio=audio,
    output_format="mp4"
)
```

### Streaming (Real-Time)
```python
from elevenlabs import stream

# Real-time streaming for live applications
audio_stream = client.text_to_speech.stream(
    voice_id=voice_id,
    text="Live streaming text...",
    model_id="eleven_v3"
)

stream(audio_stream)
```

---

## Cost Analysis

### ElevenLabs Pricing (Estimated)

| Model | Credits per Generation | Est. Cost |
|-------|----------------------|-----------|
| Sora 2 Pro (10s video) | 12,000 | ~$0.50 |
| Veo 3.1 (10s video) | 8,000 | ~$0.35 |
| Kling 2.5 (10s video) | 6,000 | ~$0.25 |
| Voice clone (initial) | 500 | ~$0.02 |
| Text-to-speech (1000 chars) | 200 | ~$0.01 |
| OmniHuman lip-sync | 4,000 | ~$0.15 |

### Monthly Plans

| Plan | Credits | Best For |
|------|---------|----------|
| Free | Limited | Testing |
| Starter | 30,000 | Light usage |
| Creator | 100,000 | Regular content |
| Pro | 500,000 | Heavy usage |

### Cost per Avatar Video (1 minute)
- Voice synthesis: ~$0.05
- Video generation (Veo 3.1): ~$2.00
- Lip-sync: ~$0.50
- **Total: ~$2.50-3.00 per minute**

---

## API Endpoints

```
Authentication:
POST   /api/auth/login
POST   /api/auth/logout
GET    /api/auth/user

Consent:
POST   /api/consent/agree
GET    /api/consent/status

Voice Clones:
GET    /api/voices                     - List voice clones
POST   /api/voices/upload              - Upload audio sample
POST   /api/voices/clone               - Start cloning
GET    /api/voices/{id}/preview        - Preview voice
DELETE /api/voices/{id}                - Delete voice

Avatar Profiles:
GET    /api/avatars                    - List avatar profiles
POST   /api/avatars                    - Create avatar profile
PUT    /api/avatars/{id}               - Update avatar
DELETE /api/avatars/{id}               - Delete avatar

Video Generation:
POST   /api/videos/generate            - Generate new video
GET    /api/videos                     - List generated videos
GET    /api/videos/{id}                - Get video details
GET    /api/videos/{id}/status         - Check generation status
GET    /api/videos/{id}/download       - Download video
DELETE /api/videos/{id}                - Delete video

Usage:
GET    /api/usage                      - Credits used/remaining
```

---

## Security & Compliance

### Consent Verification
- Required before voice cloning
- Required before avatar creation
- Logged with timestamp and IP

### Data Storage
- User uploads stored in encrypted object storage
- Voice clone IDs stored (not raw models - ElevenLabs hosts)
- Videos can be downloaded and deleted

### API Key Management
- User can bring their own ElevenLabs API key
- Or use shared API key with per-user tracking
- Keys stored encrypted in database

---

## Fallback: Self-Hosted Option

For users who want zero ongoing subscription costs, offer an alternative path:

| Component | Self-Hosted Alternative |
|-----------|------------------------|
| Voice Cloning | XTTS v2 (Coqui TTS) |
| Avatar/Video | Duix.Avatar |
| Lip-Sync | Wav2Lip |
| LLM | Ollama + Llama 3 |

**Trade-off:** More complex setup, needs GPU, lower quality

This can be Phase 6+ if there's demand.

---

## Comparison: ElevenLabs vs Self-Hosted

| Factor | ElevenLabs | Self-Hosted |
|--------|------------|-------------|
| Setup time | Hours | Days/Weeks |
| Quality | Best-in-class | Good |
| Cost model | Per-use credits | Upfront GPU |
| Maintenance | Zero | Ongoing |
| Data ownership | Cloud-hosted | Full control |
| Offline capable | No | Yes |
| Infrastructure | None needed | GPU server |

**Recommendation:** Start with ElevenLabs for MVP, add self-hosted option later if needed.

---

## Next Steps

1. **Create new Replit project** (separate from Frenzy Flow)
2. **Set up ElevenLabs account** and get API key
3. **Build Flask backend** with voice cloning integration
4. **Implement consent flow** (required for cloning)
5. **Add video generation** with lip-sync
6. **Build React frontend** for user interface
7. **Test end-to-end** voice clone → video generation

---

## References

- ElevenLabs Image & Video: https://elevenlabs.io/image-video
- ElevenLabs API Docs: https://elevenlabs.io/docs
- ElevenLabs Python SDK: https://github.com/elevenlabs/elevenlabs-python
- Studio 3.0: https://elevenlabs.io/blog/introducing-elevenlabs-image-and-video
