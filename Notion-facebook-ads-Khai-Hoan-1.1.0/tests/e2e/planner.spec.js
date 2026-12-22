const { test, expect } = require('@playwright/test');

const SUBNAV_VIEWS = new Set(['funnel', 'audiences', 'placements', 'budgets']);

test('Meta connection inventory selects Page without changing account', async ({page},testInfo)=>{
  await page.route('**/api/meta/credentials',route=>route.fulfill({json:{ok:true,can_update:true,credential:{source:'env'}}}));
  await page.route('**/api/meta/pages',route=>route.fulfill({json:{ok:true,default_page_id:'492651163923601',pages:[{id:'492651163923601',name:'Page Khải Hoàn',has_token:true}]}}));
  for(const size of [{width:1700,height:1200},{width:1366,height:768}]){
    await page.setViewportSize(size);
    await page.locator('#openMetaConnectionButton').click();
    await expect(page.locator('#metaConnectionAssets')).toContainText('Tài khoản chính · Đang dùng');
    await expect(page.locator('[data-connection-page="999"]')).toBeDisabled();
    await expect(page.locator('#metaAccessTokenInput')).toBeHidden();
    await page.screenshot({path:testInfo.outputPath(`meta-connection-${size.width}.png`),fullPage:true});
    await page.locator('[data-connection-page="492651163923601"]').click();
    await expect(page.locator('#pagePostsPage')).toHaveValue('492651163923601');
    await page.locator('#closePagePostsDialog').click();
    for(const id of ['linksInput','openPagePostsButton','linkSelectionList','campaignList','flowList','plannerActionbar']){
      const element=page.locator('#'+id);await element.scrollIntoViewIfNeeded();
      const visible=await element.evaluate(el=>{const r=el.getBoundingClientRect();return r.height>0&&r.top<innerHeight&&r.bottom>0;});
      expect(visible,`${size.width}: ${id}`).toBe(true);
    }
  }
});

test('unassigned article hint stays below its heading', async ({page}, testInfo) => {
  await addPlannerLinks(page, 'https://facebook.com/posts/layout-check');
  const card=page.locator('#articleList .article-card').first();
  await card.scrollIntoViewIfNeeded();
  const boxes=await card.evaluate(el=>{
    const heading=el.querySelector('.article-head').getBoundingClientRect();
    const hint=el.querySelector('.empty-state').getBoundingClientRect();
    const bounds=el.getBoundingClientRect();
    return {gap:hint.top-heading.bottom,inside:hint.bottom<=bounds.bottom,overflow:el.scrollWidth>el.clientWidth+1};
  });
  expect(boxes.gap).toBeGreaterThanOrEqual(0);
  expect(boxes.inside).toBe(true);
  expect(boxes.overflow).toBe(false);
  await page.screenshot({path:testInfo.outputPath('assigned-content-layout.png'),fullPage:true});
});
function appViewButton(page, view) {
  const scope = SUBNAV_VIEWS.has(view) ? '.app-subnav' : '.app-nav';
  return page.locator(`${scope} [data-app-view="${view}"]`).first();
}

async function addPlannerLinks(page, values) {
  const text = Array.isArray(values) ? values.join('\n') : values;
  await page.locator('#linksInput').fill(text);
  await page.locator('#linksInput').press('Enter');
}

async function openVideoFlow(page) {
  await page.locator('[data-campaign="ENG_BASE"]').click();
  await page.locator('[data-location="Trên quảng cáo của bạn"]').click();
  await page.locator('[data-adset="ENG_VIDEO_COLD"]').click();
  await page.locator('#audienceSelect').selectOption('AUD_BROAD_PHAN_THIET');
  if (!await page.locator('#budgetAmount').inputValue()) {
    await page.locator('#budgetSelect').evaluate(select => {
      const preferred = [...select.options].find(option => option.value === 'BUD_DAILY_800_PHP')
        || [...select.options].find(option => option.value);
      select.value = preferred ? preferred.value : '';
      select.dispatchEvent(new Event('change', { bubbles: true }));
    });
  }
  if (!await page.locator('#budgetAmount').inputValue()) {
    await page.locator('#budgetAmount').evaluate(input => {
      input.value = '10';
      input.dispatchEvent(new Event('input', { bubbles: true }));
      input.dispatchEvent(new Event('change', { bubbles: true }));
    });
  }
}

test.beforeEach(async ({ page }) => {
  await page.route('**/api/meta/connection-assets', route => route.fulfill({json:{ok:true,account_id:'act_1',accounts:[{id:'act_1',name:'Tài khoản chính',currency:'USD',account_status:1,is_current:true}],pages:[{id:'492651163923601',name:'Page Khải Hoàn',has_token:true,is_default:true},{id:'999',name:'Page chưa có quyền',has_token:false}],warnings:[]}}));
  await page.route('**/api/meta/status**', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      ok: true,
      configured: true,
      connected: true,
      account: { id: 'act_test', name: 'Tài khoản thử', currency: 'USD' },
    }),
  }));
  await page.route('**/api/meta/pixels', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      ok: true,
      account_id: 'act_test',
      pixels: [{ id: '123456789', name: 'Khải Hoàn Pixel', is_unavailable: false }],
    }),
  }));
  await page.route('**/api/meta/campaigns', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ ok: true, account_id: 'act_test', campaigns: [] }),
  }));
  await page.route('**/api/meta/campaign-tracking', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      ok: true,
      account_id: 'act_test',
      summary: { total: 0, running: 0, paused: 0 },
      campaigns: [],
    }),
  }));
  await page.route('**/api/meta/delivery-issues', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      ok: true,
      account_id: 'act_test',
      summary: { scanned: 0, delivering: 0, not_delivering: 0, error: 0, review: 0, paused: 0, action_required: 0 },
      items: [],
    }),
  }));
  await page.route('**/api/notion/campaign-sync', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      ok: true,
      configured: true,
      created: 0,
      updated: 0,
      skipped_paused: 0,
      rows: [],
    }),
  }));
  await page.route('**/api/campaign-work-items**', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ ok: true, summary: { total: 0, awaiting_campaign: 0, linked: 0, running: 0, with_warnings: 0, notion_pending: 0 }, work_items: [] }),
  }));
  await page.route('**/api/meta/preview**', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      ok: true,
      plan: {
        valid: true,
        compiler: {
          version: '1.0.0',
          knowledge_version: '1.4.2',
          status: 'READY_FOR_META_REVIEW',
          checks: [{ field: 'optimization_goal', status: 'MATCHED' }],
          warnings: [],
          issues: [],
        },
        flows: [{ position: 1, objective: 'OUTCOME_ENGAGEMENT' }],
        blocked_flows: [],
      },
    }),
  }));
  await page.route('**/api/meta/creative-previews', async route => {
    const payload = route.request().postDataJSON();
    const previews = (payload.links || []).map(link => link.includes('creative-preview-test')
      ? {
          link,
          status: 'ready',
          page_name: 'Khải Hoàn Clinic',
          message: 'Creative mẫu hiển thị ngay trong Planner',
          media_type: 'photo',
          thumbnail_url: 'data:image/svg+xml,%3Csvg xmlns="http://www.w3.org/2000/svg" width="64" height="64"%3E%3Crect width="64" height="64" fill="%231877f2"/%3E%3C/svg%3E',
          permalink_url: link,
        }
      : {
          link,
          status: 'unavailable',
          message: '',
          page_name: '',
          media_type: '',
          thumbnail_url: '',
          permalink_url: link,
        });
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        ok: true,
        previews,
        summary: {
          total: previews.length,
          ready: previews.filter(item => item.status === 'ready').length,
          unavailable: previews.filter(item => item.status !== 'ready').length,
        },
      }),
    });
  });
  await page.goto('/');
  await expect(page.locator('#serverText')).toContainText('Backend');
  await page.evaluate(() => localStorage.clear());
  await page.reload();
  await expect(page.locator('#campaignList .choice').first()).toBeVisible();
});

test('Planner chỉ nhập bài Facebook và giao nội dung Notion thẳng qua MCP', async ({ page }, testInfo) => {
  await expect(page.locator('[data-content-input-mode="notion"]')).toHaveCount(0);
  await expect(page.locator('#notionContentPanel')).toHaveCount(0);
  await expect(page.locator('#facebookContentPanel')).toBeVisible();
  await expect(page.locator('.planner-mcp-source-note')).toHaveCount(0);

  for (const viewport of [{ width: 1700, height: 1200 }, { width: 1366, height: 768 }]) {
    await page.setViewportSize(viewport);
    await expect(page.locator('#linksInput')).toBeVisible();
    await expect(page.locator('#openPagePostsButton')).toBeVisible();
    await page.screenshot({
      path: testInfo.outputPath(`planner-facebook-only-${viewport.width}x${viewport.height}.png`),
      fullPage: true,
    });
  }
});

test('lưu Access Token trong tool rồi làm mới danh sách Page mà không giữ token ở trình duyệt', async ({ page }) => {
  const secret = 'EAAB-browser-secret-token-for-playwright';
  let submitted = null;
  let csrfHeader = null;
  await page.route('**/api/auth/me', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ ok: true, authenticated: true, role: 'approver', reviewer: 'Nội bộ', csrf_token: 'csrf-meta' }),
  }));
  await page.route('**/api/meta/credentials', async route => {
    if (route.request().method() === 'POST') {
      submitted = route.request().postDataJSON();
      csrfHeader = await route.request().headerValue('x-csrf-token');
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          ok: true,
          credential: {
            saved: true,
            saved_in_tool: true,
            source: 'tool',
            updated_at: '2026-08-26T12:00:00+00:00',
            validation: {
              identity: { id: '61592693126531', name: 'KhaiHoanWorker2026' },
              pages: [
                { id: '492651163923601', name: 'Phan Thiết' },
                { id: '520285991160651', name: 'Spa Clinic' },
              ],
            },
          },
        }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ ok: true, can_update: true, credential: { saved_in_tool: false, source: 'env', updated_at: '' } }),
    });
  });

  await page.goto('/');
  await page.locator('#openMetaConnectionButton').click();
  await expect(page.locator('#metaConnectionDialog')).toBeVisible();
  await page.locator('#metaTokenDetails summary').click();
  await page.locator('#metaAccessTokenInput').fill(secret);
  await page.locator('#saveMetaAccessTokenButton').click();

  await expect(page.locator('#metaConnectionStatus')).toContainText('2 Page');
  expect(submitted).toEqual({ access_token: secret });
  expect(csrfHeader).toBe('csrf-meta');
  await expect(page.locator('#metaAccessTokenInput')).toHaveValue('');
  const storage = await page.evaluate(() => JSON.stringify(localStorage));
  expect(storage).not.toContain(secret);
});

test('planner modes preserve flows and show funnel and source maps', async ({ page }, testInfo) => {
  await page.getByRole('button', {name:'Gợi ý tên kế hoạch'}).click();
  await expect(page.locator('#planNameInput')).toHaveValue(/^Tự do \|/);
  const planName='Tự do | KH | Tin nhắn | Da dầu | 2026-10-16';
  await page.locator('#planNameInput').fill(planName);
  await expect(page.locator('#plannerWorkflowChoices')).toBeHidden();
  await page.getByRole('radio', {name: /Lập theo nghiệp vụ/}).click();
  await expect(page.locator('#plannerWorkflowChoices')).toBeVisible();
  await expect(page.locator('#plannerModeAssistant')).toBeHidden();
  await page.getByRole('radio', {name: /Lập tự do/}).click();
  await page.route('**/api/planner/funnel-map**', route => route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({ok:true,stages:{cold:[{kind:'draft_flow',position:1,campaign_code:'AWARENESS_BASE',adset_code:'AWR_REACH',audience_codes:['AUD_BROAD_PHAN_THIET'],inferred:false}],warm:[{kind:'draft_flow',position:2,campaign_code:'ENG_BASE',adset_code:'ENG_MESSAGE_CONVERSATIONS',audience_codes:['AUD_ENGAGED_PAGE_365D'],inferred:false}],hot:[{kind:'draft_flow',position:3,campaign_code:'LEADS_BASE',adset_code:'LEAD_MESSENGER',audience_codes:['AUD_MESSAGE_365D'],inferred:false}],unknown:[]},counts:{cold:1,warm:1,hot:1,unknown:0},gaps:[],overlaps:[{severity:'medium',message:'Kiểm tra chuỗi loại trừ giữa ba tầng.'}],warnings:[]})}));
  await page.route('**/api/meta/audiences', route => route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({ok:true,audiences:[]})}));
  await addPlannerLinks(page, 'https://facebook.com/page/posts/planner-mode-test');
  await openVideoFlow(page);
  await page.locator('#addFlowButton').click();
  await page.locator('[data-copy]').click();
  await expect(page.locator('.flow-card')).toHaveCount(2);
  await page.getByRole('radio', {name: /Lập theo nghiệp vụ/}).click(); await page.locator('[data-planner-mode="funnel"]').click();
  await expect(page.locator('[data-planner-mode="funnel"]')).toHaveAttribute('aria-checked', 'true');
  await expect(page.locator('.planner-mode-button.active .planner-mode-status')).toHaveText('✓ Đang dùng');
  await expect(page.locator('.planner-funnel-stage')).toHaveCount(3);
  await expect(page.locator('.flow-card')).toHaveCount(2);
  await page.screenshot({path:testInfo.outputPath('planner-che-do-pheu.png'),fullPage:true});
  await page.getByRole('radio', {name: /Lập theo nghiệp vụ/}).click(); await page.locator('[data-planner-mode="source"]').click();
  await expect(page.locator('[data-planner-mode="source"]')).toHaveAttribute('aria-checked', 'true');
  await expect(page.locator('.planner-source-button:disabled')).toHaveCount(1);
  await expect(page.locator('.planner-source-picker')).toContainText('Người đã xem video');
  await expect(page.locator('.planner-source-picker')).not.toContainText('Từ catalogue');
  await page.locator('[data-planner-source="website"]').click();
  await expect(page.locator('.flow-card')).toHaveCount(2);
  await page.screenshot({path:testInfo.outputPath('planner-che-do-nguon.png'),fullPage:true});
  await page.locator('[data-planner-mode="free"]').click();
  await expect(page.locator('[data-planner-mode="free"]')).toHaveAttribute('aria-checked', 'true');
  await expect(page.locator('#plannerModeAssistant')).toBeHidden();
  await expect(page.locator('.flow-card')).toHaveCount(2);
  await expect(page.locator('#planNameInput')).toHaveValue(planName);
  await page.locator('#previewButton').click();
  await expect(page.locator('#previewContent')).toContainText(planName);
  await page.locator('#closeDialog').click();

  await appViewButton(page, 'funnel').click();
  await expect(page.locator('#funnelView')).toBeVisible();
  await expect(page.locator('#pageTitle')).toHaveText('Toàn cảnh phễu');
  await expect(page.locator('[data-nav-group="brief"]')).toHaveClass(/active/);
  await appViewButton(page, 'planner').click();
  await expect(page.locator('.flow-card')).toHaveCount(2);
});

test('source mode uses explicit audience sources and carries the chosen audience into setup', async ({ page }, testInfo) => {
  await page.route('**/api/planner/catalog', async route => {
    const response = await route.fetch();
    const data = await response.json();
    data.catalog.audiences = [
      {code:'AUD_SOURCE_WEB_READY',name:'Khách website 180 ngày',summary:'Khách đã xem website',funnelStage:'warm',origin:'user',originLabel:'Người dùng tạo',metaAssetState:'linked',metaAssetLabel:'Có tài sản Meta',notionValues:{'Loại tệp đối tượng':'Đối tượng tùy chỉnh','Nguồn đối tượng':'Trang web','Đối tượng tuỳ chỉnh':'999999999999:Website 180 ngày','Pixel/Dataset Meta':'123456789:Pixel'}},
      {code:'AUD_SOURCE_WEB_PENDING',name:'Website chờ Ads thủ gắn tệp',summary:'Bản ghi bàn giao',funnelStage:'warm',origin:'user',originLabel:'Người dùng tạo',metaAssetState:'pending',metaAssetLabel:'Chưa gắn tài sản Meta',notionValues:{'Loại tệp đối tượng':'Đối tượng tùy chỉnh','Nguồn đối tượng':'Trang web','Ghi chú đối tượng':'Chờ gắn tệp'}},
      {code:'AUD_SOURCE_PAGE',name:'Người tương tác Trang 365 ngày',summary:'Nguồn Trang Facebook',funnelStage:'warm',origin:'system',originLabel:'Đồng bộ từ Meta',metaAssetState:'linked',metaAssetLabel:'Có tài sản Meta',metaTranslation:'Dịch từ Meta: Custom Audience nguồn Trang Facebook',notionValues:{'Loại tệp đối tượng':'Đối tượng tùy chỉnh','Đối tượng tuỳ chỉnh':'888888888888:Page engaged'}},
      {code:'AUD_BROAD_KEYWORD_TRAP',name:'Tệp rộng có ghi chú loại trừ',summary:'Không phải tệp website',funnelStage:'cold',origin:'system',originLabel:'Mẫu chuẩn của tool',metaAssetState:'linked',metaAssetLabel:'Có tài sản Meta',notionValues:{'Loại tệp đối tượng':'Tệp rộng','Loại trừ đối tượng':'999999999999:Website Page Pixel'}},
    ];
    await route.fulfill({response,body:JSON.stringify(data),contentType:'application/json'});
  });
  await page.route('**/api/meta/audiences', route => route.fulfill({
    status:200,
    contentType:'application/json',
    body:JSON.stringify({ok:true,audiences:[{id:'999999999999',name:'Website 180 ngày',approximate_count_lower_bound:1000,approximate_count_upper_bound:1000,delivery_status:{description:'This audience is ready for use.'}}]}),
  }));
  await page.reload();
  await addPlannerLinks(page, 'https://facebook.com/page/posts/source-mode-flow');

  await page.getByRole('radio', {name: /Lập theo nghiệp vụ/}).click(); await page.locator('[data-planner-mode="source"]').click();
  await page.locator('[data-planner-source="website"]').click();
  await expect(page.locator('[data-planner-source-audience]')).toHaveCount(2);
  await expect(page.locator('#plannerModeAssistant')).not.toContainText('AUD_BROAD_KEYWORD_TRAP');
  await expect(page.locator('#plannerModeAssistant')).toContainText('Sẵn sàng sử dụng');
  await expect(page.locator('#plannerModeAssistant')).toContainText('Chưa gắn tệp Meta');

  await page.locator('[data-planner-clear-filter]').click();
  await expect(page.locator('[data-planner-source-audience]')).toHaveCount(4);
  await expect(page.locator('.planner-campaign-unavailable')).toHaveCount(0);
  await expect(page.locator('#plannerModeAssistant')).toContainText('Đang xem tất cả tệp và cách chạy');
  await page.locator('[data-planner-source="website"]').click();
  await expect(page.locator('[data-planner-source-audience]')).toHaveCount(2);

  await page.locator('[data-planner-source-audience="AUD_SOURCE_WEB_READY"]').click();
  await expect(page.locator('[data-planner-source-audience="AUD_SOURCE_WEB_READY"]')).toHaveClass(/selected/);
  await expect(page.locator('[data-planner-source-campaign]')).not.toHaveCount(0);
  expect(await page.locator('#plannerModeAssistant').evaluate(element => element.scrollWidth <= element.clientWidth + 1)).toBe(true);
  await page.evaluate(() => document.activeElement?.blur());
  await page.screenshot({path:testInfo.outputPath('planner-theo-nguon-overview.png'),fullPage:true});
  const campaignCode = await page.locator('[data-planner-source-campaign]').first().getAttribute('data-planner-source-campaign');
  await page.locator('[data-planner-source-campaign]').first().click();
  await expect(page.locator(`#campaignList [data-campaign="${campaignCode}"]`)).toHaveClass(/selected/);
  await page.locator('#locationList [data-location]').first().click();
  await page.locator('#adsetList [data-adset]').first().click();
  await expect(page.locator('#audienceSelect')).toHaveValue('AUD_SOURCE_WEB_READY');
  if (!await page.locator('#budgetAmount').inputValue()) {
    await page.locator('#budgetAmount').evaluate(input => {
      input.value = '10';
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
  }
  await page.locator('#addFlowButton').click();
  await expect(page.locator('.planner-source-flow')).toHaveCount(1);
  await expect(page.locator('.planner-source-flow')).toContainText('Khách website 180 ngày');
  if ((page.viewportSize()?.width || 0) <= 560) {
    await page.locator('.planner-source-flow').evaluate(element => element.scrollIntoView({block:'center'}));
    await expect.poll(() => page.evaluate(() => {
      const flow = document.querySelector('.planner-source-flow')?.getBoundingClientRect();
      const actionbar = document.querySelector('.planner > .actionbar')?.getBoundingClientRect();
      return Boolean(flow && actionbar && flow.top >= 0 && flow.bottom < actionbar.top);
    })).toBe(true);
  }
  await page.evaluate(() => document.activeElement?.blur());
  await page.screenshot({path:testInfo.outputPath('planner-theo-nguon-hoan-chinh.png'),fullPage:true});
});

test('funnel planner waits for live context after every flow mutation', async ({ page }, testInfo) => {
  let syncedFlows = [];
  const stageByAdset = { AWR_REACH: 'cold', ENG_MESSAGE_CONVERSATIONS: 'warm', LEAD_MESSENGER: 'hot' };
  await page.route('**/api/planner/live-context', async route => {
    const body = route.request().postDataJSON();
    await new Promise(resolve => setTimeout(resolve, 80));
    syncedFlows = body.flows || [];
    await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({ok:true,context:{updated_at:new Date().toISOString(),summary:{links_count:(body.links||[]).length,selected_count:(body.selected_links||[]).length,flows_count:syncedFlows.length}}})});
  });
  await page.route('**/api/planner/funnel-map**', route => {
    const stages = {cold:[],warm:[],hot:[],unknown:[]};
    syncedFlows.forEach((flow,index) => {const stage=stageByAdset[flow.adset_code]||'unknown';stages[stage].push({kind:'draft_flow',position:index+1,...flow,inferred:false});});
    const counts=Object.fromEntries(Object.entries(stages).map(([stage,items])=>[stage,items.length]));
    return route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({ok:true,stages,counts,gaps:[],overlaps:[],warnings:[]})});
  });
  await addPlannerLinks(page, ['a','b','c','d'].map(value=>`https://facebook.com/page/posts/funnel-${value}`));
  await page.getByRole('radio', {name: /Lập theo nghiệp vụ/}).click(); await page.locator('[data-planner-mode="funnel"]').click();
  await page.evaluate(() => state.catalog.budgets.unshift({code:'BUD_DAILY_ACCOUNT_CURRENCY',name:'Ngân sách theo tiền tệ tài khoản',summary:'Mẫu chưa điền',notionValues:{'Loại ngân sách':'Daily','Ngân sách/ngày':''}}));

  const addFlow = async (campaignCode, adsetCode, audienceCode) => {
    await page.evaluate(({campaignCode,adsetCode}) => {const adset=byCode(state.catalog.adsets,adsetCode);state.campaign=campaignCode;state.location=adset.conversionLocation;state.adset=adsetCode;renderCampaigns();renderLocations();renderAdsets();openSetup();}, {campaignCode,adsetCode});
    await page.locator('#audienceSelect').selectOption(audienceCode);
    if (!await page.locator('#budgetAmount').inputValue()) await page.locator('#budgetAmount').evaluate(input=>{input.value='50';input.dispatchEvent(new Event('input',{bubbles:true}));});
    await page.locator('#addFlowButton').click();
  };
  const boardCounts = () => page.locator('.planner-funnel-stage header b').allTextContents();
  await page.locator('[data-planner-funnel-add="cold"]').click();
  await expect(page.locator('.planner-campaign-unavailable')).not.toHaveCount(0);
  await expect(page.locator('.planner-campaign-unavailable').first()).toContainText('Không có nhóm quảng cáo thuộc tầng này');
  await addFlow('AWARENESS_BASE','AWR_REACH','AUD_BROAD_PHAN_THIET');
  await expect(page.locator('#budgetSelect option').last()).toHaveAttribute('value', 'BUD_DAILY_ACCOUNT_CURRENCY');
  await expect(page.locator('#budgetSelect option').last()).toContainText('(mẫu — cần điền số tiền)');
  await expect.poll(boardCounts).toEqual(['1','0','0']);
  console.log('BẢNG SAU FLOW COLD: cold=1 warm=0 hot=0');
  await page.locator('[data-planner-funnel-add="warm"]').click();
  await addFlow('ENG_BASE','ENG_MESSAGE_CONVERSATIONS','AUD_ENGAGED_PAGE_365D');
  await expect.poll(boardCounts).toEqual(['1','1','0']);
  console.log('BẢNG SAU FLOW WARM: cold=1 warm=1 hot=0');
  await page.locator('[data-planner-funnel-add="hot"]').click();
  await addFlow('LEADS_BASE','LEAD_MESSENGER','AUD_MESSAGE_365D');
  await expect.poll(boardCounts).toEqual(['1','1','1']);
  console.log('BẢNG SAU FLOW HOT: cold=1 warm=1 hot=1');
  await page.locator('#plannerModeAssistant').scrollIntoViewIfNeeded();
  await page.screenshot({path:testInfo.outputPath('planner-funnel-live-1-1-1.png'),fullPage:true,timeout:30000});
});

