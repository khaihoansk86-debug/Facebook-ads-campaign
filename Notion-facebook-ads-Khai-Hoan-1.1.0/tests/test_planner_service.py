import unittest
from copy import deepcopy

from ads_core.planner_catalog import load_planner_bundles
from ads_core.planner_service import PlannerValidationError, preview_plan, public_catalog


class PlannerServiceTests(unittest.TestCase):
    def test_plan_name_is_preserved_and_bounded(self):
        payload = self.base_payload()
        payload['plan_name'] = '  My plan  '
        self.assertEqual(preview_plan(payload)['plan_name'], 'My plan')
        payload['plan_name'] = 'x' * 201
        with self.assertRaises(PlannerValidationError):
            preview_plan(payload)

    def base_payload(self):
        return {
            "links": ["https://facebook.com/post-a", "https://facebook.com/post-b"],
            "flows": [
                {
                    "campaign_code": "ENG_BASE",
                    "adset_code": "ENG_VIDEO_COLD",
                    "audience_codes": ["AUD_BROAD_PHAN_THIET"],
                    "dataset_code": "DATASET_NONE",
                    "budget_code": "BUD_DAILY_800_PHP",
                    "placement_code": "PLC_FB_MSG_MOBILE",
                    "custom_budget_values": {},
                }
            ],
        }

    def test_two_links_one_flow_create_two_items(self):
        result = preview_plan(self.base_payload())
        self.assertEqual(
            result["summary"],
            {"links_count": 2, "content_refs_count": 0, "flows_count": 1, "items_count": 2},
        )

    def test_notion_view_can_be_the_only_content_source(self):
        payload = self.base_payload()
        payload["links"] = []
        payload["content_refs"] = [
            {
                "type": "notion_view",
                "id": "notion-warm-content",
                "url": "https://www.notion.so/khai-hoan/warm-content-123",
                "name": "Tầng 2 — Nội dung khách ấm",
                "page_id": "492651163923601",
                "page_name": "Khải Hoàn Skincare",
                "funnel_stage": "warm",
                "scope_note": "Ads thủ chọn bài phù hợp trong view này.",
            }
        ]
        payload["flows"][0]["link_urls"] = []
        payload["flows"][0]["content_ref_ids"] = ["notion-warm-content"]
        payload["flows"][0]["creative_mode"] = "new_creative"

        result = preview_plan(payload)

        self.assertEqual(result["summary"]["content_refs_count"], 1)
        self.assertEqual(result["summary"]["items_count"], 1)
        self.assertEqual(result["flows"][0]["content_refs"][0]["funnel_stage"], "warm")
        self.assertEqual(result["items"][0]["source_type"], "notion_view")

    def test_notion_content_source_rejects_non_notion_domain(self):
        payload = self.base_payload()
        payload["links"] = []
        payload["content_refs"] = [
            {"type": "notion_view", "id": "bad-source", "url": "https://example.com/folder"}
        ]
        payload["flows"][0]["content_ref_ids"] = ["bad-source"]

        with self.assertRaisesRegex(PlannerValidationError, "Notion"):
            preview_plan(payload)

    def test_notion_article_keeps_its_parent_source_for_the_operator(self):
        payload = self.base_payload()
        payload["links"] = []
        payload["content_refs"] = [
            {
                "type": "notion_page",
                "id": "notion-item-warm-one",
                "url": "https://app.notion.com/p/warm-article-one",
                "name": "Warm article one",
                "source_url": "https://app.notion.com/p/warm-funnel-view",
                "source_name": "Warm funnel",
                "funnel_stage": "warm",
                "summary": "Video testimonial",
            }
        ]
        payload["flows"][0]["link_urls"] = []
        payload["flows"][0]["content_ref_ids"] = ["notion-item-warm-one"]
        payload["flows"][0]["creative_mode"] = "new_creative"

        result = preview_plan(payload)

        ref = result["content_refs"][0]
        self.assertEqual(ref["type"], "notion_page")
        self.assertEqual(ref["source_url"], "https://app.notion.com/p/warm-funnel-view")
        self.assertEqual(ref["source_name"], "Warm funnel")
        self.assertEqual(ref["summary"], "Video testimonial")
        self.assertEqual(result["items"][0]["source_type"], "notion_page")

    def test_notion_content_source_accepts_app_notion_com_share_links(self):
        payload = self.base_payload()
        payload["links"] = []
        payload["content_refs"] = [
            {
                "type": "notion_view",
                "id": "app-notion-source",
                "url": "https://app.notion.com/p/noi-dung-tang-2",
            }
        ]
        payload["flows"][0]["link_urls"] = []
        payload["flows"][0]["content_ref_ids"] = ["app-notion-source"]
        payload["flows"][0]["creative_mode"] = "new_creative"

        result = preview_plan(payload)

        self.assertEqual(result["content_refs"][0]["url"], "https://app.notion.com/p/noi-dung-tang-2")

    def test_flow_rejects_unknown_notion_content_reference(self):
        payload = self.base_payload()
        payload["content_refs"] = [
            {"type": "notion_view", "id": "known-source", "url": "https://notion.so/known"}
        ]
        payload["flows"][0]["content_ref_ids"] = ["missing-source"]

        with self.assertRaisesRegex(PlannerValidationError, "nguồn Notion"):
            preview_plan(payload)

    def test_campaign_budget_and_frequency_are_preserved(self):
        payload = self.base_payload()
        payload["flows"][0].update(
            {
                "budget_level": "Campaign",
                "bid_strategy": "Mức cao nhất (Highest volume)",
                "frequency_mode": "Cap",
                "frequency_count": 2,
                "frequency_window_days": 7,
            }
        )
        result = preview_plan(payload)
        flow = result["flows"][0]
        self.assertEqual(flow["budget_level"], "Campaign")
        self.assertEqual(flow["frequency_mode"], "Cap")
        self.assertEqual(flow["frequency_count"], 2)
        self.assertEqual(flow["frequency_window_days"], 7)

    def test_duration_derives_stop_time_for_lifetime_budget(self):
        payload = self.base_payload()
        payload["flows"][0].update(
            {
                "custom_budget_values": {"Ngân sách trọn đời": 2400},
                "start_time": "2026-08-20T09:00",
                "duration_days": 30,
            }
        )
        flow = preview_plan(payload)["flows"][0]
        self.assertEqual(flow["end_time"], "2026-09-19T09:00+07:00")

    def test_notes_and_handoff_status_are_normalized_without_changing_items(self):
        payload = self.base_payload()
        payload["plan_note"] = "  Ưu tiên kiểm tra creative trước khi gửi Meta.  "
        payload["flows"][0].update(
            {
                "content_note": "  Hook về kết quả khách hàng.  ",
                "ai_note": "  Nên thử thêm tầng xem video.  ",
                "operator_note": "  Kiểm tra lại lịch chạy.  ",
                "handoff_status": "READY_FOR_REVIEW",
            }
        )

        result = preview_plan(payload)
        flow = result["flows"][0]

        self.assertEqual(result["plan_note"], "Ưu tiên kiểm tra creative trước khi gửi Meta.")
        self.assertEqual(flow["content_note"], "Hook về kết quả khách hàng.")
        self.assertEqual(flow["ai_note"], "Nên thử thêm tầng xem video.")
        self.assertEqual(flow["operator_note"], "Kiểm tra lại lịch chạy.")
        self.assertEqual(flow["handoff_status"], "READY_FOR_REVIEW")
        self.assertEqual(result["summary"]["items_count"], 2)
        self.assertNotIn("content_note", flow["notion_values"])

    def test_custom_audience_handoff_note_is_exposed_to_review(self):
        catalog = deepcopy(load_planner_bundles())
        audience = next(
            item for item in catalog["audiencePresets"] if item["code"] == "AUD_ENGAGED_PAGE_365D"
        )
        audience["notionValues"].pop("Đối tượng tuỳ chỉnh", None)
        audience["notionValues"]["Nguồn đối tượng"] = "Trang Facebook"
        audience["notionValues"]["Ghi chú đối tượng"] = (
            "Tạo tệp người đã tương tác Page 365 ngày; loại trừ người đã nhắn tin."
        )
        payload = self.base_payload()
        payload["flows"][0]["audience_codes"] = [audience["code"]]

        flow = preview_plan(payload, catalog)["flows"][0]

        self.assertEqual(flow["audience_source"], "Trang Facebook")
        self.assertEqual(flow["audience_note"], audience["notionValues"]["Ghi chú đối tượng"])
        self.assertNotIn("Đối tượng tuỳ chỉnh", flow["notion_values"])

    def test_user_created_audience_can_be_used_with_any_campaign_bundle(self):
        catalog = deepcopy(load_planner_bundles())
        user_audience = {
            "code": "AUD_USER_REMARKETING",
            "name": "Remarketing · Bàn giao Ads thủ",
            "summary": "Preset do người dùng tạo",
            "origin": "user",
            "notionValues": {
                "Loại tệp đối tượng": "Đối tượng tùy chỉnh",
                "Nguồn đối tượng": "Trang Facebook",
                "Ghi chú đối tượng": "Người đã tương tác Page trong 365 ngày.",
            },
        }
        catalog["audiencePresets"].append(user_audience)
        self.assertNotIn(
            user_audience["code"],
            catalog["campaignBundles"][0]["allowedAudiencePresetCodes"],
        )
        payload = self.base_payload()
        payload["flows"][0]["audience_codes"] = [user_audience["code"]]
        payload["flows"][0]["budget_code"] = None
        payload["flows"][0]["placement_code"] = None

        flow = preview_plan(payload, catalog)["flows"][0]

        self.assertEqual(flow["audiences"], [user_audience["name"]])
        self.assertEqual(flow["audience_source"], "Trang Facebook")

    def test_unknown_audience_code_is_still_rejected(self):
        payload = self.base_payload()
        payload["flows"][0]["audience_codes"] = ["AUD_DOES_NOT_EXIST"]

        with self.assertRaisesRegex(PlannerValidationError, "nhóm người xem"):
            preview_plan(payload)

    def test_public_catalog_exposes_user_audiences_to_every_campaign(self):
        catalog = deepcopy(load_planner_bundles())
        user_audience = {
            "code": "AUD_USER_NEW",
            "name": "Tệp người dùng mới",
            "summary": "Bàn giao Ads thủ",
            "notionValues": {"Loại tệp đối tượng": "Tệp rộng"},
        }
        catalog["audiencePresets"].append(user_audience)

        published = public_catalog(catalog)

        self.assertTrue(published["campaigns"])
        for campaign in published["campaigns"]:
            self.assertIn(user_audience["code"], campaign["allowedAudiencePresetCodes"])

    def test_public_catalog_always_exposes_funnel_stage_for_adsets_and_audiences(self):
        catalog = deepcopy(load_planner_bundles())
        catalog["adSetBundles"][0]["funnelStage"] = "cold"
        catalog["audiencePresets"][0]["funnelStage"] = "warm"
        if len(catalog["adSetBundles"]) > 1:
            catalog["adSetBundles"][1].pop("funnelStage", None)
        if len(catalog["audiencePresets"]) > 1:
            catalog["audiencePresets"][1].pop("funnelStage", None)

        published = public_catalog(catalog)

        self.assertTrue(all("funnelStage" in item for item in published["adsets"]))
        self.assertTrue(all("funnelStage" in item for item in published["audiences"]))
        self.assertEqual(published["adsets"][0]["funnelStage"], "cold")
        self.assertEqual(published["audiences"][0]["funnelStage"], "warm")
        for item in published["adsets"][1:]:
            if "funnelStage" not in next(raw for raw in catalog["adSetBundles"] if raw["code"] == item["code"]):
                self.assertEqual(item["funnelStage"], "unknown")
        for item in published["audiences"][1:]:
            if "funnelStage" not in next(raw for raw in catalog["audiencePresets"] if raw["code"] == item["code"]):
                self.assertEqual(item["funnelStage"], "unknown")

    def test_public_catalog_keeps_meta_translation_separate_from_summary(self):
        catalog = {
            "campaignBundles": [],
            "adSetBundles": [],
            "audiencePresets": [
                {
                    "code": "AUD_ENGAGED_PAGE_365D",
                    "name": "Đã tương tác Trang 365 ngày",
                    "summary": "Mô tả gốc",
                    "notionValues": {},
                }
            ],
            "datasetPresets": [],
            "budgetPresets": [],
            "placementPresets": [],
        }

        audience = public_catalog(catalog)["audiences"][0]

        self.assertEqual(audience["summary"], "Mô tả gốc")
        self.assertIn("Dịch từ Meta", audience["metaTranslation"])

    def test_public_catalog_uses_unambiguous_preset_origin_labels(self):
        published = public_catalog()
        audiences = {item["code"]: item for item in published["audiences"]}
        budgets = {item["code"]: item for item in published["budgets"]}

        self.assertEqual(audiences["AUD_BROAD_PHAN_THIET"]["originLabel"], "Mẫu chuẩn của tool")
        self.assertEqual(audiences["AUD_ENGAGED_PAGE_365D"]["originLabel"], "Đồng bộ từ Meta")
        for code in ("BUD_DAILY_ACCOUNT_CURRENCY", "BUD_DAILY_800_PHP", "BUD_LIFETIME_50"):
            self.assertEqual(budgets[code]["originLabel"], "Mẫu chuẩn của tool")

    def test_public_catalog_separates_preset_owner_from_meta_asset_status(self):
        catalog = {
            "campaignBundles": [],
            "adSetBundles": [],
            "audiencePresets": [
                {
                    "code": "AUD_USER_LINKED",
                    "name": "Website đã gắn Meta",
                    "notionValues": {
                        "Loại tệp đối tượng": "Đối tượng tùy chỉnh",
                        "Nguồn đối tượng": "Trang web",
                        "Đối tượng tuỳ chỉnh": "120248482225750657:Website PageView",
                        "Pixel/Dataset Meta": "2137147817148181:Pixel KHSK",
                    },
                },
                {
                    "code": "AUD_USER_PENDING",
                    "name": "Website chưa gắn Meta",
                    "notionValues": {
                        "Loại tệp đối tượng": "Đối tượng tùy chỉnh",
                        "Nguồn đối tượng": "Trang web",
                        "Ghi chú đối tượng": "Ads thủ chọn Pixel phù hợp.",
                    },
                },
            ],
            "datasetPresets": [],
            "budgetPresets": [],
            "placementPresets": [],
        }

        audiences = {item["code"]: item for item in public_catalog(catalog)["audiences"]}

        self.assertEqual(audiences["AUD_USER_LINKED"]["origin"], "user")
        self.assertEqual(audiences["AUD_USER_LINKED"]["originLabel"], "Người dùng tạo")
        self.assertEqual(audiences["AUD_USER_LINKED"]["metaAssetState"], "linked")
        self.assertEqual(audiences["AUD_USER_LINKED"]["metaAssetLabel"], "Có tài sản Meta")
        self.assertIn("Pixel/Dataset", audiences["AUD_USER_LINKED"]["metaAssetDetails"])
        self.assertEqual(audiences["AUD_USER_PENDING"]["origin"], "user")
        self.assertEqual(audiences["AUD_USER_PENDING"]["metaAssetState"], "pending")
        self.assertEqual(audiences["AUD_USER_PENDING"]["metaAssetLabel"], "Chưa gắn tài sản Meta")

    def test_public_catalog_exposes_reviewed_funnel_blueprint_with_existing_codes(self):
        published = public_catalog()

        self.assertIn("funnelBlueprints", published)
        blueprint = next(
            item for item in published["funnelBlueprints"]
            if item["code"] == "FUNNEL_MSG_3T"
        )
        self.assertEqual(len(blueprint["stages"]), 3)
        self.assertEqual(
            [stage["funnelStage"] for stage in blueprint["stages"]],
            ["cold", "warm", "hot"],
        )
        self.assertEqual(
            blueprint["summary"],
            "Nhận biết → tương tác → nhắn tin, có sẵn ghi chú chuỗi loại trừ.",
        )
        campaign_codes = {item["code"] for item in published["campaigns"]}
        adsets = {item["code"]: item for item in published["adsets"]}
        audiences = {item["code"]: item for item in published["audiences"]}
        for stage in blueprint["stages"]:
            self.assertIn(stage["campaignCode"], campaign_codes)
            self.assertIn(stage["adsetCode"], adsets)
            self.assertIn(stage["audienceCode"], audiences)
            self.assertEqual(adsets[stage["adsetCode"]]["funnelStage"], stage["funnelStage"])
            self.assertEqual(audiences[stage["audienceCode"]]["funnelStage"], stage["funnelStage"])
    def test_device_handoff_note_is_exposed_to_review(self):
        catalog = deepcopy(load_planner_bundles())
        placement = next(
            item for item in catalog["placementPresets"] if item["code"] == "PLC_FB_MSG_MOBILE"
        )
        placement["notionValues"]["Ghi chú thiết bị"] = "Chỉ Android; iOS từ phiên bản 16."

        flow = preview_plan(self.base_payload(), catalog)["flows"][0]

        self.assertEqual(flow["placement_note"], "Chỉ Android; iOS từ phiên bản 16.")

    def test_handoff_status_defaults_to_draft_and_rejects_unknown_value(self):
        payload = self.base_payload()
        self.assertEqual(preview_plan(payload)["flows"][0]["handoff_status"], "DRAFT")

        payload["flows"][0]["handoff_status"] = "PUBLISHED"
        with self.assertRaisesRegex(PlannerValidationError, "Trạng thái bàn giao"):
            preview_plan(payload)

    def test_rejects_notes_over_the_supported_limits(self):
        payload = self.base_payload()
        payload["plan_note"] = "x" * 4001
        with self.assertRaisesRegex(PlannerValidationError, "Ghi chú chung"):
            preview_plan(payload)

        payload = self.base_payload()
        payload["flows"][0]["content_note"] = "x" * 2001
        with self.assertRaisesRegex(PlannerValidationError, "Ghi chú Content"):
            preview_plan(payload)

    def test_existing_meta_campaign_selection_is_preserved(self):
        payload = self.base_payload()
        payload["flows"][0].update(
            {"campaign_mode": "existing", "meta_campaign_id": "120247593407240657"}
        )

        flow = preview_plan(payload)["flows"][0]

        self.assertEqual(flow["campaign_mode"], "existing")
        self.assertEqual(flow["meta_campaign_id"], "120247593407240657")

    def test_existing_meta_campaign_requires_numeric_id(self):
        payload = self.base_payload()
        payload["flows"][0].update({"campaign_mode": "existing", "meta_campaign_id": "not-an-id"})

        with self.assertRaisesRegex(PlannerValidationError, "Meta"):
            preview_plan(payload)

    def test_each_flow_can_target_a_different_link_subset(self):
        payload = self.base_payload()
        first_flow = payload["flows"][0]
        first_flow["link_urls"] = list(payload["links"])
        payload["flows"].append(
            {
                **first_flow,
                "link_urls": [payload["links"][0]],
            }
        )

        result = preview_plan(payload)

        self.assertEqual(result["summary"]["items_count"], 3)
        self.assertEqual(result["flows"][0]["links"], payload["links"])
        self.assertEqual(result["flows"][1]["links"], [payload["links"][0]])
        self.assertEqual(
            [item["link"] for item in result["items"]],
            [payload["links"][0], payload["links"][1], payload["links"][0]],
        )

    def test_rejects_flow_without_assigned_links(self):
        payload = self.base_payload()
        payload["flows"][0]["link_urls"] = []
        with self.assertRaisesRegex(PlannerValidationError, "chưa được gán bài viết"):
            preview_plan(payload)

    def test_rejects_adset_from_another_campaign(self):
        payload = self.base_payload()
        payload["flows"][0]["adset_code"] = "TRAFFIC_WEBSITE_LPV"
        with self.assertRaises(PlannerValidationError):
            preview_plan(payload)

    def test_custom_budget_overrides_preset(self):
        payload = self.base_payload()
        payload["flows"][0]["custom_budget_values"] = {"Ngân sách/ngày": 1200}
        result = preview_plan(payload)
        self.assertEqual(result["flows"][0]["notion_values"]["Ngân sách/ngày"], 1200)
        self.assertEqual(result["flows"][0]["notion_values"]["Ngân sách trọn đời"], 0)
        self.assertEqual(result["flows"][0]["notion_values"]["Loại ngân sách"], "Daily")
        self.assertEqual(result["flows"][0]["custom_budget_values"], {"Ngân sách/ngày": 1200})

    def test_budget_preset_becomes_effective_budget_for_meta_compiler(self):
        result = preview_plan(self.base_payload())
        flow = result["flows"][0]
        self.assertEqual(flow["custom_budget_values"], {"Ngân sách/ngày": 800})
        self.assertEqual(flow["notion_values"]["Ngân sách/ngày"], 800)

    def test_lifetime_budget_clears_daily_budget(self):
        payload = self.base_payload()
        payload["flows"][0].update(
            {
                "custom_budget_values": {"Ngân sách trọn đời": "2400"},
                "start_time": "2026-07-26T09:00",
                "end_time": "2026-07-29T09:00",
            }
        )
        result = preview_plan(payload)
        values = result["flows"][0]["notion_values"]
        self.assertEqual(values["Ngân sách/ngày"], 0)
        self.assertEqual(values["Ngân sách trọn đời"], "2400")
        self.assertEqual(values["Loại ngân sách"], "Lifetime")

    def test_normalizes_browser_schedule_to_gmt_plus_seven(self):
        payload = self.base_payload()
        payload["flows"][0].update(
            {
                "start_time": "2026-07-26T09:05",
                "end_time": "2026-07-27T10:15",
            }
        )
        flow = preview_plan(payload)["flows"][0]
        self.assertEqual(flow["start_time"], "2026-07-26T09:05+07:00")
        self.assertEqual(flow["end_time"], "2026-07-27T10:15+07:00")
        self.assertEqual(flow["notion_values"]["Start Time"], flow["start_time"])
        self.assertEqual(flow["notion_values"]["Stop Time"], flow["end_time"])

    def test_rejects_end_not_after_start(self):
        payload = self.base_payload()
        payload["flows"][0].update(
            {
                "start_time": "2026-07-26T09:05",
                "end_time": "2026-07-26T09:05",
            }
        )
        with self.assertRaisesRegex(PlannerValidationError, "phải sau"):
            preview_plan(payload)

    def test_rejects_lifetime_budget_without_end(self):
        payload = self.base_payload()
        payload["flows"][0].update(
            {
                "custom_budget_values": {"Ngân sách trọn đời": "2400"},
                "start_time": "2026-07-26T09:05",
            }
        )
        with self.assertRaisesRegex(PlannerValidationError, "trọn đời"):
            preview_plan(payload)

    def test_rejects_invalid_custom_budget(self):
        for invalid in (0, -100, "abc"):
            with self.subTest(invalid=invalid):
                payload = self.base_payload()
                payload["flows"][0]["custom_budget_values"] = {"Ngân sách/ngày": invalid}
                with self.assertRaisesRegex(PlannerValidationError, "lớn hơn 0"):
                    preview_plan(payload)

    def test_rejects_missing_links(self):
        payload = self.base_payload()
        payload["links"] = []
        with self.assertRaises(PlannerValidationError):
            preview_plan(payload)

    def test_rejects_non_facebook_link(self):
        payload = self.base_payload()
        payload["links"] = ["https://example.com/not-facebook"]
        with self.assertRaisesRegex(PlannerValidationError, "Không phải đường dẫn Facebook"):
            preview_plan(payload)

    def test_rejects_missing_required_dataset(self):
        payload = self.base_payload()
        payload["flows"][0].update(
            {
                "campaign_code": "SALES_BASE",
                "adset_code": "SALE_WEB_APP",
                "dataset_code": "DATASET_NONE",
            }
        )
        with self.assertRaisesRegex(PlannerValidationError, "yêu cầu chọn nguồn dữ liệu"):
            preview_plan(payload)

    def test_rejects_missing_audience(self):
        payload = self.base_payload()
        payload["flows"][0]["audience_codes"] = []
        with self.assertRaisesRegex(PlannerValidationError, "đúng một nhóm người xem"):
            preview_plan(payload)

    def test_new_drafts_are_not_immediately_exportable(self):
        from bulk_ads_tool import DEFAULT_READY_STATUS_NAMES, DRAFT_DEFAULT_VALUES

        self.assertEqual(DRAFT_DEFAULT_VALUES["Trạng thái"], "In progress")
        self.assertNotIn("In progress", DEFAULT_READY_STATUS_NAMES)
        self.assertNotIn("Not started", DEFAULT_READY_STATUS_NAMES)


if __name__ == "__main__":
    unittest.main()
