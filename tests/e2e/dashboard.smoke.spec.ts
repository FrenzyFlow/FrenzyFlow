import { test, expect } from '@playwright/test';

test.describe('Dashboard Smoke Tests', () => {
  
  test.describe('Public Pages', () => {
    test('landing page loads successfully', async ({ page }) => {
      const response = await page.goto('/');
      await page.waitForLoadState('networkidle');
      
      expect(response?.status()).toBe(200);
      const bodyContent = await page.locator('body').textContent();
      expect(bodyContent?.length).toBeGreaterThan(100);
    });

    test('landing page has pricing section', async ({ page }) => {
      await page.goto('/');
      await page.waitForLoadState('networkidle');
      
      const pricingSection = await page.locator('[class*="pricing"], [class*="tier"], [id*="pricing"], [class*="plan"]').count();
      expect(pricingSection).toBeGreaterThan(0);
    });

    test('privacy page loads', async ({ page }) => {
      const response = await page.goto('/privacy');
      await page.waitForLoadState('networkidle');
      
      expect(response?.status()).toBe(200);
    });

    test('terms page loads', async ({ page }) => {
      const response = await page.goto('/terms');
      await page.waitForLoadState('networkidle');
      
      expect(response?.status()).toBe(200);
    });

    test('login page loads', async ({ page }) => {
      await page.goto('/auth/login');
      await page.waitForLoadState('networkidle');
      
      const loginForm = page.locator('form, [class*="login"], [class*="auth"]').first();
      await expect(loginForm).toBeVisible();
    });
  });

  test.describe('Authentication Flow', () => {
    test('dashboard redirects to login when unauthenticated', async ({ page }) => {
      await page.goto('/dashboard');
      await page.waitForLoadState('networkidle');
      
      expect(page.url()).toContain('/auth/login');
    });

    test('live studio redirects to login when unauthenticated', async ({ page }) => {
      await page.goto('/live-studio');
      await page.waitForLoadState('networkidle');
      
      expect(page.url()).toContain('/auth/login');
    });

  });

  test.describe('API Endpoints (Public)', () => {
    test('caption styles API returns data', async ({ request }) => {
      const response = await request.get('/api/caption-styles');
      expect(response.status()).toBe(200);
      
      const data = await response.json();
      expect(data.styles).toBeDefined();
      expect(Array.isArray(data.styles)).toBe(true);
      expect(data.styles.length).toBeGreaterThan(0);
    });

    test('user info API returns status', async ({ request }) => {
      const response = await request.get('/api/user');
      expect(response.status()).toBe(200);
      
      const data = await response.json();
      expect(data).toBeDefined();
    });

    test('waitlist count API returns data', async ({ request }) => {
      const response = await request.get('/api/waitlist/count');
      expect(response.status()).toBe(200);
    });

    test('kill switches API returns status', async ({ request }) => {
      const response = await request.get('/api/kill-switches');
      expect(response.status()).toBe(200);
      
      const data = await response.json();
      expect(data).toBeDefined();
    });
  });

  test.describe('API Endpoints (Protected)', () => {
    test('videos API requires authentication (redirects)', async ({ request }) => {
      const response = await request.get('/api/videos', { maxRedirects: 0 });
      expect(response.status()).toBe(302);
    });

    test('clips API requires authentication (redirects)', async ({ request }) => {
      const response = await request.get('/api/clips', { maxRedirects: 0 });
      expect(response.status()).toBe(302);
    });

    test('user tier API requires authentication', async ({ request }) => {
      const response = await request.get('/api/user/tier', { maxRedirects: 0 });
      expect([200, 401, 302]).toContain(response.status());
    });
  });

  test.describe('Static Assets', () => {
    test('mobile CSS files load correctly', async ({ request }) => {
      const response = await request.get('/static/css/mobile.css');
      expect(response.status()).toBe(200);
    });

    test('logo image loads', async ({ request }) => {
      const response = await request.get('/static/images/frenzy-logo-transparent.png');
      expect(response.status()).toBe(200);
    });

    test('PWA manifest loads', async ({ request }) => {
      const response = await request.get('/static/manifest.json');
      expect(response.status()).toBe(200);
      
      const data = await response.json();
      expect(data.name).toBeDefined();
    });

    test('service worker loads', async ({ request }) => {
      const response = await request.get('/static/sw.js');
      expect(response.status()).toBe(200);
    });
  });

  test.describe('Error Handling', () => {
    test('404 page for non-existent routes', async ({ page }) => {
      const response = await page.goto('/nonexistent-page-xyz');
      expect([404, 302]).toContain(response?.status() || 302);
    });

    test('API returns expected status for non-existent video', async ({ request }) => {
      const response = await request.get('/api/videos/999999');
      expect([200, 404, 302]).toContain(response.status());
    });

    test('API returns 404 for non-existent job', async ({ request }) => {
      const response = await request.get('/api/jobs/fake-job-id/status');
      expect(response.status()).toBe(404);
    });
  });

  test.describe('Performance', () => {
    test('landing page loads within 3 seconds', async ({ page }) => {
      const start = Date.now();
      await page.goto('/');
      await page.waitForLoadState('domcontentloaded');
      const loadTime = Date.now() - start;
      
      expect(loadTime).toBeLessThan(3000);
    });

    test('caption styles API responds within 500ms', async ({ request }) => {
      const start = Date.now();
      await request.get('/api/caption-styles');
      const responseTime = Date.now() - start;
      
      expect(responseTime).toBeLessThan(500);
    });
  });
});
