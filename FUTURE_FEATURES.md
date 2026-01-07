# Frenzy Future Features Roadmap

This document outlines planned features for future development. These are not currently implemented.

---

## 1. AI Video Generation & Transformation

### Overview
Integrate generative AI video models to enable object replacement, character transformation, and AI-generated VFX that create new content rather than just filtering existing footage.

### Capabilities

#### Object Transformation
- **Football → Rocket**: Replace objects in motion with AI-generated alternatives
- **Car → Spaceship**: Transform vehicles while preserving motion paths
- **Add Props**: Insert objects that weren't in the original footage

#### Character Transformation
- **Player → Batman**: Replace characters with different personas
- **Costume Changes**: Transform outfits without reshoots
- **Style Transfer**: Make real people look like anime/cartoon characters

#### AI-Generated Effects
- **Explosions**: Add realistic explosions on impact moments
- **Fire/Energy**: Generate fire, lightning, energy effects that interact with scene
- **Weather**: Add rain, snow, fog that follows scene physics
- **Superpowers**: Laser eyes, force fields, energy blasts

#### Scene Modification
- **Background Replacement**: Swap entire environments (city → space)
- **Time of Day**: Change daytime to night or sunset
- **Season Changes**: Summer → Winter with snow
- **Set Extensions**: Expand limited sets into grand environments

### Potential API Providers

| Provider | Strengths | Pricing Model |
|----------|-----------|---------------|
| **Luma Labs Ray3** | Best object/character transformation, performance preservation | Credits per second |
| **Runway Gen-3** | Highest motion consistency, production-ready | Seconds per month |
| **Pika** | Fast iteration, good for quick stylization | Credits per generation |
| **Kling** | Cost-effective, good quality | Credits per second |
| **Minimax** | Emerging option, competitive pricing | TBD |

### User Flow (Proposed)

```
1. User uploads video or selects existing clip
2. User marks segment for AI transformation (max 10 seconds)
3. User enters natural language prompt:
   "Turn the football into a flaming rocket that explodes when caught"
4. System sends to AI video API
5. Preview generated (30-60 second wait)
6. User can:
   - Accept and add to timeline
   - Regenerate with modified prompt
   - Adjust parameters (strength, style)
7. Final render combines with original clip
```

### Technical Architecture (Proposed)

```
┌─────────────────────────────────────────────────────────┐
│                    Frenzy Editor                        │
├─────────────────────────────────────────────────────────┤
│  [Select Segment] → [Enter Prompt] → [Generate]        │
└─────────────────────────────────────────────────────────┘
                           │
                           ▼
┌─────────────────────────────────────────────────────────┐
│                 AI Generation Service                   │
├─────────────────────────────────────────────────────────┤
│  • Extract segment frames                               │
│  • Send to AI API (Luma/Runway/Pika)                   │
│  • Poll for completion                                  │
│  • Download result                                      │
│  • Store in user's media library                       │
└─────────────────────────────────────────────────────────┘
                           │
                           ▼
┌─────────────────────────────────────────────────────────┐
│                  Generated Asset                        │
├─────────────────────────────────────────────────────────┤
│  • Available in clip editor                             │
│  • Can apply Frenzy VFX on top                         │
│  • Exportable with rest of project                     │
└─────────────────────────────────────────────────────────┘
```

### Database Models (Proposed)

```python
class AIGeneration(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    source_clip_id = db.Column(db.Integer, db.ForeignKey('clip.id'))
    
    # Generation parameters
    prompt = db.Column(db.Text)
    negative_prompt = db.Column(db.Text)
    provider = db.Column(db.String(50))  # luma, runway, pika
    model = db.Column(db.String(50))     # ray3, gen3, etc.
    
    # Segment info
    start_time = db.Column(db.Float)
    end_time = db.Column(db.Float)
    
    # Status tracking
    status = db.Column(db.String(20))  # pending, processing, complete, failed
    external_job_id = db.Column(db.String(100))
    
    # Result
    output_path = db.Column(db.String(500))
    generation_time_seconds = db.Column(db.Float)
    credits_used = db.Column(db.Float)
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
```

### Pricing Considerations

| Tier | AI Generation Credits/Month | Estimated Cost to Frenzy |
|------|----------------------------|--------------------------|
| **Starter** | Not included | - |
| **Pro** | 60 seconds | ~$6-9/user |
| **Business** | 300 seconds | ~$30-45/user |
| **Enterprise** | Unlimited | Custom |

### Limitations to Communicate

