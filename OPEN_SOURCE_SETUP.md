# Frenzy Flow - Open Source Setup Guide

## IMPORTANT: Before Making Public

If you're forking from the original private repo, you MUST sanitize these items before pushing to a public GitHub repo:

### 1. Clean `.replit` file
Remove or replace these lines in `.replit`:
```toml
# REMOVE these lines:
APP_BASE_URL = "https://frenzyflow.app"
defaultBucketID = "replit-objstore-..."
```

### 2. Remove user data from git history
If your repo contains any user-generated content (videos, clips, etc.), either:
- Create a fresh repo with only the source code, OR
- Use `git filter-branch` or `BFG Repo-Cleaner` to remove sensitive files from history

### 3. Verify no secrets are exposed
```bash
grep -r "sk-" --include="*.py" --include="*.js" .
grep -r "pk_live" --include="*.py" --include="*.js" .
```

---

## Quick Start

1. **Fork this repository** to your GitHub account
2. **Import to Replit** via "Import from GitHub"
3. **Copy environment variables** - Rename `.env.example` to `.env` and fill in your API keys
4. **Create a PostgreSQL database** - Use Replit's built-in PostgreSQL or connect your own
5. **Run database migrations** - `flask db upgrade`
6. **Start the app** - Click "Run"

## Required Services

### Core (Required for basic functionality)
- **PostgreSQL** - Database (Replit provides this free)
- **OpenAI** - Whisper transcription + GPT-4o analysis
- **Magic.link** - Passwordless authentication
- **Stripe** - Payment processing
- **Resend** - Transactional emails

### AI Features (Optional but recommended)
- **ElevenLabs** - AI voice synthesis
- **Replicate** - AI video generation
- **Anthropic Claude** - Enhanced AI capabilities
- **Pexels** - Stock footage for B-roll

### Web3 Features (Optional)
- **Helius** - Solana RPC for token verification

## Configuration Notes

### For Replit Deployments

After importing to Replit, update these values in your `.replit` file:

```toml
[userenv.production]
APP_BASE_URL = "https://your-app-name.replit.app"

[objectStorage]
defaultBucketID = "your-bucket-id"
```

The `objectStorage` section will be auto-configured when you enable Replit Object Storage.

### Stripe Webhook Setup

1. Create a webhook endpoint in Stripe Dashboard pointing to: `https://your-domain.com/api/stripe/webhook`
2. Subscribe to these events:
   - `checkout.session.completed`
   - `customer.subscription.updated`
   - `customer.subscription.deleted`
   - `invoice.payment_succeeded`
   - `invoice.payment_failed`
3. Copy the signing secret to your `SIGNING_SECRET` environment variable

## Project Structure

```
frenzyflow/
├── app.py              # Flask app initialization
├── routes.py           # API endpoints
├── models.py           # Database models
├── services/           # Business logic services
├── templates/          # HTML templates
├── static/             # CSS, JS, images
└── migrations/         # Database migrations
```

## Support

- GitHub Issues: Report bugs and request features
- Documentation: See `replit.md` for technical details

## License

[Your license here]