test('dựng phễu mẫu cho 4 bài tạo đủ 3 tầng và chỉ điền ghi chú loại trừ', async ({ page }, testInfo) => {
  let syncedFlows = [];
  const reviewWrites = [];
  page.on('request', request => {
    if (request.method() === 'POST' && new URL(request.url()).pathname === '/api/reviews') {
      reviewWrites.push(request.url());
    }
  });
  const stageByAdset = {
    ENG_VIDEO_COLD: 'cold',
    ENG_EVENT_RESPONSES: 'warm',
    ENG_MESSAGE_LEADS: 'hot',
  };
  await page.route('**/api/planner/live-context', async route => {
    const body = route.request().postDataJSON();
    syncedFlows = body.flows || [];
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        ok: true,
        context: {
          updated_at: new Date().toISOString(),
          summary: {
            links_count: (body.links || []).length,
            selected_count: (body.selected_links || []).length,
            flows_count: syncedFlows.length,
          },
        },
      }),
    });
  });
  await page.route('**/api/planner/funnel-map**', route => {
    const stages = { cold: [], warm: [], hot: [], unknown: [] };
    syncedFlows.forEach((flow, index) => {
      const stage = stageByAdset[flow.adset_code] || 'unknown';
      stages[stage].push({ kind: 'draft_flow', position: index + 1, ...flow, inferred: false });
    });
    const counts = Object.fromEntries(Object.entries(stages).map(([stage, items]) => [stage, items.length]));
    return route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ ok: true, stages, counts, gaps: [], overlaps: [], warnings: [] }),
    });
  });

  const catalogResponsePromise = page.waitForResponse(response =>
    response.url().includes('/api/planner/catalog') && response.request().method() === 'GET'
  );
  await page.reload();
  const catalogResponse = await catalogResponsePromise;
  expect(catalogResponse.ok()).toBeTruthy();
  const catalogPayload = await catalogResponse.json();
  const blueprint = catalogPayload.catalog?.funnelBlueprints?.find(item => item.code === 'FUNNEL_MSG_3T');
  expect(blueprint?.stages).toHaveLength(3);
  await page.getByRole('radio', {name: /Lập theo nghiệp vụ/}).click(); await page.locator('[data-planner-mode="funnel"]').click();
  const buildFromTemplateButton = page.getByRole('button', { name: 'Dựng phễu từ mẫu', exact: true });
  await expect(buildFromTemplateButton).toBeVisible();

  await addPlannerLinks(page, ['1', '2', '3', '4']
    .map(value => `https://facebook.com/khaihoan/posts/blueprint-${value}`));
  const audienceCodes = ['AUD_BROAD_PHAN_THIET', 'AUD_ENGAGED_PAGE_365D', 'AUD_MESSAGE_365D'];
  const audiencesBefore = await page.evaluate(codes => Object.fromEntries(codes.map(code => {
    const audience = byCode(state.catalog.audiences, code);
    return [code, structuredClone(audience?.notionValues?.['Loại trừ đối tượng'] ?? null)];
  })), audienceCodes);
  const audienceNames = await page.evaluate(codes => Object.fromEntries(codes.map(code => {
    const audience = byCode(state.catalog.audiences, code);
    return [code, audience?.name || code];
  })), audienceCodes);
  await expect(buildFromTemplateButton).toBeVisible();
  await buildFromTemplateButton.click();

  await expect(page.locator('.flow-card')).toHaveCount(3);
  await expect.poll(() => page.locator('.planner-funnel-stage header b').allTextContents())
    .toEqual(['1', '1', '1']);
  const expectedNotes = [
    `Tầng lớn loại trừ: ${audienceNames.AUD_ENGAGED_PAGE_365D}, ${audienceNames.AUD_MESSAGE_365D}`,
    `Tầng giữa loại trừ: ${audienceNames.AUD_MESSAGE_365D}`,
  ];
  await expect(page.locator('#operatorNoteInput')).toHaveValue(expectedNotes.join('\n'));
  expect(await page.evaluate(() => state.flows.every(flow => flow.link_urls.length === 4))).toBeTruthy();
  expect(await page.evaluate(() => state.flows.every(flow => flow.handoff_status === 'DRAFT'))).toBeTruthy();
  expect(await page.evaluate(() => state.flows.every(flow => !('suggested_exclusion_ids' in flow)))).toBeTruthy();
  expect(reviewWrites).toHaveLength(0);
  const audiencesAfter = await page.evaluate(codes => Object.fromEntries(codes.map(code => {
    const audience = byCode(state.catalog.audiences, code);
    return [code, structuredClone(audience?.notionValues?.['Loại trừ đối tượng'] ?? null)];
  })), audienceCodes);
  expect(audiencesAfter).toEqual(audiencesBefore);
  console.log('BẢNG PHỄU MẪU: cold=1 warm=1 hot=1');
  console.log(`GHI CHÚ ADS THỦ:\n${expectedNotes.join('\n')}`);
  console.log(`LOẠI TRỪ ĐỐI TƯỢNG TRƯỚC/SAU KHÔNG ĐỔI: ${JSON.stringify(audiencesAfter)}`);
  await page.locator('#plannerModeAssistant').scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath('planner-funnel-blueprint-4-bai-1-1-1.png'), fullPage: true });
  await page.locator('[data-edit]').first().click();
  await page.locator('[data-planner-fill-exclusions]').click();
  await page.locator('.flow-notes-editor summary').click();
  await expect(page.locator('#operatorNoteInput')).toHaveValue(expectedNotes.join('\n'));
  await page.locator('.flow-notes-editor').scrollIntoViewIfNeeded();
  await page.locator('.flow-notes-editor').screenshot({ path: testInfo.outputPath('planner-funnel-blueprint-ghi-chu-ads-thu.png') });
});

test('tab Phễu có trạng thái rỗng và cả 8 tab vẫn điều hướng được', async ({ page }, testInfo) => {
  const consoleErrors = [];
  page.on('console', message => { if (message.type() === 'error') consoleErrors.push(message.text()); });
  await page.route('**/api/meta/campaigns', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ ok: true, account_id: 'act_test', campaigns: [] }),
  }));
  await page.route('**/api/meta/delivery-issues', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ ok: true, summary: {}, campaigns: [] }),
  }));
  await page.route('**/api/meta/campaign-tracking', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ ok: true, summary: { total: 0, running: 0, paused: 0 }, campaigns: [] }),
  }));
  await page.route('**/api/notion/campaign-sync', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ ok: true, configured: false, created: 0, updated: 0, message: 'Chưa cấu hình database Quản lý Campaign.' }),
  }));
  await page.route('**/api/meta/audiences', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ ok: true, account_id: 'act_test', audiences: [] }),
  }));
  await page.route('**/api/planner/funnel-map**', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ ok: true, stages: { cold: [], warm: [], hot: [], unknown: [] }, counts: { cold: 0, warm: 0, hot: 0, unknown: 0 }, gaps: [], overlaps: [], warnings: ['Không đọc được chiến dịch Meta.'] }),
  }));

  await page.locator('[data-app-view="funnel"]').click();
  await expect(page.locator('#funnelView')).toContainText('Chưa chọn bài và flow nào trong Planner');
  await expect(page.locator('.funnel-warnings')).toContainText('Không đọc được chiến dịch Meta');
  await page.screenshot({ path: testInfo.outputPath('funnel-trang-thai-rong.png'), fullPage: true });

  for (const view of ['planner', 'funnel', 'reviews', 'delivery', 'audiences', 'placements', 'budgets']) {
    if (SUBNAV_VIEWS.has(view)) { await page.locator('[data-nav-group="brief"]').click(); await expect(page.locator('.app-subnav-frame')).toBeVisible(); }
    await appViewButton(page, view).click();
    await expect(appViewButton(page, view)).toHaveClass(/active/);
  }
  expect(consoleErrors).toEqual([]);
});

test('toàn cảnh phễu liệt kê từng nhóm và chỉ mở cấu trúc ba tầng khi được chọn', async ({ page }, testInfo) => {
  await page.route('**/api/planner/funnel-map**', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      ok: true,
      stages: {
        cold: [
          { kind: 'draft_flow', position: 1, campaign_code: 'ENG_BASE', adset_code: 'ENG_VIDEO_COLD', audience_codes: ['AUD_BROAD_PHAN_THIET'], inferred: false },
          { kind: 'meta_campaign', id: '120248899951760657', name: 'Tin nhắn - Khách hàng tiềm năng', status: 'ACTIVE', inferred: true },
        ],
        warm: [{ kind: 'draft_flow', position: 2, campaign_code: 'ENG_BASE', adset_code: 'ENG_POST_WARM', audience_codes: ['AUD_ENGAGED_WARM'], stage_basis: 'audience', inferred: false }],
        hot: [],
        unknown: [],
      },
      counts: { cold: 2, warm: 1, hot: 0, unknown: 0 },
      gaps: [{ code: 'NO_HOT', severity: 'low', message: 'Chưa có flow tầng cuối.' }],
      overlaps: [{ stage_a: 'cold', stage_b: 'warm', message: 'Tầng lạnh chưa loại trừ đầy đủ tệp tầng giữa.' }],
      warnings: ['Chưa đọc được một phần tài sản Meta; flow nội bộ vẫn được hiển thị.'],
    }),
  }));

  await addPlannerLinks(page, 'https://facebook.com/page/posts/funnel-flow-test');
  await openVideoFlow(page);
  await page.locator('#addFlowButton').click();
  await expect(page.locator('.flow-card')).toHaveCount(1);
  await page.locator('[data-app-view="funnel"]').click();

  await expect(page.locator('.funnel-overview-card')).toHaveCount(2);
  await expect(page.locator('.funnel-overview-card').first()).toContainText('Kế hoạch đang soạn');
  await expect(page.locator('.funnel-overview-card').nth(1)).toContainText('Tin nhắn - Khách hàng tiềm năng');
  await expect(page.locator('.funnel-columns')).toHaveCount(0);
  if (testInfo.project.name === 'máy tính') {
    for (const viewport of [{ width: 1700, height: 1200 }, { width: 1366, height: 768 }]) {
      await page.setViewportSize(viewport);
      const layout = await page.evaluate(() => Object.fromEntries(
        ['funnelView'].map(id => {
          const box = document.getElementById(id).getBoundingClientRect();
          return [id, { height: box.height, top: box.top, bottom: box.bottom, inViewport: box.height > 0 && box.top < innerHeight && box.bottom > 0 }];
        }).concat([
          ['search', (() => { const box = document.querySelector('[data-funnel-search]').getBoundingClientRect(); return { height: box.height, top: box.top, bottom: box.bottom, inViewport: box.height > 0 && box.top < innerHeight && box.bottom > 0 }; })()],
          ['firstCard', (() => { const box = document.querySelector('.funnel-overview-card').getBoundingClientRect(); return { height: box.height, top: box.top, bottom: box.bottom, inViewport: box.height > 0 && box.top < innerHeight && box.bottom > 0 }; })()],
        ])
      ));
      const verticalGap = await page.evaluate(() => {
        const warning = document.querySelector('.funnel-warnings p')?.getBoundingClientRect();
        const overview = document.querySelector('.funnel-overview').getBoundingClientRect();
        return warning ? Math.round(overview.top - warning.bottom) : Math.round(overview.top - document.getElementById('funnelView').getBoundingClientRect().top);
      });
      const warningHeight = await page.locator('.funnel-warnings p').evaluate(element => Math.round(element.getBoundingClientRect().height));
      console.log(`DANH SÁCH PHỄU ${viewport.width}x${viewport.height}: ${JSON.stringify({ ...layout, verticalGap, warningHeight })}`);
      expect(layout.funnelView.inViewport).toBe(true);
      expect(layout.search.inViewport).toBe(true);
      expect(layout.firstCard.inViewport).toBe(true);
      expect(verticalGap).toBeLessThanOrEqual(28);
      expect(warningHeight).toBeLessThanOrEqual(28);
    }
    await page.setViewportSize({ width: 1700, height: 1200 });
    await page.screenshot({ path: testInfo.outputPath('funnel-danh-sach-1700x1200.png'), fullPage: true });
  }
  await page.locator('[data-funnel-search]').fill('Tin nhắn');
  await expect(page.locator('.funnel-overview-card')).toHaveCount(1);
  await page.locator('[data-funnel-search]').fill('');
  await expect(page.locator('.funnel-overview-card')).toHaveCount(2);
  await page.getByRole('button', { name: /Xem cấu trúc Kế hoạch đang soạn/ }).click();
  await expect(page.locator('.funnel-stage-cold')).toContainText('ENG_VIDEO_COLD');
  await expect(page.locator('.funnel-stage-warm')).toContainText('ENG_POST_WARM');
  await expect(page.locator('.funnel-stage-warm')).toContainText('AUD_ENGAGED_WARM');
  await expect(page.locator('.funnel-stage-warm .funnel-inferred')).toHaveCount(0);
  await expect(page.locator('.funnel-detail')).not.toContainText('Tin nhắn - Khách hàng tiềm năng');
  await expect(page.locator('.funnel-unknown')).toHaveCount(0);
  await expect(page.locator('.funnel-warnings')).toContainText('flow nội bộ vẫn được hiển thị');
  await expect(page.locator('.funnel-alert').first()).toHaveClass(/high/);
  await page.screenshot({ path: testInfo.outputPath('funnel-co-flow.png'), fullPage: true });

  await page.getByRole('button', { name: 'Quay lại danh sách phễu' }).click();
  await page.getByRole('button', { name: /Xem cấu trúc Tin nhắn - Khách hàng tiềm năng/ }).click();
  await expect(page.locator('.funnel-stage-cold')).toContainText('Tin nhắn - Khách hàng tiềm năng');
  await expect(page.locator('.funnel-stage-cold .funnel-inferred')).toContainText('Suy đoán từ mục tiêu chiến dịch');

  await page.getByRole('button', { name: 'Quay lại danh sách phễu' }).click();
  await page.getByRole('button', { name: /Xem cấu trúc Kế hoạch đang soạn/ }).click();
  await page.evaluate(() => { state.catalog.adsets[0].funnelStage = 'hot'; });
  await expect(page.locator('.funnel-stage-hot [data-funnel-add-stage="hot"]')).toContainText('Thêm flow phễu cuối');
  await page.locator('.funnel-stage-hot [data-funnel-add-stage="hot"]').click();
  await expect(page.locator('#setupStage')).toBeVisible();
  await expect(page.locator('[data-adset].selected')).toHaveAttribute('data-adset', await page.evaluate(() => state.catalog.adsets[0].code));
});

test('làm kế hoạch mới nằm cùng hàng phiếu giao việc và không còn nút GPT MCP', async ({ page }, testInfo) => {
  await expect(page.locator('#openAiBridgeButton')).toHaveCount(0);
  await expect(page.locator('#resetButton')).toBeVisible();
  await expect(page.locator('.app-nav-frame > #resetButton')).toHaveCount(1);
  const alignment = await page.evaluate(() => {
    const nav = document.querySelector('.app-nav');
    const reset = document.querySelector('#resetButton');
    const navBox = nav.getBoundingClientRect();
    const resetBox = reset.getBoundingClientRect();
    return { navTop: Math.round(navBox.top), resetTop: Math.round(resetBox.top), navBottom: Math.round(navBox.bottom), resetBottom: Math.round(resetBox.bottom) };
  });
  expect(alignment.resetTop).toBe(alignment.navTop);
  expect(alignment.resetBottom).toBe(alignment.navBottom);
  await page.screenshot({ path: testInfo.outputPath('thanh-phieu-giao-viec-thu-gon.png'), fullPage: true });
  await expect(page.locator('#openKnowledgeButton')).toHaveCount(0);
  await expect(page.locator('#reviewExportButton')).toHaveCount(0);
  await expect(page.locator('#knowledgeDialog')).toHaveCount(0);
  await expect(page.locator('#exportView')).toHaveCount(0);
});

test('hiển thị nhanh creative của bài viết nhưng không chặn link không đọc được', async ({ page }) => {
  await addPlannerLinks(page, [
    'https://facebook.com/page/posts/creative-preview-test',
    'https://facebook.com/page/posts/no-access',
  ]);

  await expect(page.locator('.creative-preview')).toHaveCount(1);
  await expect(page.locator('.creative-preview')).toContainText('Khải Hoàn Clinic');
  await expect(page.locator('.link-select-card').first().locator('.page-label-chip').first()).toContainText('Khải Hoàn Clinic');
  await expect(page.locator('.creative-preview')).toContainText('Creative mẫu hiển thị ngay trong Planner');
  await expect(page.locator('.creative-preview img')).toHaveAttribute('loading', 'lazy');
  await expect(page.locator('.creative-preview-status.unavailable')).toHaveCount(1);
  await expect(page.locator('.creative-preview-status.unavailable')).toContainText('vẫn có thể lập kế hoạch');
  const firstPostLink = page.locator('.plan-post-link').first();
  await expect(firstPostLink).toHaveAttribute('href', 'https://facebook.com/page/posts/creative-preview-test');
  await expect(firstPostLink).toHaveAttribute('target', '_blank');
  await expect(firstPostLink).toHaveAttribute('rel', 'noopener noreferrer');
  await expect(page.locator('#selectedLinkCount')).toHaveText('2/2 bài đang chọn');
  const previewLayout = await page.locator('.creative-preview').evaluate(element => {
    const image = element.querySelector('img').getBoundingClientRect();
    const copy = element.querySelector('.creative-preview-copy').getBoundingClientRect();
    const card = element.closest('.link-select-card').getBoundingClientRect();
    return {
      separated: image.right <= copy.left,
      insideCard: copy.right <= card.right && image.bottom <= card.bottom,
    };
  });
  expect(previewLayout.separated).toBeTruthy();
  expect(previewLayout.insideCard).toBeTruthy();
});

test('nhấn Enter thêm từng link và giữ nguyên các bài đã thêm trước đó', async ({ page }, testInfo) => {
  const first = 'https://facebook.com/page/posts/add-by-enter-1';
  const second = 'https://facebook.com/page/posts/add-by-enter-2';

  await page.locator('#linksInput').fill(first);
  await expect(page.locator('.link-select-card')).toHaveCount(0);
  await page.locator('#adNameInput').click();
  await expect(page.locator('.link-select-card')).toHaveCount(0);
  await page.locator('#linksInput').focus();
  await page.locator('#linksInput').press('Enter');
  await expect(page.locator('#linksInput')).toHaveValue('');
  await expect(page.locator('.link-select-card')).toHaveCount(1);
  await expect(page.locator('.link-select-card').first()).toContainText(first);

  await page.locator('#linksInput').fill(second);
  await page.locator('#addLinkButton').click();
  await expect(page.locator('#linksInput')).toHaveValue('');
  await expect(page.locator('.link-select-card')).toHaveCount(2);
  await expect(page.locator('.link-select-card').first()).toContainText(first);
  await expect(page.locator('.link-select-card').nth(1)).toContainText(second);
  await expect(page.locator('#selectedLinkCount')).toContainText('2/2');
  await page.screenshot({ path: testInfo.outputPath('planner-add-links-with-enter.png'), fullPage: true });
});

test('imports Page posts by date without duplicating existing links', async ({ page }) => {
  const firstLink = 'https://facebook.com/page/posts/creative-preview-test-1';
  const secondLink = 'https://facebook.com/page/posts/creative-preview-test-2';
  await page.route('**/api/meta/page-posts?**', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      ok: true,
      page_id: '111',
      page_name: 'Khai Hoan Clinic',
      since: '2026-07-01',
      until: '2026-07-07',
      posts: [
        {
          link: firstLink,
          permalink_url: firstLink,
          object_story_id: '111_1',
          status: 'ready',
          page_name: 'Khai Hoan Clinic',
          message: 'Existing Planner post',
          created_time: '2026-07-07T08:00:00+0000',
          media_type: 'photo',
          thumbnail_url: 'data:image/svg+xml,%3Csvg xmlns="http://www.w3.org/2000/svg" width="72" height="72"%3E%3Crect width="72" height="72" fill="%231877f2"/%3E%3C/svg%3E',
        },
        {
          link: secondLink,
          permalink_url: secondLink,
          object_story_id: '111_2',
          status: 'ready',
          page_name: 'Khai Hoan Clinic',
          message: 'New post selected by date',
          created_time: '2026-07-06T08:00:00+0000',
          media_type: 'photo',
          thumbnail_url: '',
        },
      ],
      summary: { total: 2, truncated: false, max_posts: 500 },
    }),
  }));
  await addPlannerLinks(page, firstLink);
  await page.locator('#openPagePostsButton').click();
  await expect(page.locator('#pagePostsDialog')).toHaveAttribute('open', '');
  await page.locator('#pagePostsSince').fill('2026-07-01');
  await page.locator('#pagePostsUntil').fill('2026-07-07');
  await page.locator('#loadPagePostsButton').click();

  await expect(page.locator('.page-post-card')).toHaveCount(2);
  await expect(page.locator('.page-post-card.already-added')).toHaveCount(1);
  await expect(page.locator('.page-post-card').first().locator('.page-label-chip')).toContainText('Khai Hoan Clinic');
  await expect(page.locator('#pagePostsStatus')).toContainText('1 bài đang chọn');
  await page.locator('#addPagePostsButton').click();

  await expect(page.locator('#linksInput')).toHaveValue('');
  await expect(page.locator('.link-select-card')).toHaveCount(2);
  await expect(page.locator('.link-select-card').first()).toContainText(firstLink);
  await expect(page.locator('.link-select-card').nth(1)).toContainText(secondLink);
  await expect(page.locator('.link-select-card').nth(1).locator('.page-label-chip').first()).toContainText('Khai Hoan Clinic');
  await expect(page.locator('.creative-preview')).toHaveCount(2);
});

test('chọn đúng Page khi token quản lý nhiều Page và ghi nhớ lựa chọn', async ({ page }) => {
  await page.route('**/api/meta/pages', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      ok: true,
      default_page_id: '111',
      pages: [
        { id: '111', name: 'Khải Hoàn Phan Thiết', has_token: true, is_default: true },
        { id: '222', name: 'Khải Hoàn Spa Clinic', has_token: true, is_default: false },
      ],
    }),
  }));
  await page.route('**/api/meta/page-posts?**', route => {
    expect(new URL(route.request().url()).searchParams.get('page_id')).toBe('222');
    return route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        ok: true,
        page_id: '222',
        page_name: 'Khải Hoàn Spa Clinic',
        posts: [{
          permalink_url: 'https://facebook.com/spa/posts/1',
          object_story_id: '222_1',
          status: 'ready',
          page_name: 'Khải Hoàn Spa Clinic',
          message: 'Bài của Page Spa',
          created_time: '2026-08-12T08:00:00+0000',
          media_type: 'photo',
          thumbnail_url: '',
        }],
        summary: { total: 1, truncated: false, max_posts: 500, source: 'meta', stale: false },
      }),
    });
  });

  await page.locator('#openPagePostsButton').click();
  await expect(page.locator('#pagePostsPage option')).toHaveCount(3);
  await page.locator('#pagePostsPage').selectOption('222');
  await page.locator('#loadPagePostsButton').click();
  await expect(page.locator('.page-post-card')).toContainText('Khải Hoàn Spa Clinic');
  await expect(page.locator('.page-post-card .page-label-chip')).toContainText('Khải Hoàn Spa Clinic');

  await page.locator('#cancelPagePostsButton').click();
  await page.locator('#openPagePostsButton').click();
  await expect(page.locator('#pagePostsPage')).toHaveValue('222');
});

