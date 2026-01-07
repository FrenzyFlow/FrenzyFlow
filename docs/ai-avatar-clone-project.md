# Self-Hosted AI Avatar Clone System
## Project Overview

Build a self-hosted AI avatar cloning system that allows users to:
1. Clone their appearance from video/photos
2. Clone their voice
3. Generate talking head videos on-demand
4. Own all model data locally (no ongoing SaaS subscriptions)
5. Future: Optionally stream live with their avatar (R&D phase)

---

## Architecture Approach: Control Plane + GPU Worker Split

**Critical Design Decision:** Replit cannot run SadTalker/Wav2Lip/Duix.Avatar effectively. The system must use a **control-plane/compute-worker split**:

- **Replit (Control Plane):** API server, database, user interface, job orchestration
- **External GPU Worker (Compute Plane):** RunPod/Vast.ai/Lambda for avatar training and video generation

```
┌─────────────────────────────────────────────────────────────────┐
│                    REPLIT (CONTROL PLANE)                       │
│  ┌─────────────────────────────────────────────────────────┐    │
│  │ Flask API │ PostgreSQL │ Redis │ React Frontend         │    │
│  └─────────────────────────────────────────────────────────┘    │
└─────────────────────────────────────────────────────────────────┘
                                │
                        Job Queue / API Calls
                                │
                                ▼
┌─────────────────────────────────────────────────────────────────┐
│              EXTERNAL GPU WORKER (COMPUTE PLANE)                │
│              (RunPod / Vast.ai / Lambda Labs)                   │
│  ┌─────────────────────────────────────────────────────────┐    │
│  │ Duix.Avatar │ XTTS Voice │ GFPGAN │ Model Storage       │    │
│  └─────────────────────────────────────────────────────────┘    │
└─────────────────────────────────────────────────────────────────┘
                                │
                        Secure Model Sync
                                │
                                ▼
┌─────────────────────────────────────────────────────────────────┐
│                    OBJECT STORAGE (S3/R2)                       │
│  ┌─────────────────────────────────────────────────────────┐    │
│  │ User Models (encrypted) │ Generated Videos │ Voice Data │    │
│  └─────────────────────────────────────────────────────────┘    │
└─────────────────────────────────────────────────────────────────┘
```

---

## Technology Stack (Revised)

### Control Plane (Replit)

| Component | Technology | Purpose |
|-----------|------------|---------|
| Backend API | Python Flask | Job orchestration, user management |
| Database | PostgreSQL | User data, job tracking, metadata |
| Job Queue | Redis + RQ | Queue GPU jobs to external workers |
| Frontend | React + Tailwind | User interface |
| Auth | Replit Auth | User authentication |
| Storage Proxy | Replit Object Storage | Cache/proxy for user assets |

### Compute Plane (External GPU)

| Component | Technology | Purpose |
|-----------|------------|---------|
| Avatar Engine | Duix.Avatar | All-in-one avatar training + generation |
| Voice Cloning | XTTS v2 (Coqui) | Self-hosted voice cloning (no subscription) |
| Voice Fallback | OpenVoice | Alternative open-source option |
| Face Enhancement | GFPGAN | Quality enhancement for generated videos |
| LLM (Optional) | Ollama + Llama 3 | Offline LLM for conversational features |

### Key Changes from Initial Plan:
1. **Removed redundancy:** Duix.Avatar handles what SadTalker+Wav2Lip did - no need for both
2. **Self-hosted voice by default:** XTTS replaces ElevenLabs as primary (ElevenLabs optional for quality)
3. **GPU offloaded:** All ML workloads run on external GPU, not Replit
4. **Offline LLM option:** Ollama for users who want zero cloud dependencies

---

## System Architecture (Detailed)

