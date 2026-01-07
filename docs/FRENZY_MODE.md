# Frenzy Mode - AI-Powered Video Effects

## What is Frenzy Mode?

Frenzy Mode is a suite of AI-powered effects that transform ordinary clips into viral-ready content. It includes beat-synced visual effects, speed controls, AI-generated background music, and anime-style filters.

## Features Overview

| Feature | Description | Availability |
|---------|-------------|--------------|
| **Beat Effects** | Zoom pulses on beats, flash on drops, color boost | Paid tiers only |
| **Speed Control** | Slow-motion (0.25x) to fast-forward (4x) | All users |
| **AI Music** | Generate background music matching your clip's mood | Paid tiers only |
| **Anime Style** | Transform clips into cartoon/anime aesthetic | Paid tiers only |

---

## User Flow

### Step 1: Generate Clips
1. Upload a video or paste a YouTube/social media URL
2. Click "Generate Clips" to let AI find the best moments
3. Wait for processing (1 credit per minute of video)

### Step 2: Open the Clip Editor
1. Go to your Videos page
2. Click on a video to see its clips
3. Click "Edit" on any clip to open the editor

### Step 3: Apply Frenzy Effects
The editor sidebar has 4 effect panels:

#### Frenzy Mode (Beat Effects)
- **What it does**: Analyzes your clip's audio to detect beats, bass drops, and energy peaks
- **Effects applied**:
  - Zoom pulses (1.05x) synced to each beat
  - Flash effects on bass drops
  - Color/saturation boost during high-energy moments
- **How to use**: Click "Apply Frenzy Mode" button
- **Processing time**: 10-30 seconds depending on clip length

#### Speed Control
- **Options**: 0.25x, 0.5x, 0.75x, 1.5x, 2x, 3x, 4x
- **What it does**: Changes playback speed while preserving audio pitch
- **How to use**: Select speed from dropdown, click "Apply Speed Change"
- **Processing time**: 5-15 seconds

#### AI Background Music
- **Moods**: Auto-detect, Energetic, Calm, Dramatic, Upbeat
- **Genres**: Electronic, Acoustic, Orchestral, Lo-Fi, Rock
- **Volume**: 20% to 50% (mixed beneath original audio)
- **How to use**: Select mood/genre, click "Generate & Add Music"
- **Processing time**: 30-60 seconds (AI generation via MusicGen)

#### Anime Style
- **Styles**:
  - Hayao Miyazaki (Studio Ghibli look)
  - Makoto Shinkai (Your Name aesthetic)
  - Paprika (Surreal/dreamlike)
  - Arcane (Painterly game style)
- **Quick Mode**: Instant FFmpeg filter (fast but basic)
- **AI Mode**: Frame-by-frame processing (slower, higher quality, 30s max)
- **How to use**: Select style, toggle quick mode, click "Apply Anime Style"
- **Processing time**: Quick mode: 5-10s, AI mode: 1-3 minutes

---

## Technical Details

### Beat Detection (Librosa)
- Extracts audio from video
- Analyzes tempo (BPM), beat positions, spectral features
- Detects bass drops via low-frequency energy spikes
- Classifies mood based on tempo and energy

### FFmpeg Effects Pipeline
- Centered zoom crop preserves aspect ratio
- Flash overlay with fade timing
- Color boost via saturation filter
- Speed change via atempo filter chaining (preserves pitch)

### AI Music Generation (Meta MusicGen)
- Generates 8-30 second instrumental tracks
- Mood-specific prompts for consistent results
- Audio normalized to -20 LUFS before mixing
- Mixed beneath original audio at user-selected volume

### Anime Style Transfer (AnimeGANv2)
- Frame extraction at 10 FPS
- Per-frame style transfer via Replicate API
- Video reassembly with original audio
- Quick mode uses FFmpeg edge detection + color quantization

---

## API Endpoints

### POST /api/clips/{id}/frenzy-mode
Apply beat-synced effects to a clip.

**Request Body:**
```json
{
  "intensity": 0.7  // Optional, 0.0-1.0, default 0.7
}
```

### POST /api/clips/{id}/speed
Change clip playback speed.

**Request Body:**
```json
{
  "speed": 2.0  // 0.25 to 4.0
}
```

### POST /api/clips/{id}/ai-music
Generate and add background music.

**Request Body:**
```json
{
  "mood": "energetic",  // auto, energetic, calm, dramatic, upbeat
  "genre": "electronic", // Optional: electronic, acoustic, orchestral, lofi, rock
  "volume": 0.3  // 0.1 to 0.5
}
```

### POST /api/clips/{id}/anime-style
Apply anime/cartoon style filter.

**Request Body:**
```json
{
  "style": "hayao",  // hayao, shinkai, paprika, arcane
  "quick": true  // true for FFmpeg, false for AI processing
}
```

---

## Pricing & Credits

- **Frenzy Mode effects**: Included with paid subscription (no extra credits)
- **Speed Control**: Free for all users
- **AI Music**: Uses Replicate API (included in subscription)
- **Anime Style AI**: Uses Replicate API (included in subscription)

---

## Troubleshooting

### Effects not applying
- Ensure clip file exists and is accessible
- Check you're on a paid subscription tier
- Try refreshing the page and re-editing

### AI Music fails
- Verify REPLICATE_API_TOKEN is set
- Check clip has audio track
- Try a different mood/genre combination

### Anime Style slow
- AI mode processes each frame individually
- Use Quick Mode for instant results
- AI mode limited to 30 seconds max

### Beat detection inaccurate
- Works best with clear rhythmic audio
- Speech-only clips may have minimal beats detected
- Try adjusting intensity slider
