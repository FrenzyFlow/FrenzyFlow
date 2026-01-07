# Frenzy Launch Checklist

## Domain & Hosting
- [ ] Add custom domain to Replit deployment (frenzyflow.app or similar)
- [ ] Configure DNS records at Namecheap to point to Replit
- [ ] Enable HTTPS/SSL certificate (automatic with Replit)

## Email (Resend)
- [ ] Add `atomicmail.io` domain to Resend dashboard
- [ ] Add DNS records provided by Resend (TXT, DKIM, SPF)
- [ ] Click "Verify" in Resend after DNS propagates
- [ ] Remove development email bypass in `auth_service.py` (lines 161-165)

## Solana / $FRENZY Token
- [ ] Add `FRENZY_TREASURY_ADDRESS` - Solana wallet address for user deposits
- [ ] Add `FRENZY_CONTRACT_ADDRESS` - SPL token mint address for $FRENZY
- [ ] Update token page with actual contract address for verification
- [ ] Test deposit verification flow with real transactions

## Stripe (Payments)
- [ ] Switch from test keys to live Stripe API keys
- [ ] Update webhook endpoint URL to production domain
- [ ] Verify webhook signing secret for production
- [ ] Test a real payment end-to-end

## Magic.link (Authentication)
- [ ] Add production domain to Magic.link allowed origins
- [ ] Verify `MAGIC_PUBLISHABLE_KEY` and `MAGIC_SECRET_KEY` are for production

## Google OAuth
- [ ] Add production domain to Google Cloud Console authorized origins
- [ ] Add production callback URL to authorized redirect URIs
- [ ] Verify `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` are for production

## OpenAI / AI Services
- [ ] Verify `OPENAI_API_KEY` has sufficient credits/limits for production
- [ ] Check rate limits are appropriate for expected traffic

## Replicate (Avatar Animation)
- [ ] Verify `REPLICATE_API_TOKEN` is active and has billing set up

## ElevenLabs (Voice)
- [ ] Add `ELEVENLABS_API_KEY` if not already configured
- [ ] Verify voice quota/credits for production usage

## Helius (Solana RPC)
- [ ] Verify `HELIUS_API_KEY` is on appropriate plan for production traffic

## Database
- [ ] Verify PostgreSQL production database is ready
- [ ] Run any pending migrations
- [ ] Back up development data if needed

## Security
- [ ] Review rate limiting settings for production load
- [ ] Ensure all debug/development bypasses are removed
- [ ] Verify CORS settings allow only production domain
- [ ] Test kill switches are functional

## Final Pre-Launch
- [ ] Run full test suite: `pytest tests/ -v`
- [ ] Test all authentication flows (email, Google, Magic)
- [ ] Test payment flow with Stripe test mode one last time
- [ ] Test video upload and clip generation
- [ ] Review all pages for placeholder content
- [ ] Check mobile responsiveness on all pages

## Post-Launch
- [ ] Monitor error logs for first 24 hours
- [ ] Verify webhook events are being received
- [ ] Check email delivery rates in Resend dashboard
- [ ] Monitor Stripe dashboard for successful payments