```
┌─────────────────────────────────────────────────────────────────┐
│                         USER INTERFACE                          │
│                    (React + Tailwind Frontend)                  │
│  ┌─────────────────────────────────────────────────────────┐    │
│  │ Avatar Manager │ Voice Manager │ Video Generator │ Library│   │
│  └─────────────────────────────────────────────────────────┘    │
└─────────────────────────────────────────────────────────────────┘
                                │
                                ▼
┌─────────────────────────────────────────────────────────────────┐
│                    FLASK API (CONTROL PLANE)                    │
│  ┌─────────────┬─────────────┬─────────────┬─────────────────┐  │
│  │ Avatar API  │ Voice API   │ Video API   │ GPU Worker API  │  │
│  └─────────────┴─────────────┴─────────────┴─────────────────┘  │
│  ┌─────────────────────────────────────────────────────────┐    │
│  │ Consent Verification │ Content Moderation │ Rate Limiting│   │
│  └─────────────────────────────────────────────────────────┘    │
└─────────────────────────────────────────────────────────────────┘
                                │
           ┌────────────────────┼────────────────────┐
           ▼                    ▼                    ▼
┌─────────────────┐  ┌─────────────────┐  ┌─────────────────────┐
│   PostgreSQL    │  │     Redis       │  │  Object Storage     │
│                 │  │                 │  │  (Encrypted)        │
│ - Users         │  │ - Job Queue     │  │ - Model files       │
│ - Avatars       │  │ - Session cache │  │ - Voice models      │
│ - Voices        │  │ - Rate limits   │  │ - Generated videos  │
│ - Videos        │  │                 │  │                     │
│ - GPU Jobs      │  │                 │  │                     │
│ - Consent logs  │  │                 │  │                     │
└─────────────────┘  └─────────────────┘  └─────────────────────┘
                                │
                    Secure API / Webhook
                                │
                                ▼
┌─────────────────────────────────────────────────────────────────┐
│                    GPU WORKER SERVICE                           │
│              (RunPod Serverless / Vast.ai Pod)                  │
│  ┌─────────────────────────────────────────────────────────┐    │
│  │ Worker API (FastAPI)                                     │    │
│  │ ├── POST /train-avatar     (input: video → model)       │    │
│  │ ├── POST /generate-video   (input: audio+model → video) │    │
│  │ ├── POST /clone-voice      (input: audio → voice model) │    │
│  │ └── GET  /health                                        │    │
│  └─────────────────────────────────────────────────────────┘    │
│  ┌─────────────────────────────────────────────────────────┐    │
│  │ Duix.Avatar │ XTTS │ GFPGAN │ FFmpeg                    │    │
│  └─────────────────────────────────────────────────────────┘    │
└─────────────────────────────────────────────────────────────────┘
```

---

## Database Schema (Enhanced)

```sql
-- Users table
CREATE TABLE users (
    id SERIAL PRIMARY KEY,
    email VARCHAR(255) UNIQUE NOT NULL,
    consent_agreed_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT NOW()
);

-- Avatar models table
CREATE TABLE avatars (
    id SERIAL PRIMARY KEY,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    name VARCHAR(255),
    model_path VARCHAR(512),
    model_checksum VARCHAR(64),
    model_size_bytes BIGINT,
    encrypted BOOLEAN DEFAULT TRUE,
    training_video_path VARCHAR(512),
    preview_image_path VARCHAR(512),
    status VARCHAR(50) DEFAULT 'pending',
    error_message TEXT,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

-- Voice clones table
CREATE TABLE voice_clones (
    id SERIAL PRIMARY KEY,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    name VARCHAR(255),
    provider VARCHAR(50) DEFAULT 'xtts',
    model_path VARCHAR(512),
    model_checksum VARCHAR(64),
    model_size_bytes BIGINT,
    encrypted BOOLEAN DEFAULT TRUE,
    sample_audio_path VARCHAR(512),
    status VARCHAR(50) DEFAULT 'pending',
    error_message TEXT,
    created_at TIMESTAMP DEFAULT NOW()
);

-- Generated videos table
CREATE TABLE generated_videos (
    id SERIAL PRIMARY KEY,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    avatar_id INTEGER REFERENCES avatars(id),
    voice_id INTEGER REFERENCES voice_clones(id),
    input_text TEXT,
    input_audio_path VARCHAR(512),
    output_path VARCHAR(512),
    output_checksum VARCHAR(64),
    output_size_bytes BIGINT,
    duration_seconds FLOAT,
    resolution VARCHAR(20),
    status VARCHAR(50) DEFAULT 'pending',
    error_message TEXT,
    created_at TIMESTAMP DEFAULT NOW()
);

-- GPU jobs table (for tracking external GPU work)
CREATE TABLE gpu_jobs (
    id SERIAL PRIMARY KEY,
    user_id INTEGER REFERENCES users(id),
    job_type VARCHAR(50) NOT NULL,
    external_job_id VARCHAR(255),
    worker_provider VARCHAR(50),
    payload JSONB,
    status VARCHAR(50) DEFAULT 'pending',
    result JSONB,
    error TEXT,
    gpu_seconds_used FLOAT,
    cost_usd DECIMAL(10,4),
    attempts INTEGER DEFAULT 0,
    max_attempts INTEGER DEFAULT 3,
    created_at TIMESTAMP DEFAULT NOW(),
    started_at TIMESTAMP,
    completed_at TIMESTAMP
);

-- Consent log table (legal requirement for voice/likeness cloning)
CREATE TABLE consent_logs (
    id SERIAL PRIMARY KEY,
    user_id INTEGER REFERENCES users(id),
    consent_type VARCHAR(50),
    ip_address VARCHAR(45),
    user_agent TEXT,
    consent_text TEXT,
    agreed_at TIMESTAMP DEFAULT NOW()
);

-- Streaming sessions table (for future live streaming)
CREATE TABLE streaming_sessions (
    id SERIAL PRIMARY KEY,
    user_id INTEGER REFERENCES users(id),
    avatar_id INTEGER REFERENCES avatars(id),
    voice_id INTEGER REFERENCES voice_clones(id),
    session_token VARCHAR(255) UNIQUE,
    status VARCHAR(50) DEFAULT 'active',
    started_at TIMESTAMP DEFAULT NOW(),
    ended_at TIMESTAMP,
    total_seconds FLOAT
);
```

