# Frenzy Feature Flags

## Overview

Feature flags enable gradual rollout, A/B testing, and quick rollback of features without code deployment.

## Current Feature Flags

| Flag | Description | Default | Tiers |
|------|-------------|---------|-------|
| `avatar_studio` | AI Avatar generation | off | pro, business |
| `live_studio` | Live streaming studio | off | business |
| `voice_cloning` | Custom voice cloning | off | pro, business |
| `filler_removal` | Remove filler words | on | pro, business |
| `multi_platform_export` | Export to multiple platforms | on | all |
| `advanced_captions` | Premium caption styles | on | starter, pro, business |
| `api_access` | REST API access | off | business |

## Flag Configuration

### Environment Variables
```bash
# Enable/disable globally
FEATURE_AVATAR_STUDIO=false
FEATURE_LIVE_STUDIO=false
FEATURE_VOICE_CLONING=true
```

### Database Configuration
Feature flags can be configured per-tier in the feature_flags table.

## Implementation

### Checking Flags in Python
```python
from feature_flags import feature_flags

# Check if enabled for user
if feature_flags.is_enabled('avatar_studio', user_tier='pro'):
    # Show avatar studio
    pass
```

### Checking Flags in Frontend
```javascript
// Fetch flags on page load
fetch('/api/feature-flags')
  .then(r => r.json())
  .then(flags => {
    if (flags.avatar_studio) {
      // Show avatar studio UI
    }
  });
```

## Rollout Strategy

### Percentage Rollout
1. 0% - Feature disabled
2. 10% - Internal testing
3. 25% - Beta users
4. 50% - Staged rollout
5. 100% - Full launch

### Tier-Based Rollout
1. Business tier first
2. Pro tier
3. Starter tier
4. Free tier (if applicable)

## Kill Switch

To immediately disable a feature:

1. Set environment variable: `FEATURE_X=false`
2. Restart the deployment
3. Or use admin API: `POST /api/admin/feature-flags` with `{"flag": "x", "enabled": false}`

## Monitoring

Track feature flag usage:
- Flag evaluation count
- User segment distribution
- Error rates by flag state

## Best Practices

1. **Default Off**: New features default to disabled
2. **Clean Up**: Remove flags after full rollout
3. **Document**: Keep this file updated
4. **Test Both States**: Test with flag on and off
5. **Gradual Rollout**: Don't go 0% to 100% immediately
