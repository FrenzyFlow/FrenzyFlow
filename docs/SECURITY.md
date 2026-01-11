# Frenzy Security Documentation

## Threat Model

### Assets Protected
1. **User Data**: Email, profile, preferences
2. **Payment Information**: Stripe handles PCI compliance, we store only customer IDs
3. **Token Wallet**: $FRENZY token balances and transaction history
4. **Video Content**: User-uploaded videos and generated clips
5. **API Keys**: OpenAI, ElevenLabs, Stripe, Magic.link

### Attack Surfaces

| Surface | Risk Level | Mitigation | Status |
|---------|------------|------------|--------|
| Authentication | High | Magic.link passwordless + Google OAuth, session management via Flask-Login | Implemented |
| Payment Processing | Critical | Stripe handles all card data, webhook signature verification | Implemented |
| Token Wallet | High | Memo-based deposit verification, admin approval for withdrawals, daily limits | Implemented |
| File Uploads | Medium | File type validation, size limits, secure storage paths | Implemented |
| API Endpoints | Medium | Authentication required for sensitive endpoints | Implemented |
| API Rate Limiting | Medium | Throttle requests per user/IP | Implemented |

### Security Controls

#### Authentication
- Magic.link passwordless authentication (DID tokens)
- Google OAuth 2.0 integration
- Flask-Login session management
- CSRF protection via Flask-WTF

#### Authorization
- Role-based access control (user, admin)
- Tier-based feature access
- Resource ownership verification

#### Data Protection
- PostgreSQL with encrypted connections
- Secrets stored in environment variables
- No PII in logs
- HTTPS enforced in production

#### Payment Security
- Stripe handles all payment processing
- Webhook signature verification
- No card data stored locally

#### Token Wallet Security
- Deposits require memo matching
- Helius RPC verification of on-chain transactions
- Admin approval required for withdrawals
- Daily withdrawal limits enforced
- All transactions logged with audit trail

### Incident Response

1. **Detection**: Monitor error logs, Stripe webhooks, wallet transactions
2. **Containment**: Kill switches via feature flags
3. **Eradication**: Hotfix deployment via Replit
4. **Recovery**: Database rollback if needed
5. **Lessons Learned**: Post-incident review

### Compliance Considerations

- **GDPR**: Account deletion removes all user data
- **CCPA**: Data export available via API
- **PCI DSS**: Stripe handles all payment card data

## Security Checklist for Release

- [x] Authentication implemented (Magic.link + OAuth)
- [x] Authorization checks on all sensitive endpoints
- [x] Secrets in environment variables
- [x] Stripe webhook signature verification
- [x] Token wallet memo verification
- [x] File upload validation
- [x] CSRF protection
- [x] Rate limiting implemented on sensitive endpoints
- [x] Security headers CSP, HSTS (implemented in app.py)
- [ ] Penetration testing (TODO: schedule before scale)
- [ ] Input sanitization audit (TODO)

## Rate Limiting Configuration

The following endpoints are rate-limited:
- `/api/download`: 10 requests/minute per IP+user
- `/api/stripe/checkout`: 5 requests/minute per IP+user
- `/api/wallet/withdraw`: 3 requests/5 minutes per IP+user
- `/api/wallet/subscribe`: 5 requests/minute per IP+user
- `/api/wallet/verify-deposit`: 10 requests/minute per IP+user
- `/api/log-error`: 20 requests/minute per IP+user

Rate limit responses return HTTP 429 with `Retry-After` header.

## Known Gaps (Pre-Production)
1. ~~Rate limiting not implemented~~ - **IMPLEMENTED**
2. ~~CSP/HSTS headers not configured~~ - **IMPLEMENTED** in app.py after_request handler
3. No formal pen test conducted - schedule before major scale
