# Frenzy Deployment Guide

## Deployment Target

Frenzy uses Replit's Autoscale deployment for automatic scaling based on traffic.

## Prerequisites

### Required Environment Variables
```
DATABASE_URL          # PostgreSQL connection string (auto-provided)
SESSION_SECRET        # Flask session secret
OpenAI_API_Key        # OpenAI API key for transcription
STRIPE_SECRET_KEY     # Stripe API key
STRIPE_WEBHOOK_SECRET # Stripe webhook signing secret
MAGIC_SECRET_KEY      # Magic.link admin key
MAGIC_PUBLISHABLE_KEY # Magic.link publishable key
```

### Optional Environment Variables
```
ELEVENLABS_API_KEY    # For AI voiceover
REPLICATE_API_TOKEN   # For avatar animation
HELIUS_API_KEY        # For Solana transaction verification
RESEND_API_KEY        # For transactional email
```

## Deployment Configuration

### Build Command
None required - Python dependencies are installed automatically.

### Run Command
```bash
python run.py
```

### Port
5000 (default Flask port, exposed to internet)

## Deployment Steps

### 1. Verify Local
```bash
# Run tests
pytest tests/ -v

# Check health
curl http://localhost:5000/api/health
```

### 2. Set Production Environment Variables
Ensure all required secrets are set in Replit Secrets tab.

### 3. Deploy via Replit
1. Click "Deploy" in Replit
2. Select "Autoscale"
3. Confirm configuration
4. Click "Deploy"

### 4. Post-Deploy Verification
```bash
# Check production health
curl https://your-app.replit.app/api/health

# Verify critical endpoints
curl https://your-app.replit.app/api/videos
curl https://your-app.replit.app/api/caption-styles
```

## Rollback

### Via Replit Checkpoints
1. Go to Version History / Checkpoints
2. Select the last working version
3. Click "Restore"
4. Redeploy

### Via Feature Flags
Disable problematic features without full rollback:
```
/api/admin/feature-flags
```

## Scaling Considerations

### Database
- PostgreSQL handles concurrent connections
- Consider connection pooling for high traffic

### File Storage
- Videos stored locally on Replit
- Consider object storage for scale (S3, etc.)

### Processing
- Long video processing runs in background
- Queue system recommended for high volume

## Monitoring

### Health Endpoint
`/api/health` - Returns system status

### Logs
Available in Replit Console and `/tmp/logs/`

### Metrics
- Response times
- Error rates
- Credit consumption
- Video processing times

## Troubleshooting

### Common Issues

| Issue | Solution |
|-------|----------|
| 502 errors | Restart deployment |
| Database connection | Check DATABASE_URL |
| API key errors | Verify secrets are set |
| Disk full | Clear old videos |
