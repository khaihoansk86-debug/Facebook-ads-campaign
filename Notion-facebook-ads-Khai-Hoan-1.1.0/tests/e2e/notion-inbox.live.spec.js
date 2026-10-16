const { test, expect } = require('@playwright/test');

test.skip(
  process.env.LIVE_NOTION_INBOX_TEST !== '1',
  'Run explicitly against the local or server Notion source inbox.',
);

test('keeps the legacy Notion inbox readable without exposing it in Planner', async ({ page }, testInfo) => {
  await page.goto('/');
  await expect(page.locator('#serverText')).toContainText('Backend');
  await page.evaluate(() => localStorage.clear());
  await page.reload();

  const inboxResponse = await page.request.get('/api/planner/notion-sources?limit=100');
  expect(inboxResponse.status()).toBe(200);
  const inbox = await inboxResponse.json();
  const source = inbox.sources.find(item => item.id === 'notion-7952eed6aacedc24bba5');
  expect(source).toMatchObject({
    name: 'Kiểm thử 29/09/2026 · Nội dung khách ấm',
    page_id: '520285991160651',
    page_name: 'Khải Hoàn Skincare',
    funnel_stage: 'warm',
    requested_by: 'Codex kiểm thử local',
  });
  expect(source.items).toHaveLength(3);

  await expect(page.locator('[data-content-input-mode="notion"]')).toHaveCount(0);
  await expect(page.locator('#notionContentPanel')).toHaveCount(0);
  await expect(page.locator('.planner-mcp-source-note')).toHaveText(
    'Nội dung Notion được GPT/MCP giao thẳng sang Bàn giao Ads thủ.',
  );

  await page.screenshot({
    path: testInfo.outputPath('legacy-notion-inbox-hidden-from-planner.png'),
    fullPage: true,
  });
});