test('Page post search does not remain loading when Meta returns no posts', async ({ page }) => {
  await page.route('**/api/meta/page-posts?**', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      ok: true,
      posts: [],
      summary: { total: 0, truncated: false, max_posts: 500, source: 'meta', stale: false },
    }),
  }));
  await page.locator('#openPagePostsButton').click();
  await page.locator('#loadPagePostsButton').click();

  await expect(page.locator('#pagePostsStatus')).toContainText('Không tìm thấy bài viết');
  await expect(page.locator('#pagePostsStatus')).not.toContainText('Đang đọc');
});

test('Page post search shows the Page permission error and exits loading', async ({ page }) => {
  await page.route('**/api/meta/page-posts?**', route => route.fulfill({
    status: 400,
    contentType: 'application/json',
    body: JSON.stringify({
      ok: false,
      error: 'Không thể đọc Page. Hãy cấu hình META_PAGE_ACCESS_TOKEN.',
    }),
  }));
  await page.locator('#openPagePostsButton').click();
  await page.locator('#loadPagePostsButton').click();

  await expect(page.locator('#loadPagePostsButton')).toHaveText('Tìm bài viết');
  await expect(page.locator('#loadPagePostsButton')).toBeEnabled();
  await expect(page.locator('#pagePostsStatus')).toContainText('Kiểm tra quyền đọc Page');
  await expect(page.locator('#pagePostsList')).toContainText('META_PAGE_ACCESS_TOKEN');
  await expect(page.locator('#pagePostsStatus')).not.toContainText('Đang đọc');
});

test('bàn giao Ads thủ không yêu cầu đăng nhập hoặc duyệt', async ({ page }) => {
  await page.locator('[data-app-view="reviews"]').click();
  await expect(page.locator('#approverDialog')).toHaveCount(0);
  await expect(page.locator('#approverKey')).toHaveCount(0);
  await expect(page.locator('.review-auth-card')).toHaveCount(0);
  await expect(page.locator('#reviewHandoffBanner')).toContainText('Không cần đăng nhập');
  await expect(page.locator('#reviewActions')).toBeHidden();
});

test('lập hai bài với một cách chạy và hủy sửa an toàn', async ({ page }, testInfo) => {
  await addPlannerLinks(page, [
    'https://facebook.com/post-a',
    'https://fb.watch/video-b',
  ]);
  await openVideoFlow(page);
  await expect(page.locator('#placementSelect')).toBeVisible();
  await expect(page.locator('#budgetSelect')).toBeVisible();
  await expect(page.locator('#placementSelect')).not.toHaveValue('');
  await expect(page.locator('#placementPresetPreview')).toContainText(/Facebook|Instagram|Messenger|Audience Network/);
  await expect(page.locator('#budgetPresetPreview')).toContainText('Tiền');
  await expect(page.locator('#budgetCurrency')).toHaveText('USD');
  await page.screenshot({ path: testInfo.outputPath('cau-hinh-planner-gon.png'), fullPage: true });
  await page.locator('#addFlowButton').click();

  await expect(page.locator('#summaryText')).toContainText('2 bài Facebook · 1 chỉ dẫn · 2 mục');
  await expect(page.locator('.flow-card')).toContainText('Phan Thiết');
  await expect(page.locator('.article-card')).toHaveCount(2);

  await page.getByRole('button', { name: 'Sửa' }).click();
  await expect(page.locator('#changeSelection')).toHaveText('Hủy chỉnh sửa');
  await page.locator('#changeSelection').click();
  await expect(page.locator('.flow-card')).toHaveCount(1);
  await expect(page.locator('#selectionStage')).toBeVisible();
  const floatingLayers = await page.evaluate(() => {
    const toast = document.querySelector('#toast').getBoundingClientRect();
    const actions = document.querySelector('#plannerActionbar').getBoundingClientRect();
    return { toastBottom: toast.bottom, actionTop: actions.top };
  });
  expect(floatingLayers.toastBottom).toBeLessThanOrEqual(floatingLayers.actionTop);
  await page.screenshot({ path: testInfo.outputPath('planner-hoan-chinh.png'), fullPage: true });
});

test('ghi chú kế hoạch và bàn giao flow được lưu, sửa và xem trước', async ({ page }) => {
  await addPlannerLinks(page, 'https://facebook.com/post-note-test');
  await page.locator('#planNoteInput').fill('Ưu tiên kiểm tra phễu khách lạnh.');
  await openVideoFlow(page);
  await page.locator('.flow-notes-editor summary').click();
  await page.locator('#contentNoteInput').fill('Bài chứng thực khách hàng.');
  await page.locator('#aiNoteInput').fill('Nên thử thêm tầng xem video.');
  await page.locator('#operatorNoteInput').fill('Kiểm tra lại lịch chạy.');
  await page.locator('#handoffStatusSelect').selectOption('READY_FOR_REVIEW');
  await page.locator('#addFlowButton').click();

  await expect(page.locator('.flow-card')).toContainText('Sẵn sàng bàn giao');
  await page.locator('.flow-notes summary').click();
  await expect(page.locator('.flow-notes-content')).toContainText('Bài chứng thực khách hàng.');

  await page.reload();
  await expect(page.locator('#planNoteInput')).toHaveValue('Ưu tiên kiểm tra phễu khách lạnh.');
  await expect(page.locator('.flow-card')).toContainText('Sẵn sàng bàn giao');
  await page.locator('[data-edit]').click();
  await expect(page.locator('#operatorNoteInput')).toHaveValue('Kiểm tra lại lịch chạy.');
  await page.locator('#addFlowButton').click();
  await page.locator('#previewButton').click();
  await expect(page.locator('#previewContent')).toContainText('Ưu tiên kiểm tra phễu khách lạnh.');
  await expect(page.locator('#previewContent')).toContainText('Nên thử thêm tầng xem video.');
});

test('GPT/MCP bridge hướng dẫn AI đọc context trước khi thao tác tool', async ({ page }) => {
  await expect(page.locator('#aiBridgeBar')).toBeHidden();
  await expect(page.locator('#openAiBridgeButton')).toHaveCount(0);
  await expect(page.locator('#aiBridgeTitle')).toContainText('GPT/Codex');
  await expect(page.locator('#aiBridgeHint')).toContainText('MCP');
  await expect(page.locator('#aiBridgeDialog')).toContainText('get_planning_context');
});

test('GPT/MCP giữ ngữ cảnh nhưng không chiếm một thanh riêng trên từng tab', async ({ page }) => {
  const bridge = page.locator('#aiBridgeBar');
  const title = page.locator('#aiBridgeTitle');
  await expect(bridge).toBeHidden();
  await expect(title).toContainText('Planner');

  await page.locator('[data-app-view="audiences"]').click();
  await expect(bridge).toBeHidden();
  await expect(title).toContainText('Tệp đối tượng');

  await page.locator('[data-app-view="placements"]').click();
  await expect(bridge).toBeHidden();
  await expect(title).toContainText('Vị trí quảng cáo');

  await page.locator('[data-app-view="budgets"]').click();
  await expect(bridge).toBeHidden();
  await expect(title).toContainText('Ngân sách');
  await expect(page.locator('#openAiBridgeButton')).toHaveCount(0);
  await expect(page.locator('#copilotDialog')).toHaveCount(0);
});

test('compact Facebook input keeps manual selection without ZIP controls', async ({page}, testInfo) => {
  await expect(page.locator('#exportChatGptPackageButton')).toHaveCount(0);
  await expect(page.locator('#importChatGptResultButton')).toHaveCount(0);
  await expect(page.locator('#linkSelectionActions')).toBeHidden();
  await addPlannerLinks(page, ['https://facebook.com/post-one','https://facebook.com/post-two']);
  await expect(page.locator('#linkSelectionActions')).toBeVisible();
  await page.locator('#clearLinkSelectionButton').click();
  await expect(page.locator('#selectedLinkCount')).toContainText('0/2');
  await page.locator('#selectAllLinksButton').click();
  await expect(page.locator('#selectedLinkCount')).toContainText('2/2');
  await page.screenshot({path:testInfo.outputPath('compact-facebook-input.png'),fullPage:true});
  await page.locator('[data-remove-plan-link-index]').first().click();
  await page.locator('[data-remove-plan-link-index]').first().click();
  await expect(page.locator('#linkSelectionActions')).toBeHidden();
});

test('áp dụng tuần tự một flow cho nhiều link rồi thêm flow riêng cho một link', async ({ page }) => {
  await addPlannerLinks(page, [
    'https://facebook.com/post-a',
    'https://facebook.com/post-b',
  ]);
  await expect(page.locator('#selectedLinkCount')).toHaveText('2/2 bài đang chọn');

  await openVideoFlow(page);
  await page.locator('#addFlowButton').click();
  await expect(page.locator('.flow-card')).toHaveCount(1);
  await expect(page.locator('.flow-card').first()).toContainText('2 bài');

  await page.locator('[data-plan-link-index="1"]').uncheck();
  await expect(page.locator('#selectedLinkCount')).toHaveText('1/2 bài đang chọn');
  await page.locator('[data-campaign="AWARENESS_BASE"]').click();
  await page.locator('#locationList [data-location]').first().click();
  await page.locator('[data-adset="AWR_REACH"]').click();
  await page.locator('#audienceSelect').selectOption('AUD_BROAD_PHAN_THIET');
  if (!await page.locator('#budgetAmount').inputValue()) {
    await page.locator('#budgetSelect').evaluate(select => {
      const preferred = [...select.options].find(option => option.value === 'BUD_DAILY_800_PHP')
        || [...select.options].find(option => option.value);
      select.value = preferred ? preferred.value : '';
      select.dispatchEvent(new Event('change', { bubbles: true }));
    });
  }
  await page.locator('#addFlowButton').click();

  await expect(page.locator('.flow-card')).toHaveCount(2);
  await expect(page.locator('#summaryText')).toContainText('2 bài Facebook · 2 chỉ dẫn · 3 mục');
  await expect(page.locator('.article-card').nth(0).locator('.article-flow')).toHaveCount(2);
  await expect(page.locator('.article-card').nth(1).locator('.article-flow')).toHaveCount(1);

  await page.locator('#previewButton').click();
  await expect(page.locator('#previewContent')).toContainText('2 campaign · 2 nhóm quảng cáo · 3 mục nội dung');
});

test('chặn preset ngân sách không hợp lệ ngay tại Planner', async ({ page }) => {
  await addPlannerLinks(page, 'https://facebook.com/post-a');
  await openVideoFlow(page);
  await page.locator('#budgetAmount').evaluate(input => {
    input.value = '-1';
    input.dispatchEvent(new Event('input', { bubbles: true }));
  });
  await page.locator('#addFlowButton').click();

  await expect(page.locator('#toast')).toContainText('Preset ngân sách chưa có số tiền hợp lệ');
  await expect(page.locator('#budgetSelect')).toBeFocused();
  await expect(page.locator('.flow-card')).toHaveCount(0);
});

test('Planner chỉ chọn preset ngân sách và hiện tóm tắt bàn giao', async ({ page }) => {
  await addPlannerLinks(page, 'https://facebook.com/post-a');
  await openVideoFlow(page);

  await expect(page.locator('#budgetSelect')).toBeVisible();
  await expect(page.locator('#budgetPresetPreview')).toBeVisible();
  await expect(page.locator('#budgetPresetPreview')).toContainText('Cấp');
  await expect(page.locator('#budgetPresetPreview')).toContainText('Tiền');
  await expect(page.locator('#budgetAmount')).not.toHaveValue('');
  await expect(page.locator('#budgetAmount')).toBeHidden();
  await expect(page.locator('#budgetType')).toBeHidden();
  await expect(page.locator('#budgetLevel')).toBeHidden();
  await expect(page.locator('#startTime')).not.toHaveValue('');
  await expect(page.locator('#schedulePresetPreview')).toContainText('Bắt đầu');

  await page.locator('#addFlowButton').click();
  await expect(page.locator('.flow-card')).toContainText(/10 USD|50 USD|800 USD/);
});

test('Mẫu brief giữ ba cột lựa chọn và thẻ chi tiết thẳng hàng', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1700, height: 1200 });
  await addPlannerLinks(page, 'https://facebook.com/post-a');
  await openVideoFlow(page);

  const columns = page.locator('.planner-preset-picker');
  await expect(columns).toHaveCount(3);
  const assertAligned = async label => {
    const layout = await columns.evaluateAll(items => items.map(item => {
      const select = item.querySelector('select').getBoundingClientRect();
      const help = item.querySelector('.field-help').getBoundingClientRect();
      const preview = item.querySelector('.planner-preset-preview').getBoundingClientRect();
      const details = item.querySelector('.planner-preset-preview-grid').getBoundingClientRect();
      return {
        selectTop: select.top,
        selectHeight: select.height,
        helpTop: help.top,
        previewTop: preview.top,
        previewBottom: preview.bottom,
        detailsTop: details.top,
      };
    }));
    const spread = key => Math.max(...layout.map(item => item[key])) - Math.min(...layout.map(item => item[key]));
    console.log(`MẪU BRIEF ${label}:`, JSON.stringify(layout));
    expect(spread('selectTop')).toBeLessThanOrEqual(1);
    expect(spread('selectHeight')).toBeLessThanOrEqual(1);
    expect(spread('helpTop')).toBeLessThanOrEqual(1);
    expect(spread('previewTop')).toBeLessThanOrEqual(1);
    expect(spread('previewBottom')).toBeLessThanOrEqual(1);
    expect(spread('detailsTop')).toBeLessThanOrEqual(1);
  };

  await assertAligned('1700x1200');
  await page.screenshot({
    path: testInfo.outputPath('mau-brief-1700x1200.png'),
    fullPage: true,
    timeout: 30_000,
  });
  await page.setViewportSize({ width: 1366, height: 768 });
  const compactColumns = await page.locator('.planner-preset-picker-grid').evaluate(grid => {
    const template = getComputedStyle(grid).gridTemplateColumns;
    const gridWidth = grid.getBoundingClientRect().width;
    const itemWidths = [...grid.children].map(item => item.getBoundingClientRect().width);
    return { template, gridWidth, itemWidths };
  });
  console.log('MẪU BRIEF 1366x768:', JSON.stringify(compactColumns));
  expect(compactColumns.template.trim().split(/\s+/)).toHaveLength(1);
  expect(compactColumns.itemWidths.every(width => Math.abs(width - compactColumns.gridWidth) <= 1)).toBeTruthy();
  await page.screenshot({
    path: testInfo.outputPath('mau-brief-1366x768.png'),
    fullPage: true,
    timeout: 30_000,
  });
});

test('Lịch chạy giữ ba trường thẳng hàng và thu gọn đúng trên khung hẹp', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1700, height: 1200 });
  await addPlannerLinks(page, 'https://facebook.com/post-a');
  await openVideoFlow(page);

  const fields = page.locator('.planner-schedule-field');
  await expect(fields).toHaveCount(3);
  const layout = await fields.evaluateAll(items => items.map(item => {
    const input = item.querySelector('input').getBoundingClientRect();
    const help = item.querySelector('.field-help').getBoundingClientRect();
    return { inputTop: input.top, inputHeight: input.height, helpTop: help.top };
  }));
  const spread = key => Math.max(...layout.map(item => item[key])) - Math.min(...layout.map(item => item[key]));
  console.log('LỊCH FLOW 1700x1200:', JSON.stringify(layout));
  expect(spread('inputTop')).toBeLessThanOrEqual(1);
  expect(spread('inputHeight')).toBeLessThanOrEqual(1);
  expect(spread('helpTop')).toBeLessThanOrEqual(1);
  await page.locator('.planner-schedule-card').screenshot({
    path: testInfo.outputPath('lich-flow-1700x1200.png'),
    timeout: 30_000,
  });

  await page.setViewportSize({ width: 1366, height: 768 });
  const compact = await page.locator('.budget-schedule-grid').evaluate(grid => {
    const template = getComputedStyle(grid).gridTemplateColumns;
    const width = grid.getBoundingClientRect().width;
    const itemWidths = [...grid.children].map(item => item.getBoundingClientRect().width);
    return { template, width, itemWidths };
  });
  console.log('LỊCH FLOW 1366x768:', JSON.stringify(compact));
  expect(compact.template.trim().split(/\s+/)).toHaveLength(1);
  expect(compact.itemWidths.every(width => Math.abs(width - compact.width) <= 1)).toBeTruthy();
});

test('tạo tệp đối tượng bằng lựa chọn Kiểm soát và Gợi ý như Meta', async ({ page }, testInfo) => {
  let created;
  await page.setViewportSize({ width: 760, height: 820 });
  await page.route('**/api/meta/audiences', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      ok: true,
      account_id: 'act_1',
      audiences: [
        { id: '120246010546010657', name: 'Đã tương tác trang 365 ngày', kind: 'custom', subtype: 'ENGAGEMENT' },
        { id: '120299999999999999', name: 'Tương tự khách tốt nhất 1%', kind: 'lookalike', subtype: 'LOOKALIKE' },
      ],
    }),
  }));
  await page.route('**/api/presets/audiences', async route => {
    if (route.request().method() === 'POST') {
      created = route.request().postDataJSON();
      await route.fulfill({ status: 201, contentType: 'application/json', body: JSON.stringify({ ok: true, preset: created }) });
      return;
    }
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, presets: created ? [created] : [] }) });
  });
  await page.getByRole('button', { name: 'Tệp đối tượng' }).click();
  await expect(page.locator('#libraryView')).toBeVisible();
  await page.locator('#newPresetButton').click();
  await expect(page.locator('.audience-kind-card[data-audience-type="broad"]')).toHaveClass(/selected/);
  await expect(page.locator('.audience-kind-card[data-audience-type="custom"]')).toBeVisible();
  await expect(page.locator('.audience-kind-card[data-audience-type="lookalike"]')).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Kiểm soát đối tượng' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Gợi ý đối tượng' })).toBeVisible();
  const audienceLayout = await page.locator('.audience-composer').evaluate(composer => {
    const sections = [...composer.querySelectorAll('.audience-section')];
    const firstNumber = sections[0].querySelector('.audience-section-number').getBoundingClientRect();
    const firstTitle = sections[0].querySelector('h3').getBoundingClientRect();
    const editor = composer.closest('.preset-editor').getBoundingClientRect();
    return {
      numberAligned: Math.abs(firstNumber.top - firstTitle.top) <= 6,
      sectionsInsideEditor: sections.every(section => {
        const box = section.getBoundingClientRect();
        return box.left >= editor.left && box.right <= editor.right;
      }),
      sectionsSeparated: sections[1].getBoundingClientRect().top >= sections[0].getBoundingClientRect().bottom,
      noHorizontalOverflow: composer.scrollWidth <= composer.clientWidth,
    };
  });
  expect(audienceLayout).toEqual({
    numberAligned: true,
    sectionsInsideEditor: true,
    sectionsSeparated: true,
    noHorizontalOverflow: true,
  });
  await page.screenshot({ path: testInfo.outputPath('tep-doi-tuong-760px.png'), fullPage: true });
  await expect(page.locator('#presetCodeField')).toBeHidden();
  await page.locator('#presetName').fill('Khách mới Phan Thiết');
  await page.locator('[data-preset-field="Vị trí địa lý"]').selectOption('Phan Thiet, Bình Thuận Province, Vietnam +25km');
  await page.locator('[data-preset-field="Tuổi kiểm soát min"]').selectOption('18');
  await page.locator('[data-preset-field="Tuổi min"]').selectOption('22');
  await page.locator('[data-preset-field="Tuổi max"]').selectOption('45');
  await page.getByRole('button', { name: 'Nữ', exact: true }).click();
  await expect(page.locator('[data-preset-field="Loại trừ đối tượng"]')).toHaveValue('');
  await expect(page.locator('[data-preset-field="Nhắm mục tiêu chi tiết"]')).toHaveValue('');
  await page.locator('#savePresetButton').click();
  await expect(page.locator('#presetList')).toContainText('Khách mới Phan Thiết');
  expect(created.code).toMatch(/^AUD_/);
  expect(created.notionValues['Tuổi min']).toBe(22);
  expect(created.notionValues['Tuổi max']).toBe(45);
  expect(created.notionValues['Giới tính']).toBe('Nữ');
  expect(created.notionValues).not.toHaveProperty('Loại trừ đối tượng');
  expect(created.notionValues).not.toHaveProperty('Nhắm mục tiêu chi tiết');
  await page.getByRole('button', { name: 'Lập kế hoạch', exact: true }).click();
  await expect(page.locator('#plannerWorkspace')).toBeVisible();
});

test('đối tượng tùy chỉnh chọn nguồn Meta rồi ghi note bàn giao', async ({ page }, testInfo) => {
  const saved = [];
  await page.route('**/api/meta/audiences', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      ok: true,
      account_id: 'act_1',
      audiences: [
        { id: '120246010546010657', name: 'Đã tương tác trang 365 ngày', kind: 'custom', subtype: 'ENGAGEMENT' },
        { id: '120299999999999999', name: 'Tương tự khách tốt nhất 1%', kind: 'lookalike', subtype: 'LOOKALIKE' },
      ],
    }),
  }));
  await page.route('**/api/presets/audiences', async route => {
    if (route.request().method() === 'POST') {
      saved.push(route.request().postDataJSON());
      await route.fulfill({ status: 201, contentType: 'application/json', body: JSON.stringify({ ok: true, preset: saved.at(-1) }) });
      return;
    }
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, presets: saved }) });
  });

  await page.getByRole('button', { name: 'Tệp đối tượng' }).click();
  await page.locator('#newPresetButton').click();
  await page.locator('.audience-kind-card[data-audience-type="custom"]').click();
  await expect(page.locator('[data-preset-field="Đối tượng tuỳ chỉnh"]')).toHaveCount(0);
  await expect(page.locator('.meta-audience-create-box')).toHaveCount(0);
  await expect(page.locator('[data-audience-source]')).toHaveCount(12);
  await expect(page.getByRole('heading', { name: 'Nguồn của bạn' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Nguồn trên Meta' })).toBeVisible();
  await expect(page.locator('[data-preset-field="Ghi chú đối tượng"]')).toBeDisabled();
  await page.getByRole('button', { name: /Trang Facebook/ }).click();
  await expect(page.locator('[data-preset-field="Nguồn đối tượng"]')).toHaveValue('Trang Facebook');
  await expect(page.locator('[data-preset-field="Ghi chú đối tượng"]')).toBeEnabled();
  await page.locator('[data-preset-field="Ghi chú đối tượng"]').fill(
    'Tạo tệp người đã nhắn tin Page Khải Hoàn trong 365 ngày; loại trừ khách đã mua.',
  );
  await page.screenshot({ path: testInfo.outputPath('note-ban-giao-doi-tuong.png'), fullPage: true });
  await page.locator('#savePresetButton').click();
  expect(saved[0].notionValues['Loại tệp đối tượng']).toBe('Đối tượng tùy chỉnh');
  expect(saved[0].notionValues['Nguồn đối tượng']).toBe('Trang Facebook');
  expect(saved[0].notionValues['Ghi chú đối tượng']).toContain('nhắn tin Page Khải Hoàn');
  expect(saved[0].notionValues).not.toHaveProperty('Đối tượng tuỳ chỉnh');

  await expect(page.locator('#presetList')).toContainText('Remarketing · Bàn giao Ads thủ');
  await page.locator('#newPresetButton').click();
  await page.getByRole('button', { name: /Đối tượng tương tự/ }).click();
  await page.locator('[data-preset-field="Đối tượng tương tự"]').selectOption({ label: 'Tương tự khách tốt nhất 1%' });
  await page.locator('#savePresetButton').click();
  expect(saved[1].notionValues['Loại tệp đối tượng']).toBe('Đối tượng tương tự');
  expect(saved[1].notionValues['Đối tượng tương tự']).toContain('120299999999999999');
});

test('nguồn Trang web bắt buộc chọn Pixel lấy trực tiếp từ Meta', async ({ page }) => {
  let savedPreset;
  await page.route('**/api/meta/audiences', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ ok: true, account_id: 'act_test', audiences: [] }),
  }));
  await page.route('**/api/presets/audiences', async route => {
    if (route.request().method() === 'POST') savedPreset = route.request().postDataJSON();
    await route.fulfill({
      status: route.request().method() === 'POST' ? 201 : 200,
      contentType: 'application/json',
      body: JSON.stringify({ ok: true, presets: savedPreset ? [savedPreset] : [], preset: savedPreset }),
    });
  });

  await page.getByRole('button', { name: 'Tệp đối tượng' }).click();
  await page.locator('#newPresetButton').click();
  await page.locator('.audience-kind-card[data-audience-type="custom"]').click();
  await page.getByRole('button', { name: /^Trang web/ }).click();
  await expect(page.locator('[data-audience-website-source]')).toBeVisible();
  await expect(page.locator('[data-preset-field="Pixel/Dataset Meta"]')).toContainText('Khải Hoàn Pixel');
  await page.locator('[data-preset-field="Ghi chú đối tượng"]').fill('Tất cả khách truy cập website trong 180 ngày.');
  await page.locator('#savePresetButton').click();
  await expect(page.locator('#toast')).toContainText('chọn Pixel/Dataset');

  await page.locator('[data-preset-field="Pixel/Dataset Meta"]').selectOption('123456789:Khải Hoàn Pixel');
  await page.locator('#savePresetButton').click();
  expect(savedPreset.notionValues['Nguồn đối tượng']).toBe('Trang web');
  expect(savedPreset.notionValues['Pixel/Dataset Meta']).toBe('123456789:Khải Hoàn Pixel');
});

