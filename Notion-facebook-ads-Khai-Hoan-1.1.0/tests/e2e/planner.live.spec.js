const fs = require('node:fs');
const { test, expect } = require('@playwright/test');

test.skip(process.env.LIVE_META_TEST !== '1', 'Run explicitly against the configured Meta Page.');

test('imports live Page creatives and previews a multi-funnel plan', async ({ page }, testInfo) => {
  await page.goto('/');
  await expect(page.locator('#serverText')).toContainText('Backend');
  await page.evaluate(() => localStorage.clear());
  await page.reload();

  await page.locator('#openPagePostsButton').click();
  await page.locator('#pagePostsSince').fill('2026-07-15');
  await page.locator('#pagePostsUntil').fill('2026-08-03');
  const postsResponse = page.waitForResponse(response =>
    response.url().includes('/api/meta/page-posts?') && response.status() === 200,
  );
  await page.locator('#loadPagePostsButton').click();
  const livePostsResponse = await postsResponse;
  const livePostsBody = await livePostsResponse.json();
  const livePostsPath = testInfo.outputPath('live-posts.json');
  fs.writeFileSync(livePostsPath, JSON.stringify(livePostsBody.posts || [], null, 2));
  await testInfo.attach('live-posts.json', {
    path: livePostsPath,
    contentType: 'application/json',
  });
  await expect(page.locator('#loadPagePostsButton')).toBeEnabled();

  const scannedCount = await page.locator('.page-post-card').count();
  expect(scannedCount).toBeGreaterThan(0);
  await page.locator('#selectAllPagePosts').click();
  await expect(page.locator('#pagePostsDialog')).not.toHaveAttribute('open', '');

  const importedLinks = (await page.locator('#linksInput').inputValue()).split('\n').filter(Boolean);
  expect(importedLinks).toHaveLength(scannedCount);
  await expect(page.locator('.link-select-card')).toHaveCount(scannedCount);
  await expect(page.locator('.creative-preview')).toHaveCount(scannedCount);

  const sample = importedLinks.slice(0, Math.min(6, importedLinks.length));
  expect(sample.length).toBeGreaterThanOrEqual(3);
  const flow = (campaignCode, adsetCode, audienceCode, linkUrls) => ({
    campaign_code: campaignCode,
    adset_code: adsetCode,
    link_urls: linkUrls,
    audience_codes: [audienceCode],
    dataset_code: 'DATASET_NONE',
    budget_code: 'BUD_DAILY_ACCOUNT_CURRENCY',
    custom_budget_values: { 'Ngân sách/ngày': '10' },
    placement_code: 'PLC_FB_FEED_REELS_SEARCH_MOBILE',
    creative_mode: 'existing_post',
  });
  const flows = [
    flow('ENG_BASE', 'ENG_POST_COLD', 'AUD_BROAD_PHAN_THIET', sample),
    flow('ENG_BASE', 'ENG_POST_COLD', 'AUD_ENGAGED_PAGE_365D', sample.slice(0, 3)),
    flow('ENG_BASE', 'ENG_MESSAGE_CONVERSATIONS', 'AUD_MESSAGE_365D', sample.slice(0, 2)),
    flow('AWARENESS_BASE', 'AWR_REACH', 'AUD_BROAD_PHAN_THIET', sample),
    flow('AWARENESS_BASE', 'AWR_REACH', 'AUD_ENGAGED_PAGE_365D', sample.slice(0, 3)),
    flow('TRAFFIC_BASE', 'TRF_PAGE_VISIT', 'AUD_BROAD_PHAN_THIET', sample.slice(0, 3)),
  ];
  const previewResponse = await page.request.post('/api/planner/preview', {
    data: { links: importedLinks, flows, ad_name: '' },
  });
  expect(previewResponse.ok()).toBeTruthy();
  const previewBody = await previewResponse.json();
  const plan = previewBody.plan;
  const campaignCount = new Set(plan.flows.map(item => item.campaign_code)).size;
  const expectedAds = sample.length * 2 + 3 * 3 + 2;
  expect(campaignCount).toBe(3);
  expect(plan.flows).toHaveLength(6);
  expect(plan.items).toHaveLength(expectedAds);

  const livePosts = livePostsBody.posts || [];
  const videoLinks = livePosts
    .filter(post => post.media_type === 'video')
    .map(post => post.permalink_url)
    .filter(Boolean)
    .slice(0, 6);
  const photoLinks = livePosts
    .filter(post => post.media_type === 'photo')
    .map(post => post.permalink_url)
    .filter(Boolean)
    .slice(0, 4);
  expect(videoLinks).toHaveLength(6);
  expect(photoLinks).toHaveLength(4);
  const warmLinks = [...videoLinks.slice(0, 3), ...photoLinks.slice(0, 2)];
  const hotLinks = [videoLinks[0], photoLinks[0], photoLinks[1]];
  const funnelFlows = [
    flow('ENG_BASE', 'ENG_VIDEO_COLD', 'AUD_BROAD_PHAN_THIET', videoLinks),
    flow('ENG_BASE', 'ENG_POST_COLD', 'AUD_BROAD_PHAN_THIET', photoLinks),
    flow('ENG_BASE', 'ENG_MESSAGE_CONVERSATIONS', 'AUD_ENGAGED_PAGE_365D', warmLinks),
    flow('ENG_BASE', 'ENG_MESSAGE_CONVERSATIONS', 'AUD_MESSAGE_365D', hotLinks),
  ];
  const funnelResponse = await page.request.post('/api/planner/preview', {
    data: { links: importedLinks, flows: funnelFlows, ad_name: '' },
  });
  expect(funnelResponse.ok()).toBeTruthy();
  const funnelPlan = (await funnelResponse.json()).plan;
  expect(funnelPlan.flows).toHaveLength(4);
  expect(funnelPlan.items).toHaveLength(18);
  console.log(`LIVE_FUNNEL_RESULT ${JSON.stringify({
    cold_video_thruplay: videoLinks.length,
    cold_photo_engagement: photoLinks.length,
    warm_messages: warmLinks.length,
    hot_remarketing_messages: hotLinks.length,
    campaigns: new Set(funnelPlan.flows.map(item => item.campaign_code)).size,
    adsets: funnelPlan.flows.length,
    ads: funnelPlan.items.length,
  })}`);

  const creativeWithImage = await page.locator('.creative-preview img').count();
  const result = {
    since: '2026-07-15',
    until: '2026-08-03',
    scanned_posts: scannedCount,
    imported_links: importedLinks.length,
    creative_previews: await page.locator('.creative-preview').count(),
    creative_with_image: creativeWithImage,
    sample_links_used: sample.length,
    campaigns: campaignCount,
    adsets: plan.flows.length,
    ads: plan.items.length,
  };
  console.log(`LIVE_PLANNER_RESULT ${JSON.stringify(result)}`);
  await page.screenshot({ path: testInfo.outputPath('live-creatives-imported.png'), fullPage: true });
});
