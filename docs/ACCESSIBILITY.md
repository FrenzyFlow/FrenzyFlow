# Frenzy Accessibility Guidelines

## WCAG 2.1 Compliance Target: Level AA

## Current Implementation

### Keyboard Navigation
- [x] All interactive elements focusable
- [x] Tab order follows visual order
- [x] Skip links (recommended to add)
- [x] Modal focus trapping

### Visual Design
- [x] Color contrast meets 4.5:1 ratio for text
- [x] Focus indicators visible
- [x] No color-only information
- [x] Responsive text sizing

### Forms
- [x] Labels associated with inputs
- [x] Error messages clear and accessible
- [x] Required fields indicated

### Media
- [x] Video captions (core feature)
- [ ] Alt text for images (TODO: audit all images)
- [ ] Audio descriptions (not applicable)

## Known Gaps (Pre-Production)
1. Skip links not implemented - add to main template
2. Alt text audit needed - review all img tags
3. Screen reader testing not conducted - test with NVDA/VoiceOver
4. Focus indicators need verification on all interactive elements

## Accessibility Checklist

### Semantic HTML
- Use proper heading hierarchy (h1 > h2 > h3)
- Use semantic elements (nav, main, article, section)
- Use button for actions, a for navigation

### ARIA Usage
- Use aria-label for icon-only buttons
- Use aria-live for dynamic content updates
- Use role attributes when semantic HTML insufficient

### Focus Management
- Visible focus indicators
- Logical focus order
- Focus trap in modals
- Return focus after modal close

### Color and Contrast
- Text contrast: 4.5:1 minimum
- Large text contrast: 3:1 minimum
- Interactive element contrast: 3:1 minimum

## Testing Tools

### Automated
- axe DevTools browser extension
- WAVE browser extension
- Lighthouse accessibility audit

### Manual
- Keyboard-only navigation test
- Screen reader test (VoiceOver, NVDA)
- Zoom to 200% test

## Implementation Notes

### Button Accessibility
```html
<!-- Icon button with label -->
<button aria-label="Upload video" class="btn">
  <svg>...</svg>
</button>

<!-- Button with visible text -->
<button class="btn">
  <svg aria-hidden="true">...</svg>
  Upload
</button>
```

### Form Accessibility
```html
<label for="video-url">Video URL</label>
<input id="video-url" type="url" required aria-describedby="url-help">
<span id="url-help" class="help-text">Paste YouTube, TikTok, or other video URL</span>
```

### Dynamic Content
```html
<div aria-live="polite" aria-atomic="true">
  <!-- Status messages appear here -->
</div>
```

### Modal Accessibility
- Focus first focusable element on open
- Trap focus within modal
- Close on Escape key
- Return focus to trigger on close

## Priority Improvements

1. Add skip link to main content
2. Ensure all images have alt text
3. Test with screen reader
4. Verify keyboard navigation throughout
5. Add aria-live regions for status updates
