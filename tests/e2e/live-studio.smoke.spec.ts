import { test, expect, Page } from '@playwright/test';

test.describe('Live Studio Smoke Tests', () => {
  
  test.beforeEach(async ({ page }) => {
    await page.goto('/live-studio');
    await page.waitForLoadState('networkidle');
  });

  test('page loads with build stamp', async ({ page }) => {
    const buildStamp = page.locator('#build-stamp');
    await expect(buildStamp).toBeVisible();
    const text = await buildStamp.textContent();
    expect(text).toMatch(/^v\d{4}\.\d{2}\.\d{2}/);
  });

  test('event bus is initialized', async ({ page }) => {
    const events = await page.evaluate(() => (window as any).__EVENTS__);
    expect(Array.isArray(events)).toBe(true);
  });

  test.describe('Output Aspect Ratio Controls', () => {
    test('16:9 button is active by default', async ({ page }) => {
      const btn = page.locator('[data-testid="output-16x9"]');
      await expect(btn).toHaveClass(/active/);
    });

    test('clicking 9:16 changes aspect ratio', async ({ page }) => {
      const btn = page.locator('[data-testid="output-9x16"]');
      await btn.click();
      
      await expect(btn).toHaveClass(/active/);
      
      const event = await page.evaluate(() => {
        const events = (window as any).__EVENTS__ as any[];
        return events.find(e => e.type === 'output.aspect.changed' && e.payload.ratio === '9:16');
      });
      expect(event).toBeTruthy();
      
      const wrapper = page.locator('.canvas-wrapper');
      await expect(wrapper).toHaveAttribute('data-aspect', '9:16');
    });

    test('clicking 1:1 changes aspect ratio', async ({ page }) => {
      const btn = page.locator('[data-testid="output-1x1"]');
      await btn.click();
      
      await expect(btn).toHaveClass(/active/);
      
      const wrapper = page.locator('.canvas-wrapper');
      await expect(wrapper).toHaveAttribute('data-aspect', '1:1');
    });
  });

  test.describe('Layout Presets', () => {
    test('auto layout is active by default', async ({ page }) => {
      const preset = page.locator('[data-testid="layout-auto"]');
      await expect(preset).toHaveClass(/active/);
    });

    test('clicking solo layout emits event', async ({ page }) => {
      const preset = page.locator('[data-testid="layout-solo"]');
      await preset.click();
      
      await expect(preset).toHaveClass(/active/);
      
      const event = await page.evaluate(() => {
        const events = (window as any).__EVENTS__ as any[];
        return events.find(e => e.type === 'layout.preset.changed' && e.payload.preset === 'solo');
      });
      expect(event).toBeTruthy();
    });

    test('clicking 2-up layout emits event', async ({ page }) => {
      const preset = page.locator('[data-testid="layout-two-up"]');
      await preset.click();
      
      await expect(preset).toHaveClass(/active/);
      
      const event = await page.evaluate(() => {
        const events = (window as any).__EVENTS__ as any[];
        return events.find(e => e.type === 'layout.preset.changed' && e.payload.preset === 'two_up');
      });
      expect(event).toBeTruthy();
    });
  });

  test.describe('Transport Controls', () => {
    test.beforeEach(async ({ page }) => {
      await page.addInitScript(() => {
        const fakeStream = {
          getTracks: () => [{
            stop: () => {},
            kind: 'video',
            enabled: true,
            addEventListener: () => {},
            removeEventListener: () => {},
          }],
          getVideoTracks: () => [{
            stop: () => {},
            kind: 'video',
            enabled: true,
            getSettings: () => ({ width: 1280, height: 720 }),
          }],
          getAudioTracks: () => [{
            stop: () => {},
            kind: 'audio',
            enabled: true,
          }],
        };
        
        if (!navigator.mediaDevices) {
          (navigator as any).mediaDevices = {};
        }
        navigator.mediaDevices.getUserMedia = async () => fakeStream as any;
        navigator.mediaDevices.getDisplayMedia = async () => fakeStream as any;
        navigator.mediaDevices.enumerateDevices = async () => [
          { deviceId: 'fake-camera', kind: 'videoinput', label: 'Fake Camera', groupId: '1' },
          { deviceId: 'fake-mic', kind: 'audioinput', label: 'Fake Mic', groupId: '1' },
        ] as any;
      });
    });

    test('camera button exists and is clickable', async ({ page }) => {
      const btn = page.locator('[data-testid="btn-camera"]');
      await expect(btn).toBeVisible();
      await expect(btn).toBeEnabled();
    });

    test('clicking camera button emits event', async ({ page }) => {
      const btn = page.locator('[data-testid="btn-camera"]');
      await btn.click();
      
      await page.waitForTimeout(500);
      
      const event = await page.evaluate(() => {
        const events = (window as any).__EVENTS__ as any[];
        return events.find(e => e.type === 'transport.camera.start');
      });
      expect(event).toBeTruthy();
      expect(event.payload.requested).toBe(true);
    });

    test('screen button exists and is clickable', async ({ page }) => {
      const btn = page.locator('[data-testid="btn-screen"]');
      await expect(btn).toBeVisible();
      await expect(btn).toBeEnabled();
    });

    test('clicking screen button emits event', async ({ page }) => {
      const btn = page.locator('[data-testid="btn-screen"]');
      await btn.click();
      
      await page.waitForTimeout(500);
      
      const event = await page.evaluate(() => {
        const events = (window as any).__EVENTS__ as any[];
        return events.find(e => e.type === 'transport.screen.start');
      });
      expect(event).toBeTruthy();
      expect(event.payload.requested).toBe(true);
    });

    test('record button is initially disabled', async ({ page }) => {
      const btn = page.locator('[data-testid="btn-record"]');
      await expect(btn).toBeVisible();
      await expect(btn).toBeDisabled();
    });

    test('go live button is initially disabled', async ({ page }) => {
      const btn = page.locator('[data-testid="btn-go-live"]');
      await expect(btn).toBeVisible();
      await expect(btn).toBeDisabled();
    });

    test('camera enables record/go-live buttons', async ({ page }) => {
      const cameraBtn = page.locator('[data-testid="btn-camera"]');
      await cameraBtn.click();
      
      await page.waitForTimeout(1000);
      
      const recordBtn = page.locator('[data-testid="btn-record"]');
      const goLiveBtn = page.locator('[data-testid="btn-go-live"]');
      
      await expect(recordBtn).toBeEnabled();
      await expect(goLiveBtn).toBeEnabled();
    });
  });

  test.describe('Clips Queue', () => {
    test('clips queue toggle button exists', async ({ page }) => {
      const btn = page.locator('[data-testid="btn-clips-queue"]');
      await expect(btn).toBeVisible();
    });

    test('clicking clips queue toggle emits event', async ({ page }) => {
      const btn = page.locator('[data-testid="btn-clips-queue"]');
      await btn.click();
      
      const event = await page.evaluate(() => {
        const events = (window as any).__EVENTS__ as any[];
        return events.find(e => e.type === 'clips.queue.toggle');
      });
      expect(event).toBeTruthy();
      expect(event.payload.opening).toBe(true);
    });
  });

  test.describe('Invite Flow', () => {
    test('invite button exists', async ({ page }) => {
      const btn = page.locator('[data-testid="btn-invite"]');
      await expect(btn).toBeVisible();
    });

    test('clicking invite button emits event', async ({ page }) => {
      const btn = page.locator('[data-testid="btn-invite"]');
      await btn.click();
      
      const event = await page.evaluate(() => {
        const events = (window as any).__EVENTS__ as any[];
        return events.find(e => e.type === 'invite.modal.opened');
      });
      expect(event).toBeTruthy();
    });
  });

  test.describe('AI Agents', () => {
    test('add AI button exists', async ({ page }) => {
      const btn = page.locator('[data-testid="btn-add-ai"]');
      await expect(btn).toBeVisible();
    });
  });

  test('all buttons with data-testid are clickable or disabled', async ({ page }) => {
    const buttons = page.locator('[data-testid^="btn-"], [data-testid^="layout-"], [data-testid^="output-"]');
    const count = await buttons.count();
    
    expect(count).toBeGreaterThan(10);
    
    for (let i = 0; i < count; i++) {
      const button = buttons.nth(i);
      const isDisabled = await button.isDisabled();
      const isVisible = await button.isVisible();
      
      expect(isVisible).toBe(true);
    }
  });
});