test('nguồn và note đối tượng tùy chỉnh đều bắt buộc, không gọi API ghi Meta', async ({ page }) => {
  let createRequest = 0;
  let savedPreset;
  await page.route('**/api/auth/me', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ ok: true, configured: true, authenticated: true, role: 'approver', reviewer: 'IT Test', csrf_token: 'csrf-test' }),
  }));
  await page.route('**/api/meta/audiences**', async route => {
    const url = new URL(route.request().url());
    if (url.pathname === '/api/meta/audiences/create') {
      createRequest += 1;
      await route.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ ok: false }) });
      return;
    }
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, account_id: 'act_1', audiences: [] }) });
  });
  await page.route('**/api/presets/audiences', async route => {
    if (route.request().method() === 'POST') savedPreset = route.request().postDataJSON();
    await route.fulfill({
      status: route.request().method() === 'POST' ? 201 : 200,
      contentType: 'application/json',
      body: JSON.stringify({ ok: true, presets: savedPreset ? [savedPreset] : [], preset: savedPreset }),
    });
  });

  await page.getByRole('button', { name: 'Tệp đối tượng' }).click();
  await page.locator('#newPresetButton').click();
  await page.locator('.audience-kind-card[data-audience-type="custom"]').click();
  await page.locator('#savePresetButton').click();
  await expect(page.locator('#toast')).toContainText('chọn một nguồn');
  expect(savedPreset).toBeUndefined();

  await page.getByRole('button', { name: /^Video/ }).click();
  await page.locator('#savePresetButton').click();
  await expect(page.locator('#toast')).toContainText('mô tả đối tượng');
  expect(savedPreset).toBeUndefined();

  await page.locator('[data-preset-field="Ghi chú đối tượng"]').fill('Người đã nhắn tin Page 365 ngày, chưa mua liệu trình.');
  await page.locator('#savePresetButton').click();
  expect(savedPreset.notionValues['Nguồn đối tượng']).toBe('Video');
  expect(savedPreset.notionValues['Ghi chú đối tượng']).toContain('chưa mua liệu trình');
  expect(createRequest).toBe(0);
});

test('lựa chọn nguồn đối tượng không làm tràn layout mobile', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('button', { name: 'Tệp đối tượng' }).click();
  await page.locator('#newPresetButton').click();
  await page.locator('.audience-kind-card[data-audience-type="custom"]').click();
  await expect(page.locator('[data-audience-source]')).toHaveCount(12);
  const overflows = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
  expect(overflows).toBe(false);
});

test('tạo vị trí quảng cáo bằng lựa chọn thiết bị nền tảng và placement như Meta', async ({ page }, testInfo) => {
  let created;
  await page.setViewportSize({ width: 760, height: 820 });
  await page.route('**/api/presets/placements', async route => {
    if (route.request().method() === 'POST') {
      created = route.request().postDataJSON();
      await route.fulfill({ status: 201, contentType: 'application/json', body: JSON.stringify({ ok: true, preset: created }) });
      return;
    }
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, presets: created ? [created] : [] }) });
  });

  await page.getByRole('button', { name: 'Vị trí', exact: true }).click();
  await page.locator('#newPresetButton').click();
  await expect(page.getByRole('heading', { name: 'Thiết bị' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Nền tảng' })).toBeVisible();
  await expect(page.locator('#presetFields').getByRole('heading', { name: 'Vị trí quảng cáo', exact: true })).toBeVisible();
  await expect(page.locator('#presetCodeField')).toBeHidden();
  await expect(page.locator('[data-preset-field="Thiết bị"]')).toHaveValue('');
  await expect(page.locator('[data-preset-field="Ghi chú thiết bị"]')).toBeVisible();
  await expect(page.locator('[data-preset-field="Nền tảng quảng cáo"]')).toHaveValue('');
  await expect(page.locator('[data-preset-field="Vị trí Facebook"]')).toHaveValue('');
  await expect(page.locator('[data-placement-group="instagram"]')).toBeHidden();

  await page.getByRole('button', { name: 'Tất cả', exact: true }).click();
  await page.locator('[data-preset-field="Ghi chú thiết bị"]').fill('Ưu tiên Android; nếu chạy iOS thì từ iOS 16 trở lên.');
  await page.locator('[data-placement-platform="facebook"]').check();
  await page.locator('[data-placement-group="facebook"] [value="feed"]').check();
  await page.locator('[data-placement-group="facebook"] [value="facebook_reels"]').check();
  await page.locator('[data-placement-group="facebook"] [value="search"]').check();
  await page.locator('[data-placement-platform="instagram"]').check();
  await expect(page.locator('[data-placement-group="instagram"]')).toBeVisible();
  await page.locator('[data-placement-group="instagram"] [value="stream"]').check();
  await page.locator('[data-placement-group="instagram"] [value="reels"]').check();
  await page.screenshot({ path: testInfo.outputPath('vi-tri-quang-cao-760px.png'), fullPage: true });
  await page.locator('#savePresetButton').click();

  await expect(page.locator('#presetList')).toContainText('Facebook + Instagram · Tất cả');
  expect(created.code).toMatch(/^PLC_/);
  expect(created.notionValues['Thiết bị']).toBe('Tất cả');
  expect(created.notionValues['Ghi chú thiết bị']).toContain('Android');
  expect(created.notionValues['Nền tảng quảng cáo']).toBe('Facebook + Instagram');
  expect(created.notionValues['Vị trí Facebook']).toBe('feed, facebook_reels, search');
  expect(created.notionValues['Vị trí Instagram']).toBe('stream, reels');
  expect(created.notionValues).not.toHaveProperty('Vị trí Messenger');
});

test('ghi chú Android iOS là tùy chọn và để trống vẫn lưu được vị trí', async ({ page }, testInfo) => {
  let created;
  await page.route('**/api/presets/placements', async route => {
    if (route.request().method() === 'POST') created = route.request().postDataJSON();
    await route.fulfill({
      status: route.request().method() === 'POST' ? 201 : 200,
      contentType: 'application/json',
      body: JSON.stringify({ ok: true, presets: created ? [created] : [], preset: created }),
    });
  });

  await page.getByRole('button', { name: 'Vị trí', exact: true }).click();
  await page.locator('#newPresetButton').click();
  await page.getByRole('button', { name: 'Tất cả', exact: true }).click();
  await page.locator('[data-placement-platform="facebook"]').check();
  await page.locator('[data-placement-group="facebook"] [value="feed"]').check();
  await expect(page.locator('[data-preset-field="Ghi chú thiết bị"]')).toHaveValue('');
  await expect(page.locator('.placement-device-note')).not.toHaveClass(/required-field/);
  await page.screenshot({ path: testInfo.outputPath('vi-tri-ghi-chu-he-dieu-hanh-tuy-chon.png'), fullPage: true });
  await page.locator('#savePresetButton').click();

  expect(created).toBeTruthy();
  expect(created.notionValues).not.toHaveProperty('Ghi chú thiết bị');
  await expect(page.locator('#toast')).toContainText('Đã lưu');
});

test('mở lại bundle vị trí lấy checkbox và tóm tắt từ thông tin chi tiết đã lưu', async ({ page }) => {
  const preset = {
    code: 'PLC_MOB_IOS18_FB_FEED_STORIES',
    name: 'Di động iOS 18 - Facebook Feed & Stories',
    summary: 'Facebook · Di động · Bảng feed, Facebook Stories · iOS 18.',
    notionValues: {
      'Nền tảng quảng cáo': 'Facebook',
      'Thiết bị': 'Di động',
      'Ghi chú thiết bị': 'iOS 18',
      'Vị trí Facebook': 'feed, story',
    },
  };
  await page.route('**/api/presets/placements', async route => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ ok: true, presets: [preset] }),
    });
  });

  await page.getByRole('button', { name: 'Vị trí', exact: true }).click();
  const card = page.locator('[data-preset-code="PLC_MOB_IOS18_FB_FEED_STORIES"]');
  await expect(card.locator('em')).toHaveText('Facebook · Di động · Bảng feed, Stories · iOS 18.');
  await expect(card).not.toContainText(preset.summary);
  await card.click();

  await expect(page.locator('[data-preset-field="Nền tảng quảng cáo"]')).toHaveValue('Facebook');
  await expect(page.locator('[data-preset-field="Thiết bị"]')).toHaveValue('Di động');
  await expect(page.locator('[data-preset-field="Ghi chú thiết bị"]')).toHaveValue('iOS 18');
  await expect(page.locator('[data-preset-field="Vị trí Facebook"]')).toHaveValue('feed, story');
  await expect(page.locator('[data-placement-group="facebook"] [value="feed"]')).toBeChecked();
  await expect(page.locator('[data-placement-group="facebook"] [value="story"]')).toBeChecked();
  await expect(page.locator('[data-placement-group="facebook"] [value="facebook_reels"]')).not.toBeChecked();
  await expect(page.locator('[data-placement-group="facebook"] [value="search"]')).not.toBeChecked();
});

test('bundle ngân sách bắt buộc đủ chi tiết và tự sinh tóm tắt chuẩn', async ({ page }) => {
  let created;
  await page.route('**/api/presets/budgets', async route => {
    if (route.request().method() === 'POST') {
      created = route.request().postDataJSON();
      await route.fulfill({ status: 201, contentType: 'application/json', body: JSON.stringify({ ok: true, preset: created }) });
      return;
    }
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, presets: created ? [created] : [] }) });
  });

  await page.getByRole('button', { name: 'Ngân sách' }).click();
  await page.locator('#newPresetButton').click();
  await expect(page.locator('#presetSummary')).toHaveAttribute('readonly', '');
  await expect(page.locator('[data-preset-field="Cấp ngân sách"]')).toHaveValue('');
  await expect(page.locator('[data-preset-field="Loại ngân sách"]')).toHaveValue('');
  await expect(page.locator('[data-preset-field="Chiến lược giá thầu"]')).toHaveValue('');

  await page.locator('#presetCode').fill('BUD_ADSET_DAILY_50');
  await page.locator('#presetName').fill('Ngân sách nhóm 50 mỗi ngày');
  await page.locator('[data-preset-field="Cấp ngân sách"]').selectOption('Ad set');
  await page.locator('[data-preset-field="Loại ngân sách"]').selectOption('Daily');
  await page.locator('[data-preset-field="Ngân sách/ngày"]').fill('50');
  await page.locator('[data-preset-field="Số ngày chạy"]').fill('30');
  await page.locator('[data-preset-field="Chiến lược giá thầu"]').selectOption('Mức cao nhất (Highest volume)');
  await page.locator('details.budget-advanced-options summary').click();
  await page.locator('[data-preset-field="Chia sẻ ngân sách nhóm"]').selectOption('Không bật');
  await page.locator('[data-preset-field="Ghi chú ngân sách"]').fill('Ads thủ kiểm tra lịch trước khi chạy.');

  await expect(page.locator('#presetSummary')).toHaveValue(
    'Ngân sách nhóm quảng cáo · Mỗi ngày: 50 · 30 ngày · Mức cao nhất (Highest volume) · Chia sẻ nhóm: Không bật · Ghi chú: Ads thủ kiểm tra lịch trước khi chạy.'
  );
  await expect(page.locator('[data-preset-field-wrap="Kiểm soát tần suất"]')).toBeHidden();
  await page.locator('#savePresetButton').click();

  expect(created.summary).toBe(await page.locator('[data-preset-code="BUD_ADSET_DAILY_50"] em').textContent());
  expect(created.notionValues).toEqual({
    'Cấp ngân sách': 'Ad set',
    'Loại ngân sách': 'Daily',
    'Ngân sách/ngày': 50,
    'Số ngày chạy': 30,
    'Chiến lược giá thầu': 'Mức cao nhất (Highest volume)',
    'Chia sẻ ngân sách nhóm': 'Không bật',
    'Ghi chú ngân sách': 'Ads thủ kiểm tra lịch trước khi chạy.',
    'Kiểm soát tần suất': 'Không áp dụng',
  });
});

test('ngân sách chỉ hỏi bốn quyết định chính và dùng chung hàng lịch chạy', async ({ page }, testInfo) => {
  await page.getByRole('button', { name: 'Ngân sách' }).click();
  await page.locator('#newPresetButton').click();
  await page.locator('[data-preset-field="Cấp ngân sách"]').selectOption('Ad set');
  await page.locator('[data-preset-field="Loại ngân sách"]').selectOption('Daily');
  await page.locator('[data-preset-field="Chiến lược giá thầu"]').selectOption('Mức cao nhất (Highest volume)');

  await expect(page.locator('[data-preset-field="Đơn vị tiền tệ"]')).toHaveCount(0);
  await expect(page.locator('#presetFields .required-hint')).toHaveCount(4);
  await expect(page.locator('[data-preset-field="Ngân sách/ngày"]')).toBeEnabled();
  await expect(page.locator('[data-preset-field-wrap="Ngân sách/ngày"]')).toBeVisible();
  await expect(page.locator('[data-preset-field-wrap="Ngân sách/ngày"]')).toContainText('USD');
  await expect(page.locator('[data-preset-field-wrap="Ngân sách trọn đời"]')).toBeHidden();
  await expect(page.locator('details.budget-advanced-options')).not.toHaveAttribute('open', '');

  await page.locator('[data-preset-field="Thời gian bắt đầu gợi ý"]').fill('2026-09-01T08:00');
  await page.locator('[data-preset-field="Số ngày chạy"]').fill('30');
  await expect(page.locator('[data-budget-schedule-end]')).toHaveValue('2026-10-01T08:00');
  console.log(`NGÂN SÁCH DAILY: required=${await page.locator('#presetFields .required-hint').count()} end=${await page.locator('[data-budget-schedule-end]').inputValue()}`);
  await page.screenshot({ path: testInfo.outputPath('ngan-sach-daily-4-bat-buoc.png'), fullPage: true });

  await page.locator('[data-preset-field="Loại ngân sách"]').selectOption('Lifetime');
  await expect(page.locator('[data-preset-field-wrap="Ngân sách/ngày"]')).toBeHidden();
  await expect(page.locator('[data-preset-field-wrap="Ngân sách trọn đời"]')).toBeVisible();
  await expect(page.locator('[data-preset-field-wrap="Ngân sách trọn đời"]')).toContainText('USD');
  await expect(page.locator('[data-preset-field="Ngân sách trọn đời"]')).toBeEnabled();
  console.log(`NGÂN SÁCH LIFETIME: required=${await page.locator('#presetFields .required-hint').count()}`);
  await page.screenshot({ path: testInfo.outputPath('ngan-sach-lifetime-4-bat-buoc.png'), fullPage: true });

  await page.locator('[data-preset-field="Chiến lược giá thầu"]').selectOption('Mục tiêu chi phí trên mỗi kết quả');
  await expect(page.locator('[data-preset-field="Mục tiêu chi phí/kết quả"]')).toBeVisible();
  await expect(page.locator('#presetFields .required-hint')).toHaveCount(5);
  console.log(`NGÂN SÁCH COST GOAL: required=${await page.locator('#presetFields .required-hint').count()}`);
  await page.locator('[data-preset-field="Chiến lược giá thầu"]').selectOption('Giới hạn giá thầu');
  await expect(page.locator('[data-preset-field="Giới hạn giá thầu"]')).toBeVisible();
  await expect(page.locator('#presetFields .required-hint')).toHaveCount(5);
  await page.locator('details.budget-advanced-options summary').click();
  await page.locator('[data-preset-field="Cấp ngân sách"]').selectOption('Campaign');
  await expect(page.locator('[data-preset-field-wrap="Kiểm soát tần suất"]')).toContainText('Ads thủ phải xác nhận mục tiêu và tài khoản Meta có hỗ trợ');
  console.log(`NGÂN SÁCH BID CAP: required=${await page.locator('#presetFields .required-hint').count()}`);
});

test('preset chỉ hiện mô tả một lần, form rỗng dùng placeholder và cột thao tác thẳng hàng', async ({ page }, testInfo) => {
  await page.getByRole('button', { name: 'Tệp đối tượng' }).click();
  const translatedCard = page.locator('[data-preset-code="AUD_ENGAGED_PAGE_365D"]');
  await expect(translatedCard).not.toBeVisible();
  await page.locator('.preset-meta-group > summary').click();
  await expect(translatedCard).toBeVisible();
  const translatedText = await translatedCard.textContent();
  expect((translatedText.match(/Dịch từ Meta/g) || []).length).toBe(1);

  for (const tab of ['Ngân sách', 'Vị trí']) {
    await page.getByRole('button', { name: tab }).click();
    await page.locator('#newPresetButton').click();
    await expect(page.locator('#presetSummary')).toHaveValue('');
    await expect(page.locator('#presetSummary')).toHaveAttribute('placeholder', /tự tạo/i);
    await page.locator('#cancelPresetButton').click();
  }

  for (const tab of ['Tệp đối tượng', 'Ngân sách', 'Vị trí']) {
    await page.getByRole('button', { name: tab }).click();
    const layout = await page.locator('.preset-card-row').evaluateAll(rows => rows.map(row => {
      const heights = [...row.children].map(child => child.getBoundingClientRect().height);
      return {
        delta: Math.max(...heights) - Math.min(...heights),
        clipped: row.scrollWidth > row.clientWidth + 1,
        columns: getComputedStyle(row).gridTemplateColumns.split(' ').length,
      };
    }));
    if (page.viewportSize().width > 560) expect(Math.max(...layout.map(item => item.delta))).toBe(0);
    else {
      expect(layout.every(item => item.columns === 1)).toBeTruthy();
      expect(layout.some(item => item.clipped)).toBeFalsy();
    }
    console.log(`${tab}: responsive=${JSON.stringify(layout)}`);
    await page.screenshot({
      path: testInfo.outputPath(`preset-${tab.normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/\s+/g, '-').toLowerCase()}.png`),
      fullPage: true,
    });
  }
});

test('tệp Meta là sổ nguồn chỉ đọc và dùng trong brief vẫn giữ đúng Meta ID', async ({ page }, testInfo) => {
  await page.context().grantPermissions(['clipboard-read', 'clipboard-write']);
  const metaAudience = {
    id: '23851234567890123',
    name: 'Khách đã xem website 180 ngày',
    kind: 'custom',
    subtype: 'WEBSITE',
    description: 'Tệp remarketing thật trên tài khoản quảng cáo',
    approximate_count_lower_bound: 1200,
    approximate_count_upper_bound: 1800,
    operation_status: { description: 'Sẵn sàng' },
  };
  let savedPayload = null;
  let presets = [];
  await page.route('**/api/meta/audiences', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ ok: true, account_id: 'act_test', audiences: [metaAudience] }),
  }));
  await page.route('**/api/presets/audiences**', async route => {
    if (route.request().method() === 'POST') {
      savedPayload = route.request().postDataJSON();
      presets = [{ ...savedPayload, origin: 'user' }];
      await route.fulfill({ status: 201, contentType: 'application/json', body: JSON.stringify({ ok: true, preset: presets[0] }) });
      return;
    }
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, presets }) });
  });

  await appViewButton(page, 'audiences').click();
  const workingFolder = page.getByRole('tab', { name: /Tệp đang làm/ });
  const metaFolder = page.getByRole('tab', { name: /Tệp đã có trên Meta/ });
  await expect(workingFolder).toHaveAttribute('aria-selected', 'true');
  await expect(metaFolder).toHaveAttribute('aria-selected', 'false');
  await expect(page.locator('#presetLibraryTools')).toBeVisible();
  await expect(page.locator('#newPresetButton')).toBeVisible();
  await expect(page.locator('.meta-source-register')).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('thu-muc-tep-dang-lam.png'), fullPage: true });

  await metaFolder.click();
  await expect(workingFolder).toHaveAttribute('aria-selected', 'false');
  await expect(metaFolder).toHaveAttribute('aria-selected', 'true');
  await expect(page.locator('#presetLibraryTools')).not.toBeVisible();
  await expect(page.locator('#newPresetButton')).not.toBeVisible();
  const register = page.locator('.meta-source-register');
  const source = page.locator(`[data-meta-audience-id="${metaAudience.id}"]`).locator('..');
  await expect(register).toContainText('Bản Meta gốc chỉ đọc');
  await expect(source).toBeVisible();
  if (testInfo.project.name === 'máy tính') {
    for (const viewportSize of [{ width: 1700, height: 1200 }, { width: 1366, height: 768 }]) {
      await page.setViewportSize(viewportSize);
      await page.locator('#audienceLibraryFolders').scrollIntoViewIfNeeded();
      const folderLayout = await page.locator('#audienceLibraryFolders, .meta-source-register').evaluateAll(elements => elements.map(element => {
        const box = element.getBoundingClientRect();
        return { className: element.id || element.className, height: box.height, top: box.top, bottom: box.bottom, inViewport: box.height > 0 && box.top < innerHeight && box.bottom > 0 };
      }));
      expect(folderLayout.every(item => item.inViewport)).toBeTruthy();
      console.log(`AUDIENCE FOLDERS ${viewportSize.width}x${viewportSize.height}: ${JSON.stringify(folderLayout)}`);
      await page.screenshot({ path: testInfo.outputPath(`thu-muc-tep-meta-${viewportSize.width}x${viewportSize.height}.png`), fullPage: true });
    }
  }
  const namingGuide = register.locator('.audience-naming-guide');
  await expect(namingGuide).toContainText('Quy chuẩn đặt tên cho Ads thủ');
  await expect(namingGuide.locator('code')).toHaveText('[PAGE] | [NGUỒN] | [HÀNH VI] | [THỜI GIAN]');
  await namingGuide.scrollIntoViewIfNeeded();
  const namingBox = await namingGuide.boundingBox();
  const viewport = page.viewportSize();
  expect(namingBox.height).toBeGreaterThan(0);
  expect(namingBox.y).toBeLessThan(viewport.height);
  expect(namingBox.y + namingBox.height).toBeGreaterThan(0);
  console.log(`audience-naming-guide ${testInfo.project.name}: ${JSON.stringify(namingBox)}`);
  await expect(source).toContainText(metaAudience.name);
  await expect(source).toContainText('1,2 N–1,8 N người');
  await expect(source).toContainText('Sẵn sàng');
  await expect(source.locator('.meta-audience-name-suggestion')).toContainText('[PAGE] | WEB | [HÀNH VI] | 180D');
  const copyNameButton = source.getByRole('button', { name: 'Sao chép tên gợi ý', exact: true });
  await expect(copyNameButton).toBeVisible();
  await copyNameButton.click();
  await expect(page.locator('#toast')).toContainText('Đã sao chép tên gợi ý');
  await expect.poll(() => page.evaluate(() => navigator.clipboard.readText())).toBe('[PAGE] | WEB | [HÀNH VI] | 180D');
  await page.screenshot({ path: testInfo.outputPath('goi-y-dat-ten-tep-meta.png'), fullPage: true });
  await page.getByRole('button', { name: 'Dùng tệp này trong brief', exact: true }).click();
  await expect(page.locator('#presetName')).toHaveValue(`Meta · ${metaAudience.name}`);
  await expect(page.locator('[data-direct-meta-audience]')).toHaveValue(`${metaAudience.id}:${metaAudience.name}`);
  await expect(page.locator('.audience-linked-meta-asset')).toContainText('Tool dùng trực tiếp ID này');
  await expect(page.locator('.audience-source-picker')).not.toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('brief-meta-lien-ket-chi-dung-id.png'), fullPage: true });
  await page.locator('#presetSummary').fill('Brief remarketing website để Ads thủ dùng tệp Meta có sẵn.');
  await page.locator('#savePresetButton').click();

  expect(savedPayload.notionValues['Đối tượng tuỳ chỉnh']).toBe(`${metaAudience.id}:${metaAudience.name}`);
  expect(savedPayload.notionValues['Loại tệp đối tượng']).toBe('Đối tượng tùy chỉnh');
  await expect(workingFolder).toHaveAttribute('aria-selected', 'true');
  await expect(metaFolder).toHaveAttribute('aria-selected', 'false');
  await expect(page.locator(`[data-preset-code="${savedPayload.code}"]`)).toContainText(metaAudience.name);
  await page.screenshot({ path: testInfo.outputPath('hai-thu-muc-tep-doi-tuong.png'), fullPage: true });
});

