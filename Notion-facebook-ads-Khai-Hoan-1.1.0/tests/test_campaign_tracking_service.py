import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ads_core.campaign_tracking_service import (
    CampaignTrackingValidationError,
    aggregate_work_items_for_notion,
    build_performance_recommendations,
    build_campaign_tracking_snapshot,
    campaign_tracking_database_schema,
    campaign_notion_config,
    create_campaign_tracking_database,
    create_campaign_tracking_summary_page,
    attach_meta_campaign,
    delete_campaign_work_item,
    get_account_ads_analysis,
    get_campaign_performance,
    list_campaign_work_items,
    queue_all_work_items_notion_sync,
    queue_work_item_notion_sync,
    register_review_work_items,
    resolve_notion_parent_page_id,
    sync_pending_work_items_to_notion,
    sync_campaigns_to_notion,
    update_work_item_status,
)
from ads_core.meta_service import MetaApiError, MetaConfig


class FakeMetaClient:
    def __init__(self, campaigns):
        self.campaigns = campaigns
        self.calls = []

    def get(self, path, **params):
        self.calls.append((path, params))
        return {"data": self.campaigns}


class FakePerformanceClient:
    def __init__(self):
        self.calls = []

    def get(self, path, **params):
        self.calls.append((path, params))
        if path == "act_123":
            return {"currency": "PHP", "timezone_name": "Asia/Manila"}
        if path == "1001":
            return {
                "id": "1001",
                "name": "Campaign thật",
                "account_id": "123",
                "status": "ACTIVE",
                "effective_status": "ACTIVE",
                "objective": "OUTCOME_ENGAGEMENT",
            }
        if path == "1001/adsets":
            return {"data": [{"id": "2001", "name": "Nhóm ấm", "effective_status": "ACTIVE"}]}
        if path == "1001/ads":
            return {"data": [{"id": "3001", "name": "Quảng cáo 1", "adset_id": "2001", "effective_status": "ACTIVE"}]}
        if path == "1001/insights":
            breakdowns = params.get("breakdowns") or []
            base = {
                "spend": "24.90",
                "impressions": "1000",
                "reach": "800",
                "frequency": "1.25",
                "clicks": "20",
                "ctr": "2.0",
                "cpc": "1.245",
                "cpm": "24.9",
                "actions": [{"action_type": "onsite_conversion.messaging_conversation_started_7d", "value": "1"}],
                "cost_per_action_type": [{"action_type": "onsite_conversion.messaging_conversation_started_7d", "value": "24.9"}],
                "date_start": "2026-08-23",
                "date_stop": "2026-09-21",
            }
            if breakdowns == ["age", "gender"]:
                return {"data": [{**base, "age": "25-34", "gender": "female"}]}
            if breakdowns == ["country"]:
                return {"data": [{**base, "country": "VN"}]}
            if breakdowns == ["region"]:
                return {"data": [{**base, "region": "Binh Thuan"}]}
            if breakdowns == ["publisher_platform", "platform_position"]:
                return {"data": [{**base, "publisher_platform": "facebook", "platform_position": "feed"}]}
            if breakdowns == ["impression_device"]:
                return {"data": [{**base, "impression_device": "iphone"}]}
            if params.get("time_increment") == 1:
                return {"data": [{
                    **base,
                    "actions": [
                        {"action_type": "onsite_conversion.messaging_conversation_started_7d", "value": "1"},
                        {"action_type": "post_engagement", "value": "111"},
                    ],
                }]}
            level = params.get("level")
            if level == "adset":
                return {"data": [{**base, "adset_id": "2001", "adset_name": "Nhóm ấm"}]}
            if level == "ad":
                return {"data": [{**base, "ad_id": "3001", "ad_name": "Quảng cáo 1", "adset_id": "2001", "adset_name": "Nhóm ấm"}]}
            return {"data": [{**base, "campaign_id": "1001", "campaign_name": "Campaign thật"}]}
        raise AssertionError((path, params))


class FakeMessagingLeadClient(FakePerformanceClient):
    def get(self, path, **params):
        if path == "1001":
            result = super().get(path, **params)
            result["objective"] = "OUTCOME_ENGAGEMENT"
            return result
        if path == "1001/adsets":
            return {"data": [{
                "id": "2001",
                "name": "Nhóm tin nhắn tạo lead",
                "effective_status": "ACTIVE",
                "optimization_goal": "LEAD_GENERATION",
            }]}
        if path == "1001/insights":
            result = super().get(path, **params)
            for row in result.get("data", []):
                row["actions"] = [
                    {"action_type": "onsite_conversion.messaging_conversation_started_7d", "value": "33"},
                    {"action_type": "lead", "value": "4"},
                    {"action_type": "post_engagement", "value": "1922"},
                ]
                row["cost_per_action_type"] = [
                    {"action_type": "onsite_conversion.messaging_conversation_started_7d", "value": "4.218485"},
                    {"action_type": "lead", "value": "34.8025"},
                ]
            return result
        return super().get(path, **params)


