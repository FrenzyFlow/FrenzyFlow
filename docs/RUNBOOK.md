# Frenzy Operational Runbook

## System Overview

Frenzy is an AI-powered video clipping platform. Core components:
- **Flask Web Server**: Main application on port 5000
- **PostgreSQL**: Primary database
- **FFmpeg**: Video processing
- **OpenAI**: Transcription and analysis
- **Stripe**: Payment processing
- **Helius RPC**: Solana blockchain verification

## Health Checks

### Application Health
```bash
curl https://your-domain.replit.app/api/health
```

Expected response:
```json
{
  "status": "healthy",
  "checks": {
    "database": {"status": "ok"},
    "ffmpeg": {"status": "ok"},
    "openai": {"status": "ok"}
  }
}
```

### Database Health
```sql
SELECT 1;
SELECT count(*) FROM users;
SELECT count(*) FROM videos;
```

## Common Issues and Fixes

### 1. Server Not Responding

**Symptoms**: 502/503 errors, timeout

**Diagnosis**:
```bash
# Check if process is running
ps aux | grep python
# Check logs
cat /tmp/logs/Dashboard_*.log | tail -100
```

**Fix**: Restart the Dashboard workflow in Replit

### 2. Video Processing Fails

**Symptoms**: Clips not generating, stuck at "Processing"

**Diagnosis**:
```bash
# Check FFmpeg
which ffmpeg
# Check disk space
df -h
# Check video file
ls -la downloads/
```

**Fix**:
1. Verify FFmpeg is installed
2. Check disk space (clear old videos if needed)
3. Restart the workflow

### 3. OpenAI API Errors

**Symptoms**: Transcription fails, "API error" messages

**Diagnosis**:
- Check `OpenAI_API_Key` environment variable
- Check OpenAI API status: https://status.openai.com

**Fix**:
1. Verify API key is set correctly
2. Check account billing status
3. Wait if rate limited

### 4. Stripe Payment Issues

**Symptoms**: Checkout fails, subscription not updating

**Diagnosis**:
- Check Stripe Dashboard for webhook failures
- Verify `STRIPE_SECRET_KEY` and `STRIPE_WEBHOOK_SECRET`

**Fix**:
1. Resend failed webhooks from Stripe Dashboard
2. Manually update subscription status if needed

### 5. Token Wallet Issues

**Symptoms**: Deposit not credited, withdrawal stuck

**Diagnosis**:
```sql
SELECT * FROM token_transactions 
WHERE status = 'pending' 
ORDER BY created_at DESC;
```

**Fix**:
1. For deposits: Verify transaction on Solana explorer
2. For withdrawals: Admin approval required via `/api/admin/wallet/approve-withdrawal`

## Rollback Procedures

### Code Rollback
1. Use Replit Checkpoints to restore previous version
2. Restart Dashboard workflow

### Database Rollback
1. Use Replit Database rollback feature
2. Or restore from backup if available

### Feature Rollback
1. Disable feature flag via `/api/admin/feature-flags`
2. Or set `FEATURE_X_ENABLED=false` in environment

## Monitoring

### Key Metrics to Watch
- Error rate in logs
- Response times
- Database connection count
- Disk usage
- Credit consumption rate

### Alerts to Set Up
- 5xx error rate > 1%
- Response time > 5s
- Disk usage > 80%
- Failed payment webhooks

## Escalation

| Issue | First Response | Escalation |
|-------|----------------|------------|
| App down | Restart workflow | Check logs, rollback |
| Payment failure | Check Stripe | Contact Stripe support |
| Security incident | Disable feature | Full incident response |
| Data loss | Restore from backup | Database recovery |

## Scheduled Maintenance

### Daily
- Review error logs
- Check failed jobs

### Weekly
- Clear old processed videos (if disk space low)
- Review credit usage patterns

### Monthly
- Review security alerts
- Update dependencies
- Backup verification