test('thư viện preset tìm nhanh theo nội dung, lọc đúng nguồn và không làm mất chi tiết đang xem', async ({ page }, testInfo) => {
  const presets = [
    {
      code: 'AUD_TOOL_BROAD',
      name: 'Tệp rộng Phan Thiết',
      summary: 'Khách mới tại Phan Thiết',
      origin: 'tool',
      notionValues: { 'Loại tệp đối tượng': 'Tệp rộng' },
    },
    {
      code: 'AUD_META_PAGE_365D',
      name: 'Người tương tác Trang 365 ngày',
      summary: 'Remarketing từ Trang Facebook',
      origin: 'system',
      metaTranslation: 'Dịch từ Meta Page engaged',
      metaAssetState: 'linked',
      metaAssetLabel: 'Có tài sản Meta',
      metaAssetDetails: 'Đồng bộ từ Meta',
      notionValues: { 'Loại tệp đối tượng': 'Đối tượng tùy chỉnh' },
    },
    {
      code: 'AUD_USER_CUSTOM',
      name: 'Khách chăm sóc da',
      summary: 'Mẫu riêng của nhân viên',
      origin: 'user',
      metaAssetState: 'linked',
      metaAssetLabel: 'Có tài sản Meta',
      metaAssetDetails: 'Đối tượng tùy chỉnh · Pixel/Dataset',
      notionValues: { 'Loại tệp đối tượng': 'Tệp rộng' },
    },
  ];
  await page.route('**/api/presets/audiences', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ ok: true, presets }),
  }));

  await page.setViewportSize({ width: 1700, height: 1200 });
  await page.locator('[data-nav-group="brief"]').click();
  await appViewButton(page, 'audiences').click();
  await expect(page.locator('.preset-card')).toHaveCount(3);
  await expect(page.locator('#libraryCount')).toHaveText('3 mẫu brief đã lưu');
  await expect(page.locator('.preset-card .preset-origin-badge')).toHaveCount(3);
  await expect(page.locator('[data-preset-code="AUD_USER_CUSTOM"] .preset-meta-asset-badge')).toContainText('Có tài sản Meta');
  await expect(page.locator('.preset-meta-group')).not.toHaveAttribute('open', '');
  await expect(page.locator('[data-preset-code="AUD_META_PAGE_365D"]')).not.toBeVisible();
  await expect(page.locator('.preset-meta-group > summary')).toContainText('Mẫu đồng bộ từ Meta · 1');
  await page.locator('.preset-meta-group > summary').click();
  await expect(page.locator('[data-preset-code="AUD_META_PAGE_365D"]')).toBeVisible();
  await page.screenshot({
    path: testInfo.outputPath('thu-vien-preset-meta-dang-mo.png'),
    fullPage: true,
    timeout: 30_000,
  });
  const originRows = await page.locator('.preset-card-row').evaluateAll(rows => rows.map(row => {
    const badge = row.querySelector('.preset-origin-badge');
    const label = badge?.textContent?.trim() || '';
    const occurrences = label ? (row.textContent.match(new RegExp(label, 'g')) || []).length : 0;
    return { children: row.children.length, label, occurrences };
  }));
  expect(originRows.every(row => row.children === 1), 'nhãn nguồn phải nằm trong thẻ, không chiếm cột riêng').toBeTruthy();
  expect(originRows.every(row => row.label && row.occurrences === 1), 'mỗi nguồn chỉ được hiển thị một lần').toBeTruthy();

  await page.locator('[data-preset-code="AUD_USER_CUSTOM"]').click();
  await expect(page.locator('#presetName')).toHaveValue('Khách chăm sóc da');
  await page.locator('#presetSearchInput').fill('meta page');
  await expect(page.locator('.preset-card')).toHaveCount(1);
  await expect(page.locator('[data-preset-code="AUD_META_PAGE_365D"]')).toBeVisible();
  await expect(page.locator('#presetName')).toHaveValue('Khách chăm sóc da');
  await expect(page.locator('#presetFilterStatus')).toContainText('1 trong 3');

  await page.locator('#clearPresetFiltersButton').click();
  await page.locator('[data-preset-origin-filter="tool"]').click();
  await expect(page.locator('.preset-card')).toHaveCount(1);
  await expect(page.locator('[data-preset-code="AUD_TOOL_BROAD"]')).toBeVisible();
  await page.locator('[data-preset-origin-filter="meta"]').click();
  await expect(page.locator('[data-preset-code="AUD_META_PAGE_365D"]')).toBeVisible();
  await page.locator('[data-preset-origin-filter="meta_asset"]').click();
  await expect(page.locator('[data-preset-code="AUD_META_PAGE_365D"]')).toBeVisible();
  await expect(page.locator('[data-preset-code="AUD_USER_CUSTOM"]')).toBeVisible();
  await page.locator('[data-preset-origin-filter="user"]').click();
  await expect(page.locator('[data-preset-code="AUD_USER_CUSTOM"]')).toBeVisible();

  await page.locator('#presetSearchInput').fill('không tồn tại');
  await expect(page.locator('#presetList')).toContainText('Không tìm thấy mẫu brief phù hợp');
  await page.locator('#clearPresetFiltersButton').click();
  await expect(page.locator('.preset-card')).toHaveCount(3);

  await page.setViewportSize({ width: 1700, height: 1200 });
  const desktop = await page.locator('.library-list-panel').evaluate(element => {
    const toolbar = element.querySelector('.preset-library-tools').getBoundingClientRect();
    return {
      overflow: element.scrollWidth - element.clientWidth,
      toolbarHeight: Math.round(toolbar.height),
      toolbarVisible: toolbar.height > 0 && toolbar.top < innerHeight && toolbar.bottom > 0,
    };
  });
  expect(desktop.overflow, 'desktop không được tràn ngang').toBeLessThanOrEqual(1);
  expect(desktop.toolbarVisible, 'desktop phải thấy thanh tìm/lọc').toBeTruthy();
  expect(desktop.toolbarHeight, 'thanh tìm/lọc desktop phải gọn').toBeLessThanOrEqual(110);
  await page.screenshot({
    path: testInfo.outputPath('thu-vien-preset-desktop.png'),
    fullPage: true,
    timeout: 30_000,
  });

  await page.setViewportSize({ width: 1366, height: 768 });
  const laptop = await page.locator('.library-list-panel').evaluate(element => {
    const toolbar = element.querySelector('.preset-library-tools').getBoundingClientRect();
    return {
      overflow: element.scrollWidth - element.clientWidth,
      toolbarVisible: toolbar.height > 0 && toolbar.top < innerHeight && toolbar.bottom > 0,
    };
  });
  expect(laptop.overflow, 'laptop không được tràn ngang').toBeLessThanOrEqual(1);
  expect(laptop.toolbarVisible, 'laptop phải thấy thanh tìm/lọc').toBeTruthy();

  await page.setViewportSize({ width: 390, height: 844 });
  const overflow = await page.locator('.library-list-panel').evaluate(element => element.scrollWidth - element.clientWidth);
  expect(overflow, 'thanh tìm/lọc preset không được làm tràn ngang mobile').toBeLessThanOrEqual(1);
  console.log(`PRESET FILTER LAYOUT: desktop=${JSON.stringify(desktop)} laptop=${JSON.stringify(laptop)} mobileOverflow=${overflow}`);
  await page.screenshot({ path: testInfo.outputPath('thu-vien-preset-tim-kiem-loc-nguon.png'), fullPage: true });
});

test('thẻ đối tượng ngân sách và vị trí luôn tóm tắt từ thiết lập chi tiết thay vì mô tả cũ', async ({ page }, testInfo) => {
  await page.route('**/api/presets/audiences', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      ok: true,
      presets: [{
        code: 'AUD_DETAIL_SOURCE',
        name: 'Tệp tương tác kiểm tra',
        summary: 'MÔ TẢ CŨ KHÔNG KHỚP CHI TIẾT',
        origin: 'user',
        notionValues: {
          'Loại tệp đối tượng': 'Đối tượng tùy chỉnh',
          'Vị trí địa lý': 'Phan Thiết +25 km',
          'Tuổi min': 18,
          'Tuổi max': 45,
          'Giới tính': 'Nữ',
          'Đối tượng tuỳ chỉnh': '120000000000001:Đã tương tác Page 365 ngày',
          'Loại trừ đối tượng': '120000000000002:Đã nhắn tin 365 ngày',
        },
      }],
    }),
  }));
  await page.route('**/api/presets/budgets', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      ok: true,
      presets: [{
        code: 'BUD_DETAIL_SOURCE',
        name: 'Ngân sách kiểm tra',
        summary: 'MÔ TẢ CŨ KHÔNG KHỚP CHI TIẾT',
        origin: 'tool',
        notionValues: {
          'Cấp ngân sách': 'Ad set',
          'Loại ngân sách': 'Daily',
          'Ngân sách/ngày': 50,
          'Số ngày chạy': 30,
          'Chiến lược giá thầu': 'Mức cao nhất (Highest volume)',
          'Chia sẻ ngân sách nhóm': 'Không bật',
          'Kiểm soát tần suất': 'Không áp dụng',
        },
      }],
    }),
  }));
  await page.route('**/api/presets/placements', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      ok: true,
      presets: [{
        code: 'PLC_DETAIL_SOURCE',
        name: 'Vị trí kiểm tra',
        summary: 'MÔ TẢ CŨ KHÔNG KHỚP CHI TIẾT',
        origin: 'tool',
        notionValues: {
          'Nền tảng quảng cáo': 'Facebook',
          'Thiết bị': 'Di động',
          'Vị trí Facebook': 'feed, story',
          'Ghi chú thiết bị': 'iOS 18',
        },
      }],
    }),
  }));

  await appViewButton(page, 'audiences').click();
  const audienceSummary = page.locator('[data-preset-code="AUD_DETAIL_SOURCE"] em');
  await expect(audienceSummary).toHaveText(
    'Đối tượng tùy chỉnh · Phan Thiết +25 km · 18-45 tuổi · Nữ · Bao gồm: Đã tương tác Page 365 ngày · Loại trừ: Đã nhắn tin 365 ngày'
  );
  await expect(audienceSummary).not.toContainText('MÔ TẢ CŨ');
  await page.locator('#presetSearchInput').fill('đã nhắn tin 365 ngày');
  await expect(page.locator('[data-preset-code="AUD_DETAIL_SOURCE"]')).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('tom-tat-doi-tuong-tu-chi-tiet.png'), fullPage: true });
  const audienceLayouts = [];
  for (const viewport of [{ width: 1700, height: 1200 }, { width: 1366, height: 768 }]) {
    await page.setViewportSize(viewport);
    audienceLayouts.push(await page.locator('[data-preset-code="AUD_DETAIL_SOURCE"]').evaluate(card => {
      const box = card.getBoundingClientRect();
      return {
        viewport: `${innerWidth}x${innerHeight}`,
        height: Math.round(box.height),
        visible: box.height > 0 && box.top < innerHeight && box.bottom > 0,
        overflow: card.scrollWidth - card.clientWidth,
      };
    }));
  }
  expect(audienceLayouts.every(item => item.visible && item.overflow <= 1)).toBeTruthy();
  console.log(`AUDIENCE DETAIL SUMMARY LAYOUT: ${JSON.stringify(audienceLayouts)}`);

  await appViewButton(page, 'budgets').click();
  const budgetSummary = page.locator('[data-preset-code="BUD_DETAIL_SOURCE"] em');
  await expect(budgetSummary).toHaveText(
    'Ngân sách nhóm quảng cáo · Mỗi ngày: 50 · 30 ngày · Mức cao nhất (Highest volume) · Chia sẻ nhóm: Không bật'
  );
  await expect(budgetSummary).not.toContainText('MÔ TẢ CŨ');
  await page.locator('#presetSearchInput').fill('mỗi ngày 50');
  await expect(page.locator('[data-preset-code="BUD_DETAIL_SOURCE"]')).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('tom-tat-ngan-sach-tu-chi-tiet.png'), fullPage: true });

  await appViewButton(page, 'placements').click();
  const placementSummary = page.locator('[data-preset-code="PLC_DETAIL_SOURCE"] em');
  await expect(placementSummary).toHaveText('Facebook · Di động · Bảng feed, Stories · iOS 18.');
  await expect(placementSummary).not.toContainText('MÔ TẢ CŨ');
  await page.locator('#presetSearchInput').fill('bảng feed stories');
  await expect(page.locator('[data-preset-code="PLC_DETAIL_SOURCE"]')).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('tom-tat-vi-tri-tu-chi-tiet.png'), fullPage: true });
});

test('bundle vị trí chỉ mở khóa sau khi bấm sửa, có thể hủy và lưu từng thay đổi', async ({ page }) => {
  let preset = {
    code: 'PLC_EDIT_MODE',
    name: 'Facebook Feed và Stories',
    summary: 'Facebook · Di động · Bảng feed, Stories · iOS 18.',
    notionValues: {
      'Nền tảng quảng cáo': 'Facebook',
      'Thiết bị': 'Di động',
      'Ghi chú thiết bị': 'iOS 18',
      'Vị trí Facebook': 'feed, story',
    },
  };
  let updatedPayload;
  await page.route('**/api/presets/placements**', async route => {
    if (route.request().method() === 'PUT') {
      updatedPayload = route.request().postDataJSON();
      preset = updatedPayload;
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, preset }) });
      return;
    }
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, presets: [preset] }) });
  });

  await page.getByRole('button', { name: 'Vị trí', exact: true }).click();
  await page.locator('[data-preset-code="PLC_EDIT_MODE"]').click();
  await expect(page.locator('#presetForm')).toHaveClass(/preset-view-mode/);
  await expect(page.locator('#presetName')).toHaveJSProperty('readOnly', true);
  await expect(page.locator('[data-placement-group="facebook"] [value="facebook_reels"]')).toBeDisabled();
  await expect(page.locator('#editPresetButton')).toBeVisible();
  await expect(page.locator('#savePresetButton')).toBeHidden();

  await page.locator('#editPresetButton').click();
  await expect(page.locator('#presetForm')).toHaveClass(/preset-edit-mode/);
  await expect(page.locator('#presetName')).toHaveJSProperty('readOnly', false);
  await expect(page.locator('[data-placement-group="facebook"] [value="facebook_reels"]')).toBeEnabled();
  await expect(page.locator('#cancelPresetEditButton')).toBeVisible();
  await page.locator('#presetName').fill('Tên thay đổi chưa lưu');
  await page.locator('#cancelPresetEditButton').click();
  await expect(page.locator('#presetName')).toHaveValue('Facebook Feed và Stories');
  await expect(page.locator('#presetForm')).toHaveClass(/preset-view-mode/);

  await page.locator('#editPresetButton').click();
  await page.locator('#presetName').fill('Facebook Feed, Stories và Reels');
  await page.locator('[data-placement-group="facebook"] [value="facebook_reels"]').check();
  await page.locator('#savePresetButton').click();

  expect(updatedPayload.name).toBe('Facebook Feed, Stories và Reels');
  expect(updatedPayload.notionValues['Vị trí Facebook']).toBe('feed, facebook_reels, story');
  if (await page.evaluate(() => window.innerWidth <= 820)) {
    await expect(page.locator('.preset-editor')).toBeHidden();
  } else {
    await expect(page.locator('#emptyPresetEditor')).toBeVisible();
  }
  await expect(page.locator('[data-preset-code="PLC_EDIT_MODE"]')).toContainText('Facebook Feed, Stories và Reels');
});

test('bundle ngân sách mở ở chế độ xem và chỉ cho sửa sau khi xác nhận', async ({ page }) => {
  const preset = {
    code: 'BUD_EDIT_MODE',
    name: 'Ngân sách nhóm 50 mỗi ngày',
    summary: 'Ngân sách nhóm quảng cáo · Mỗi ngày: 50 · theo tiền tệ TKQC · 30 ngày',
    notionValues: {
      'Cấp ngân sách': 'Ad set',
      'Loại ngân sách': 'Daily',
      'Ngân sách/ngày': 50,
      'Đơn vị tiền tệ': 'Theo tiền tệ tài khoản',
      'Số ngày chạy': 30,
      'Chiến lược giá thầu': 'Mức cao nhất (Highest volume)',
      'Chia sẻ ngân sách nhóm': 'Không bật',
      'Ghi chú ngân sách': 'Không có yêu cầu bổ sung.',
    },
  };
  await page.route('**/api/presets/budgets**', async route => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, presets: [preset] }) });
  });

  await page.getByRole('button', { name: 'Ngân sách' }).click();
  await page.locator('[data-preset-code="BUD_EDIT_MODE"]').click();
  await expect(page.locator('[data-preset-field="Cấp ngân sách"]')).toBeDisabled();
  await expect(page.locator('[data-preset-field="Ngân sách/ngày"]')).toHaveJSProperty('readOnly', true);
  await page.locator('#editPresetButton').click();
  await expect(page.locator('[data-preset-field="Cấp ngân sách"]')).toBeEnabled();
  await expect(page.locator('[data-preset-field="Ngân sách/ngày"]')).toHaveJSProperty('readOnly', false);
  await expect(page.locator('#savePresetButton')).toHaveText('Lưu thay đổi');
});

test('bundle audience can be viewed, edited, cancelled and saved safely', async ({ page }) => {
  let preset = {
    code: 'AUD_EDIT_MODE',
    name: 'Khách lạnh Phan Thiết',
    summary: 'Tệp rộng · Phan Thiết · Nữ',
    notionValues: {
      'Loại tệp đối tượng': 'Tệp rộng',
      'Vị trí địa lý': 'Phan Thiet, Bình Thuận Province, Vietnam +25km',
      'Tuổi kiểm soát min': 18,
      'Tuổi min': 22,
      'Tuổi max': 45,
      'Giới tính': 'Nữ',
    },
  };
  let updatedPayload;
  await page.route('**/api/meta/audiences', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ ok: true, account_id: 'act_1', audiences: [] }),
  }));
  await page.route('**/api/presets/audiences**', async route => {
    if (route.request().method() === 'PUT') {
      updatedPayload = route.request().postDataJSON();
      preset = updatedPayload;
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, preset }) });
      return;
    }
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, presets: [preset] }) });
  });

  await page.locator('[data-app-view="audiences"]').click();
  await page.locator('[data-preset-code="AUD_EDIT_MODE"]').click();
  const locationField = page.locator('.audience-controls select').first();
  await expect(page.locator('#presetForm')).toHaveClass(/preset-view-mode/);
  await expect(page.locator('#presetName')).toHaveJSProperty('readOnly', true);
  await expect(page.locator('[data-audience-type="broad"]')).toBeDisabled();
  await expect(locationField).toBeDisabled();

  await page.locator('#editPresetButton').click();
  await expect(page.locator('[data-audience-type="broad"]')).toBeEnabled();
  await expect(locationField).toBeEnabled();
  await page.locator('#presetName').fill('Tên chưa lưu');
  await page.locator('#cancelPresetEditButton').click();
  await expect(page.locator('#presetName')).toHaveValue('Khách lạnh Phan Thiết');
  await expect(page.locator('#presetForm')).toHaveClass(/preset-view-mode/);

  await page.locator('#editPresetButton').click();
  await page.locator('#presetName').fill('Khách lạnh Phan Thiết 22-45');
  await page.locator('#savePresetButton').click();
  expect(updatedPayload.name).toBe('Khách lạnh Phan Thiết 22-45');
  await expect(page.locator('[data-preset-code="AUD_EDIT_MODE"]')).toContainText('Khách lạnh Phan Thiết 22-45');
});

test('system audience preset remains read only', async ({ page }, testInfo) => {
  const preset = {
    code: 'AUD_BROAD_PHAN_THIET',
    name: 'Tệp rộng Phan Thiết',
    summary: 'Mẫu hệ thống',
    origin: 'system',
    notionValues: {
      'Loại tệp đối tượng': 'Tệp rộng',
      'Vị trí địa lý': 'Phan Thiet, Bình Thuận Province, Vietnam +25km',
      'Tuổi kiểm soát min': 18,
      'Tuổi min': 18,
      'Tuổi max': 45,
      'Giới tính': 'Nữ',
    },
  };
  await page.route('**/api/meta/audiences', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ ok: true, account_id: 'act_1', audiences: [] }),
  }));
  await page.route('**/api/presets/audiences**', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ ok: true, presets: [preset] }),
  }));

  await page.locator('[data-app-view="audiences"]').click();
  await page.locator('[data-preset-code="AUD_BROAD_PHAN_THIET"]').click();
  await expect(page.locator('#presetFormTitle')).toHaveText('Chi tiết mẫu hệ thống');
  await expect(page.locator('#editPresetButton')).toBeHidden();
  await expect(page.locator('#savePresetButton')).toBeHidden();
  await expect(page.locator('#deletePresetButton')).toBeHidden();
  await expect(page.locator('[data-preset-code="AUD_BROAD_PHAN_THIET"]')).toContainText('Mẫu chuẩn của tool');
  await expect(page.locator('[data-preset-code="AUD_BROAD_PHAN_THIET"]')).not.toContainText('Đồng bộ từ Meta');
  await expect(page.locator('#presetName')).toHaveJSProperty('readOnly', true);
  await expect(page.locator('[data-audience-type="broad"]')).toBeDisabled();
  await page.screenshot({ path: testInfo.outputPath('tep-rong-mau-chuan-cua-tool.png'), fullPage: true });
});