class CampaignTrackingServiceTests(unittest.TestCase):
    def config(self):
        return MetaConfig(
            access_token="secret",
            ad_account_id="act_123",
            page_id="456",
            api_version="v25.0",
            test_mode=True,
            adset_template_map={},
            default_adset_template_id="",
            allow_default_template=False,
        )

    def test_campaign_performance_returns_tree_metrics_and_breakdowns(self):
        client = FakePerformanceClient()

        result = get_campaign_performance(
            self.config(),
            "1001",
            date_preset="last_30d",
            client=client,
        )

        self.assertEqual(result["campaign"]["id"], "1001")
        self.assertEqual(len(result["adsets"]), 1)
        self.assertEqual(len(result["ads"]), 1)
        self.assertEqual(result["summary"]["spend"], 24.9)
        self.assertEqual(result["summary"]["actions"]["onsite_conversion.messaging_conversation_started_7d"], 1)
        self.assertEqual(result["primary_result"]["type"], "onsite_conversion.messaging_conversation_started_7d")
        self.assertEqual(result["primary_result"]["label"], "Cuộc trò chuyện")
        self.assertEqual(result["summary"]["primary_result"]["value"], 1)
        self.assertEqual(result["breakdowns"]["daily"][0]["primary_result"]["value"], 1)
        self.assertEqual(result["breakdowns"]["daily"][0]["actions"]["post_engagement"], 111)
        self.assertEqual(result["currency"], "PHP")
        self.assertEqual(result["timezone"], "Asia/Manila")
        self.assertEqual(result["data_quality"]["status"], "sufficient")
        self.assertTrue(result["retrieved_at"])
        self.assertEqual(result["breakdowns"]["age_gender"][0]["gender"], "female")
        self.assertEqual(result["breakdowns"]["region"][0]["region"], "Binh Thuan")
        self.assertEqual(result["breakdowns"]["placement"][0]["platform_position"], "feed")
        self.assertEqual(result["date_preset"], "last_30d")
        self.assertNotIn("secret", str(result))

    def test_campaign_performance_rejects_unknown_date_preset(self):
        with self.assertRaisesRegex(CampaignTrackingValidationError, "khoảng thời gian"):
            get_campaign_performance(
                self.config(),
                "1001",
                date_preset="all_time_forever",
                client=FakePerformanceClient(),
            )

    def test_campaign_performance_marks_result_without_impressions_as_partial(self):
        class PartialClient(FakePerformanceClient):
            def get(self, path, **params):
                result = super().get(path, **params)
                if path == "1001/insights":
                    for row in result.get("data", []):
                        row.pop("impressions", None)
                return result

        result = get_campaign_performance(self.config(), "1001", client=PartialClient())

        self.assertEqual(result["primary_result"]["value"], 1)
        self.assertEqual(result["data_quality"]["status"], "partial")
        self.assertIn("thiếu số lần hiển thị", result["data_quality"]["warnings"][0])

    def test_messaging_lead_adset_uses_leads_not_conversations_as_primary_result(self):
        result = get_campaign_performance(
            self.config(),
            "1001",
            client=FakeMessagingLeadClient(),
        )

        self.assertEqual(result["primary_result"]["type"], "lead")
        self.assertEqual(result["primary_result"]["label"], "Khách hàng tiềm năng")
        self.assertEqual(result["primary_result"]["value"], 4)
        self.assertEqual(result["primary_result"]["cost"], 34.8025)
        self.assertEqual(
            result["summary"]["actions"]["onsite_conversion.messaging_conversation_started_7d"],
            33,
        )
        self.assertEqual(result["supporting_results"][0]["label"], "Cuộc trò chuyện bắt đầu")
        self.assertEqual(result["supporting_results"][0]["value"], 33)

    def test_messaging_lead_adset_uses_depth_two_signal_when_meta_omits_lead_action(self):
        class MessagingLeadWithoutLeadAction(FakeMessagingLeadClient):
            def get(self, path, **params):
                result = super().get(path, **params)
                if path == "1001/insights":
                    for row in result.get("data", []):
                        row["actions"] = [
                            {"action_type": "onsite_conversion.messaging_conversation_started_7d", "value": "12"},
                            {"action_type": "onsite_conversion.messaging_user_depth_2_message_send", "value": "1"},
                        ]
                        row["cost_per_action_type"] = [
                            {"action_type": "onsite_conversion.messaging_conversation_started_7d", "value": "2.08"},
                            {"action_type": "onsite_conversion.messaging_user_depth_2_message_send", "value": "24.95"},
                        ]
                return result

        result = get_campaign_performance(
            self.config(),
            "1001",
            client=MessagingLeadWithoutLeadAction(),
        )

        self.assertEqual(
            result["primary_result"]["type"],
            "onsite_conversion.messaging_user_depth_2_message_send",
        )
        self.assertEqual(result["primary_result"]["label"], "Khách hàng tiềm năng qua tin nhắn")
        self.assertEqual(result["primary_result"]["value"], 1)
        self.assertEqual(result["supporting_results"][0]["value"], 12)

    def test_account_ads_analysis_keeps_full_data_and_isolates_campaign_errors(self):
        client = FakeMetaClient([
            {"id": "1001", "name": "Camp A", "status": "ACTIVE", "effective_status": "ACTIVE"},
            {"id": "1002", "name": "Camp B", "status": "ACTIVE", "effective_status": "ACTIVE"},
        ])
        performance = {
            "campaign": {"id": "1001", "name": "Camp A", "status": "ACTIVE", "effective_status": "ACTIVE", "objective": "OUTCOME_ENGAGEMENT"},
            "summary": {"spend": 30, "impressions": 2000, "actions": {"post_engagement": 4}},
            "ads": [
                {"id": "3001", "name": "Ad tốt", "adset_id": "2001"},
                {"id": "3002", "name": "Ad chưa có kết quả", "adset_id": "2001"},
            ],
            "ad_insights": [
                {"ad_id": "3001", "spend": 20, "impressions": 1000, "ctr": 2, "actions": {"post_engagement": 4}},
                {"ad_id": "3002", "spend": 10, "impressions": 1000, "ctr": 0.5, "actions": {}},
            ],
            "breakdowns": {"age_gender": [{"age": "25-34", "gender": "female"}]},
        }
        with patch(
            "ads_core.campaign_tracking_service.get_campaign_performance",
            side_effect=[performance, MetaApiError("Lỗi Meta mẫu")],
        ):
            result = get_account_ads_analysis(self.config(), client=client)

        self.assertEqual(result["summary"]["campaigns_found"], 2)
        self.assertEqual(result["summary"]["campaigns_analyzed"], 1)
        self.assertEqual(result["summary"]["campaigns_failed"], 1)
        self.assertEqual(result["campaigns"][0]["breakdowns"]["age_gender"][0]["age"], "25-34")
        self.assertTrue(any(item["action"] == "KEEP_RUNNING" for item in result["recommendations"]))
        self.assertTrue(any(item["action"] == "REVIEW_PAUSE" and item["object_id"] == "3002" for item in result["recommendations"]))
        self.assertIn("Lỗi Meta mẫu", result["warnings"][0])
        self.assertTrue(all(item["requires_human_confirmation"] for item in result["recommendations"]))
        self.assertIn("không tự bật", result["disclaimer"])

    def test_account_ads_analysis_rejects_unknown_status(self):
        with self.assertRaisesRegex(CampaignTrackingValidationError, "Trạng thái Campaign"):
            get_account_ads_analysis(self.config(), campaign_status="DELETED", client=FakeMetaClient([]))

    def test_results_prove_delivery_when_meta_omits_impressions(self):
        performance = {
            "campaign": {"id": "1001", "name": "Camp có lead", "status": "ACTIVE", "effective_status": "ACTIVE"},
            "summary": {"actions": {"lead": 1}},
            "ads": [],
            "ad_insights": [],
        }

        recommendations = build_performance_recommendations(performance)

        self.assertEqual(recommendations[0]["action"], "KEEP_RUNNING")
        self.assertIn("lead", recommendations[0]["evidence"][0])

    def test_snapshot_keeps_running_campaigns_simple_and_links_matching_review(self):
        client = FakeMetaClient([
            {
                "id": "1001",
                "name": "Campaign đang chạy",
                "status": "ACTIVE",
                "effective_status": "ACTIVE",
                "objective": "OUTCOME_ENGAGEMENT",
                "buying_type": "AUCTION",
                "updated_time": "2026-09-11T08:00:00+0000",
            },
            {
                "id": "1002",
                "name": "Campaign tạm dừng",
                "status": "PAUSED",
                "effective_status": "PAUSED",
                "objective": "OUTCOME_LEADS",
            },
            {
                "id": "1003",
                "name": "Campaign đang chạy nhưng có vấn đề",
                "status": "ACTIVE",
                "effective_status": "WITH_ISSUES",
                "objective": "OUTCOME_ENGAGEMENT",
            },
        ])
        reviews = [{
            "id": "a" * 32,
            "payload": {"flows": []},
            "meta_result": {"objects": {"1": {"campaign_id": "1001"}}},
        }]

        result = build_campaign_tracking_snapshot(
            self.config(),
            client=client,
            reviews=reviews,
            tool_base_url="https://ads.example.vn",
        )

        self.assertEqual(result["summary"], {"total": 3, "running": 2, "paused": 1, "observed": 3, "ignored": 0})
        running = result["campaigns"][0]
        self.assertEqual(running["meta_status_label"], "Đang chạy")
        self.assertTrue(running["is_running"])
        self.assertEqual(running["review_id"], "a" * 32)
        self.assertIn("view=reviews", running["tool_url"])
        self.assertIn("review_id=", running["tool_url"])
        with_issues = next(item for item in result["campaigns"] if item["id"] == "1003")
        self.assertTrue(with_issues["is_running"])
        self.assertEqual(with_issues["status_detail"], "Có vấn đề trên Meta")
        self.assertNotIn("secret", str(result))

    def test_notion_sync_creates_running_updates_known_paused_and_preserves_human_fields(self):
        calls = []
        source_id = "source-1"
        schema = {
            "properties": {
                "Campaign": {"type": "title"},
                "Campaign ID": {"type": "rich_text"},
                "Trạng thái Meta": {"type": "select"},
                "Mục tiêu": {"type": "rich_text"},
                "Tài khoản quảng cáo": {"type": "rich_text"},
                "Phiếu liên quan": {"type": "rich_text"},
                "Mở trong tool": {"type": "url"},
                "Mở Ads Manager": {"type": "url"},
                "Cập nhật Meta": {"type": "date"},
                "Đồng bộ lúc": {"type": "date"},
                "Ads thủ": {"type": "rich_text"},
                "Trạng thái công việc": {"type": "status"},
            }
        }
        existing = {
            "id": "page-paused",
            "url": "https://notion.so/page-paused",
            "properties": {
                "Campaign ID": {"type": "rich_text", "rich_text": [{"plain_text": "1002"}]},
                "Ads thủ": {"type": "rich_text", "rich_text": [{"plain_text": "Lan"}]},
                "Trạng thái công việc": {"type": "status", "status": {"name": "Đang triển khai"}},
            },
        }

        def request(method, path, payload=None, notion_version=None):
            calls.append((method, path, payload, notion_version))
            if method == "GET":
                return schema
            if path.endswith("/query"):
                return {"results": [existing], "has_more": False, "next_cursor": None}
            if method == "PATCH":
                return {"id": "page-paused", "url": "https://notion.so/page-paused"}
            if method == "POST" and path == "/pages":
                return {"id": "page-running", "url": "https://notion.so/page-running"}
            raise AssertionError((method, path, payload))

        snapshot = {
            "account_id": "act_123",
            "campaigns": [
                {"id": "1001", "name": "Đang chạy", "effective_status": "ACTIVE", "meta_status_label": "Đang chạy", "is_running": True, "objective": "OUTCOME_ENGAGEMENT", "review_id": "", "tool_url": "https://ads.example.vn/?view=delivery&campaign_id=1001", "ads_manager_url": "https://adsmanager.facebook.com/a", "updated_time": "2026-09-11T08:00:00+00:00"},
                {"id": "1002", "name": "Đã dừng", "effective_status": "PAUSED", "meta_status_label": "Tạm dừng", "is_running": False, "objective": "OUTCOME_LEADS", "review_id": "", "tool_url": "https://ads.example.vn/?view=delivery&campaign_id=1002", "ads_manager_url": "https://adsmanager.facebook.com/b", "updated_time": "2026-09-11T09:00:00+00:00"},
                {"id": "1003", "name": "Tạm dừng chưa từng theo dõi", "effective_status": "PAUSED", "meta_status_label": "Tạm dừng", "is_running": False, "objective": "OUTCOME_LEADS", "review_id": "", "tool_url": "", "ads_manager_url": "https://adsmanager.facebook.com/c", "updated_time": ""},
            ],
        }

        result = sync_campaigns_to_notion(
            snapshot,
            source_id=source_id,
            source_kind="data_source",
            request_func=request,
            synced_at="2026-09-11T10:00:00+00:00",
        )

        self.assertEqual(result["created"], 1)
        self.assertEqual(result["updated"], 1)
        self.assertEqual(result["skipped_paused"], 1)
        writes = [item for item in calls if item[0] in {"POST", "PATCH"} and not item[1].endswith("/query")]
        self.assertEqual(len(writes), 2)
        for _, _, payload, _ in writes:
            properties = payload["properties"]
            self.assertNotIn("Ads thủ", properties)
            self.assertNotIn("Trạng thái công việc", properties)

    def test_notion_sync_requires_campaign_id_property_before_writing(self):
        calls = []

        def request(method, path, payload=None, notion_version=None):
            calls.append((method, path))
            return {"properties": {"Campaign": {"type": "title"}}}

        with self.assertRaisesRegex(CampaignTrackingValidationError, "Campaign ID"):
            sync_campaigns_to_notion(
                {"account_id": "act_1", "campaigns": []},
                source_id="source-1",
                source_kind="data_source",
                request_func=request,
            )
        self.assertEqual(calls, [("GET", "/data_sources/source-1")])

    def test_campaign_notion_config_prefers_campaign_database_inside_summary_page(self):
        with patch.dict(os.environ, {
            "NOTION_DATA_SOURCE_ID": "legacy-drafts",
            "NOTION_CAMPAIGN_SUMMARY_PAGE_ID": "campaign-summary",
            "NOTION_CAMPAIGN_DATA_SOURCE_ID": "campaign-source",
            "PLANNER_PUBLIC_BASE_URL": "https://ads.example.vn/",
        }, clear=True):
            config = campaign_notion_config()
        self.assertEqual(config["source_id"], "campaign-source")
        self.assertEqual(config["source_kind"], "data_source")
        self.assertEqual(config["tool_base_url"], "https://ads.example.vn")

    def test_campaign_database_template_only_keeps_human_dispatch_columns(self):
        schema = campaign_tracking_database_schema()

        self.assertEqual(
            set(schema),
            {"Campaign", "Ads thủ", "Campaign ID Meta", "Mở phiếu"},
        )
        self.assertEqual(schema["Campaign"]["title"], {})
        self.assertEqual(schema["Ads thủ"]["people"], {})
        self.assertEqual(schema["Campaign ID Meta"]["rich_text"], {})
        self.assertEqual(schema["Mở phiếu"]["url"], {})

    def test_marking_linked_work_item_done_queues_notion_and_updates_campaign_status(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store_path = Path(temp_dir) / "campaign-work-items.json"
            review_id = "6" * 32
            key = f"{review_id}:1"
            register_review_work_items(
                {
                    "id": review_id,
                    "tree": [{
                        "code": "ENG_BASE",
                        "name": "Chiến dịch tin nhắn",
                        "adsets": [{
                            "position": 1,
                            "code": "ENG_MESSAGE_CONVERSATIONS",
                            "name": "Tin nhắn",
                            "pages": [],
                            "ads": [{"link": "https://facebook.com/p/1"}],
                        }],
                    }],
                },
                store_path,
            )
            store = json.loads(store_path.read_text(encoding="utf-8"))
            store["work_items"][0]["meta_campaign_id"] = "123456"
            store["work_items"][0]["work_status"] = "TRACKING"
            store["outbox"][0]["status"] = "DONE"
            store_path.write_text(json.dumps(store, ensure_ascii=False), encoding="utf-8")

            result = update_work_item_status(key, "DONE", store_path)
            listed = list_campaign_work_items(store_path, review_id=review_id)
            notion_rows = aggregate_work_items_for_notion(listed["work_items"])

            self.assertEqual(result["work_item"]["work_status"], "DONE")
            self.assertEqual(listed["summary"]["completed"], 1)
            self.assertEqual(listed["summary"]["notion_pending"], 1)
            self.assertEqual(notion_rows[0]["work_status_label"], "Đã xong")

    def test_work_item_cannot_be_done_before_campaign_is_attached(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store_path = Path(temp_dir) / "campaign-work-items.json"
            review_id = "5" * 32
            key = f"{review_id}:1"
            register_review_work_items(
                {
                    "id": review_id,
                    "tree": [{
                        "code": "ENG_BASE",
                        "name": "Tương tác",
                        "adsets": [{"position": 1, "code": "ENG_POST_COLD", "name": "Bài viết", "ads": []}],
                    }],
                },
                store_path,
            )

            with self.assertRaisesRegex(CampaignTrackingValidationError, "gắn Campaign"):
                update_work_item_status(key, "DONE", store_path)

    def test_create_campaign_database_uses_parent_page_and_returns_safe_ids(self):
        calls = []

        def request(method, path, payload=None, notion_version=None):
            calls.append((method, path, payload, notion_version))
            return {
                "id": "database-id",
                "url": "https://notion.so/database-id",
                "data_sources": [{"id": "data-source-id", "name": "Quản lý Campaign"}],
            }

        result = create_campaign_tracking_database(
            "parent-page-id",
            request_func=request,
            inline=True,
        )

        self.assertEqual(result["database_id"], "database-id")
        self.assertEqual(result["data_source_id"], "data-source-id")
        self.assertEqual(calls[0][0:2], ("POST", "/databases"))
        self.assertEqual(calls[0][2]["parent"], {"type": "page_id", "page_id": "parent-page-id"})
        self.assertEqual(calls[0][2]["title"][0]["text"]["content"], "Quản lý Campaign")
        self.assertTrue(calls[0][2]["is_inline"])
        self.assertEqual(
            set(calls[0][2]["properties"]),
            {"Campaign", "Ads thủ", "Campaign ID Meta", "Mở phiếu"},
        )

    def test_create_campaign_summary_page_creates_one_plain_page(self):
        calls = []

        def request(method, path, payload=None, notion_version=None):
            calls.append((method, path, payload, notion_version))
            return {"id": "summary-id", "url": "https://notion.so/summary-id"}

        result = create_campaign_tracking_summary_page("parent-page", request_func=request)

        self.assertEqual(result, {"page_id": "summary-id", "url": "https://notion.so/summary-id"})
        self.assertEqual(calls[0][0:2], ("POST", "/pages"))
        self.assertEqual(calls[0][2]["parent"], {"type": "page_id", "page_id": "parent-page"})
        self.assertEqual(
            calls[0][2]["properties"]["title"]["title"][0]["text"]["content"],
            "Tổng hợp Campaign Ads",
        )

    def test_setup_resolves_database_id_to_its_parent_page(self):
        calls = []

        def request(method, path, payload=None, notion_version=None):
            calls.append((method, path))
            if path == "/pages/database-id":
                raise RuntimeError("Notion API lỗi 400: object is a database")
            if path == "/databases/database-id":
                return {"parent": {"type": "page_id", "page_id": "parent-page-id"}}
            raise AssertionError((method, path))

        result = resolve_notion_parent_page_id("database-id", request_func=request)

        self.assertEqual(result, "parent-page-id")
        self.assertEqual(calls, [("GET", "/pages/database-id"), ("GET", "/databases/database-id")])

    def test_review_registration_creates_one_durable_work_item_per_flow(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store_path = Path(temp_dir) / "campaign-work-items.json"
            review = {
                "id": "r" * 32,
                "submitted_at": "2026-09-14T08:00:00+00:00",
                "tree": [{
                    "code": "ENG_BASE",
                    "name": "Tương tác",
                    "adsets": [
                        {
                            "position": 1,
                            "code": "ENG_VIDEO_COLD",
                            "name": "Video lạnh",
                            "pages": [{"page_id": "520", "page_name": "Page A"}],
                            "ads": [{"source_type": "notion_view", "link": "https://app.notion.com/p/abc"}],
                        },
                        {
                            "position": 2,
                            "code": "ENG_MESSAGE_CONVERSATIONS",
                            "name": "Tin nhắn ấm",
                            "pages": [{"page_id": "492", "page_name": "Page B"}],
                            "ads": [{"source_type": "facebook_post", "link": "https://facebook.com/p/2"}],
                        },
                    ],
                }],
            }

            first = register_review_work_items(review, store_path)
            second = register_review_work_items(review, store_path)
            listed = list_campaign_work_items(store_path, review_id=review["id"])

            self.assertEqual(first["created"], 2)
            self.assertEqual(second["created"], 0)
            self.assertEqual(listed["summary"]["total"], 2)
            self.assertEqual(listed["summary"]["awaiting_campaign"], 2)
            notion_item = next(item for item in listed["work_items"] if item["flow_position"] == 1)
            self.assertEqual(notion_item["source_urls"], ["https://app.notion.com/p/abc"])
            raw = store_path.read_text(encoding="utf-8")
            self.assertIn('"outbox"', raw)
            self.assertNotIn("secret", raw)

    def test_delete_unlinked_work_item_removes_outbox_and_prevents_recreation(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store_path = Path(temp_dir) / "campaign-work-items.json"
            review = {
                "id": "d" * 32,
                "tree": [{"code": "ENG_BASE", "name": "Tương tác", "adsets": [
                    {"position": 1, "code": "ENG_VIDEO_COLD", "name": "Video lạnh", "ads": []},
                    {"position": 2, "code": "ENG_EVENT_RESPONSES", "name": "Khách ấm", "ads": []},
                ]}],
            }
            register_review_work_items(review, store_path)
            key = f"{review['id']}:1"

            deleted = delete_campaign_work_item(key, store_path)
            register_review_work_items(review, store_path)
            listed = list_campaign_work_items(store_path, review_id=review["id"])
            registry = json.loads(store_path.read_text(encoding="utf-8"))

            self.assertEqual(deleted["work_item"]["key"], key)
            self.assertEqual([item["flow_position"] for item in listed["work_items"]], [2])
            self.assertNotIn(key, {item.get("work_item_key") for item in registry["outbox"]})
            self.assertIn(key, registry["deleted_work_item_keys"])

    def test_linked_work_item_cannot_be_deleted(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store_path = Path(temp_dir) / "campaign-work-items.json"
            key = "e" * 32 + ":1"
            store_path.write_text(
                json.dumps({
                    "version": 1,
                    "work_items": [{"key": key, "meta_campaign_id": "123456"}],
                    "outbox": [],
                }),
                encoding="utf-8",
            )

            with self.assertRaisesRegex(CampaignTrackingValidationError, "đã gắn Campaign Meta"):
                delete_campaign_work_item(key, store_path)

    def test_attach_campaign_is_get_only_and_keeps_mismatch_as_visible_warning(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store_path = Path(temp_dir) / "campaign-work-items.json"
            review = {
                "id": "a" * 32,
                "tree": [{"code": "ENG_BASE", "name": "Tương tác", "adsets": [{
                    "position": 1,
                    "code": "ENG_MESSAGE_CONVERSATIONS",
                    "name": "Tin nhắn",
                    "pages": [{"page_id": "520", "page_name": "Page A"}],
                    "ads": [{"source_type": "notion_view", "link": "https://app.notion.com/p/abc"}],
                }]}],
            }
            register_review_work_items(review, store_path)

            class Client:
                def __init__(self):
                    self.calls = []

                def get(self, path, **params):
                    self.calls.append((path, params))
                    if path.endswith("/ads"):
                        return {"data": [{"creative": {"actor_id": "999"}}]}
                    return {
                        "id": "123456",
                        "name": "Campaign Meta",
                        "account_id": "999",
                        "status": "PAUSED",
                        "effective_status": "PAUSED",
                        "objective": "OUTCOME_LEADS",
                        "insights": {"data": [{
                            "spend": "125000",
                            "clicks": "30",
                            "actions": [
                                {"action_type": "lead", "value": "4"},
                                {
                                    "action_type": "onsite_conversion.messaging_conversation_started_7d",
                                    "value": "7",
                                },
                            ],
                        }]},
                    }

            client = Client()
            result = attach_meta_campaign(
                f"{'a' * 32}:1",
                "123456",
                self.config(),
                store_path=store_path,
                client=client,
            )

            self.assertEqual([call[0] for call in client.calls], ["123456", "123456/ads"])
            self.assertEqual(result["work_item"]["meta_campaign_id"], "123456")
            warning_codes = {item["code"] for item in result["warnings"]}
            self.assertIn("META_ACCOUNT_MISMATCH", warning_codes)
            self.assertIn("META_PAGE_MISMATCH", warning_codes)
            self.assertIn("META_OBJECTIVE_MISMATCH", warning_codes)
            self.assertEqual(result["work_item"]["spend"], 125000.0)
            self.assertEqual(result["work_item"]["result_summary"], "Cuộc trò chuyện: 7")

    def test_notion_failure_keeps_outbox_pending_for_retry(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store_path = Path(temp_dir) / "campaign-work-items.json"
            review = {
                "id": "b" * 32,
                "tree": [{"code": "ENG_BASE", "name": "Tương tác", "adsets": [{
                    "position": 1, "code": "ENG_VIDEO_COLD", "name": "Video lạnh", "pages": [], "ads": []
                }]}],
            }
            register_review_work_items(review, store_path)

            def broken_request(*_args, **_kwargs):
                raise RuntimeError("Notion tạm thời không phản hồi")

            result = sync_pending_work_items_to_notion(
                store_path,
                source_id="source-1",
                source_kind="data_source",
                request_func=broken_request,
            )
            listed = list_campaign_work_items(store_path)

            self.assertFalse(result["ok"])
            self.assertEqual(result["pending"], 1)
            self.assertEqual(listed["summary"]["notion_pending"], 1)
            self.assertIn("không phản hồi", listed["work_items"][0]["notion_sync_error"])

    def test_manual_notion_send_requeues_the_selected_work_item(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store_path = Path(temp_dir) / "campaign-work-items.json"
            review_id = "d" * 32
            key = f"{review_id}:1"
            register_review_work_items(
                {
                    "id": review_id,
                    "tree": [{
                        "code": "ENG_BASE",
                        "name": "Tương tác",
                        "adsets": [{
                            "position": 1,
                            "code": "ENG_VIDEO_COLD",
                            "name": "Video lạnh",
                            "pages": [],
                            "ads": [],
                        }],
                    }],
                },
                store_path,
            )
            store = json.loads(store_path.read_text(encoding="utf-8"))
            store["work_items"][0]["notion_sync_status"] = "SYNCED"
            store["outbox"][0]["status"] = "DONE"
            store_path.write_text(json.dumps(store, ensure_ascii=False), encoding="utf-8")

            queued = queue_work_item_notion_sync(key, store_path)
            listed = list_campaign_work_items(store_path, review_id=review_id)

            self.assertEqual(queued["work_item"]["key"], key)
            self.assertEqual(queued["work_item"]["notion_sync_status"], "PENDING")
            self.assertEqual(listed["summary"]["notion_pending"], 1)
            self.assertEqual(listed["work_items"][0]["notion_sync_error"], "")

    def test_database_migration_requeues_every_existing_work_item(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store_path = Path(temp_dir) / "campaign-work-items.json"
            review_id = "b" * 32
            register_review_work_items(
                {
                    "id": review_id,
                    "tree": [{
                        "code": "ENG_BASE",
                        "name": "Tương tác",
                        "adsets": [
                            {"position": 1, "code": "ENG_VIDEO_COLD", "name": "Lạnh", "pages": [], "ads": []},
                            {"position": 2, "code": "ENG_EVENT_RESPONSES", "name": "Ấm", "pages": [], "ads": []},
                        ],
                    }],
                },
                store_path,
            )
            store = json.loads(store_path.read_text(encoding="utf-8"))
            for item in store["work_items"]:
                item["notion_sync_status"] = "SYNCED"
            for event in store["outbox"]:
                event["status"] = "DONE"
            store_path.write_text(json.dumps(store, ensure_ascii=False), encoding="utf-8")

            result = queue_all_work_items_notion_sync(store_path)
            listed = list_campaign_work_items(store_path)

            self.assertEqual(result["queued"], 2)
            self.assertEqual(listed["summary"]["notion_pending"], 2)
            self.assertEqual(
                {item["notion_sync_status"] for item in listed["work_items"]},
                {"PENDING"},
            )

    def test_notion_rows_group_one_review_campaign_and_count_all_ads(self):
        review_id = "e" * 32
        rows = aggregate_work_items_for_notion(
            [
                {
                    "key": f"{review_id}:1",
                    "review_id": review_id,
                    "campaign_code": "ENG_BASE",
                    "campaign_brief_name": "Chiến dịch tin nhắn tháng 9",
                    "adset_code": "ENG_MESSAGE_CONVERSATIONS",
                    "adset_name": "Tin nhắn tệp ấm",
                    "conversion_location": "MESSAGING_APPS",
                    "performance_goal": "CONVERSATIONS",
                    "ads_count": 12,
                    "flow_position": 1,
                    "flow_label": "Flow 1",
                    "funnel_stage_label": "Phễu giữa",
                    "page_label": "Khải Hoàn Skincare",
                    "source_url": "https://app.notion.com/p/noi-dung",
                }
            ],
            tool_base_url="https://ads.khaihoan.vn",
        )

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["key"], f"plan:{review_id}:campaign:ENG_BASE")
        self.assertEqual(rows[0]["ads_count"], 12)
        self.assertEqual(rows[0]["adsets_count"], 1)
        self.assertIn("Tin nhắn", rows[0]["characteristic"])
        self.assertEqual(
            rows[0]["tool_url"],
            f"https://ads.khaihoan.vn/?view=reviews&review_id={review_id}",
        )

    def test_notion_rows_create_one_row_for_each_campaign_in_same_review(self):
        review_id = "f" * 32
        rows = aggregate_work_items_for_notion(
            [
                {
                    "key": f"{review_id}:1",
                    "review_id": review_id,
                    "campaign_code": "ENG_BASE",
                    "campaign_brief_name": "Tương tác",
                    "adset_code": "ENG_POST_COLD",
                    "ads_count": 4,
                },
                {
                    "key": f"{review_id}:2",
                    "review_id": review_id,
                    "campaign_code": "LEADS_BASE",
                    "campaign_brief_name": "Khách hàng tiềm năng",
                    "adset_code": "LEAD_MESSENGER",
                    "ads_count": 2,
                },
            ]
        )

        self.assertEqual(len(rows), 2)
        self.assertEqual({row["campaign_code"] for row in rows}, {"ENG_BASE", "LEADS_BASE"})

    def test_notion_summary_uses_one_page_and_one_table_for_many_campaigns(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store_path = Path(temp_dir) / "campaign-work-items.json"
            review_id = "8" * 32
            register_review_work_items(
                {
                    "id": review_id,
                    "tree": [
                        {
                            "code": "ENG_BASE",
                            "name": "Chiến dịch tin nhắn",
                            "adsets": [{
                                "position": 1,
                                "code": "ENG_MESSAGE_CONVERSATIONS",
                                "name": "Tin nhắn khách ấm",
                                "conversion_location": "MESSAGING_APPS",
                                "performance_goal": "CONVERSATIONS",
                                "pages": [{"page_id": "520", "page_name": "Khải Hoàn Skincare"}],
                                "ads": [
                                    {"source_type": "facebook_post", "link": f"https://facebook.com/p/{index}"}
                                    for index in range(12)
                                ],
                            }],
                        },
                        {
                            "code": "LEADS_BASE",
                            "name": "Khách hàng tiềm năng",
                            "adsets": [{
                                "position": 2,
                                "code": "LEAD_MESSENGER",
                                "name": "Lead Messenger",
                                "conversion_location": "MESSAGING_APPS",
                                "pages": [{"page_id": "492", "page_name": "Page B"}],
                                "ads": [{"source_type": "notion_view", "link": "https://notion.so/content"}],
                            }],
                        },
                    ],
                },
                store_path,
            )
            calls = []

            def request(method, path, payload=None, notion_version=None):
                calls.append((method, path, payload, notion_version))
                if method == "GET" and path == "/pages/summary-page":
                    return {"id": "summary-page", "url": "https://notion.so/summary-page"}
                if method == "GET" and path == "/blocks/summary-page/children":
                    return {"results": [], "has_more": False}
                if method == "PATCH" and path == "/blocks/summary-page/children":
                    return {"results": [{"id": "summary-table", "type": "table"}]}
                raise AssertionError((method, path, payload, notion_version))

            with patch.dict(os.environ, {"PLANNER_PUBLIC_BASE_URL": "https://ads.example.vn"}):
                result = sync_pending_work_items_to_notion(
                    store_path,
                    source_id="summary-page",
                    source_kind="page",
                    request_func=request,
                )

            self.assertTrue(result["ok"])
            self.assertEqual(result["summary_page_id"], "summary-page")
            self.assertEqual(result["campaigns"], 2)
            self.assertFalse(any(method == "POST" and path == "/pages" for method, path, *_ in calls))
            table_write = next(
                payload for method, path, payload, _ in calls
                if method == "PATCH" and path == "/blocks/summary-page/children"
            )
            tables = [child for child in table_write["children"] if child.get("type") == "table"]
            self.assertEqual(len(tables), 1)
            table_rows = tables[0]["table"]["children"]
            self.assertEqual(len(table_rows), 3)
            rendered = json.dumps(table_rows, ensure_ascii=False)
            self.assertIn("Chiến dịch tin nhắn", rendered)
            self.assertIn("12", rendered)
            self.assertIn("Tin nhắn", rendered)
            self.assertIn("Khải Hoàn Skincare", rendered)
            self.assertIn(f"review_id={review_id}", rendered)

    def test_resending_summary_replaces_table_on_same_page_without_new_pages(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store_path = Path(temp_dir) / "campaign-work-items.json"
            review_id = "7" * 32
            register_review_work_items(
                {
                    "id": review_id,
                    "tree": [{
                        "code": "ENG_BASE",
                        "name": "Chiến dịch tin nhắn",
                        "adsets": [{
                            "position": 1,
                            "code": "ENG_MESSAGE_CONVERSATIONS",
                            "name": "Tin nhắn",
                            "pages": [{"page_id": "520", "page_name": "Khải Hoàn Skincare"}],
                            "ads": [{"source_type": "facebook_post", "link": "https://facebook.com/p/1"}],
                        }],
                    }],
                },
                store_path,
            )
            calls = []
            table_exists = False

            def header_row():
                return {
                    "id": "header-row",
                    "type": "table_row",
                    "table_row": {
                        "cells": [
                            [{"plain_text": value}]
                            for value in ("Campaign", "Số quảng cáo", "Đặc điểm", "Page", "Trạng thái", "Mở kế hoạch")
                        ]
                    },
                }

            def request(method, path, payload=None, notion_version=None):
                nonlocal table_exists
                calls.append((method, path, payload, notion_version))
                if method == "GET" and path == "/pages/summary-page":
                    return {"id": "summary-page", "url": "https://notion.so/summary-page"}
                if method == "GET" and path == "/blocks/summary-page/children":
                    return {
                        "results": ([{"id": "summary-table", "type": "table"}] if table_exists else []),
                        "has_more": False,
                    }
                if method == "GET" and path == "/blocks/summary-table/children":
                    return {"results": [header_row()], "has_more": False}
                if method == "PATCH" and path == "/blocks/summary-table":
                    self.assertEqual(payload, {"archived": True})
                    table_exists = False
                    return {"id": "summary-table", "archived": True}
                if method == "PATCH" and path == "/blocks/summary-page/children":
                    table_exists = True
                    return {"results": [{"id": "summary-table", "type": "table"}]}
                raise AssertionError((method, path, payload, notion_version))

            with patch.dict(os.environ, {"PLANNER_PUBLIC_BASE_URL": "https://ads.example.vn"}):
                first = sync_pending_work_items_to_notion(
                    store_path,
                    source_id="summary-page",
                    source_kind="page",
                    request_func=request,
                )
                queue_work_item_notion_sync(f"{review_id}:1", store_path)
                second = sync_pending_work_items_to_notion(
                    store_path,
                    source_id="summary-page",
                    source_kind="page",
                    request_func=request,
                )

            listed = list_campaign_work_items(store_path, review_id=review_id)
            self.assertEqual((first["created"], first["updated"]), (1, 0))
            self.assertEqual((second["created"], second["updated"]), (0, 1))
            self.assertFalse(any(method == "POST" and path == "/pages" for method, path, *_ in calls))
            self.assertEqual(listed["work_items"][0]["notion_page_id"], "summary-page")
            self.assertEqual(listed["work_items"][0]["notion_url"], "https://notion.so/summary-page")

    def test_resending_any_flow_updates_the_same_campaign_row(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store_path = Path(temp_dir) / "campaign-work-items.json"
            review_id = "9" * 32
            review = {
                "id": review_id,
                "tree": [{
                    "code": "ENG_BASE",
                    "name": "Chiến dịch tin nhắn",
                    "adsets": [{
                        "position": 1,
                        "code": "ENG_MESSAGE_CONVERSATIONS",
                        "name": "Tin nhắn khách ấm",
                        "conversion_location": "MESSAGING_APPS",
                        "performance_goal": "CONVERSATIONS",
                        "pages": [{"page_id": "520", "page_name": "Khải Hoàn Skincare"}],
                        "ads": [
                            {"source_type": "facebook_post", "link": f"https://facebook.com/p/{index}"}
                            for index in range(12)
                        ],
                    }],
                }],
            }
            register_review_work_items(review, store_path)
            page = {"id": "campaign-row", "url": "https://notion.so/campaign-row"}
            stored_page = None
            writes = []
            schema = {
                name: {"type": next(iter(definition)), **definition}
                for name, definition in campaign_tracking_database_schema().items()
            }

            def request(method, path, payload=None, notion_version=None):
                nonlocal stored_page
                if method == "GET" and path == "/data_sources/source-1":
                    return {"properties": schema}
                if method == "POST" and path == "/data_sources/source-1/query":
                    return {"results": [stored_page] if stored_page else [], "has_more": False}
                if method == "POST" and path == "/pages":
                    writes.append((method, path, payload))
                    response_properties = dict(payload["properties"])
                    stored_page = {
                        **page,
                        "properties": response_properties,
                    }
                    return page
                if method == "PATCH" and path == "/pages/campaign-row":
                    writes.append((method, path, payload))
                    stored_page["properties"].update(payload["properties"])
                    return page
                raise AssertionError((method, path, payload, notion_version))

            with patch.dict(os.environ, {
                "NOTION_ADS_OPERATOR_USER_ID": "notion-user-1",
                "PLANNER_PUBLIC_BASE_URL": "https://ads.example.vn",
            }):
                first = sync_pending_work_items_to_notion(
                    store_path,
                    source_id="source-1",
                    source_kind="data_source",
                    request_func=request,
                )
                queue_work_item_notion_sync(f"{review_id}:1", store_path)
                second = sync_pending_work_items_to_notion(
                    store_path,
                    source_id="source-1",
                    source_kind="data_source",
                    request_func=request,
                )

            self.assertEqual((first["created"], first["updated"]), (1, 0))
            self.assertEqual((second["created"], second["updated"]), (0, 1))
            self.assertEqual([method for method, _, _ in writes], ["POST", "PATCH"])
            self.assertEqual(
                writes[0][2]["properties"]["Ads thủ"]["people"],
                [{"object": "user", "id": "notion-user-1"}],
            )
            self.assertNotIn("Ads thủ", writes[1][2]["properties"])
            self.assertEqual(
                set(writes[0][2]["properties"]),
                {"Campaign", "Ads thủ", "Mở phiếu"},
            )
            self.assertEqual(
                set(writes[1][2]["properties"]),
                {"Campaign", "Mở phiếu"},
            )

    def test_notion_success_upgrades_schema_upserts_rows_and_marks_outbox_done(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store_path = Path(temp_dir) / "campaign-work-items.json"
            review_id = "c" * 32
            review = {
                "id": review_id,
                "tree": [{"code": "ENG_BASE", "name": "Tương tác", "adsets": [
                    {
                        "position": 1,
                        "code": "ENG_VIDEO_COLD",
                        "name": "Video lạnh",
                        "pages": [{"page_id": "520", "page_name": "Page A"}],
                        "ads": [{"source_type": "notion_view", "link": "https://app.notion.com/p/abc"}],
                    },
                    {
                        "position": 2,
                        "code": "ENG_MESSAGE_CONVERSATIONS",
                        "name": "Tin nhắn ấm",
                        "pages": [{"page_id": "520", "page_name": "Page A"}],
                        "ads": [{"source_type": "facebook_post", "link": "https://facebook.com/p/2"}],
                    },
                ]}],
            }
            register_review_work_items(review, store_path)

            calls = []
            schema = {
                "Campaign": {"type": "title", "title": {}},
                "Ads thủ": {"type": "people", "people": {}},
                "Mã công việc": {"type": "rich_text", "rich_text": {}},
                "Số quảng cáo": {"type": "number", "number": {}},
                "Trạng thái công việc": {"type": "select", "select": {}},
                "Ghi chú": {"type": "rich_text", "rich_text": {}},
            }
            existing_key = f"plan:{review_id}:campaign:ENG_BASE"
            existing_page = {
                "id": "page-existing",
                "url": "https://notion.so/page-existing",
                "properties": {
                    "Mã công việc": {
                        "type": "rich_text",
                        "rich_text": [{"plain_text": existing_key}],
                    },
                    "Ads thủ": {
                        "type": "rich_text",
                        "rich_text": [{"plain_text": "Lan"}],
                    },
                },
            }

            def request(method, path, payload=None, notion_version=None):
                calls.append((method, path, payload, notion_version))
                if method == "GET" and path == "/data_sources/source-1":
                    return {"properties": schema}
                if method == "PATCH" and path == "/data_sources/source-1":
                    for name, definition in payload["properties"].items():
                        if definition is None:
                            schema.pop(name, None)
                            continue
                        property_type = next(iter(definition))
                        schema[name] = {"type": property_type, **definition}
                    return {"properties": schema}
                if method == "POST" and path == "/data_sources/source-1/query":
                    return {"results": [existing_page], "has_more": False, "next_cursor": None}
                if method == "PATCH" and path == "/pages/page-existing":
                    return {"id": "page-existing", "url": "https://notion.so/page-existing"}
                if method == "POST" and path == "/pages":
                    return {"id": "page-new", "url": "https://notion.so/page-new"}
                raise AssertionError((method, path, payload))

            with patch.dict(os.environ, {"PLANNER_PUBLIC_BASE_URL": "https://ads.example.vn"}):
                result = sync_pending_work_items_to_notion(
                    store_path,
                    source_id="source-1",
                    source_kind="data_source",
                    request_func=request,
                )
            listed = list_campaign_work_items(store_path)
            raw_store = json.loads(store_path.read_text(encoding="utf-8"))

            self.assertTrue(result["ok"])
            self.assertEqual((result["created"], result["updated"], result["pending"]), (0, 1, 0))
            self.assertEqual({item["notion_sync_status"] for item in listed["work_items"]}, {"SYNCED"})
            self.assertTrue(all(event["status"] == "DONE" for event in raw_store["outbox"]))

            schema_patch = next(
                payload for method, path, payload, _ in calls
                if method == "PATCH" and path == "/data_sources/source-1"
            )
            self.assertIn("Campaign ID Meta", schema_patch["properties"])
            self.assertIn("Mở phiếu", schema_patch["properties"])
            self.assertIsNone(schema_patch["properties"]["Mã công việc"])
            self.assertIsNone(schema_patch["properties"]["Số quảng cáo"])
            self.assertNotIn("Ads thủ", schema_patch["properties"])
            self.assertIsNone(schema_patch["properties"]["Trạng thái công việc"])
            self.assertIsNone(schema_patch["properties"]["Ghi chú"])
            self.assertEqual(
                set(schema),
                {"Campaign", "Ads thủ", "Campaign ID Meta", "Mở phiếu"},
            )

            page_writes = [
                payload for method, path, payload, _ in calls
                if (method, path) in {("PATCH", "/pages/page-existing"), ("POST", "/pages")}
            ]
            self.assertEqual(len(page_writes), 1)
            for payload in page_writes:
                properties = payload["properties"]
                self.assertNotIn("Ads thủ", properties)
                self.assertEqual(set(properties), {"Campaign", "Mở phiếu"})


if __name__ == "__main__":
    unittest.main()