---

## Build Phases (Revised Priority)

### Phase 1: Infrastructure + GPU Worker (Week 1-2)
**Priority: Highest - foundation must be solid before UI**

- [ ] Set up Replit project with Flask backend
- [ ] Configure PostgreSQL database with enhanced schema
- [ ] Set up Redis for job queue
- [ ] **Design GPU worker API contract**
- [ ] **Set up RunPod serverless template with Duix.Avatar**
- [ ] Implement secure model sync between worker and storage
- [ ] Add encrypted object storage for model files
- [ ] Implement job retry logic with exponential backoff
- [ ] Add observability/logging (structured logs)

### Phase 2: Avatar Training Pipeline (Week 2-3)
- [ ] Build video upload endpoint with validation
- [ ] Implement consent verification workflow
- [ ] Queue training jobs to GPU worker
- [ ] Handle webhook callbacks for job completion
- [ ] Store trained models in encrypted storage
- [ ] Add training progress tracking

### Phase 3: Voice Cloning (Week 3)
- [ ] Integrate XTTS v2 on GPU worker (self-hosted, no subscription)
- [ ] Build audio upload interface
- [ ] Implement voice training pipeline
- [ ] Store voice models with user
- [ ] Optional: Add ElevenLabs as premium fallback

### Phase 4: Video Generation (Week 4)
- [ ] Build text-to-video pipeline
- [ ] Connect voice synthesis + avatar model
- [ ] Implement quality enhancement (GFPGAN)
- [ ] Add video download/streaming
- [ ] Implement lifecycle policies for old videos

### Phase 5: Frontend (Week 5)
- [ ] Dashboard with avatar management
- [ ] Training/generation progress UI
- [ ] Video library with preview
- [ ] Settings and model management
- [ ] Consent and privacy controls

### Phase 6: Live Streaming (Future R&D)
**Deferred - requires significant GPU infrastructure**
- [ ] Research feasibility benchmarks
- [ ] Evaluate batch-mode vs true real-time
- [ ] Build prototype if benchmarks pass

---

## GPU Worker Service Design

### RunPod Serverless Template

```python
# worker/handler.py
import runpod
from duix_avatar import DuixAvatar
from xtts import XTTS
import boto3

def handler(event):
    job_type = event["input"]["job_type"]
    
    if job_type == "train_avatar":
        return train_avatar(event["input"])
    elif job_type == "generate_video":
        return generate_video(event["input"])
    elif job_type == "clone_voice":
        return clone_voice(event["input"])
    else:
        return {"error": f"Unknown job type: {job_type}"}

def train_avatar(input_data):
    video_url = input_data["video_url"]
    output_key = input_data["output_key"]
    
    avatar = DuixAvatar()
    model_path = avatar.train(video_url)
    
    upload_to_storage(model_path, output_key)
    return {"status": "complete", "model_key": output_key}

def generate_video(input_data):
    avatar_model_url = input_data["avatar_model_url"]
    audio_url = input_data["audio_url"]
    output_key = input_data["output_key"]
    
    avatar = DuixAvatar()
    avatar.load_model(avatar_model_url)
    video_path = avatar.generate(audio_url)
    
    upload_to_storage(video_path, output_key)
    return {"status": "complete", "video_key": output_key}

def clone_voice(input_data):
    audio_url = input_data["audio_url"]
    output_key = input_data["output_key"]
    
    xtts = XTTS()
    voice_model = xtts.clone(audio_url)
    
    upload_to_storage(voice_model, output_key)
    return {"status": "complete", "voice_key": output_key}

runpod.serverless.start({"handler": handler})
```

### API Contract: Control Plane ↔ GPU Worker