test('xóa bundle đã tạo sau khi xác nhận', async ({ page }) => {
  let presets = [{
    code: 'PLC_DELETE_ME',
    name: 'Vị trí thử cần xóa',
    summary: 'Bundle thử nghiệm',
    notionValues: {
      'Thiết bị': 'Di động',
      'Nền tảng quảng cáo': 'Facebook',
      'Vị trí Facebook': 'feed',
    },
  }];
  let deleteMethod = '';
  await page.route('**/api/presets/placements**', async route => {
    if (route.request().method() === 'DELETE') {
      deleteMethod = route.request().method();
      const deleted = presets[0];
      presets = [];
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, deleted }) });
      return;
    }
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, presets }) });
  });

  await page.getByRole('button', { name: 'Vị trí', exact: true }).click();
  await expect(page.locator('[data-preset-code="PLC_DELETE_ME"]')).toBeVisible();
  await expect(page.locator('#presetList [data-delete-preset-code]')).toHaveCount(0);
  await page.locator('[data-preset-code="PLC_DELETE_ME"]').click();
  await expect(page.locator('#deletePresetButton')).toBeVisible();
  page.once('dialog', async dialog => {
    expect(dialog.message()).toContain('Vị trí thử cần xóa');
    await dialog.accept();
  });
  await page.locator('#deletePresetButton').click();

  await expect(page.locator('[data-preset-code="PLC_DELETE_ME"]')).toHaveCount(0);
  expect(deleteMethod).toBe('DELETE');
});

test('Content giao phiếu và Ads thủ đọc cây triển khai', async ({ page }, testInfo) => {
  let submittedPayload;
  const review = {
    id: 'review-1',
    status: 'PENDING_REVIEW',
    submitted_by: 'Content',
    submitted_at: '2026-07-27T08:00:00+00:00',
    reviewer_note: '',
    payload: { links: ['https://facebook.com/post-a'], flows: [{ campaign_code: 'ENG_BASE', adset_code: 'ENG_VIDEO_COLD' }] },
    summary: { campaigns_count: 1, adsets_count: 1, ads_count: 1 },
    tree: [{
      code: 'ENG_BASE',
      name: 'Tương tác',
      adsets: [{
        position: 1,
        code: 'ENG_VIDEO_COLD',
        name: 'Xem video',
        conversion_location: 'Trên quảng cáo của bạn',
        performance_goal: 'Tối đa hóa lượt xem video',
        audiences: ['Khách lạnh Phan Thiết'],
        custom_budget_values: { 'Ngân sách/ngày': '800' },
        budget: '800/ngày',
        placement: 'Facebook mobile',
        start_time: '2026-07-27T15:00+07:00',
        end_time: null,
        ads: [{ position: 1, name: 'Bài 1', link: 'https://facebook.com/post-a' }],
      }],
    }],
  };
  await page.route('**/api/reviews**', async route => {
    const url = new URL(route.request().url());
    if (route.request().method() === 'POST' && url.pathname === '/api/reviews') {
      submittedPayload = route.request().postDataJSON();
      await route.fulfill({ status: 201, contentType: 'application/json', body: JSON.stringify({ ok: true, review, deduplicated: false }) });
      return;
    }
    if (url.pathname === '/api/reviews') {
      const { tree, ...summary } = review;
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, reviews: [summary] }) });
      return;
    }
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, review }) });
  });

  await addPlannerLinks(page, 'https://facebook.com/post-a');
  await openVideoFlow(page);
  await page.locator('#addFlowButton').click();
  await page.locator('#previewButton').click();
  await expect(page.locator('#previewContent')).toContainText('Ads thủ');
  await page.locator('#closeDialog').click();
  await page.locator('#createDraftsButton').click();

  await expect(page.locator('#reviewView')).toBeVisible();
  await expect(page.locator('#reviewDetailStatus')).toHaveText('Mới giao');
  await expect(page.locator('#reviewHandoffBanner')).toContainText('không cần duyệt');
  await expect(page.locator('.review-auth-card')).toHaveCount(0);
  await expect(page.locator('#reviewActions')).toBeHidden();
  await expect(page.locator('#reviewTree')).toContainText('Campaign · Tương tác');
  await expect(page.locator('#reviewTree')).toContainText('Nhóm quảng cáo 1 · Xem video');
  await expect(page.locator('#reviewTree')).toContainText('Bài 1');
  await page.screenshot({ path: testInfo.outputPath('duyet-ke-hoach.png'), fullPage: true });
  expect(submittedPayload.links).toEqual(['https://facebook.com/post-a']);
  expect(submittedPayload.flows).toHaveLength(1);
  expect(submittedPayload.flows[0].audience_codes).toEqual(['AUD_BROAD_PHAN_THIET']);
  const submittedBudget = submittedPayload.flows[0].custom_budget_values;
  expect(Object.keys(submittedBudget).some(key => ['Ngân sách/ngày', 'Ngân sách trọn đời'].includes(key))).toBe(true);
  expect(Number(Object.values(submittedBudget)[0])).toBeGreaterThan(0);
  expect(submittedPayload.flows[0].start_time).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/);
  if (Object.prototype.hasOwnProperty.call(submittedBudget, 'Ngân sách trọn đời')) {
    expect(submittedPayload.flows[0].end_time).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/);
  } else {
    expect(submittedPayload.flows[0].end_time).toBeNull();
  }
});

test('xóa kế hoạch khỏi lịch sử và thay tên cũ bị lỗi dấu bằng nhãn an toàn', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  let reviews = [{
    id: 'review-delete-history',
    status: 'META_CREATED',
    submitted_by: 'Ch? t?i kho?n - ki?m th?',
    submitted_at: '2026-08-15T08:00:00+00:00',
    reviewer_note: '',
    summary: { campaigns_count: 1, adsets_count: 1, ads_count: 3 },
  }];
  const fullReview = {
    ...reviews[0],
    payload: { links: [], flows: [] },
    meta_result: { created: 3, failed: 0, objects: {} },
    tree: [],
  };
  let deleteMethod = '';
  await page.route('**/api/auth/me', route => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({ ok: true, configured: true, authenticated: false, role: 'content', csrf_token: null }),
  }));
  await page.route('**/api/reviews**', async route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (request.method() === 'DELETE') {
      deleteMethod = request.method();
      reviews = [];
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, deleted: fullReview }) });
      return;
    }
    if (path === '/api/reviews') {
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, reviews }) });
      return;
    }
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, review: fullReview }) });
  });

  await page.locator('[data-app-view="reviews"]').click();
  await expect(page.locator('#reviewList')).toContainText('Người gửi nội bộ');
  await expect(page.locator('#reviewList')).not.toContainText('Ch? t?i');
  await page.locator('[data-review-id="review-delete-history"]').click();
  await expect(page.locator('#reviewDetailMeta')).toContainText('Người gửi nội bộ');
  const overflows = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
  expect(overflows).toBe(false);

  page.once('dialog', async dialog => {
    expect(dialog.message()).toContain('không xóa bất kỳ tài sản nào trên Meta');
    expect(dialog.message()).toContain('Các tài sản đó vẫn được giữ nguyên');
    await dialog.accept();
  });
  await page.locator('[data-delete-review-id="review-delete-history"]').click();

  expect(deleteMethod).toBe('DELETE');
  await expect(page.locator('#reviewList')).toContainText('Không có phiếu');
  await expect(page.locator('#emptyReviewDetail')).toBeVisible();
  await expect(page.locator('#reviewDetail')).toBeHidden();
});

test('loại một bài khỏi kế hoạch duyệt để tạo bản sửa trong Planner', async ({ page }) => {
  const links = ['https://facebook.com/post-remove', 'https://facebook.com/post-keep'];
  const payload = {
    links,
    plan_note: 'Giữ lịch sử bản cũ.',
    flows: [{
      campaign_code: 'ENG_BASE',
      adset_code: 'ENG_VIDEO_COLD',
      audience_codes: ['AUD_BROAD_PHAN_THIET'],
      dataset_code: 'DATASET_NONE',
      budget_code: 'BUD_DAILY_800_PHP',
      placement_code: 'PLC_FB_MSG_MOBILE',
      link_urls: links,
    }],
  };
  const review = {
    id: 'review-remove-one',
    status: 'PENDING_REVIEW',
    submitted_by: 'Content',
    submitted_at: '2026-08-15T08:00:00+00:00',
    reviewer_note: '',
    summary: { campaigns_count: 1, adsets_count: 1, ads_count: 2 },
    payload,
    tree: [{
      code: 'ENG_BASE', name: 'Tương tác', adsets: [{
        position: 1, code: 'ENG_VIDEO_COLD', name: 'Xem video',
        conversion_location: 'Trên quảng cáo của bạn', performance_goal: 'Tối đa hóa lượt xem video',
        audiences: ['Khách lạnh'], budget: '800/ngày', custom_budget_values: {},
        placement: 'Facebook mobile', start_time: null, end_time: null,
        ads: links.map((link, index) => ({ position: index + 1, name: `Bài ${index + 1}`, link })),
      }],
    }],
  };
  await page.route('**/api/auth/me', route => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({ ok: true, configured: true, authenticated: false, role: 'content', csrf_token: null }),
  }));
  await page.route('**/api/reviews**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/reviews') {
      const { tree, payload: _payload, ...summary } = review;
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, reviews: [summary] }) });
    }
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, review }) });
  });

  await page.locator('[data-app-view="reviews"]').click();
  await page.locator('[data-review-id="review-remove-one"]').click();
  await expect(page.locator('[data-review-remove-link]')).toHaveCount(2);
  page.once('dialog', dialog => dialog.accept());
  await page.locator(`[data-review-remove-link="${links[0]}"]`).click();

  await expect(page.locator('#plannerWorkspace')).toBeVisible();
  await expect(page.locator('#linksInput')).toHaveValue('');
  await expect(page.locator('.link-select-card')).toHaveCount(1);
  await expect(page.locator('.link-select-card').first()).toContainText(links[1]);
  await expect(page.locator('.flow-card')).toHaveCount(1);
  await expect(page.locator('#toast')).toContainText('gửi lại kế hoạch mới');
});

test('phiếu bàn giao chỉ đọc không duyệt hoặc đưa lên Meta từ giao diện', async ({ page }) => {
  let currentStatus = 'PENDING_REVIEW';
  let csrfHeader;
  let publishPayload;
  const fullReview = () => ({
    id: 'review-it',
    status: currentStatus,
    submitted_by: 'Content',
    submitted_at: '2026-07-27T08:00:00+00:00',
    reviewer_note: '',
    payload: { links: ['https://facebook.com/post-a'], flows: [{ campaign_code: 'ENG_BASE', adset_code: 'ENG_VIDEO_COLD' }] },
    summary: { campaigns_count: 1, adsets_count: 1, ads_count: 1 },
    meta_result: currentStatus === 'META_CREATED' ? {
      write_mode: 'PAUSED_ONLY',
      account: { id: 'act_1328593895341351' },
      objects: {
        1: {
          campaign_id: '120247593407240657',
          adset_id: '120247593407430657',
          ads: { 'page_post': { ad_id: '120247593689860657' } },
        },
      },
    } : null,
    tree: [{
      code: 'ENG_BASE',
      name: 'Tương tác',
      adsets: [{
        position: 1, code: 'ENG_VIDEO_COLD', name: 'Xem video',
        conversion_location: 'Trên quảng cáo của bạn', performance_goal: 'Tối đa hóa lượt xem video',
        audiences: ['Khách lạnh'], custom_budget_values: { 'Ngân sách/ngày': '800' },
        audience_note: 'Tạo tệp người đã nhắn tin Page 365 ngày; loại trừ khách đã mua.',
        placement: 'Facebook mobile', start_time: null, end_time: null,
        ads: [{ position: 1, name: 'Bài 1', link: 'https://facebook.com/post-a' }],
      }],
    }],
  });
  await page.route('**/api/auth/me', route => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({ ok: true, authenticated: true, role: 'approver', reviewer: 'IT Test', csrf_token: 'csrf-test' }),
  }));
  await page.route('**/api/reviews**', async route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (request.method() === 'POST' && path.endsWith('/approve')) {
      csrfHeader = await request.headerValue('x-csrf-token');
      currentStatus = 'APPROVED';
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, review: fullReview() }) });
      return;
    }
    if (request.method() === 'POST' && path.endsWith('/publish')) {
      csrfHeader = await request.headerValue('x-csrf-token');
      publishPayload = request.postDataJSON();
      currentStatus = 'META_CREATED';
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, review: fullReview() }) });
      return;
    }
    if (path === '/api/reviews') {
      const { tree, ...summary } = fullReview();
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, reviews: [summary] }) });
      return;
    }
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, review: fullReview() }) });
  });

  await page.locator('[data-app-view="reviews"]').click();
  await page.locator('[data-review-id="review-it"]').click();
  await expect(page.locator('.review-flow-notes')).toContainText('Bàn giao đối tượng');
  await expect(page.locator('.review-flow-notes')).toContainText('loại trừ khách đã mua');
  await expect(page.locator('#reviewDetailStatus')).toHaveText('Mới giao');
  await expect(page.locator('#reviewHandoffBanner')).toContainText('không cần duyệt');
  await expect(page.locator('#reviewActions')).toBeHidden();
  expect(csrfHeader).toBeUndefined();
  expect(publishPayload).toBeUndefined();
});

test('phiếu chỉ đọc hiển thị dry-run đã lưu và phần Ads thủ cần hoàn thiện', async ({ page }, testInfo) => {
  const review = {
    id: 'review-best-effort',
    status: 'APPROVED',
    submitted_by: 'Content',
    submitted_at: '2026-08-27T08:00:00+00:00',
    reviewer_note: '',
    payload: { links: ['https://facebook.com/post-a'], flows: [{ campaign_code: 'ENG_BASE', adset_code: 'ENG_POST_COLD' }] },
    summary: { campaigns_count: 1, adsets_count: 2, ads_count: 2 },
    meta_check: {
      status: 'META_READY_WITH_HANDOFF',
      ok: true,
      can_publish: true,
      message: 'Có thể tạo phần hợp lệ lên Meta ở trạng thái PAUSED.',
      compiler: { warnings: [] },
      issues: [{ code: 'PAGES_MESSAGING_MISSING', flow_position: 1, message: 'Ads thủ hoàn thiện quảng cáo Messenger trong Ads Manager.' }],
    },
    meta_result: null,
    tree: [{
      code: 'ENG_BASE', name: 'Tương tác', adsets: [{
        position: 1, code: 'ENG_POST_COLD', name: 'Tương tác bài viết',
        conversion_location: 'Trên quảng cáo', performance_goal: 'Tương tác bài viết',
        audiences: ['Khách lạnh'], custom_budget_values: { 'Ngân sách/ngày': '50' },
        placement: 'Facebook', start_time: null, end_time: null,
        ads: [{ position: 1, name: 'Bài 1', link: 'https://facebook.com/post-a' }],
      }],
    }],
  };
  await page.unroute('**/api/meta/preview**');
  await page.route('**/api/meta/preview**', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      ok: true,
      plan: {
        valid: true,
        compiler: {
          version: '1.0.0', knowledge_version: '1.4.2', status: 'READY_WITH_HANDOFF', checks: [], warnings: [],
          issues: [{ code: 'PAGES_MESSAGING_MISSING', flow_position: 1, message: 'Ads thủ hoàn thiện quảng cáo Messenger trong Ads Manager.' }],
        },
        flows: [{ position: 1, objective: 'OUTCOME_ENGAGEMENT', ads_publishable: false }],
        blocked_flows: [],
      },
    }),
  }));
  await page.route('**/api/auth/me', route => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({ ok: true, authenticated: true, role: 'approver', reviewer: 'IT Test', csrf_token: 'csrf-test' }),
  }));
  await page.route('**/api/reviews**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/reviews') {
      const { tree, payload, ...summary } = review;
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, reviews: [summary] }) });
    }
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, review }) });
  });

  await page.reload();
  await page.locator('[data-app-view="reviews"]').click();
  await page.locator('[data-review-id="review-best-effort"]').click();
  await expect(page.locator('#reviewCompilerTitle')).toHaveText('Có thể tạo PAUSED · Ads thủ hoàn thiện phần còn lại');
  await expect(page.locator('#reviewCompilerDetails')).toContainText('PAGES_MESSAGING_MISSING');
  await expect(page.locator('[data-flow-support-position="1"]')).toContainText('Ghi chú hỗ trợ Ads thủ');
  await expect(page.locator('[data-flow-support-position="1"]')).toContainText('CTA Gửi tin nhắn');
  await expect(page.locator('#reviewActions')).toBeHidden();
  await page.screenshot({ path: testInfo.outputPath('review-best-effort-ban-giao-ads-thu.png'), fullPage: true });
});




test('không tràn ngang ở kích thước đang kiểm thử', async ({ page }) => {
  const dimensions = await page.evaluate(() => ({
    viewport: window.innerWidth,
    content: document.documentElement.scrollWidth,
  }));
  expect(dimensions.content).toBeLessThanOrEqual(dimensions.viewport);
});

test('Planner giữ vùng nhập bài, chọn ad set và flow trong khung nhìn ở hai kích thước', async ({ page }, testInfo) => {
  const targets = ['linksInput', 'openPagePostsButton', 'adsetList', 'flowList'];
  const viewports = [
    { width: 1700, height: 1200, name: '1700x1200' },
    { width: 1366, height: 768, name: '1366x768' },
  ];

  for (const viewport of viewports) {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await page.evaluate(() => window.scrollTo(0, 0));
    await expect(page.locator('.planner-mode-panel')).toBeVisible();
    await expect(page.locator('#plannerWorkspace')).toBeVisible();
    const layout = await page.evaluate(ids => {
      const workspace = document.querySelector('#plannerWorkspace');
      const modePanel = document.querySelector('.planner-mode-panel');
      return {
        workspaceChildren: workspace.children.length,
        workspaceRows: getComputedStyle(workspace).gridTemplateRows,
        modePanelHeight: modePanel.getBoundingClientRect().height,
        modePanelInsideWorkspace: workspace.contains(modePanel),
        elements: Object.fromEntries(ids.map(id => {
          const element = document.getElementById(id);
          const rect = element.getBoundingClientRect();
          return [id, {
            width: rect.width,
            height: rect.height,
            top: rect.top,
            bottom: rect.bottom,
            left: rect.left,
            right: rect.right,
            inViewport: rect.height > 0 && rect.width > 0
              && rect.bottom > 0 && rect.top < window.innerHeight
              && rect.right > 0 && rect.left < window.innerWidth,
          }];
        })),
      };
    }, targets);

    expect(layout.workspaceChildren).toBe(3);
    expect(layout.workspaceRows.trim().split(/\s+/)).toHaveLength(1);
    expect(layout.modePanelHeight).toBeGreaterThan(0);
    expect(layout.modePanelHeight).toBeLessThan(200);
    expect(layout.modePanelInsideWorkspace).toBeFalsy();
    for (const id of targets) {
      expect(layout.elements[id].height, `${id} phải có chiều cao tại ${viewport.name}`).toBeGreaterThan(0);
      expect(layout.elements[id].inViewport, `${id} phải nằm trong viewport ${viewport.name}`).toBeTruthy();
    }
    console.log(`LAYOUT ${viewport.name}: children=${layout.workspaceChildren} rows=${layout.workspaceRows} panel=${layout.modePanelHeight}px elements=${JSON.stringify(layout.elements)}`);
    await page.screenshot({ path: testInfo.outputPath(`planner-layout-${viewport.name}.png`), fullPage: false });
  }
});

test('Phiếu giao việc ưu tiên nội dung, ý định, brief và bàn giao Ads thủ', async ({ page }, testInfo) => {
  await expect(page.locator('#pageTitle')).toHaveText('Phiếu giao việc Ads');
  await expect(page.locator('.work-order-progress')).toContainText('Nội dung cần chạy');
  await expect(page.locator('.work-order-progress')).toContainText('Ý định chính');
  await expect(page.locator('.work-order-progress')).toContainText('Hướng dẫn Ads thủ');
  await expect(page.locator('.work-order-progress')).toContainText('Kiểm tra và giao việc');
  await expect(page.locator('.builder-panel')).toContainText('Mục tiêu chính');
  await expect(page.locator('.builder-panel')).toContainText('Điểm đến');
  await expect(page.locator('.builder-panel')).toContainText('Cách tối ưu gợi ý');

  await addPlannerLinks(page, 'https://facebook.com/page/posts/work-order-ui');
  await openVideoFlow(page);
  await page.locator('.flow-notes-editor summary').click();
  await page.locator('#operatorNoteInput').fill('Ads thủ kiểm tra lại tệp loại trừ và chủ động hoàn thiện trên Meta.');
  await page.locator('#addFlowButton').click();

  await expect(page.locator('#readiness')).toHaveText('Sẵn sàng giao Ads thủ');
  await expect(page.locator('#createDraftsButton')).toHaveText('Gửi phiếu cho Ads thủ');
  await expect(page.locator('.flow-card-eyebrow')).toHaveText('Chỉ dẫn 1');
  await expect(page.locator('.flow-card')).toContainText('Ads thủ');
  await page.screenshot({ path: testInfo.outputPath('phieu-giao-viec-ads.png'), fullPage: true });
});

test('panel chế độ chỉ hiển thị ở tab Planner trong cả 7 tab', async ({ page }) => {
  const views = ['planner', 'funnel', 'reviews', 'delivery', 'audiences', 'placements', 'budgets'];
  for (const view of views) {
    if (SUBNAV_VIEWS.has(view)) { await page.locator('[data-nav-group="brief"]').click(); await expect(page.locator('.app-subnav-frame')).toBeVisible(); }
    await appViewButton(page, view).click();
    if (view === 'planner') await expect(page.locator('.planner-mode-panel')).toBeVisible();
    else await expect(page.locator('.planner-mode-panel')).toBeHidden();
  }
});

test('bố cục 7 tab giữ vùng thao tác dễ thấy trên mobile và laptop', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 390, height: 844 });

  // Gọi cùng hàm đổi tab như ứng dụng (không nhờ Playwright tự cuộn nút vào
  // khung nhìn) để kiểm tra tab đang chọn luôn được người dùng nhìn thấy.
  await page.evaluate(() => showAppView('delivery'));
  const navPosition = await page.evaluate(() => {
    const nav = document.querySelector('.app-nav').getBoundingClientRect();
    const active = document.querySelector('.app-nav-item.active').getBoundingClientRect();
    return { navLeft: nav.left, navRight: nav.right, activeLeft: active.left, activeRight: active.right };
  });
  expect(navPosition.activeLeft).toBeGreaterThanOrEqual(navPosition.navLeft - 1);
  expect(navPosition.activeRight).toBeLessThanOrEqual(navPosition.navRight + 1);

  await page.evaluate(() => showAppView('planner'));
  const plannerTop = await page.locator('#plannerWorkspace').evaluate(element => Math.round(element.getBoundingClientRect().top));
  expect(plannerTop, 'vùng nhập liệu Planner phải xuất hiện sớm trên mobile').toBeLessThan(850);
  await expect(page.locator('#aiBridgeBar')).toBeHidden();
  await expect(page.locator('#openAiBridgeButton')).toHaveCount(0);

  await page.evaluate(() => showAppView('delivery'));
  await expect(page.locator('#deliveryView')).toBeVisible();
  const deliveryOverflow = await page.locator('.delivery-panel').evaluate(element => element.scrollWidth - element.clientWidth);
  expect(deliveryOverflow, 'tab kiểm tra phân phối không được cắt ngang').toBeLessThanOrEqual(1);

  for (const view of ['audiences', 'placements', 'budgets']) {
    await page.evaluate(currentView => showAppView(currentView), view);
    await expect(page.locator('#libraryView')).toBeVisible();
    const clipped = await page.locator('.preset-card-row').evaluateAll(rows => rows.filter(row => {
      const card = row.querySelector('.preset-card');
      return row.scrollWidth > row.clientWidth + 1 || (card && card.scrollWidth > card.clientWidth + 1);
    }).length);
    expect(clipped, `${view}: card preset không được cắt nội dung`).toBe(0);
  }

  await page.setViewportSize({ width: 1366, height: 768 });
  await page.evaluate(() => showAppView('reviews'));
  await expect(page.locator('#reviewView')).toBeVisible();
  const reviewEmptyHeight = await page.locator('#emptyReviewDetail').evaluate(element => Math.round(element.getBoundingClientRect().height));
  expect(reviewEmptyHeight, 'trạng thái rỗng Duyệt kế hoạch không chiếm biển khoảng trống').toBeLessThanOrEqual(460);

  await page.screenshot({ path: testInfo.outputPath('audit-7-tab-laptop.png'), fullPage: true });
});

