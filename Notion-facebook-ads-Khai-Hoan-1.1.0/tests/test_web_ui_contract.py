import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


class WebUiContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "web_ui" / "index.html").read_text(encoding="utf-8")
        cls.javascript = (ROOT / "web_ui" / "app.js").read_text(encoding="utf-8")
        cls.styles = (ROOT / "web_ui" / "styles.css").read_text(encoding="utf-8")

    def test_audience_is_visibly_required(self):
        self.assertIn("Tệp đối tượng", self.html)
        self.assertIn("required-hint", self.html)
        self.assertIn("Hãy chọn một tệp đối tượng", self.javascript)

    def test_static_assets_are_versioned_to_avoid_stale_layout(self):
        self.assertRegex(self.html, r'href="styles\.css\?v=[^"]+"')
        self.assertRegex(self.html, r'src="app\.js\?v=[^"]+"')

    def test_flows_can_be_edited(self):
        self.assertIn("data-edit", self.javascript)
        self.assertIn("Lưu thay đổi cách chạy", self.javascript)
        self.assertIn("Hủy chỉnh sửa", self.javascript)
        self.assertIn("cách chạy cũ được giữ nguyên", self.javascript)

    def test_flow_cards_show_operational_details(self):
        self.assertIn("flow-meta", self.javascript)
        self.assertIn("audience.name", self.javascript)
        self.assertIn("placement.name", self.javascript)

    def test_planner_notes_and_handoff_status_are_part_of_the_full_flow(self):
        self.assertIn('id="planNoteInput"', self.html)
        self.assertIn('id="contentNoteInput"', self.html)
        self.assertIn('id="aiNoteInput"', self.html)
        self.assertIn('id="operatorNoteInput"', self.html)
        self.assertIn('id="handoffStatusSelect"', self.html)
        self.assertIn("version:4", self.javascript)
        self.assertIn("[1,2,3,4].includes(saved.version)", self.javascript)
        self.assertIn("plan_note", self.javascript)
        self.assertIn("handoff_status", self.javascript)
        self.assertIn("link_metadata", self.javascript)
        self.assertIn("flow-notes", self.styles)
        self.assertIn("review-plan-note", self.styles)

    def test_ai_workflow_uses_gpt_mcp_bridge_instead_of_inline_copilot(self):
        self.assertNotIn('id="openAiBridgeButton"', self.html)
        self.assertIn('id="aiBridgeBar"', self.html)
        self.assertIn('id="liveContextStatus"', self.html)
        self.assertIn('id="copyMcpPromptButton"', self.html)
        self.assertIn('id="openAiBridgeInlineButton"', self.html)
        self.assertNotIn('class="ai-bridge-steps"', self.html)
        self.assertIn('id="aiBridgeDialog"', self.html)
        self.assertIn('data-preset-funnel-stage', self.javascript)
        self.assertIn('payload.funnelStage=field.value', self.javascript)
        self.assertIn("get_planning_context", self.javascript)
        self.assertIn("get_funnel_map", self.javascript)
        self.assertIn("get_creative_previews", self.javascript)
        self.assertIn("preview_meta_publish_contract", self.javascript)
        self.assertIn("live_session_id", self.javascript)
        self.assertIn("/api/planner/live-context", self.javascript)
        self.assertIn("copyTextForExternalAi", self.javascript)
        self.assertIn("externalAiPrompt", self.javascript)
        self.assertIn("live-context-status", self.styles)
        self.assertNotIn('id="copilotDialog"', self.html)
        self.assertNotIn('id="contextCopilotInput"', self.html)
        self.assertNotIn("/api/ai-chat", self.javascript)
        self.assertNotIn("function runCopilot", self.javascript)
        self.assertNotIn(".copilot-", self.styles)
        self.assertNotIn("#openCopilotButton", self.styles)

    def test_new_plan_action_is_compact_and_lives_in_primary_navigation(self):
        nav_frame_start = self.html.index('<div class="app-nav-frame">')
        nav_end = self.html.index('</nav>', nav_frame_start)
        reset_position = self.html.index('id="resetButton"')
        subnav_start = self.html.index('<div class="app-subnav-frame"')
        self.assertLess(nav_end, reset_position)
        self.assertLess(reset_position, subnav_start)
        self.assertIn("app-nav-reset", self.styles)
        self.assertNotIn("page-actions", self.html)

    def test_every_primary_work_tab_keeps_a_visible_ai_bridge_entry(self):
        self.assertIn('id="aiBridgeBar"', self.html)
        self.assertIn('id="aiBridgeTitle"', self.html)
        self.assertIn('id="aiBridgeHint"', self.html)
        self.assertIn("renderAiBridgeContext", self.javascript)
        self.assertNotIn("renderContextCopilot", self.javascript)
        self.assertIn("ai-bridge-bar", self.styles)

    def test_retired_quick_knowledge_and_csv_fallback_are_not_in_web_ui(self):
        for retired_id in (
            "openKnowledgeButton",
            "knowledgeDialog",
            "reviewExportButton",
            "backToPlannerButton",
            "exportView",
        ):
            self.assertNotIn(f'id="{retired_id}"', self.html)
        self.assertNotIn("openKnowledgeGuide", self.javascript)
        self.assertNotIn("showExportView", self.javascript)

    def test_chatgpt_web_package_has_safe_export_and_json_import_controls(self):
        self.assertIn('id="exportChatGptPackageButton"', self.html)
        self.assertIn('id="importChatGptResultButton"', self.html)
        self.assertIn('id="chatGptResultFile"', self.html)
        self.assertIn('accept=".json,application/json"', self.html)
        self.assertIn("/api/chatgpt/export-package", self.javascript)
        self.assertIn("/api/chatgpt/import-result", self.javascript)
        self.assertIn("file.size>2000000", self.javascript)
        self.assertIn("applyImportedChatGptPlan", self.javascript)
        self.assertIn("chatgpt-package-actions", self.styles)

    def test_flow_ids_work_on_insecure_lan_http(self):
        self.assertIn("function createClientId()", self.javascript)
        self.assertIn("crypto.getRandomValues", self.javascript)
        self.assertIn("Object.defineProperty(crypto,'randomUUID'", self.javascript)

    def test_planner_uses_preset_summaries_instead_of_budget_detail_clone(self):
        self.assertIn('id="budgetCurrency"', self.html)
        self.assertIn('id="audiencePresetPreview"', self.html)
        self.assertIn('id="placementPresetPreview"', self.html)
        self.assertIn('id="budgetPresetPreview"', self.html)
        self.assertIn("planner-technical-fields", self.html)
        self.assertIn("planner-preset-preview", self.styles)
        self.assertNotIn("<b>PHP</b>", self.html)
        self.assertIn("/api/meta/status?verify=true", self.javascript)
        self.assertIn("meta.account?.currency", self.javascript)
        self.assertIn("Preset ngân sách chưa có số tiền hợp lệ", self.javascript)
        self.assertIn("updatePlannerPresetSummaries", self.javascript)

    def test_planner_is_presented_as_a_concise_ads_operator_work_order(self):
        self.assertIn("Phiếu giao việc Ads", self.html)
        self.assertIn("Nội dung cần chạy", self.html)
        self.assertIn("Ý định chính", self.html)
        self.assertIn("Mẫu brief làm việc", self.html)
        self.assertIn("Hướng dẫn Ads thủ", self.html)
        self.assertIn("Kiểm tra và giao việc", self.html)
        self.assertIn("Gửi phiếu cho Ads thủ", self.html)
        self.assertIn("Mục tiêu chính", self.html)
        self.assertIn("Điểm đến", self.html)
        self.assertIn("Cách tối ưu gợi ý", self.html)
        self.assertIn("Mẫu brief", self.html)
        self.assertIn("preset-brief-kind", self.javascript)
        self.assertIn("Thiết lập tham khảo", self.html)
        self.assertIn("work-order-progress", self.styles)
        self.assertIn("planner-core-note", self.styles)

    def test_presets_have_separate_management_areas(self):
        self.assertIn('data-app-view="audiences"', self.html)
        self.assertIn('data-app-view="placements"', self.html)
        self.assertIn('data-app-view="budgets"', self.html)
        self.assertIn('id="libraryView"', self.html)
        self.assertIn("loadPresetLibrary", self.javascript)
        self.assertIn('id="deletePresetButton"', self.html)
        self.assertIn("deletePresetBundle", self.javascript)
        self.assertNotIn("data-delete-preset-code", self.javascript)
        self.assertNotIn("preset-delete-button", self.styles)
        self.assertNotIn('data-config-tab=', self.html)

    def test_preset_library_has_search_and_origin_filters(self):
        self.assertIn('id="presetSearchInput"', self.html)
        self.assertIn('id="presetFilterStatus"', self.html)
        self.assertIn('id="clearPresetFiltersButton"', self.html)
        for origin in ("all", "tool", "meta", "user"):
            self.assertIn(f'data-preset-origin-filter="{origin}"', self.html)
        self.assertIn("function filteredPresets()", self.javascript)
        self.assertIn("function presetOriginKind", self.javascript)
        self.assertIn("Không tìm thấy mẫu brief phù hợp", self.javascript)
        self.assertIn("preset-library-tools", self.styles)

    def test_preset_brief_is_handoff_focused(self):
        self.assertIn("Chọn mẫu bắt đầu", self.javascript)
        self.assertIn("không phải ba chế độ loại trừ lẫn nhau trên Meta", self.javascript)
        self.assertNotIn("Tạo trên Meta và lưu Planner", self.javascript)
        self.assertNotIn("/api/meta/audiences/create", self.javascript)
        self.assertIn("Không bắt buộc · để trống = Android và iOS", self.javascript)
        self.assertIn("Ads thủ phải xác nhận mục tiêu và tài khoản Meta có hỗ trợ", self.javascript)

    def test_funnel_tab_is_isolated_from_preset_library_and_has_all_states(self):
        self.assertIn('data-app-view="funnel"', self.html)
        self.assertIn('id="funnelView"', self.html)
        self.assertIn("library=!planner&&!reviews&&!delivery&&!funnel", self.javascript)
        self.assertIn("/api/planner/funnel-map?session_id=", self.javascript)
        self.assertIn("Chưa chọn bài và flow nào trong Planner", self.javascript)
        self.assertIn("Đang chạy trên Meta", self.javascript)
        self.assertIn("Suy đoán từ mục tiêu chiến dịch", self.javascript)
        self.assertIn("funnelWarningsHtml", self.javascript)
        self.assertIn("matchingFunnelAdset", self.javascript)
        self.assertIn("startFunnelStage", self.javascript)
        self.assertIn("unknownItems.length?", self.javascript)

    def test_saved_presets_require_explicit_edit_mode(self):
        self.assertIn('id="editPresetButton"', self.html)
        self.assertIn('id="cancelPresetEditButton"', self.html)
        self.assertIn("presetEditMode", self.javascript)
        self.assertIn("applyPresetEditMode", self.javascript)
        self.assertIn("Bấm “Sửa bundle” trước khi thay đổi", self.javascript)
        self.assertIn("preset-view-mode", self.styles)
        self.assertIn("preset-edit-mode", self.styles)

    def test_catalogue_is_a_complete_review_first_frontend_workspace(self):
        self.assertIn('data-app-view="catalogues"', self.html)
        self.assertIn('id="catalogueView"', self.html)
        self.assertIn('id="toolCatalogueList"', self.html)
        self.assertIn('id="metaCatalogueList"', self.html)
        self.assertIn('id="catalogueFormDialog"', self.html)
        self.assertIn('id="catalogueProductDialog"', self.html)
        self.assertIn('id="catalogueMediaInput"', self.html)
        self.assertIn('id="submitCatalogueButton"', self.html)
        self.assertIn('id="approveCatalogueButton"', self.html)
        self.assertIn('id="syncCatalogueButton"', self.html)
        self.assertIn("library=!planner&&!reviews&&!delivery&&!funnel&&!catalogues", self.javascript)
        self.assertIn("api('/api/catalogues/workspace')", self.javascript)
        self.assertIn("data-adopt-meta-catalogue", self.javascript)
        self.assertIn("asset.deletion_locked?'disabled", self.javascript)
        service = (ROOT / "ads_core" / "catalogue_service.py").read_text(encoding="utf-8")
        self.assertIn("Catalogue đã thay đổi sau khi duyệt", service)
        self.assertIn(".planner>.catalogue-view{grid-column:1/-1", self.styles)

    def test_audience_library_uses_meta_like_controls_and_suggestions(self):
        self.assertIn("Đối tượng tùy chỉnh", self.javascript)
        self.assertIn("Đối tượng tương tự", self.javascript)
        self.assertIn("/api/meta/audiences", self.javascript)
        self.assertIn("audience-kind-card", self.styles)
        self.assertIn("Kiểm soát đối tượng", self.javascript)
        self.assertIn("Gợi ý đối tượng", self.javascript)
        self.assertIn('data-preset-field="Loại trừ đối tượng"', self.javascript)
        self.assertIn('data-preset-field="Nhắm mục tiêu chi tiết"', self.javascript)
        self.assertIn("Không bắt buộc · có thể để trống", self.javascript)
        self.assertIn("segmented-control", self.styles)
        self.assertIn("Nguồn của bạn", self.javascript)
        self.assertIn("Nguồn trên Meta", self.javascript)
        self.assertIn('data-audience-source="', self.javascript)
        self.assertIn('data-preset-field="Nguồn đối tượng"', self.javascript)
        self.assertIn("audience-source-grid", self.styles)
        self.assertIn("/api/meta/pixels", self.javascript)
        self.assertIn('data-preset-field="Pixel/Dataset Meta"', self.javascript)
        self.assertNotIn("Tạo trên Meta và lưu Planner", self.javascript)
        self.assertIn("Chưa gắn tệp Meta — ad set sẽ chạy tệp rộng.", self.javascript)
        self.assertIn("preset-audience-warning", self.styles)

    def test_placement_library_uses_selectable_meta_like_controls(self):
        self.assertIn("placementFieldsHtml", self.javascript)
        self.assertIn("Thiết bị", self.javascript)
        self.assertIn("Nền tảng", self.javascript)
        self.assertIn("Bảng feed", self.javascript)
        self.assertIn("Facebook Reels", self.javascript)
        self.assertIn("Kết quả tìm kiếm", self.javascript)
        self.assertIn('data-preset-field="Vị trí Instagram"', self.javascript)
        self.assertIn('data-preset-field="Ghi chú thiết bị"', self.javascript)
        self.assertIn("Android", self.javascript)
        self.assertIn("placement-device-note", self.styles)
        self.assertIn("placement-platform-card", self.styles)

    def test_article_preview_does_not_hide_after_three_flows(self):
        self.assertNotIn("flows.slice(0,3)", self.javascript)
        self.assertIn("Cách chạy ${flowIndex+1}", self.javascript)
        self.assertIn("các bài đang được chọn", self.html)

    def test_invalid_links_block_readiness(self):
        self.assertIn("isFacebookLink", self.javascript)
        self.assertIn("link không hợp lệ", self.javascript)

    def test_creative_previews_are_loaded_safely_and_lazily(self):
        self.assertIn("/api/meta/creative-previews", self.javascript)
        self.assertIn('loading="lazy"', self.javascript)
        self.assertIn("vẫn có thể lập kế hoạch", self.javascript)
        self.assertIn("creative-preview", self.javascript)
        self.assertIn("page-label-chip", self.javascript)
        self.assertIn("page-label-chip", self.styles)
        self.assertIn("plan-post-link", self.javascript)
        self.assertIn('target="_blank"', self.javascript)
        self.assertIn('rel="noopener noreferrer"', self.javascript)
        self.assertIn(".link-select-content{min-width:0;overflow:hidden}", self.styles)
        self.assertIn("align-items:start", self.styles)

    def test_page_posts_can_be_imported_by_date_range(self):
        self.assertIn('id="openPagePostsButton"', self.html)
        self.assertIn('id="pagePostsDialog"', self.html)
        self.assertIn('id="pagePostsSince"', self.html)
        self.assertIn('id="pagePostsUntil"', self.html)
        self.assertIn("/api/meta/page-posts?since=", self.javascript)
        self.assertIn("addSelectedPagePosts", self.javascript)
        self.assertIn("rememberLinkMeta", self.javascript)
        self.assertIn(".page-posts-dialog", self.styles)
        self.assertIn(".page-post-card", self.styles)




    def test_review_is_read_only_handoff_for_ads_operator(self):
        self.assertIn("/api/reviews", self.javascript)
        self.assertIn("Gửi phiếu cho Ads thủ", self.html)
        self.assertIn("Bàn giao Ads thủ", self.html)
        self.assertIn('id="reviewHandoffBanner"', self.html)
        self.assertNotIn("review-auth-card", self.html)
        self.assertIn('class="review-actions legacy-review-actions hidden"', self.html)
        self.assertIn(".legacy-review-actions{display:none!important}", self.styles)
        self.assertIn('id="reviewMetaBatch"', self.html)
        self.assertIn('id="openMetaBatchButton"', self.html)
        self.assertIn("publishedMetaObjects", self.javascript)
        self.assertIn("selected_ad_ids", self.javascript)
        self.assertIn("adsmanager/manage/${level}", self.javascript)
        self.assertIn("cần Ads thủ hoàn thiện", self.javascript)
        self.assertIn("Mở ${count} Ads để theo dõi", self.javascript)
        self.assertIn("data-review-remove-link", self.javascript)
        self.assertIn("removeReviewAdFromRevision", self.javascript)
        self.assertIn("Bản duyệt cũ vẫn được giữ làm lịch sử", self.javascript)
        self.assertIn("review-remove-ad-button", self.styles)
        self.assertIn("data-delete-review-id", self.javascript)
        self.assertIn("deleteReviewPlan", self.javascript)
        self.assertIn("safeReviewActor", self.javascript)
        self.assertIn("review-delete-button", self.styles)
        self.assertIn("không xóa bất kỳ tài sản nào trên Meta", self.javascript)
        self.assertIn('id="reviewCompiler"', self.html)
        self.assertIn("/api/meta/preview", self.javascript)
        self.assertIn("Không thể tạo Campaign an toàn", self.javascript)
        self.assertIn("Sẵn sàng tạo phần hợp lệ · Có bàn giao Ads thủ", self.javascript)
        self.assertIn("phần chưa tương thích không chặn phần còn lại", self.javascript)
        self.assertIn("Ghi chú hỗ trợ Ads thủ", self.javascript)
        self.assertIn("data-flow-support-position", self.javascript)
        self.assertIn("Mở nhóm trên Meta để sửa", self.javascript)
        self.assertIn("review-operator-support", self.styles)
        self.assertIn("review-compiler", self.styles)
        self.assertIn("url=metaBatchUrl(review)", self.javascript)
        self.assertIn("if(reviews){$('pageTitle').textContent='Bàn giao Ads thủ'", self.javascript)
        self.assertIn("await loadReviews();return;", self.javascript)
        self.assertNotIn("renderReviewDetail();await loadReviewCompilation()", self.javascript)

    def test_internal_review_session_has_no_manual_login_form(self):
        self.assertIn("Không cần đăng nhập", self.html)
        self.assertNotIn('id="approverDialog"', self.html)
        self.assertNotIn('id="approverKey"', self.html)
        self.assertNotIn("/api/auth/approver", self.javascript)
        self.assertIn("/api/auth/me", self.javascript)
        self.assertIn("Phiên nội bộ đã sẵn sàng", self.javascript)

    def test_planner_can_choose_existing_or_new_meta_campaign(self):
        self.assertIn('id="campaignModeSelect"', self.html)
        self.assertIn('id="existingCampaignSelect"', self.html)
        self.assertIn("/api/meta/campaigns", self.javascript)
        self.assertIn("campaign_mode", self.javascript)
        self.assertIn("meta_campaign_id", self.javascript)

    def test_delivery_issue_dashboard_is_read_only_and_opens_ads_manager(self):
        self.assertIn('data-app-view="delivery"', self.html)
        self.assertIn('id="deliveryView"', self.html)
        self.assertIn("/api/meta/delivery-issues", self.javascript)
        self.assertIn("safeAdsManagerUrl", self.javascript)
        self.assertIn("adsmanager.facebook.com", self.javascript)
        self.assertIn("delivery-ad", self.styles)
        self.assertIn("api('/api/meta/delivery-issues')", self.javascript)
        self.assertNotIn("Cần đăng nhập người duyệt để đọc lỗi quảng cáo", self.javascript)


    def test_planner_modes_are_advisory_and_live_context_only(self):
        for mode in ("free", "funnel", "source"):
            self.assertIn(f'data-planner-mode="{mode}"', self.html)
        self.assertIn("plannerMode:'free'", self.javascript)
        self.assertIn("planner_mode:state.plannerMode", self.javascript)
        self.assertIn("Bỏ lọc, xem tất cả", self.javascript)
        self.assertIn("Người đã xem video", self.javascript)
        self.assertIn("Từ catalogue", self.javascript)
        review_payload = self.javascript.split("function payload(){", 1)[1].split("}", 1)[0]
        self.assertNotIn("planner_mode", review_payload)

    def test_planner_mode_panel_is_outside_workspace_and_follows_planner_visibility(self):
        panel_start = self.html.index('<section class="planner-mode-panel panel"')
        panel_end = self.html.index("</section>", panel_start)
        workspace_start = self.html.index('<section class="workspace" id="plannerWorkspace">')

        self.assertLess(panel_start, workspace_start)
        self.assertLess(panel_end, workspace_start)
        panel_rule = self.styles.split(".planner-mode-panel{", 1)[1].split("}", 1)[0]
        self.assertNotIn("grid-column", panel_rule)
        self.assertIn(
            "document.querySelector('.planner-mode-panel').classList.toggle('hidden',kind!=='planner')",
            self.javascript,
        )

    def test_responsive_tab_layout_has_regression_guards(self):
        self.assertIn("scroll-snap-type:x proximity", self.styles)
        self.assertIn("scrollActiveAppNavItem", self.javascript)
        self.assertIn("overflow-wrap:anywhere", self.styles)
        self.assertIn(".delivery-panel", self.styles)
        self.assertIn(".catalogue-empty-detail", self.styles)

    def test_mobile_navigation_and_compact_empty_states_have_contract_guards(self):
        self.assertIn('class="app-nav-frame"', self.html)
        self.assertIn('class="app-nav-cue"', self.html)
        self.assertIn('class="planner-mobile-jumps"', self.html)
        self.assertIn('data-planner-jump="links-panel"', self.html)
        self.assertIn('data-planner-jump="builder-panel"', self.html)
        self.assertIn('data-planner-jump="summary-panel"', self.html)
        self.assertIn("scrollPlannerPanelIntoView", self.javascript)
        self.assertIn(".preset-editor:has(#emptyPresetEditor:not(.hidden))", self.styles)
        self.assertIn(".ai-bridge-bar{display:none!important}", self.styles)
        self.assertIn(".planner-mode-heading>div:first-child{display:none}", self.styles)

    def test_funnel_blueprint_is_draft_only_and_writes_exclusions_to_operator_note(self):
        self.assertIn("Dựng phễu từ mẫu", self.javascript)
        self.assertIn("data-planner-build-blueprint", self.javascript)
        self.assertIn("confirm(", self.javascript)
        self.assertIn("fillSuggestedExclusions();", self.javascript)
        self.assertIn("giữ nguyên flow cũ", self.javascript)
        self.assertIn("missing.push(stage.campaignCode)", self.javascript)
        self.assertIn("missing.push(stage.adsetCode)", self.javascript)
        self.assertIn("missing.push(stage.audienceCode)", self.javascript)
        self.assertIn("thiếu mã: ${[...new Set(missing)].join(', ')}", self.javascript)
        self.assertNotIn("suggested_exclusion_ids", self.javascript)
        self.assertNotIn("exclusionDraftInput", self.html)
        blueprint_function = self.javascript.split("async function buildFunnelBlueprint", 1)[1].split("let plannerFunnelRefreshPromise", 1)[0]
        self.assertNotIn("/api/reviews", blueprint_function)
        self.assertNotIn("/api/meta", blueprint_function)

    def test_meta_connection_dialog_saves_runtime_token_without_browser_persistence(self):
        self.assertIn('id="openMetaConnectionButton"', self.html)
        self.assertIn('id="metaConnectionDialog"', self.html)
        self.assertIn('id="metaAccessTokenInput"', self.html)
        self.assertIn('type="password"', self.html)
        self.assertIn("/api/meta/credentials", self.javascript)
        self.assertIn("metaAccessTokenInput').value=''", self.javascript)
        self.assertNotIn("localStorage.setItem('META_ACCESS_TOKEN", self.javascript)
        self.assertNotIn('name="META_ACCESS_TOKEN"', self.html)


if __name__ == "__main__":
    unittest.main()
