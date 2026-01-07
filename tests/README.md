# Frenzy Live Studio Test Suite

## Overview
This directory contains end-to-end tests for the Live Studio using Playwright.

## Test Coverage
The smoke tests cover 6 critical flows:
1. **Build Stamp & Event Bus** - Verifies app loads with correct version
2. **Output Aspect Ratio** - Tests 16:9, 9:16, 1:1 switching
3. **Layout Presets** - Tests auto, solo, 2-up, 3-up, quad layouts
4. **Transport Controls** - Camera, screen share, record, go live
5. **Clips Queue** - Toggle visibility and event emission
6. **Invite Flow** - Guest invitation modal

## Running Tests

### Prerequisites
Playwright requires system dependencies that are not available in the Replit cloud environment.

**Option 1: Run locally**
```bash
# Clone the repo locally
git clone <repo-url>
cd <repo>

# Install dependencies
npm install
npx playwright install

# Start the server
python run.py &

# Run tests
npm test
```

**Option 2: CI/CD (GitHub Actions)**
Add this workflow to `.github/workflows/e2e.yml`:
```yaml
name: E2E Tests
on: [push, pull_request]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: 20
      - uses: actions/setup-python@v5
        with:
          python-version: '3.11'
      - run: npm ci
      - run: npx playwright install --with-deps
      - run: pip install -r requirements.txt
      - run: python run.py &
      - run: npx playwright test
```

## Test Commands
- `npm test` - Run all tests
- `npm run test:headed` - Run with visible browser
- `npm run test:ui` - Open Playwright UI

## Event Bus
Tests verify the `window.__EVENTS__` array for event emissions:
- `transport.camera.start`
- `transport.screen.start`
- `transport.record.toggle`
- `transport.live.toggle`
- `aspect.change`
- `layout.change`
- `invite.modal.open`
- `clips.queue.toggle`

## data-testid Attributes
All interactive controls have `data-testid` attributes for reliable test targeting.