test('không còn tab Catalogue và 7 tab còn lại vẫn điều hướng được', async ({ page }, testInfo) => {
  const views = ['planner', 'funnel', 'reviews', 'delivery', 'audiences', 'placements', 'budgets'];
  for (const viewport of [{ width: 1700, height: 1200 }, { width: 1366, height: 768 }]) {
    await page.setViewportSize(viewport);
    await expect(page.getByRole('button', { name: 'Catalogue', exact: true })).toHaveCount(0);
    await expect(page.locator('#catalogueView')).toHaveCount(0);
    for (const view of views) {
      if (SUBNAV_VIEWS.has(view)) {
        await page.locator('[data-nav-group="brief"]').click();
        await expect(page.locator('.app-subnav-frame')).toBeVisible();
      }
      await appViewButton(page, view).click();
      await expect(appViewButton(page, view)).toHaveClass(/active/);
    }
    await appViewButton(page, 'planner').click();
    await expect(page.locator('#plannerWorkspace')).toBeVisible();
    await page.screenshot({
      path: testInfo.outputPath(`planner-khong-catalogue-${viewport.width}x${viewport.height}.png`),
      fullPage: true,
    });
  }
});

test('mobile có header gọn, điều hướng nhanh Planner và không để khung preset rỗng quá dài', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 390, height: 844 });

  await expect(page.locator('.app-nav-cue')).toBeVisible();
  await expect(page.locator('.planner-mobile-jumps')).toBeVisible();
  await expect(page.locator('#aiBridgeBar')).toBeHidden();

  const compact = await page.evaluate(() => ({
    topbarHeight: Math.round(document.querySelector('.topbar').getBoundingClientRect().height),
    workspaceTop: Math.round(document.querySelector('#plannerWorkspace').getBoundingClientRect().top),
    modePanelHeight: Math.round(document.querySelector('.planner-mode-panel').getBoundingClientRect().height),
    modePanelDisplay: getComputedStyle(document.querySelector('.planner-mode-panel')).display,
    modeChildren: [...document.querySelector('.planner-mode-panel').children].map(el => ({tag:el.tagName, cls:el.className, h:Math.round(el.getBoundingClientRect().height), display:getComputedStyle(el).display})),
  }));
  expect(compact.topbarHeight, 'topbar mobile phải gọn').toBeLessThanOrEqual(60);
  expect(compact.workspaceTop, 'ba vùng làm việc phải xuất hiện sớm hơn trên mobile').toBeLessThan(400);
  expect(compact.modePanelHeight, 'thanh chọn chế độ mobile phải gọn').toBeLessThan(150);
  console.log(`MOBILE COMPACT: topbar=${compact.topbarHeight}px workspaceTop=${compact.workspaceTop}px modePanel=${compact.modePanelHeight}px`);
  await page.screenshot({ path: testInfo.outputPath('mobile-planner-dieu-huong.png'), fullPage: true });

  for (const [target, label] of [
    ['links-panel', 'Nội dung'],
    ['builder-panel', 'Ý định'],
    ['summary-panel', 'Kiểm tra'],
  ]) {
    await page.locator('.planner-mobile-jumps').getByRole('button', { name: new RegExp(label) }).click();
    const position = await page.locator(`.${target}`).evaluate(element => {
      const rect = element.getBoundingClientRect();
      return { top: Math.round(rect.top), bottom: Math.round(rect.bottom) };
    });
    expect(position.top, `${label} phải được đưa vào khung nhìn`).toBeLessThan(180);
    expect(position.bottom, `${label} phải còn nhìn thấy sau khi nhảy`).toBeGreaterThan(0);
  }

  await page.locator('[data-nav-group="brief"]').click();
  await expect(page.locator('.app-subnav-frame')).toBeVisible();
  await appViewButton(page, 'budgets').click();
  await expect(page.locator('#libraryView')).toBeVisible();
  await expect(page.locator('.preset-editor')).toBeHidden();
  const libraryHeight = await page.locator('#libraryView').evaluate(element => Math.round(element.getBoundingClientRect().height));
  expect(libraryHeight, 'thư viện preset rỗng không được kéo dài vô ích').toBeLessThan(720);
  console.log(`MOBILE PRESET: library=${libraryHeight}px emptyEditorHidden=true`);
  await page.screenshot({ path: testInfo.outputPath('mobile-preset-gon.png'), fullPage: true });

  await page.setViewportSize({ width: 1700, height: 1200 });
  await appViewButton(page, 'planner').click();
  await expect(page.locator('.planner-mobile-jumps')).toBeHidden();
  const desktopModePanelHeight = await page.locator('.planner-mode-panel').evaluate(element => Math.round(element.getBoundingClientRect().height));
  expect(desktopModePanelHeight, 'desktop chỉ giữ thanh chọn chế độ gọn').toBeLessThan(90);
  await page.locator('[data-nav-group="brief"]').click();
  await expect(page.locator('.app-subnav-frame')).toBeVisible();
  await appViewButton(page, 'budgets').click();
  await expect(page.locator('.preset-editor')).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('desktop-preset-giu-nguyen.png'), fullPage: true });
});

test('desktop thấp giữ các khung Planner đủ cao và action bar không đè nội dung', async ({ page }) => {
  await page.setViewportSize({ width: 1870, height: 749 });
  await addPlannerLinks(page, [
    'https://facebook.com/page/posts/layout-height-1',
    'https://facebook.com/page/posts/layout-height-2',
    'https://facebook.com/page/posts/layout-height-3',
  ]);

  const layout = await page.evaluate(() => {
    const workspace = document.querySelector('#plannerWorkspace').getBoundingClientRect();
    const actionbar = document.querySelector('#plannerActionbar').getBoundingClientRect();
    const linkList = document.querySelector('#linkSelectionList').getBoundingClientRect();
    const articleList = document.querySelector('#articleList').getBoundingClientRect();
    return {
      workspaceHeight: workspace.height,
      actionbarAfterWorkspace: actionbar.top >= workspace.bottom,
      actionbarPosition: getComputedStyle(document.querySelector('#plannerActionbar')).position,
      linkListHeight: linkList.height,
      articleListHeight: articleList.height,
      horizontalOverflow: document.documentElement.scrollWidth > window.innerWidth,
      pageCanScroll: document.documentElement.scrollHeight > window.innerHeight,
    };
  });

  expect(layout.workspaceHeight).toBeGreaterThanOrEqual(560);
  expect(layout.linkListHeight).toBeGreaterThanOrEqual(96);
  expect(layout.articleListHeight).toBeGreaterThanOrEqual(160);
  expect(layout.actionbarAfterWorkspace).toBeTruthy();
  expect(layout.actionbarPosition).not.toBe('fixed');
  expect(layout.horizontalOverflow).toBeFalsy();
  expect(layout.pageCanScroll).toBeTruthy();
});

test('Planner desktop 1876x899 không bị action bar che ghi chú', async ({ page }) => {
  await page.setViewportSize({ width: 1876, height: 899 });
  await page.locator('.links-panel').evaluate(panel => { panel.scrollTop = panel.scrollHeight; });

  const layout = await page.evaluate(() => {
    const note = document.querySelector('#planNoteInput').getBoundingClientRect();
    const actionbar = document.querySelector('#plannerActionbar').getBoundingClientRect();
    const workspace = document.querySelector('#plannerWorkspace').getBoundingClientRect();
    const columns = Array.from(document.querySelectorAll('#plannerWorkspace > .panel'))
      .map(panel => panel.getBoundingClientRect().width);
    return {
      noteAboveActionbar: note.bottom <= actionbar.top,
      actionbarAfterWorkspace: actionbar.top >= workspace.bottom,
      actionbarPosition: getComputedStyle(document.querySelector('#plannerActionbar')).position,
      horizontalOverflow: document.documentElement.scrollWidth > window.innerWidth,
      columns,
    };
  });

  expect(layout.noteAboveActionbar).toBeTruthy();
  expect(layout.actionbarAfterWorkspace).toBeTruthy();
  expect(layout.actionbarPosition).not.toBe('fixed');
  expect(layout.horizontalOverflow).toBeFalsy();
  expect(Math.min(...layout.columns)).toBeGreaterThanOrEqual(300);
});

test('imports every scanned Page post in one click and removes imported links', async ({ page }) => {
  const links = [
    'https://facebook.com/page/posts/import-all-1',
    'https://facebook.com/page/posts/import-all-2',
    'https://facebook.com/page/posts/import-all-3',
  ];
  await page.route('**/api/meta/page-posts?**', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      ok: true,
      page_id: '111',
      page_name: 'Khai Hoan Clinic',
      posts: links.map((link, index) => ({
        link,
        permalink_url: link,
        object_story_id: `111_${index + 1}`,
        status: 'ready',
        page_name: 'Khai Hoan Clinic',
        message: `Imported post ${index + 1}`,
        created_time: `2026-07-0${index + 1}T08:00:00+0000`,
        media_type: 'photo',
        thumbnail_url: '',
      })),
      summary: { total: links.length, truncated: false, max_posts: 500 },
    }),
  }));

  await page.locator('#openPagePostsButton').click();
  await page.locator('#pagePostsSince').fill('2026-07-01');
  await page.locator('#pagePostsUntil').fill('2026-07-07');
  await page.locator('#loadPagePostsButton').click();
  await expect(page.locator('.page-post-card')).toHaveCount(3);

  await page.locator('#selectAllPagePosts').click();
  await expect(page.locator('#pagePostsDialog')).not.toHaveAttribute('open', '');
  await expect(page.locator('#linksInput')).toHaveValue('');
  await expect(page.locator('.link-select-card')).toHaveCount(3);

  await page.locator('[data-remove-plan-link-index="1"]').click();
  await expect(page.locator('#linksInput')).toHaveValue('');
  await expect(page.locator('.link-select-card')).toHaveCount(2);
  await expect(page.locator('.link-select-card').first()).toContainText(links[0]);
  await expect(page.locator('.link-select-card').nth(1)).toContainText(links[2]);
  await expect(page.locator('#selectedLinkCount')).toContainText('2/2');
});

test('removing an imported link also repairs assigned flows', async ({ page }) => {
  await addPlannerLinks(page, [
    'https://facebook.com/page/posts/remove-flow-1',
    'https://facebook.com/page/posts/remove-flow-2',
  ]);
  await openVideoFlow(page);
  await page.locator('#addFlowButton').click();
  await expect(page.locator('.flow-card')).toContainText('2');

  await page.locator('[data-remove-plan-link-index="0"]').click();
  await expect(page.locator('.flow-card')).toContainText('1');

  await page.locator('[data-remove-plan-link-index="0"]').click();
  await expect(page.locator('.flow-card')).toHaveCount(0);
  await expect(page.locator('#linksInput')).toHaveValue('');
});

test('tổng hợp quảng cáo lỗi để người duyệt mở Ads Manager sửa', async ({ page }, testInfo) => {
  let requestMethod = '';
  let notionSyncMethod = '';
  let workItemDeleteMethod = '';
  let workItems = [
    { key: 'linked', review_id: 'a'.repeat(32), meta_campaign_id: '201', meta_status: 'ACTIVE', campaign_brief_name: 'Campaign tin nhắn', flow_label: 'Flow 1' },
    { key: 'waiting', review_id: 'b'.repeat(32), meta_campaign_id: '', campaign_brief_name: 'Lượt tương tác', flow_label: 'Flow 2', funnel_stage_label: 'Phễu giữa', page_label: 'Khải Hoàn' },
  ];
  await page.unroute('**/api/campaign-work-items**');
  await page.route('**/api/campaign-work-items**', async route => {
    if (route.request().method() === 'DELETE') {
      workItemDeleteMethod = 'DELETE';
      const key = decodeURIComponent(new URL(route.request().url()).pathname.split('/').pop());
      const deleted = workItems.find(item => item.key === key);
      workItems = workItems.filter(item => item.key !== key);
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, deleted }) });
    }
    return route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        ok: true,
        summary: { total: workItems.length, awaiting_campaign: workItems.filter(item => !item.meta_campaign_id).length, linked: workItems.filter(item => item.meta_campaign_id).length, running: 1, notion_pending: 0 },
        work_items: workItems,
      }),
    });
  });
  await page.route('**/api/meta/campaign-tracking', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      ok: true,
      account_id: 'act_1',
      summary: { total: 2, running: 1, paused: 1 },
      campaigns: [
        { id: '201', name: 'Campaign tin nhắn', objective: 'OUTCOME_ENGAGEMENT', effective_status: 'ACTIVE', meta_status_label: 'Đang chạy', is_running: true, review_id: 'a'.repeat(32), tool_path: `/?view=reviews&review_id=${'a'.repeat(32)}`, ads_manager_url: 'https://adsmanager.facebook.com/adsmanager/manage/campaigns?act=1&selected_campaign_ids=201', updated_time: '2026-09-11T08:00:00+00:00' },
        { id: '202', name: 'Campaign nhận biết', objective: 'OUTCOME_AWARENESS', effective_status: 'PAUSED', meta_status_label: 'Tạm dừng', is_running: false, review_id: '', tool_path: '/?view=delivery&campaign_id=202', ads_manager_url: 'https://adsmanager.facebook.com/adsmanager/manage/campaigns?act=1&selected_campaign_ids=202', updated_time: '2026-09-11T07:00:00+00:00' },
      ],
    }),
  }));
  await page.route('**/api/notion/campaign-sync', async route => {
    notionSyncMethod = route.request().method();
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ ok: true, configured: true, created: 1, updated: 0, skipped_paused: 1, synced_at: '2026-09-11T10:00:00+00:00', rows: [] }),
    });
  });
  await page.route('**/api/meta/delivery-issues', async route => {
    requestMethod = route.request().method();
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        ok: true,
        account_id: 'act_1',
        summary: { scanned: 4, delivering: 1, not_delivering: 3, error: 1, review: 1, paused: 1, action_required: 1, truncated: false },
        items: [
          { id: '101', name: 'Ad bị từ chối', category: 'error', effective_status: 'WITH_ISSUES', issues: ['Nội dung vi phạm chính sách'], campaign: { id: '201', name: 'Campaign tin nhắn' }, adset: { id: '301', name: 'Khách ấm' }, ads_manager_url: 'https://adsmanager.facebook.com/adsmanager/manage/ads?act=1&selected_ad_ids=101' },
          { id: '102', name: 'Ad đang duyệt', category: 'review', effective_status: 'PENDING_REVIEW', issues: ['Quảng cáo đang chờ Meta xét duyệt.'], campaign: { id: '201', name: 'Campaign tin nhắn' }, adset: { id: '302', name: 'Khách nóng' }, ads_manager_url: 'https://adsmanager.facebook.com/adsmanager/manage/ads?act=1&selected_ad_ids=102' },
          { id: '103', name: 'Ad tạm dừng', category: 'paused', effective_status: 'PAUSED', issues: ['Quảng cáo đang tạm dừng.'], campaign: { id: '202', name: 'Campaign nhận biết' }, adset: { id: '303', name: 'Khách lạnh' }, ads_manager_url: 'https://adsmanager.facebook.com/adsmanager/manage/ads?act=1&selected_ad_ids=103' },
        ],
      }),
    });
  });
  await page.route('**/api/meta/campaign-performance**', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      ok: true,
      campaign: { id: '201', name: 'Campaign tin nhắn' },
      date_preset: 'last_30d',
      currency: 'PHP',
      timezone: 'Asia/Manila',
      retrieved_at: '2026-09-21T12:00:00+00:00',
      primary_result: { type: 'lead', label: 'Khách hàng tiềm năng', value: 4, cost: 34.8025 },
      supporting_results: [{ type: 'onsite_conversion.messaging_conversation_started_7d', label: 'Cuộc trò chuyện bắt đầu', value: 33, cost: 4.218485 }],
      data_quality: { status: 'sufficient', warnings: [] },
      summary: { spend: 139.21, reach: 800, impressions: 1000, frequency: 1.25, ctr: 2, cpc: 1.245, date_start: '2026-08-23', date_stop: '2026-09-21', actions: { lead: 4, 'onsite_conversion.messaging_conversation_started_7d': 33 }, cost_per_action: { lead: 34.8025, 'onsite_conversion.messaging_conversation_started_7d': 4.218485 }, primary_result: { type: 'lead', label: 'Khách hàng tiềm năng', value: 4, cost: 34.8025 } },
      adsets: [{ id: '301', name: 'Khách ấm' }],
      ads: [{ id: '101', name: 'Ad 1', adset_id: '301' }],
      adset_insights: [{ adset_id: '301', adset_name: 'Khách ấm', spend: 24.9, impressions: 1000, actions: { 'onsite_conversion.messaging_conversation_started_7d': 1 }, cost_per_action: { 'onsite_conversion.messaging_conversation_started_7d': 24.9 } }],
      ad_insights: [{ ad_id: '101', ad_name: 'Ad 1', adset_name: 'Khách ấm', spend: 24.9, impressions: 1000, actions: { 'onsite_conversion.messaging_conversation_started_7d': 1 }, cost_per_action: { 'onsite_conversion.messaging_conversation_started_7d': 24.9 } }],
      breakdowns: {
        daily: [{ date_start: '2026-09-21', spend: 139.21, impressions: 1000, actions: { lead: 4, 'onsite_conversion.messaging_conversation_started_7d': 33, post_engagement: 111 }, cost_per_action: { lead: 34.8025, 'onsite_conversion.messaging_conversation_started_7d': 4.218485 }, primary_result: { type: 'lead', label: 'Khách hàng tiềm năng', value: 4, cost: 34.8025 } }],
        age_gender: [{ age: '25-34', gender: 'female', spend: 20, impressions: 800, actions: { 'onsite_conversion.messaging_conversation_started_7d': 1 }, cost_per_action: { 'onsite_conversion.messaging_conversation_started_7d': 20 }, primary_result: { type: 'onsite_conversion.messaging_conversation_started_7d', label: 'Cuộc trò chuyện', value: 1, cost: 20 } }],
        region: [{ region: 'Bình Thuận', spend: 24.9, impressions: 1000 }],
        country: [{ country: 'VN', spend: 24.9, impressions: 1000 }],
        placement: [{ publisher_platform: 'facebook', platform_position: 'feed', spend: 18, impressions: 700 }, { publisher_platform: 'instagram', platform_position: 'story', spend: 6.9, impressions: 300 }],
        device: [{ impression_device: 'iphone', spend: 24.9, impressions: 1000 }],
      },
    }),
  }));

  await page.route('**/api/meta/ads-analysis**', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      ok: true,
      date_preset: 'last_30d',
      summary: {
        campaigns_found: 1,
        campaigns_analyzed: 1,
        campaigns_failed: 0,
        recommendation_counts: { KEEP_RUNNING: 1, REVIEW_PAUSE: 0, CHECK_DELIVERY: 0, CHECK_REOPEN: 0, REFRESH_CREATIVE: 1, INSUFFICIENT_DATA: 0 },
      },
      campaigns: [],
      warnings: [],
      recommendations: [
        { campaign_id: '201', campaign_name: 'Campaign tin nhan', level: 'campaign', object_id: '201', object_name: 'Campaign tin nhan', action: 'KEEP_RUNNING', action_label: 'Tiep tuc theo doi', severity: 'info', message: 'Campaign dang co tin hieu ket qua.', evidence: ['Ket qua: 4'], requires_human_confirmation: true },
        { campaign_id: '201', campaign_name: 'Campaign tin nhan', level: 'ad', object_id: '101', object_name: 'Ad 1', action: 'REFRESH_CREATIVE', action_label: 'Thu noi dung moi', severity: 'medium', message: 'CTR thap hon quang cao cung nhom.', evidence: ['CTR: 0.5%', 'CTR tot nhat: 2%'], requires_human_confirmation: true },
      ],
      disclaimer: 'Tool khong tu bat, tat Meta.',
    }),
  }));

  await page.locator('[data-app-view="delivery"]').click();
  await expect(page.locator('#campaignMetaSection')).toBeVisible();
  await expect(page.locator('#campaignDraftSection')).toBeHidden();
  await expect(page.locator('#campaignTrackingSummary')).toContainText('1 Campaign thật đang chạy trên Meta');
  await expect(page.locator('.campaign-tracking-card')).toHaveCount(1);
  await page.locator('#analyzeAllAdsButton').click();
  await expect(page.locator('#accountAdsAnalysisStatus')).toContainText('1/1 Campaign');
  await expect(page.locator('#accountAdsRecommendations')).toContainText('Tiep tuc theo doi');
  await expect(page.locator('#accountAdsRecommendations')).toContainText('Thu noi dung moi');
  await expect(page.locator('#accountAdsRecommendations')).toContainText('Ads');
  await page.locator('#accountAdsAnalysisTitle').scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath('account-ads-analysis.png'), fullPage: true });
  await expect(page.locator('.campaign-tracking-card')).toContainText('Campaign tin nhắn');
  await page.locator('[data-campaign-section="drafts"]').click();
  await expect(page.locator('#campaignMetaSection')).toBeHidden();
  await expect(page.locator('#campaignDraftSection')).toBeVisible();
  await expect(page.locator('#deliveryIssuesPanel')).toBeHidden();
  await expect(page.locator('#campaignPlanDrafts')).toBeVisible();
  await expect(page.locator('#campaignMetaDrafts')).toBeHidden();
  await expect(page.locator('#campaignMetaErrors')).toBeHidden();
  await expect(page.locator('#campaignWorkRegisterTitle')).toHaveText('Bản nháp & kế hoạch chưa lên Meta');
  await expect(page.locator('.campaign-work-item')).toHaveCount(1);
  await expect(page.locator('.campaign-work-item')).toContainText('Lượt tương tác');
  await expect(page.locator('.campaign-work-item')).not.toContainText('Campaign tin nhắn');
  await page.screenshot({ path: testInfo.outputPath('campaign-draft-delete-button.png'), fullPage: true });
  page.once('dialog', dialog => dialog.accept());
  await page.locator('[data-delete-campaign-draft="waiting"]').click();
  await expect(page.locator('.campaign-work-item')).toHaveCount(0);
  await expect(page.locator('#campaignWorkItemsSummary')).toContainText('0 phiếu');
  expect(workItemDeleteMethod).toBe('DELETE');
  await page.locator('[data-campaign-draft-view="paused"]').click();
  await expect(page.locator('#campaignPlanDrafts')).toBeHidden();
  await expect(page.locator('#campaignMetaDrafts')).toBeVisible();
  await expect(page.locator('#campaignMetaDraftList')).toContainText('Campaign nhận biết');
  await expect(page.locator('#campaignMetaDraftList')).not.toContainText('Campaign tin nhắn');
  await page.locator('[data-campaign-draft-view="errors"]').click();
  await expect(page.locator('#campaignMetaDrafts')).toBeHidden();
  await expect(page.locator('#campaignMetaErrors')).toBeVisible();
  await expect(page.locator('#campaignMetaErrorList')).toContainText('Campaign tin nhắn');
  await expect(page.locator('#campaignMetaErrorList')).toContainText('1 quảng cáo lỗi');
  await page.screenshot({ path: testInfo.outputPath('campaign-drafts-categorized.png'), fullPage: true });
  await page.locator('[data-campaign-section="meta"]').click();
  await expect(page.locator('#campaignMetaSection')).toBeVisible();
  await expect(page.locator('#campaignDraftSection')).toBeHidden();
  await expect(page.locator('#deliveryIssuesPanel')).toBeVisible();
  await expect(page.locator('#campaignTrackingList [data-campaign-performance="201"]')).toHaveText('Xem số liệu');
  await page.locator('#campaignTrackingList [data-campaign-performance="201"]').click();
  await expect(page.locator('#campaignPerformancePanel')).toBeVisible();
  await expect(page.locator('#campaignPerformanceContent')).toContainText('139,21');
  await expect(page.locator('#campaignPerformanceStatus')).toContainText('PHP');
  await expect(page.locator('#campaignPerformanceStatus')).toContainText('Asia/Manila');
  await expect(page.locator('[data-chart="primary-result"]')).toBeVisible();
  await expect(page.locator('[data-chart="primary-result"]')).toContainText('Khách hàng tiềm năng');
  await expect(page.locator('[data-chart="primary-result"]')).toContainText('4');
  await expect(page.locator('[data-chart="primary-result"]')).not.toContainText('33');
  await expect(page.locator('[data-chart="primary-result"]')).not.toContainText('111');
  await expect(page.locator('.campaign-performance-metrics')).toContainText('Cuộc trò chuyện bắt đầu');
  await expect(page.locator('.campaign-performance-metrics')).toContainText('33');
  await page.screenshot({ path: testInfo.outputPath('campaign-performance-desktop.png'), fullPage: true });
  await page.locator('[data-performance-tab="demographics"]').click();
  await expect(page.locator('.performance-horizontal-chart')).toBeVisible();
  await expect(page.locator('#campaignPerformanceContent')).toContainText('25-34');
  await expect(page.locator('#campaignPerformanceContent')).toContainText('Nữ');
  await page.locator('[data-performance-tab="placements"]').click();
  await expect(page.locator('.performance-donut')).toBeVisible();
  await expect(page.locator('.performance-chart-legend')).toContainText('Facebook');
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.locator('#campaignPerformancePanel')).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('campaign-performance-mobile.png'), fullPage: true });
  await expect(page.locator('#campaignNotionStatus')).toContainText('Đã thêm 1');
  await expect(page.locator('#deliverySummary')).toContainText('4');
  await expect(page.locator('.delivery-ad')).toHaveCount(2);
  await expect(page.locator('.delivery-campaign')).toContainText('Campaign tin nhắn');
  await expect(page.locator('.delivery-ad.error')).toContainText('Nội dung vi phạm chính sách');
  await expect(page.locator('.delivery-ad.error a')).toHaveAttribute('href', /adsmanager\.facebook\.com/);
  expect(requestMethod).toBe('GET');
  expect(notionSyncMethod).toBe('POST');
  await page.screenshot({ path: testInfo.outputPath('campaign-meta-notion-register.png'), fullPage: true });

  await page.locator('[data-delivery-filter="paused"]').click();
  await expect(page.locator('.delivery-ad')).toHaveCount(1);
  await expect(page.locator('.delivery-ad')).toContainText('Ad tạm dừng');
});

