# Frenzy Release Checklist

## Pre-Release Verification

### Code Quality
- [ ] All tests passing (`pytest tests/`)
- [ ] No critical LSP errors
- [ ] Code review completed
- [ ] No hardcoded secrets

### Functionality
- [ ] Video upload works
- [ ] URL download works
- [ ] Clip generation completes
- [ ] Caption styles apply correctly
- [ ] Download/export works
- [ ] Stripe checkout works
- [ ] Token wallet deposits verify
- [ ] User authentication works

### Security
- [ ] Review SECURITY.md
- [ ] All secrets in environment variables
- [ ] Webhook signatures verified
- [ ] No PII in logs

### Performance
- [ ] Health endpoint responds < 1s
- [ ] Video list loads < 2s
- [ ] No memory leaks in long sessions

### Accessibility
- [ ] Keyboard navigation works
- [ ] Color contrast adequate
- [ ] Forms have labels

## Deployment Steps

### 1. Pre-Deploy
```bash
# Run tests
pytest tests/ -v

# Check health endpoint locally
curl localhost:5000/api/health
```

### 2. Deploy
1. Go to Replit Deployments
2. Click "Deploy"
3. Select "Autoscale" for web application
4. Configure:
   - Build command: (none needed)
   - Run command: `python run.py`
   - Port: 5000

### 3. Post-Deploy Verification
```bash
# Check production health
curl https://your-app.replit.app/api/health

# Test critical flows
# - Visit homepage
# - Try signup/login
# - Upload a short video
# - Verify checkout flow
```

### 4. Monitoring (First 24 Hours)
- Watch error logs
- Monitor response times
- Check Stripe webhook delivery
- Verify email delivery

## Rollback Plan

### Quick Rollback (< 5 min)
1. Go to Replit Checkpoints
2. Select last known good checkpoint
3. Click "Restore"
4. Verify functionality

### Feature Rollback
1. Disable problematic feature via feature flag
2. Or set environment variable to disable

### Database Rollback
1. Use Replit Database rollback
2. Or run migration rollback script

## Roles and Responsibilities

| Role | Responsibility |
|------|----------------|
| Developer | Code, tests, deployment |
| Product Owner | Go/no-go decision |
| On-Call | First response to incidents |

## Communication

### Launch Announcement
- Update changelog
- Notify users of new features

### Incident Communication
- Status page update (if major)
- User notification (if data affected)

## Post-Release

- [ ] Monitor for 24 hours
- [ ] Address any issues
- [ ] Document lessons learned
- [ ] Update replit.md with changes
