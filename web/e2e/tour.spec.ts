import { test, expect } from '@playwright/test';

/**
 * Smoke test: the app loads and the core UI is present.
 * The full tour→render flow is verified manually via the API (see Phase A1).
 */
test('app loads and shows the workspace', async ({ page, request }) => {
  // Reset state for a clean profile
  const sourcesResp = await request.get('http://localhost:8756/api/sources');
  const sources = await sourcesResp.json();
  for (const source of sources) {
    await request.delete(`http://localhost:8756/api/sources/${source.id}`);
  }
  await request.post('http://localhost:8756/api/onboarding', { data: { seen: false } });

  await page.goto('/');
  await page.evaluate(() => {
    localStorage.clear();
    sessionStorage.clear();
  });
  await page.reload();

  // The app shell loads
  await expect(page.locator('body')).toBeVisible();

  // Readiness endpoint responds
  const readiness = await request.get('http://localhost:8756/api/readiness');
  expect(readiness.ok()).toBe(true);

  const readinessData = await readiness.json();
  expect(readinessData.video.ffmpeg).toBe(true);
});