test('link Notion mở đúng campaign hoặc phiếu liên quan trong tool', async ({ page }) => {
  const reviewId = 'b'.repeat(32);
  const review = {
    id: reviewId,
    status: 'PENDING_REVIEW',
    submitted_by: 'Content Test',
    submitted_at: '2026-09-11T08:00:00+00:00',
    reviewer_note: '',
    summary: { campaigns_count: 1, adsets_count: 1, ads_count: 1 },
    tree: [],
    payload: { links: [], flows: [], plan_note: '' },
  };
  await page.route('**/api/meta/campaign-tracking', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      ok: true,
      account_id: 'act_1',
      summary: { total: 1, running: 1, paused: 0 },
      campaigns: [{ id: '201', name: 'Campaign tin nhắn', objective: 'OUTCOME_ENGAGEMENT', effective_status: 'ACTIVE', meta_status_label: 'Đang chạy', is_running: true, review_id: reviewId, tool_path: `/?view=reviews&review_id=${reviewId}`, ads_manager_url: 'https://adsmanager.facebook.com/adsmanager/manage/campaigns?act=1&selected_campaign_ids=201', updated_time: '2026-09-11T08:00:00+00:00' }],
    }),
  }));
  await page.route('**/api/notion/campaign-sync', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ ok: true, configured: true, created: 0, updated: 1, skipped_paused: 0 }),
  }));
  await page.route('**/api/meta/delivery-issues', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ ok: true, summary: { scanned: 0, action_required: 0, review: 0, paused: 0 }, items: [] }),
  }));
  await page.route('**/api/reviews**', route => {
    const pathname = new URL(route.request().url()).pathname;
    const body = pathname === '/api/reviews'
      ? { ok: true, reviews: [{ ...review, tree: undefined, payload: undefined }] }
      : { ok: true, review };
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
  });

  await page.goto('/?view=delivery&campaign_id=201');
  await expect(page.locator('#deliveryView')).toBeVisible();
  await expect(page.locator('[data-campaign-tracking-id="201"]')).toHaveClass(/focused/);
  await expect(page.locator('[data-campaign-tracking-id="201"] a').first()).toHaveText('Mở phiếu');

  await page.locator('[data-campaign-tracking-id="201"] a').first().click();
  await expect(page).toHaveURL(new RegExp(`view=reviews.*review_id=${reviewId}`));
  await expect(page.locator('#reviewView')).toBeVisible();
  await expect(page.locator('#reviewDetailTitle')).toContainText(reviewId.slice(0, 8));
});

test('đa Page giữ nhãn xuyên Planner, duyệt, xem trước và vận hành kể cả preview Meta lỗi', async ({ page }, testInfo) => {
  const links = ['https://facebook.com/page-a/posts/101', 'https://facebook.com/page-b/posts/202'];
  const pageMeta = {
    [links[0]]: { page_id: '111', page_name: 'Page Khải Hoàn A' },
    [links[1]]: { page_id: '222', page_name: 'Page Khải Hoàn B' },
  };
  await page.route('**/api/meta/page-posts?**', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      ok: true,
      posts: links.map((link, index) => ({
        link,
        permalink_url: link,
        object_story_id: `${index ? '222' : '111'}_${index ? '202' : '101'}`,
        status: 'ready',
        ...pageMeta[link],
        message: `Bài ${index + 1}`,
        media_type: 'photo',
        thumbnail_url: '',
        created_time: '2026-08-20T08:00:00+0000',
      })),
      summary: { total: 2, truncated: false },
    }),
  }));

  await page.locator('#openPagePostsButton').click();
  await page.locator('#pagePostsSince').fill('2026-08-20');
  await page.locator('#pagePostsUntil').fill('2026-08-26');
  await page.locator('#loadPagePostsButton').click();
  await page.locator('#selectAllPagePosts').click();
  await expect(page.locator('.link-select-card')).toHaveCount(2);

  await page.locator('[data-plan-link-index="1"]').uncheck();
  await openVideoFlow(page);
  await page.locator('#addFlowButton').click();
  await page.locator('[data-plan-link-index="0"]').uncheck();
  await page.locator('[data-plan-link-index="1"]').check();
  await openVideoFlow(page);
  await page.locator('#addFlowButton').click();

  await expect(page.locator('.flow-card .page-label-chip')).toHaveCount(2);
  await expect(page.locator('.flow-card').nth(0)).toContainText('Page Khải Hoàn A');
  await expect(page.locator('.flow-card').nth(1)).toContainText('Page Khải Hoàn B');
  await page.screenshot({ path: testInfo.outputPath('da-page-planner-flow.png'), fullPage: true });

  await page.unroute('**/api/meta/creative-previews');
  await page.route('**/api/meta/creative-previews', route => route.fulfill({
    status: 502,
    contentType: 'application/json',
    body: JSON.stringify({ ok: false, error: 'Meta tạm thời ngoại tuyến' }),
  }));
  await page.locator('#linksInput').dispatchEvent('input');
  await expect(page.locator('.flow-card').nth(0)).toContainText('Page Khải Hoàn A');
  await expect(page.locator('.flow-card').nth(1)).toContainText('Page Khải Hoàn B');

  await page.locator('#previewButton').click();
  await expect(page.locator('#previewContent .page-label-chip')).toHaveCount(2);
  await page.screenshot({ path: testInfo.outputPath('da-page-xem-truoc.png'), fullPage: true });
  await page.locator('#closeDialog').click();

  let review;
  await page.route('**/api/reviews**', async route => {
    const path = new URL(route.request().url()).pathname;
    if (route.request().method() === 'POST' && path === '/api/reviews') {
      const payload = route.request().postDataJSON();
      const pages = Object.values(payload.link_metadata || {});
      review = {
        id: 'review-multi-page', status: 'PENDING_REVIEW', submitted_by: 'Content',
        submitted_at: '2026-08-27T08:00:00Z', reviewer_note: '', payload,
        summary: { campaigns_count: 1, adsets_count: 2, ads_count: 2, pages },
        meta_check: { status: 'META_READY', ok: true, can_publish: true, issues: [], compiler: { warnings: [] } },
        tree: [{
          code: 'ENG_BASE', name: 'Tương tác', pages,
          adsets: payload.flows.map((flow, index) => ({
            position: index + 1, code: flow.adset_code, name: `Nhóm ${index + 1}`,
            conversion_location: 'Trên quảng cáo của bạn', performance_goal: 'Lượt xem video',
            audiences: ['Tệp lạnh'], custom_budget_values: flow.custom_budget_values,
            budget: '', placement: 'Facebook', start_time: flow.start_time, end_time: flow.end_time,
            handoff_status: 'DRAFT', pages: [pageMeta[flow.link_urls[0]]],
            ads: [{ position: 1, name: 'Bài 1', link: flow.link_urls[0], ...pageMeta[flow.link_urls[0]] }],
          })),
        }],
      };
      return route.fulfill({ status: 201, contentType: 'application/json', body: JSON.stringify({ ok: true, review, deduplicated: false }) });
    }
    if (path === '/api/reviews') {
      const { tree, payload, ...summary } = review;
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, reviews: [summary] }) });
    }
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, review }) });
  });
  await page.locator('#createDraftsButton').click();
  await expect(page.locator('.review-card .page-label-chip')).toHaveCount(1);
  await expect(page.locator('.review-adset>header .page-label-chip')).toHaveCount(2);
  await page.screenshot({ path: testInfo.outputPath('da-page-duyet-ke-hoach.png'), fullPage: true });

  await page.route('**/api/meta/delivery-issues', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      ok: true,
      summary: { scanned: 2, error: 2, review: 0, paused: 0, action_required: 2 },
      items: links.map((link, index) => ({
        id: String(900 + index), name: `[${pageMeta[link].page_name}] Ad ${index + 1}`,
        ...pageMeta[link], category: 'error', effective_status: 'WITH_ISSUES', issues: ['Cần Ads thủ kiểm tra'],
        campaign: { id: '700', name: 'Campaign đa Page' }, adset: { id: String(800 + index), name: `Nhóm ${index + 1}` },
        ads_manager_url: `https://adsmanager.facebook.com/adsmanager/manage/ads?act=1&selected_ad_ids=${900 + index}`,
      })),
    }),
  }));
  await page.locator('[data-app-view="delivery"]').click();
  await expect(page.locator('.delivery-ad .page-label-chip')).toHaveCount(2);
  await page.screenshot({ path: testInfo.outputPath('da-page-van-hanh.png'), fullPage: true });
});

test('mở phiếu bàn giao không tự gọi dry-run Meta hoặc chặn Ads thủ', async ({ page }, testInfo) => {
  const review = {
    id: 'review-meta-network-error',
    status: 'PENDING_REVIEW',
    submitted_by: 'Content',
    source: 'web',
    submitted_at: '2026-08-27T08:00:00+00:00',
    reviewer_note: '',
    payload: {
      links: ['https://facebook.com/page/posts/123'],
      flows: [{ campaign_code: 'ENG_BASE', adset_code: 'ENG_POST_COLD' }],
    },
    summary: { campaigns_count: 1, adsets_count: 1, ads_count: 1 },
    tree: [],
  };
  let previewCalls = 0;
  await page.unroute('**/api/meta/preview**');
  await page.route('**/api/meta/preview**', route => {
    previewCalls += 1;
    return route.fulfill({
    status: 502,
    contentType: 'application/json',
    body: JSON.stringify({
      ok: false,
      error: '[META_SOCKET_BLOCKED] Python bị Windows Firewall hoặc phần mềm bảo mật chặn kết nối HTTPS tới graph.facebook.com.',
      error_code: 'META_SOCKET_BLOCKED',
      user_action: 'Cho phép Python truy cập graph.facebook.com qua TCP 443 rồi bấm Kiểm tra lại.',
      retryable: true,
    }),
  });
  });
  await page.route('**/api/auth/me', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ ok: true, authenticated: true, role: 'approver', reviewer: 'IT Test', csrf_token: 'csrf-test' }),
  }));
  await page.route('**/api/reviews**', route => {
    const pathname = new URL(route.request().url()).pathname;
    if (pathname === '/api/reviews') {
      const { tree, payload, ...summary } = review;
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, reviews: [summary] }) });
    }
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, review }) });
  });

  await page.reload();
  await page.locator('[data-app-view="reviews"]').click();
  await page.locator('[data-review-id="review-meta-network-error"]').click();

  await expect(page.locator('#reviewCompilerTitle')).toHaveText('Chưa kiểm tra bản dịch');
  await expect(page.locator('#reviewHandoffBanner')).toContainText('Ads thủ đọc brief');
  await expect(page.locator('#reviewActions')).toBeHidden();
  expect(previewCalls).toBe(0);
  await page.screenshot({
    path: testInfo.outputPath('review-meta-error-tieng-viet.png'),
    fullPage: true,
  });
});

test('publish một phần chỉ đưa ads lỗi về Planner để sửa', async ({ page }, testInfo) => {
  const review = {
    id: 'partial-review-1',
    status: 'META_PARTIAL',
    submitted_by: 'Content Test',
    submitted_at: '2026-08-04T08:00:00Z',
    reviewer_note: '',
    summary: { campaigns_count: 1, adsets_count: 1, ads_count: 2 },
    tree: [{
      code: 'ENG_BASE', name: 'Tương tác', adsets: [{
        position: 1, code: 'ENG_VIDEO_COLD', name: 'Video cold',
        conversion_location: 'Trên quảng cáo', performance_goal: 'ThruPlay',
        audiences: ['Khách lạnh'], custom_budget_values: { 'Ngân sách/ngày': '10' },
        placement: 'Facebook', start_time: null, end_time: null,
        ads: [
          { position: 1, name: 'Bài đạt', link: 'https://facebook.com/post-ok' },
          { position: 2, name: 'Bài lỗi', link: 'https://facebook.com/post-failed' },
        ],
      }],
    }],
    payload: {
      links: ['https://facebook.com/post-ok', 'https://facebook.com/post-failed'],
      ad_name: '',
      flows: [{
        campaign_code: 'ENG_BASE',
        adset_code: 'ENG_VIDEO_COLD',
        audience_codes: ['AUD_BROAD_PHAN_THIET'],
        dataset_code: 'DATASET_NONE',
        budget_code: 'BUD_DAILY_800_PHP',
        placement_code: 'PLC_FB_MSG_MOBILE',
        custom_budget_values: { 'Ngân sách/ngày': 10 },
        link_urls: ['https://facebook.com/post-ok', 'https://facebook.com/post-failed'],
      }],
    },
    meta_result: {
      status: 'partial',
      created: 1,
      skipped: 0,
      failed: 1,
      account: { id: 'act_1328593895341351' },
      objects: {
        1: {
          campaign_name: 'Tương tác',
          adset_name: 'Video cold',
          campaign_id: '120247593407240657',
          adset_id: '120247593407430657',
          ads: {},
        },
      },
      failures: [{
        stage: 'ad',
        flow_position: 1,
        adset_name: 'Video cold',
        link: 'https://facebook.com/post-failed',
        message: 'Nội dung bị từ chối',
        code: 'META_NETWORK_TIMEOUT',
        retryable: true,
        user_action: 'Tool đã giữ các ID thành công. Bấm thử lại để tiếp tục phần còn thiếu.',
      }],
    },
  };
  await page.route('**/api/auth/me', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ ok: true, authenticated: true, role: 'approver', reviewer: 'IT Test', csrf_token: 'csrf' }),
  }));
  await page.route('**/api/reviews', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ ok: true, reviews: [review] }),
  }));
  await page.route('**/api/reviews/partial-review-1', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ ok: true, review }),
  }));

  await page.goto('/');
  await page.locator('[data-app-view="reviews"]').click();
  await page.locator('[data-review-id="partial-review-1"]').click();
  await expect(page.locator('#reviewFailures')).toContainText('Nội dung bị từ chối');
  await expect(page.locator('#reviewFailures')).toContainText('Đã tạo tới Nhóm quảng cáo');
  await expect(page.locator('#reviewFailures')).toContainText('Campaign 120247593407240657');
  await expect(page.locator('#reviewFailures')).toContainText('Nhóm 120247593407430657');
  await expect(page.locator('#reviewFailures')).toContainText('META_NETWORK_TIMEOUT');
  await expect(page.locator('#reviewFailures')).toContainText('Tool đã giữ các ID thành công');
  await expect(page.locator('[data-flow-support-position="1"]')).toContainText('Nội dung bị từ chối');
  await expect(page.locator('[data-flow-support-position="1"] a')).toHaveText('Mở nhóm trên Meta để sửa');
  await expect(page.locator('[data-flow-support-position="1"] a')).toHaveAttribute('href', /manage\/adsets.*selected_adset_ids=120247593407430657/);
  await expect(page.locator('#reviewActions')).toBeHidden();
  await page.screenshot({ path: testInfo.outputPath('review-meta-partial-ghi-chu-dung-nhom.png'), fullPage: true });

  review.meta_result.failures = [{
    ...review.meta_result.failures[0],
    stage: 'compiler',
    code: 'ADSET_CONTRACT_MISSING',
    retryable: false,
    user_action: 'Mở Campaign PAUSED để Ads thủ hoàn thiện nhóm quảng cáo.',
  }];
  await page.locator('[data-review-id="partial-review-1"]').click();
  await expect(page.locator('#reviewActions')).toBeHidden();
  await page.locator('#editFailedAdsButton').click();

  await expect(page.locator('#linksInput')).toHaveValue('');
  await expect(page.locator('.link-select-card')).toHaveCount(1);
  await expect(page.locator('.link-select-card').first()).toContainText('https://facebook.com/post-failed');
  await expect(page.locator('#flowList .flow-card')).toHaveCount(1);
});

test('Ads thủ gửi Campaign vào trang Notion tổng hợp rồi gắn Meta đúng flow', async ({ page }, testInfo) => {
  const reviewId = 'c'.repeat(32);
  const key = `${reviewId}:1`;
  const sourceUrl = 'https://app.notion.com/p/noi-dung-tang-2';
  const review = {
    id: reviewId, status: 'PENDING_REVIEW', submitted_by: 'Content Test', submitted_at: '2026-09-14T08:00:00+00:00', reviewer_note: '',
    summary: { campaigns_count: 1, adsets_count: 1, ads_count: 12, pages: [{ page_id: '520', page_name: 'Khai Hoan Skincare' }] },
    tree: [{ code: 'ENG_BASE', name: 'Tương tác cơ bản', pages: [{ page_id: '520', page_name: 'Khai Hoan Skincare' }], adsets: [{
      position: 1, code: 'ENG_MESSAGE_CONVERSATIONS', name: 'Tin nhắn khách ấm', conversion_location: 'Ứng dụng nhắn tin', performance_goal: 'Tối đa lượt trò chuyện', audiences: ['Khách ấm'], audience_source: 'Trang Facebook', audience_note: '', placement_note: '', dataset: 'Không dùng', budget: 'Ads thủ đặt', budget_type: '', custom_budget_values: {}, start_time: '', end_time: '', placement: 'Advantage+', content_note: '', ai_note: '', operator_note: '', handoff_status: 'READY_FOR_REVIEW', pages: [{ page_id: '520', page_name: 'Khai Hoan Skincare' }],
      ads: Array.from({ length: 12 }, (_, index) => ({ position: index + 1, name: `Nội dung tầng 2 · ${index + 1}`, link: `${sourceUrl}-${index + 1}`, source_type: 'notion_view', funnel_stage: 'warm', creative_mode: 'new_creative' })),
    }] }],
    payload: { links: [], flows: [], plan_note: '' }, meta_check: { code: 'META_CHECK_NOT_APPLICABLE_NOTION_SOURCE', message: 'Nguồn Notion do Ads thủ triển khai.' },
  };
  let item = { key, review_id: reviewId, flow_position: 1, flow_label: 'Flow 1', campaign_brief_name: 'Tương tác cơ bản', adset_name: 'Tin nhắn khách ấm', funnel_stage_label: 'Phễu giữa', page_label: 'Khai Hoan Skincare', source_url: sourceUrl, meta_campaign_id: '', meta_status_label: 'Chưa gắn Campaign', work_status: 'NEW', warnings: [], notion_sync_status: 'PENDING', notion_url: '' };
  await page.route(`**/api/reviews/${reviewId}`, route => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, review }) }));
  await page.route(`**/api/campaign-work-items?review_id=${reviewId}`, route => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, summary: { total: 1, awaiting_campaign: item.meta_campaign_id ? 0 : 1 }, work_items: [item] }) }));
  await page.route('**/api/campaign-work-items/sync', async route => {
    expect(route.request().method()).toBe('POST');
    expect(route.request().postDataJSON()).toEqual({ work_item_key: key });
    item = { ...item, notion_sync_status: 'SYNCED', notion_url: 'https://notion.so/tong-hop-campaign' };
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, configured: true, created: 1, updated: 0 }) });
  });
  await page.route(`**/api/campaign-work-items/${encodeURIComponent(key)}/attach`, async route => {
    expect(route.request().method()).toBe('POST');
    expect(route.request().postDataJSON()).toEqual({ campaign_id: '123456789' });
    item = { ...item, meta_campaign_id: '123456789', meta_campaign_name: 'Campaign Meta tầng 2', meta_status: 'PAUSED', meta_status_label: 'Tạm dừng', work_status: 'TRACKING', ads_manager_url: 'https://adsmanager.facebook.com/adsmanager/manage/campaigns?act=1&selected_campaign_ids=123456789', warnings: [{ code: 'META_PAGE_MISMATCH', severity: 'high', message: 'Campaign đang dùng Page khác Page trên phiếu.' }] };
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, work_item: item, warnings: item.warnings, notion: { configured: true, ok: true } }) });
  });
  await page.route(`**/api/campaign-work-items/${encodeURIComponent(key)}/status`, async route => {
    expect(route.request().method()).toBe('POST');
    expect(route.request().postDataJSON()).toEqual({ status: 'DONE' });
    item = { ...item, work_status: 'DONE', notion_sync_status: 'SYNCED' };
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, work_item: item, notion: { configured: true, ok: true, updated: 1 } }) });
  });

  await page.goto(`/?view=reviews&review_id=${reviewId}`);
  await expect(page.getByRole('button', { name: /Gửi qua Notion/ })).toHaveCount(1);
  await expect(page.locator('.review-campaign-binding').getByRole('button', { name: /Gửi qua Notion/ })).toBeVisible();
  await expect(page.locator('.review-campaign-notion')).toContainText('1 Campaign · 1 nhóm quảng cáo · 12 quảng cáo · Tin nhắn');
  await page.getByRole('button', { name: /Gửi qua Notion/ }).click();
  await expect(page.getByRole('button', { name: /Gửi lại Notion/ })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Mở trên Notion' })).toHaveAttribute('href', 'https://notion.so/tong-hop-campaign');
  await expect(page.getByRole('button', { name: 'Gắn Campaign Meta' })).toBeVisible();
  await page.locator(`[data-campaign-id-input="${key}"]`).fill('123456789');
  await page.getByRole('button', { name: 'Gắn Campaign Meta' }).click();
  await expect(page.locator('.review-campaign-binding')).toContainText('Campaign Meta tầng 2');
  await expect(page.locator('.review-campaign-binding')).toContainText('META_PAGE_MISMATCH');
  await expect(page.getByRole('button', { name: 'Đã thực hiện xong' })).toBeVisible();
  await page.getByRole('button', { name: 'Đã thực hiện xong' }).click();
  await expect(page.locator('.review-campaign-binding')).toContainText('Đã xong');
  await expect(page.locator('.review-campaign-notion')).toContainText('Đã báo Notion');
  await page.screenshot({ path: testInfo.outputPath('notion-mot-dong-theo-campaign.png'), fullPage: true });
});