```yaml
# Train Avatar
POST /runsync
{
  "input": {
    "job_type": "train_avatar",
    "video_url": "https://storage.example.com/uploads/video.mp4",
    "output_key": "users/123/avatars/abc123/model.pth",
    "webhook_url": "https://app.example.com/api/webhooks/gpu-job"
  }
}

# Response (async via webhook)
{
  "id": "job-xyz",
  "status": "COMPLETED",
  "output": {
    "status": "complete",
    "model_key": "users/123/avatars/abc123/model.pth"
  }
}
```

---

## Security & Compliance

### Consent Verification (Required)
```python
def require_consent(user_id, consent_type):
    consent = ConsentLog.query.filter_by(
        user_id=user_id,
        consent_type=consent_type
    ).first()
    
    if not consent:
        raise ConsentRequiredError(
            f"User must agree to {consent_type} terms before proceeding"
        )
```

### Model Encryption at Rest
- All model files encrypted with AES-256 before storage
- Encryption keys stored in Replit Secrets (per-user)
- Decryption happens only on GPU worker during inference

### Content Moderation Hooks
- Pre-training video scan for inappropriate content
- Post-generation video scan before delivery
- Abuse detection for voice cloning requests

---

## Cost Analysis (Revised)

### GPU Worker Costs (RunPod Serverless)

| Operation | GPU Required | Time | Cost |
|-----------|--------------|------|------|
| Train avatar | RTX 3090 | ~10-20 min | $0.80-1.60 |
| Generate 1-min video | RTX 3090 | ~2-5 min | $0.16-0.40 |
| Clone voice (XTTS) | RTX 3090 | ~5 min | $0.40 |

### Storage Costs

| Item | Size | Monthly Cost |
|------|------|--------------|
| Avatar model | ~500MB | $0.01 |
| Voice model | ~100MB | $0.002 |
| Generated video (1 min) | ~50MB | $0.001 |

### Total Cost per User (Example)
- Train 1 avatar: $1.50
- Train 1 voice: $0.40
- Generate 10 videos: $2.00
- Storage (1 month): $0.05
- **Total initial setup: ~$4**
- **Per video after: ~$0.20**

---

## Risk Mitigation

| Risk | Mitigation |
|------|------------|
| GPU availability/cost spikes | Multi-provider support (RunPod + Vast.ai), spot instances |
| Pipeline fragility (ML models fail) | Retry logic, fallback models, graceful degradation |
| Legal issues (voice cloning) | Mandatory consent workflow, audit logs, terms of service |
| Live streaming infeasibility | Batch-first UX (generate clips, not real-time), defer streaming to R&D |
| Model storage costs | Lifecycle policies (auto-delete old videos), user storage limits |

---

## API Endpoints Summary

```
Authentication:
POST   /api/auth/login
POST   /api/auth/logout
GET    /api/auth/user

Consent:
POST   /api/consent/agree               - Record user consent
GET    /api/consent/status              - Check consent status

Avatars:
GET    /api/avatars                     - List user's avatars
POST   /api/avatars/upload              - Upload training video
POST   /api/avatars/{id}/train          - Start training (queues GPU job)
GET    /api/avatars/{id}/status         - Training status
DELETE /api/avatars/{id}                - Delete avatar + model

Voice Clones:
GET    /api/voices                      - List voice clones
POST   /api/voices/upload               - Upload voice sample
POST   /api/voices/{id}/clone           - Start cloning (queues GPU job)
DELETE /api/voices/{id}                 - Delete voice + model

Video Generation:
POST   /api/videos/generate             - Generate new video
GET    /api/videos                      - List generated videos
GET    /api/videos/{id}                 - Get video details
GET    /api/videos/{id}/download        - Download video
DELETE /api/videos/{id}                 - Delete video

GPU Jobs (Internal):
GET    /api/jobs/{id}/status            - Check GPU job status
POST   /api/webhooks/gpu-job            - Receive GPU job completion

Admin/Debug:
GET    /api/health                      - Health check
GET    /api/metrics                     - Usage metrics
```

---

## Next Steps

1. **Create new Replit project** for this system (separate from Frenzy Flow)
2. **Set up RunPod account** and create serverless template with Duix.Avatar + XTTS
3. **Build control plane API** with job queue and storage integration
4. **Implement consent workflow** before any training features
5. **Test end-to-end** avatar training → video generation pipeline
6. **Build frontend** once backend is proven
7. **Benchmark live streaming feasibility** in future R&D phase

---

## References

- Duix.Avatar: https://github.com/duixcom/Duix-Avatar
- XTTS (Coqui): https://github.com/coqui-ai/TTS
- RunPod Serverless: https://docs.runpod.io/serverless
- GFPGAN: https://github.com/TencentARC/GFPGAN