- Max 10 seconds per generation (API limit)
- 30-60 second generation time
- Results vary - may need multiple attempts
- Best with clear, specific prompts
- Complex transformations may require Pro/Business tier

---

## 2. AI Voice Cloning & Dubbing

### Overview
Clone voices and automatically dub content into different languages while preserving the original speaker's voice characteristics.

### Capabilities
- **Voice Cloning**: Create AI voice from 30-second sample
- **Auto-Dubbing**: Translate and re-voice content in 29+ languages
- **Voice Replacement**: Replace speaker's voice with cloned voice
- **Lip Sync**: AI-generated lip movements matching new audio

### Potential Providers
- ElevenLabs (already integrated for TTS)
- HeyGen
- Synthesia
- Rask AI

---

## 3. AI Script & Content Generation

### Overview
Generate scripts, hooks, and content ideas using AI based on trends and user's niche.

### Capabilities
- **Hook Generator**: Generate viral hooks for any topic
- **Script Writer**: Full scripts for shorts/reels
- **Trend Analysis**: What's trending in user's niche
- **A/B Title Testing**: Generate multiple title variations
- **Hashtag Optimization**: AI-suggested hashtags per platform

---

## 4. Multi-Platform Auto-Posting

### Overview
Direct publishing to TikTok, YouTube Shorts, Instagram Reels, X/Twitter from Frenzy.

### Capabilities
- **Scheduled Posting**: Queue content across platforms
- **Platform Optimization**: Auto-adjust aspect ratio, captions per platform
- **Analytics Dashboard**: Track performance across all platforms
- **Best Time to Post**: AI-suggested posting times

### Platforms
- TikTok (API available)
- YouTube Shorts (API available)
- Instagram Reels (requires Meta approval)
- X/Twitter (API available)
- LinkedIn (API available)

---

## 5. Real-Time Collaboration

### Overview
Multiple users editing the same project simultaneously (Google Docs style).

### Capabilities
- **Live Cursors**: See where collaborators are working
- **Conflict Resolution**: Smart merging of edits
- **Comments & Feedback**: Timestamped comments on clips
- **Version History**: Full edit history with rollback
- **Role Permissions**: Viewer, Editor, Admin roles

---

## 6. Mobile App (iOS/Android)

### Overview
Native mobile apps for on-the-go editing and quick clip creation.

### Capabilities
- **Quick Clip**: Record and process directly from phone
- **Push Notifications**: Clip ready, comments, etc.
- **Offline Mode**: Basic editing without internet
- **Camera Integration**: Shoot directly into Frenzy

---

## 7. AI Avatar Enhancements

### Overview
Expand current avatar system with more capabilities.

### Capabilities
- **Full Body Avatars**: Not just face, but full body motion
- **Custom Avatar Training**: Train avatar on user's likeness
- **Real-Time Avatar**: Live avatar for streaming
- **Avatar Wardrobe**: Different outfits and styles
- **Multi-Avatar Scenes**: Multiple avatars interacting

---

## 8. Advanced Analytics & Insights

### Overview
Deep analytics on clip performance and audience engagement.

### Capabilities
- **Engagement Heatmaps**: Where viewers drop off
- **A/B Testing**: Compare clip variations
- **Audience Insights**: Demographics, interests
- **Trend Predictions**: What will go viral next
- **Competitor Analysis**: What's working for similar creators

---

## Priority Matrix

| Feature | Impact | Effort | Priority |
|---------|--------|--------|----------|
| AI Video Generation | Very High | High | P1 |
| Multi-Platform Posting | High | Medium | P2 |
| AI Voice Cloning | High | Medium | P2 |
| Advanced Analytics | Medium | Medium | P3 |
| Mobile App | High | Very High | P3 |
| Real-Time Collaboration | Medium | High | P4 |
| AI Script Generation | Medium | Low | P4 |
| Avatar Enhancements | Low | High | P5 |

---

## Implementation Notes

### AI Video Generation (P1) - Recommended First

**Why prioritize:**
- Highest differentiator from competitors
- Enables "impossible" edits that excite users
- Strong viral potential (users share AI transformations)
- Clear monetization path (credit-based usage)

**MVP Scope:**
1. Single provider integration (recommend Luma Ray3)
2. Simple prompt interface
3. Basic preview/accept workflow
4. Credit tracking
5. Pro/Business tier only

**Estimated Timeline:** 4-6 weeks

---

*Last Updated: December 2024*
*Status: Planning - Not Yet Implemented*
