const fs = require('node:fs');
const path = require('node:path');
const { test, expect } = require('@playwright/test');

const LIVE_CATALOGUE_NAME = 'KH ADS CATALOGUE TEST 20260827';
const LIVE_SKU = 'KH-E2E-20260827-001';
const LIVE_PRODUCT_NAME = 'Sản phẩm kiểm thử Catalogue - Không bán';
const LIVE_IMAGE = path.resolve(__dirname, '../../scratch/catalogue-test-khong-ban.png');

test.skip(process.env.LIVE_CATALOGUE_TEST !== '1', 'Chỉ chạy khi chủ dự án cho phép ghi Catalogue test thật.');

test('Catalogue đi từ frontend qua Supabase, duyệt, Meta và đọc ngược lại', async ({ page }, testInfo) => {
  test.setTimeout(240_000);
  expect(fs.existsSync(LIVE_IMAGE), `Thiếu ảnh kiểm thử ${LIVE_IMAGE}`).toBeTruthy();

  await page.setViewportSize({ width: 1700, height: 1200 });
  await page.goto('/');
  await expect(page.locator('#serverText')).toContainText('Backend');
  await page.evaluate(() => localStorage.clear());
  await page.reload();

  const workspaceResponsePromise = page.waitForResponse(response =>
    response.url().endsWith('/api/catalogues/workspace') && response.request().method() === 'GET',
  );
  await page.getByRole('button', { name: 'Catalogue', exact: true }).click();
  const workspaceResponse = await workspaceResponsePromise;
  const workspaceText = await workspaceResponse.text();
  expect(workspaceResponse.ok(), workspaceText).toBeTruthy();
  const workspace = JSON.parse(workspaceText);
  expect(workspace.storage?.configured, 'Supabase Storage chưa được cấu hình').toBeTruthy();
  expect(workspace.meta?.business?.id, 'Không đọc được Business từ Meta').toBe('2524216234606163');
  expect(workspace.meta?.account?.id, 'Sai tài khoản quảng cáo').toBe('act_1328593895341351');
  await expect(page.locator('#catalogueWorkspaceStatus')).toContainText('BM US');
  await expect(page.locator('#catalogueWorkspaceStatus')).toContainText('Supabase catalog-media đã cấu hình');

  let toolCatalogue = (workspace.tool_catalogues || []).find(item => item.name === LIVE_CATALOGUE_NAME);
  if (!toolCatalogue) {
    await page.getByRole('button', { name: '+ Tạo Catalogue', exact: true }).click();
    await page.locator('#catalogueNameInput').fill(LIVE_CATALOGUE_NAME);
    await page.locator('#catalogueBusinessInput').fill('2524216234606163');
    await page.locator('#catalogueAdAccountInput').fill('act_1328593895341351');
    await page.locator('#catalogueVerticalInput').selectOption('beauty');
    await page.locator('#catalogueCurrencyInput').fill('VND');
    await page.locator('#catalogueNoteInput').fill('Tài sản kiểm thử E2E ngày 27/08/2026. Không bán, không dùng cho chiến dịch thật.');
    const createPromise = page.waitForResponse(response =>
      response.url().endsWith('/api/catalogues') && response.request().method() === 'POST',
    );
    await page.locator('#saveCatalogueButton').click();
    const createResponse = await createPromise;
    const createText = await createResponse.text();
    expect(createResponse.ok(), createText).toBeTruthy();
    toolCatalogue = JSON.parse(createText).catalogue;
  } else {
    await page.locator(`[data-tool-catalogue-id="${toolCatalogue.id}"]`).click();
  }

  await expect(page.locator('#catalogueDetailName')).toHaveText(LIVE_CATALOGUE_NAME);

  let detailResponse = await page.request.get(`/api/catalogues/${encodeURIComponent(toolCatalogue.id)}`);
  let detailText = await detailResponse.text();
  expect(detailResponse.ok(), detailText).toBeTruthy();
  let catalogue = JSON.parse(detailText).catalogue;

  if (!(catalogue.media_assets || []).some(item => item.original_name === path.basename(LIVE_IMAGE))) {
    await page.getByRole('button', { name: 'Kho hình ảnh', exact: true }).click();
    const uploadPromise = page.waitForResponse(response =>
      response.url().includes(`/api/catalogues/${catalogue.id}/media`) && response.request().method() === 'POST',
    );
    await page.locator('#catalogueMediaInput').setInputFiles(LIVE_IMAGE);
    const uploadResponse = await uploadPromise;
    if (!uploadResponse.ok()) {
      await expect(page.locator('#toast')).toBeVisible();
      const message = (await page.locator('#toast').textContent() || '').trim();
      throw new Error(`Upload Supabase trả HTTP ${uploadResponse.status()}: ${message}`);
    }
    const uploadedDetailResponse = await page.request.get(`/api/catalogues/${encodeURIComponent(catalogue.id)}`);
    const uploadedDetailText = await uploadedDetailResponse.text();
    expect(uploadedDetailResponse.ok(), uploadedDetailText).toBeTruthy();
    catalogue = JSON.parse(uploadedDetailText).catalogue;
    const uploadedAsset = (catalogue.media_assets || []).find(item => item.original_name === path.basename(LIVE_IMAGE));
    const publicUrl = uploadedAsset?.public_url;
    expect(publicUrl).toContain('/storage/v1/object/public/catalog-media/');
    const imageResponse = await page.request.get(publicUrl);
    expect(imageResponse.ok(), `Ảnh Supabase trả HTTP ${imageResponse.status()}`).toBeTruthy();
    expect(imageResponse.headers()['content-type'] || '').toMatch(/^image\/(png|jpeg)/);
  }

  if (!(catalogue.products || []).some(item => item.sku === LIVE_SKU)) {
    await page.getByRole('button', { name: 'Sản phẩm', exact: true }).click();
    await page.getByRole('button', { name: '+ Thêm sản phẩm', exact: true }).click();
    await page.locator('#catalogueProductSku').fill(LIVE_SKU);
    await page.locator('#catalogueProductName').fill(LIVE_PRODUCT_NAME);
    await page.locator('#catalogueProductDescription').fill('Sản phẩm giả lập chỉ dùng để kiểm thử luồng Catalogue của Khải Hoàn Ads.');
    await page.locator('#catalogueProductPrice').fill('1000');
    await page.locator('#catalogueProductCurrency').fill('VND');
    await page.locator('#catalogueProductBrand').fill('Khải Hoàn Test');
    await page.locator('#catalogueProductAvailability').selectOption('out of stock');
    await page.locator('#catalogueProductCondition').selectOption('new');
    await page.locator('#catalogueProductUrl').fill('https://example.com/khai-hoan-catalogue-test-khong-ban');
    const imageOption = page.locator('#catalogueProductImage option').filter({ hasNotText: 'Chọn ảnh đã tải lên' }).first();
    const imageAssetId = await imageOption.getAttribute('value');
    expect(imageAssetId, 'Ảnh Supabase chưa lên danh sách chọn của sản phẩm').toBeTruthy();
    await page.locator('#catalogueProductImage').selectOption(imageAssetId);
    const productPromise = page.waitForResponse(response =>
      response.url().includes(`/api/catalogues/${catalogue.id}/products`) && response.request().method() === 'POST',
    );
    await page.locator('#saveCatalogueProductButton').click();
    const productResponse = await productPromise;
    const productText = await productResponse.text();
    expect(productResponse.ok(), productText).toBeTruthy();
    catalogue = JSON.parse(productText).catalogue;
  }

  await page.getByRole('button', { name: 'Kho hình ảnh', exact: true }).click();
  await expect(page.locator('.catalogue-media-card').filter({ hasText: path.basename(LIVE_IMAGE) })).toContainText('1 SKU đang dùng');
  await expect(page.locator('.catalogue-media-card').filter({ hasText: path.basename(LIVE_IMAGE) }).getByRole('button')).toBeDisabled();

  await page.getByRole('button', { name: 'Đồng bộ Meta', exact: true }).click();
  const status = (await page.locator('#catalogueDetailStatus').textContent() || '').trim();
  if (['Bản nháp', 'Có thay đổi'].includes(status)) {
    const submitPromise = page.waitForResponse(response =>
      response.url().includes(`/api/catalogues/${catalogue.id}/submit`) && response.request().method() === 'POST',
    );
    await page.locator('#submitCatalogueButton').click();
    const submitResponse = await submitPromise;
    const submitText = await submitResponse.text();
    expect(submitResponse.ok(), submitText).toBeTruthy();
    await expect(page.locator('#catalogueDetailStatus')).toHaveText('Chờ duyệt');
  }
  if ((await page.locator('#catalogueDetailStatus').textContent() || '').trim() === 'Chờ duyệt') {
    const approvePromise = page.waitForResponse(response =>
      response.url().includes(`/api/catalogues/${catalogue.id}/approve`) && response.request().method() === 'POST',
    );
    await page.locator('#approveCatalogueButton').click();
    const approveResponse = await approvePromise;
    const approveText = await approveResponse.text();
    expect(approveResponse.ok(), approveText).toBeTruthy();
    await expect(page.locator('#catalogueDetailStatus')).toHaveText('Đã duyệt');
  }
  const approvedStatus = (await page.locator('#catalogueDetailStatus').textContent() || '').trim();
  if (['Đã duyệt', 'Đồng bộ một phần'].includes(approvedStatus)) {
    page.once('dialog', dialog => dialog.accept());
    const syncPromise = page.waitForResponse(response =>
      response.url().includes(`/api/catalogues/${catalogue.id}/sync`) && response.request().method() === 'POST',
      { timeout: 120_000 },
    );
    await page.locator('#syncCatalogueButton').click();
    const syncResponse = await syncPromise;
    const syncText = await syncResponse.text();
    expect(syncResponse.ok(), syncText).toBeTruthy();
    const syncBody = JSON.parse(syncText);
    expect(syncBody.catalogue?.last_sync_result?.failures || [], syncText).toHaveLength(0);
  }

  await expect(page.locator('#catalogueDetailStatus')).toHaveText('Đã đồng bộ');
  await expect(page.locator('#catalogueDetailMeta')).toContainText('Revision');
  await page.getByRole('button', { name: 'Sản phẩm', exact: true }).click();
  await expect(page.locator('.catalogue-product-card').filter({ hasText: LIVE_SKU })).toContainText('Meta Product ID');

  const refreshPromise = page.waitForResponse(response =>
    response.url().endsWith('/api/catalogues/workspace') && response.request().method() === 'GET',
  );
  await page.locator('#refreshCataloguesButton').click();
  const refreshResponse = await refreshPromise;
  const refreshText = await refreshResponse.text();
  expect(refreshResponse.ok(), refreshText).toBeTruthy();
  const refreshed = JSON.parse(refreshText);
  const refreshedTool = (refreshed.tool_catalogues || []).find(item => item.id === catalogue.id);
  expect(refreshedTool?.meta_catalogue_id, refreshText).toMatch(/^\d+$/);
  const metaCopy = (refreshed.meta?.catalogues || []).find(item => item.id === refreshedTool.meta_catalogue_id);
  expect(metaCopy?.managed_by_tool, 'Catalogue chưa đọc ngược từ Meta hoặc chưa được đánh dấu đang quản lý').toBeTruthy();
  await expect(page.locator('#metaCatalogueList').getByText(LIVE_CATALOGUE_NAME, { exact: true })).toBeVisible();
  await expect(page.locator('#metaCatalogueList')).toContainText('Đang quản lý');

  for (const viewport of [{ width: 1700, height: 1200 }, { width: 1366, height: 768 }]) {
    await page.setViewportSize(viewport);
    await page.locator('#catalogueView').scrollIntoViewIfNeeded();
    await page.screenshot({
      path: testInfo.outputPath(`catalogue-live-synced-${viewport.width}x${viewport.height}.png`),
      fullPage: true,
    });
  }

  console.log(`LIVE_CATALOGUE_RESULT ${JSON.stringify({
    catalogue_name: LIVE_CATALOGUE_NAME,
    catalogue_id: refreshedTool.meta_catalogue_id,
    sku: LIVE_SKU,
    product_id_visible: true,
    supabase_public_image: true,
    meta_readback_managed: true,
  })}`);
});
