import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import web_app
from ads_core.chatgpt_package_service import ChatGptPackageArtifact
from ads_core.meta_service import MetaValidationError
from ads_core.notion_source_inbox_service import receive_notion_sources


class WebApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory()
        cls.previous_web_env_path = web_app.ENV_PATH
        web_app.ENV_PATH = Path(cls.temp_dir.name) / ".env"
        cls.previous_review_store = os.environ.get("PLANNER_REVIEW_STORE")
        cls.previous_live_context_store = os.environ.get("PLANNER_LIVE_CONTEXT_STORE")
        cls.previous_meta_dry_run = os.environ.get("PLANNER_META_DRY_RUN_ON_SUBMIT")
        cls.previous_meta_runtime_credential = os.environ.get("META_RUNTIME_CREDENTIAL_PATH")
        cls.previous_campaign_tracking_store = os.environ.get("CAMPAIGN_TRACKING_STORE")
        cls.previous_campaign_notion_summary = os.environ.get("NOTION_CAMPAIGN_SUMMARY_PAGE_ID")
        cls.previous_campaign_notion_source = os.environ.get("NOTION_CAMPAIGN_DATA_SOURCE_ID")
        cls.previous_campaign_notion_database = os.environ.get("NOTION_CAMPAIGN_DATABASE_ID")
        cls.previous_notion_source_inbox = os.environ.get("NOTION_SOURCE_INBOX_PATH")
        os.environ["PLANNER_REVIEW_STORE"] = os.path.join(cls.temp_dir.name, "reviews.json")
        os.environ["PLANNER_LIVE_CONTEXT_STORE"] = os.path.join(cls.temp_dir.name, "planner_live_context.json")
        os.environ["PLANNER_META_DRY_RUN_ON_SUBMIT"] = "0"
        os.environ["META_RUNTIME_CREDENTIAL_PATH"] = os.path.join(cls.temp_dir.name, "meta-runtime.json")
        os.environ["CAMPAIGN_TRACKING_STORE"] = os.path.join(cls.temp_dir.name, "campaign-work-items.json")
        os.environ["NOTION_CAMPAIGN_SUMMARY_PAGE_ID"] = ""
        os.environ["NOTION_CAMPAIGN_DATA_SOURCE_ID"] = ""
        os.environ["NOTION_CAMPAIGN_DATABASE_ID"] = ""
        os.environ["NOTION_SOURCE_INBOX_PATH"] = os.path.join(cls.temp_dir.name, "notion-source-inbox.json")
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), web_app.ApiHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)
        web_app.ENV_PATH = cls.previous_web_env_path
        if cls.previous_review_store is None:
            os.environ.pop("PLANNER_REVIEW_STORE", None)
        else:
            os.environ["PLANNER_REVIEW_STORE"] = cls.previous_review_store
        if cls.previous_live_context_store is None:
            os.environ.pop("PLANNER_LIVE_CONTEXT_STORE", None)
        else:
            os.environ["PLANNER_LIVE_CONTEXT_STORE"] = cls.previous_live_context_store
        if cls.previous_meta_dry_run is None:
            os.environ.pop("PLANNER_META_DRY_RUN_ON_SUBMIT", None)
        else:
            os.environ["PLANNER_META_DRY_RUN_ON_SUBMIT"] = cls.previous_meta_dry_run
        if cls.previous_meta_runtime_credential is None:
            os.environ.pop("META_RUNTIME_CREDENTIAL_PATH", None)
        else:
            os.environ["META_RUNTIME_CREDENTIAL_PATH"] = cls.previous_meta_runtime_credential
        if cls.previous_campaign_tracking_store is None:
            os.environ.pop("CAMPAIGN_TRACKING_STORE", None)
        else:
            os.environ["CAMPAIGN_TRACKING_STORE"] = cls.previous_campaign_tracking_store
        if cls.previous_campaign_notion_source is None:
            os.environ.pop("NOTION_CAMPAIGN_DATA_SOURCE_ID", None)
        else:
            os.environ["NOTION_CAMPAIGN_DATA_SOURCE_ID"] = cls.previous_campaign_notion_source
        if cls.previous_campaign_notion_summary is None:
            os.environ.pop("NOTION_CAMPAIGN_SUMMARY_PAGE_ID", None)
        else:
            os.environ["NOTION_CAMPAIGN_SUMMARY_PAGE_ID"] = cls.previous_campaign_notion_summary
        if cls.previous_campaign_notion_database is None:
            os.environ.pop("NOTION_CAMPAIGN_DATABASE_ID", None)
        else:
            os.environ["NOTION_CAMPAIGN_DATABASE_ID"] = cls.previous_campaign_notion_database
        if cls.previous_notion_source_inbox is None:
            os.environ.pop("NOTION_SOURCE_INBOX_PATH", None)
        else:
            os.environ["NOTION_SOURCE_INBOX_PATH"] = cls.previous_notion_source_inbox
        cls.temp_dir.cleanup()

    def request(self, path, payload=None, method=None, headers=None):
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            self.base_url + path,
            data=data,
            method=method or ("GET" if payload is None else "POST"),
            headers={"Content-Type": "application/json", **(headers or {})},
        )
        try:
            with urllib.request.urlopen(request, timeout=3) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                return exc.code, json.loads(exc.read().decode("utf-8"))
            finally:
                exc.close()

    def approver_session(self):
        request = urllib.request.Request(
            self.base_url + "/api/auth/me",
            method="GET",
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=3) as response:
            result = json.loads(response.read().decode("utf-8"))
            cookie = response.headers["Set-Cookie"].split(";", 1)[0]
        return cookie, result["csrf_token"]

    def test_meta_error_payload_keeps_safe_vietnamese_diagnostics(self):
        error = web_app.MetaApiError(
            "[META_SOCKET_BLOCKED] Python bị Windows chặn kết nối HTTPS tới Meta.",
            category="META_SOCKET_BLOCKED",
            user_action="Cho phép Python truy cập graph.facebook.com qua TCP 443 rồi bấm Kiểm tra lại.",
            retryable=True,
        )

        payload = web_app._meta_api_error_payload(error)

        self.assertEqual(payload["error_code"], "META_SOCKET_BLOCKED")
        self.assertTrue(payload["retryable"])
        self.assertIn("TCP 443", payload["user_action"])
        self.assertNotIn("access_token", json.dumps(payload).lower())

    def test_notion_source_inbox_endpoint_returns_sources_received_from_mcp_store(self):
        received = receive_notion_sources(
            [{
                "url": "https://app.notion.com/p/nguon-tang-2-api",
                "name": "Nguồn tầng 2",
                "page_name": "Khải Hoàn Skincare",
                "funnel_stage": "warm",
                "items": [
                    {"url": "https://app.notion.com/p/article-one-api", "name": "Article one"},
                    {"url": "https://app.notion.com/p/article-two-api", "name": "Article two"},
                ],
            }],
            requested_by="ChatGPT MCP",
        )

        status, result = self.request("/api/planner/notion-sources")

        self.assertEqual(status, 200)
        self.assertTrue(result["ok"])
        self.assertEqual(result["sources"], received["sources"])
        self.assertEqual(result["summary"]["total"], 1)
        self.assertEqual(
            [item["name"] for item in result["sources"][0]["items"]],
            ["Article one", "Article two"],
        )

    def test_web_server_class_rejects_a_second_listener_on_same_port(self):
        first = web_app.ExclusiveThreadingHTTPServer(("127.0.0.1", 0), web_app.ApiHandler)
        try:
            with self.assertRaises(OSError):
                second = web_app.ExclusiveThreadingHTTPServer(
                    ("127.0.0.1", first.server_port),
                    web_app.ApiHandler,
                )
                second.server_close()
        finally:
            first.server_close()

    def test_auth_me_creates_internal_approver_session_without_credentials(self):
        request = urllib.request.Request(self.base_url + "/api/auth/me", method="GET")
        with urllib.request.urlopen(request, timeout=3) as response:
            result = json.loads(response.read().decode("utf-8"))
            cookie = response.headers.get("Set-Cookie", "")

        self.assertTrue(result["authenticated"])
        self.assertEqual(result["role"], "approver")
        self.assertEqual(result["reviewer"], "Người duyệt nội bộ")
        self.assertTrue(result["csrf_token"])
        self.assertIn(web_app.APPROVER_COOKIE, cookie)

    def test_planner_live_context_endpoint_saves_selected_posts_for_gpt(self):
        status, result = self.request(
            "/api/planner/live-context",
            {
                "session_id": "browser-1",
                "links": ["https://facebook.com/post-a", "https://facebook.com/post-b"],
                "selected_links": ["https://facebook.com/post-b"],
                "link_metadata": {
                    "https://facebook.com/post-b": {
                        "page_id": "222",
                        "page_name": "Khai Hoan Spa",
                    }
                },
                "creative_previews": {
                    "https://facebook.com/post-b": {
                        "status": "ready",
                        "message": "Bài trị nám",
                        "media_type": "photo",
                    }
                },
            },
        )

        self.assertEqual(status, 200)
        self.assertTrue(result["context"]["available"])
        self.assertEqual(result["context"]["summary"]["selected_count"], 1)
        self.assertEqual(result["context"]["selected_posts"][0]["page_name"], "Khai Hoan Spa")
        self.assertEqual(result["context"]["selected_posts"][0]["message"], "Bài trị nám")

    def test_audience_put_without_funnel_stage_preserves_existing_stage(self):
        runtime_path = os.path.join(self.temp_dir.name, "funnel-roundtrip-overlay.json")
        with patch.dict(os.environ, {"PLANNER_USER_BUNDLES_PATH": runtime_path}):
            status, created = self.request(
                "/api/presets/audiences",
                {
                    "code": "AUD_API_STAGE_ROUNDTRIP",
                    "name": "Tệp kiểm tra API",
                    "funnelStage": "warm",
                    "notionValues": {
                        "Loại tệp đối tượng": "Tệp rộng",
                        "Vị trí địa lý": "Phan Thiết",
                    },
                },
            )
            self.assertEqual(status, 201)
            self.assertEqual(created["preset"]["funnelStage"], "warm")

            status, updated = self.request(
                "/api/presets/audiences/AUD_API_STAGE_ROUNDTRIP",
                {
                    "code": "AUD_API_STAGE_ROUNDTRIP",
                    "name": "Tệp đã sửa qua PUT",
                    "notionValues": {
                        "Loại tệp đối tượng": "Tệp rộng",
                        "Vị trí địa lý": "Phan Thiết",
                    },
                },
                method="PUT",
            )
            self.assertEqual(status, 200)
            self.assertEqual(updated["preset"]["funnelStage"], "warm")

            status, listed = self.request("/api/presets/audiences")
            self.assertEqual(status, 200)
            saved = next(item for item in listed["presets"] if item["code"] == "AUD_API_STAGE_ROUNDTRIP")
            self.assertEqual(saved["funnelStage"], "warm")

    def raw_post(self, path, payload):
        request = urllib.request.Request(
            self.base_url + path,
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=3) as response:
            return response.status, response.headers, response.read()

    def raw_get(self, path):
        with urllib.request.urlopen(self.base_url + path, timeout=3) as response:
            return response.status, response.headers, response.read()

    def payload(self):
        return {
            "links": ["https://facebook.com/a", "https://facebook.com/b"],
            "flows": [
                {
                    "campaign_code": "ENG_BASE",
                    "adset_code": "ENG_VIDEO_COLD",
                    "audience_codes": ["AUD_BROAD_PHAN_THIET"],
                    "dataset_code": "DATASET_NONE",
                    "budget_code": "BUD_DAILY_800_PHP",
                    "placement_code": "PLC_FB_MSG_MOBILE",
                }
            ],
        }

    def test_health_and_catalog(self):
        status, health = self.request("/api/health")
        _, catalog = self.request("/api/planner/catalog")
        self.assertEqual(status, 200)
        self.assertTrue(health["ok"])
        self.assertEqual(len(catalog["catalog"]["campaigns"]), 5)
        self.assertEqual(len(catalog["catalog"]["adsets"]), 70)
        self.assertEqual(
            catalog["catalog"]["placements"][0]["code"],
            "PLC_FB_FEED_REELS_SEARCH_MOBILE",
        )
        self.assertEqual(
            catalog["catalog"]["budgets"][0]["code"],
            "BUD_DAILY_ACCOUNT_CURRENCY",
        )

    def test_quick_knowledge_and_illustration_are_served_without_auth(self):
        status, result = self.request("/api/knowledge/quick-guide?tab=budgets")
        self.assertEqual(status, 200)
        self.assertEqual(result["knowledge_version"], "1.4.2")
        self.assertTrue(result["guide"]["reasoning_steps"])
        asset_url = result["guide"]["illustrations"][0]["asset_url"]
        image_status, headers, content = self.raw_get(asset_url)
        self.assertEqual(image_status, 200)
        self.assertEqual(headers.get_content_type(), "image/png")
        self.assertTrue(content.startswith(b"\x89PNG"))

        invalid_status, invalid = self.request("/api/knowledge/quick-guide?tab=unknown")
        self.assertEqual(invalid_status, 404)
        self.assertFalse(invalid["ok"])

    def test_static_html_declares_utf8(self):
        with urllib.request.urlopen(self.base_url + "/", timeout=3) as response:
            content_type = response.headers.get("Content-Type", "")
            html = response.read().decode("utf-8")
        self.assertIn("charset=utf-8", content_type.lower())

    def test_static_ui_assets_disable_browser_cache(self):
        with urllib.request.urlopen(self.base_url + "/styles.css", timeout=3) as response:
            response.read()
            cache_control = response.headers.get("Cache-Control", "")
        self.assertIn("no-store", cache_control)

    def test_preview_and_validation_error(self):
        status, result = self.request("/api/planner/preview", self.payload())
        self.assertEqual(status, 200)
        self.assertEqual(result["plan"]["summary"]["items_count"], 2)
        invalid = self.payload()
        invalid["links"] = []
        status, result = self.request("/api/planner/preview", invalid)
        self.assertEqual(status, 400)
        self.assertFalse(result["ok"])

    def test_notion_only_plan_can_be_previewed_and_handed_to_ads_operator(self):
        payload = self.payload()
        payload["links"] = []
        payload["content_refs"] = [
            {
                "type": "notion_view",
                "id": "notion-warm",
                "url": "https://www.notion.so/khai-hoan/warm-123",
                "name": "Tầng 2 — Nội dung khách ấm",
                "funnel_stage": "warm",
            }
        ]
        payload["flows"][0]["link_urls"] = []
        payload["flows"][0]["content_ref_ids"] = ["notion-warm"]
        payload["flows"][0]["creative_mode"] = "new_creative"

        preview_status, preview = self.request("/api/planner/preview", payload)
        review_status, submitted = self.request("/api/reviews", payload)

        self.assertEqual(preview_status, 200)
        self.assertEqual(preview["plan"]["summary"]["content_refs_count"], 1)
        self.assertEqual(review_status, 201)
        self.assertEqual(submitted["review"]["payload"]["content_refs"][0]["id"], "notion-warm")
        self.assertEqual(
            submitted["review"]["meta_check"]["code"],
            "META_CHECK_NOT_APPLICABLE_NOTION_SOURCE",
        )
        self.assertEqual(submitted["work_order_sync"]["registered"]["created"], 1)
        tracking_status, tracking = self.request(
            f"/api/campaign-work-items?review_id={submitted['review']['id']}"
        )
        self.assertEqual(tracking_status, 200)
        self.assertEqual(tracking["summary"]["total"], 1)
        self.assertEqual(tracking["summary"]["awaiting_campaign"], 1)
        self.assertEqual(
            tracking["work_items"][0]["source_url"],
            "https://www.notion.so/khai-hoan/warm-123",
        )

    def test_drafts_endpoint_returns_detailed_counts(self):
        fake_result = {"total": 2, "created": 1, "skipped": 1, "failed": 0, "results": []}
        with patch("web_app.create_drafts_safely", return_value=fake_result):
            status, result = self.request("/api/planner/drafts", self.payload())
        self.assertEqual(status, 200)
        self.assertEqual(result["created"], 1)
        self.assertEqual(result["skipped"], 1)

    def test_config_status_does_not_expose_tokens(self):
        status, result = self.request("/api/config/status")
        self.assertEqual(status, 200)
        self.assertNotIn("NOTION_TOKEN", result)
        self.assertNotIn("SUPABASE_SECRET_KEY", result)

    def test_meta_status_does_not_expose_token(self):
        safe_status = {
            "configured": True,
            "api_version": "v25.0",
            "account_id": "act_1",
            "template_codes": ["ENG_POST_COLD"],
            "account": {"id": "act_1", "currency": "USD"},
        }
        with patch("web_app.get_meta_status", return_value=safe_status):
            status, result = self.request("/api/meta/status?verify=true")
        self.assertEqual(status, 200)
        self.assertTrue(result["configured"])
        self.assertEqual(result["account"]["currency"], "USD")
        self.assertNotIn("META_ACCESS_TOKEN", result)

    def test_meta_credential_replace_requires_approver_and_never_echoes_token(self):
        secret = "EAAB-browser-submitted-secret-token"
        with patch("web_app.save_runtime_meta_access_token") as save_mock:
            status, result = self.request("/api/meta/credentials", {"access_token": secret})
        self.assertEqual(status, 403)
        self.assertFalse(result["ok"])
        save_mock.assert_not_called()

        cookie, csrf = self.approver_session()
        safe_result = {
            "saved": True,
            "source": "tool",
            "saved_in_tool": True,
            "updated_at": "2026-08-26T12:00:00+00:00",
            "validation": {
                "identity": {"id": "61592693126531", "name": "KhaiHoanWorker2026"},
                "pages": [{"id": "492651163923601", "name": "Phan Thiết"}],
            },
        }
        with patch("web_app.save_runtime_meta_access_token", return_value=safe_result) as save_mock:
            status, result = self.request(
                "/api/meta/credentials",
                {"access_token": secret},
                headers={"Cookie": cookie, "X-CSRF-Token": csrf},
            )

        self.assertEqual(status, 200)
        self.assertEqual(result["credential"]["source"], "tool")
        self.assertNotIn(secret, json.dumps(result, ensure_ascii=False))
        save_mock.assert_called_once()

    def test_chatgpt_package_export_is_a_zip_download(self):
        artifact = ChatGptPackageArtifact(
            package_id="KH-20260814T010203Z-1234abcd",
            filename="KHAI_HOAN_CHATGPT_TEST.zip",
            content=b"PK-test-package",
            manifest={
                "posts_count": 2,
                "posts": [
                    {"media_status": "complete"},
                    {"media_status": "partial"},
                ],
            },
        )
        with patch("web_app.build_chatgpt_package", return_value=artifact) as build:
            status, headers, content = self.raw_post(
                "/api/chatgpt/export-package",
                {"links": ["https://facebook.com/page/posts/1"]},
            )
        self.assertEqual(status, 200)
        self.assertEqual(headers.get_content_type(), "application/zip")
        self.assertIn("KHAI_HOAN_CHATGPT_TEST.zip", headers.get("Content-Disposition", ""))
        self.assertEqual(headers.get("X-KH-Posts"), "2")
        self.assertEqual(headers.get("X-KH-Media-Warnings"), "1")
        self.assertEqual(content, artifact.content)
        self.assertEqual(build.call_args.args[0], ["https://facebook.com/page/posts/1"])

    def test_chatgpt_result_import_returns_validated_planner_payload(self):
        imported = {
            "package_id": "KH-20260814T010203Z-1234abcd",
            "payload": self.payload(),
            "summary": {"items_count": 2},
            "creative_analysis": [],
        }
        result_file = {
            "schema_version": "1.0",
            "package_id": imported["package_id"],
            "flows": [],
        }
        with patch("web_app.import_chatgpt_result", return_value=imported) as importer:
            status, response = self.request(
                "/api/chatgpt/import-result",
                {"result": result_file},
            )
        self.assertEqual(status, 200)
        self.assertEqual(response["payload"]["links"], self.payload()["links"])
        importer.assert_called_once_with(result_file)

    def test_meta_audiences_endpoint_returns_only_safe_assets(self):
        safe_result = {
            "account_id": "act_1",
            "audiences": [
                {"id": "123", "name": "Đã tương tác Page", "kind": "custom", "subtype": "ENGAGEMENT"}
            ],
        }
        with patch("web_app.get_meta_audiences", return_value=safe_result):
            status, result = self.request("/api/meta/audiences")
        self.assertEqual(status, 200)
        self.assertEqual(result["audiences"][0]["kind"], "custom")
        self.assertNotIn("access_token", result)

    def test_meta_pixels_endpoint_returns_only_safe_assets(self):
        safe_result = {
            "account_id": "act_1",
            "pixels": [{"id": "123", "name": "Khải Hoàn Pixel", "is_unavailable": False}],
        }
        with patch("web_app.get_meta_pixels", return_value=safe_result):
            status, result = self.request("/api/meta/pixels")
        self.assertEqual(status, 200)
        self.assertEqual(result["pixels"][0]["name"], "Khải Hoàn Pixel")
        self.assertNotIn("access_token", result)

    def test_meta_audience_create_requires_approver_and_saves_planner_preset(self):
        request_payload = {
            "name": "Meta · Đã nhắn tin 365 ngày",
            "description": "Tầng 3",
            "event": "page_messaged",
            "retention_days": 365,
            "terms_accepted": True,
            "preset": {
                "code": "AUD_MESSAGE_365D_TEST",
                "name": "Đã nhắn tin 365 ngày",
                "summary": "Tầng 3",
                "notionValues": {"Vị trí địa lý": "Phan Thiết"},
            },
        }
        with patch("web_app.create_and_save_meta_audience") as create_mock:
            status, result = self.request("/api/meta/audiences/create", request_payload)
        self.assertEqual(status, 403)
        self.assertFalse(result["ok"])
        create_mock.assert_not_called()

        cookie, csrf = self.approver_session()
        audience = {
            "id": "123456789",
            "name": "Meta · Đã nhắn tin 365 ngày",
            "kind": "custom",
            "subtype": "ENGAGEMENT",
        }
        saved = {
            "code": "AUD_MESSAGE_365D_TEST",
            "name": "Đã nhắn tin 365 ngày",
            "notionValues": {"Đối tượng tuỳ chỉnh": "123456789:Meta · Đã nhắn tin 365 ngày"},
        }
        headers = {"Cookie": cookie, "X-CSRF-Token": csrf}
        with patch(
            "web_app.create_and_save_meta_audience",
            return_value={"audience": audience, "preset": saved, "saved": True},
        ) as create_mock:
            status, result = self.request(
                "/api/meta/audiences/create",
                request_payload,
                headers=headers,
            )

        self.assertEqual(status, 201)
        self.assertTrue(result["saved"])
        self.assertEqual(result["audience"]["id"], "123456789")
        create_mock.assert_called_once()

    def test_meta_website_audience_create_dispatches_to_pixel_service(self):
        request_payload = {
            "source_type": "website",
            "name": "Website 180 ngày",
            "description": "Remarketing website",
            "pixel_id": "123456789",
            "event": "PageView",
            "retention_days": 180,
            "terms_accepted": True,
            "preset": {
                "code": "AUD_WEBSITE_180D_TEST",
                "name": "Website 180 ngày",
                "summary": "Remarketing website",
                "notionValues": {
                    "Nguồn đối tượng": "Trang web",
                    "Pixel/Dataset Meta": "123456789:Khải Hoàn Pixel",
                },
            },
        }
        cookie, csrf = self.approver_session()
        headers = {"Cookie": cookie, "X-CSRF-Token": csrf}
        audience = {"id": "987654321", "name": "Website 180 ngày", "subtype": "WEBSITE"}
        saved = {"code": "AUD_WEBSITE_180D_TEST", "name": "Website 180 ngày"}
        with patch(
            "web_app.create_and_save_meta_audience",
            return_value={"audience": audience, "preset": saved, "saved": True},
        ) as create_mock:
            status, result = self.request(
                "/api/meta/audiences/create",
                request_payload,
                headers=headers,
            )

        self.assertEqual(status, 201)
        self.assertEqual(result["audience"]["subtype"], "WEBSITE")
        create_mock.assert_called_once()

    def test_meta_campaigns_endpoint_returns_safe_selectable_campaigns(self):
        safe_result = {
            "account_id": "act_1",
            "campaigns": [
                {
                    "id": "120247593407240657",
                    "name": "Existing campaign",
                    "effective_status": "ACTIVE",
                    "objective": "OUTCOME_ENGAGEMENT",
                }
            ],
        }
        with patch("web_app.get_meta_campaigns", return_value=safe_result):
            status, result = self.request("/api/meta/campaigns")
        self.assertEqual(status, 200)
        self.assertEqual(result["campaigns"][0]["objective"], "OUTCOME_ENGAGEMENT")
        self.assertNotIn("access_token", result)

    def test_meta_delivery_issues_endpoint_returns_safe_read_only_report(self):
        safe_result = {
            "account_id": "act_1",
            "summary": {
                "scanned": 2,
                "delivering": 1,
                "not_delivering": 1,
                "error": 1,
                "review": 0,
                "paused": 0,
                "action_required": 1,
                "truncated": False,
            },
            "items": [
                {
                    "id": "101",
                    "name": "Rejected ad",
                    "category": "error",
                    "issues": ["Nội dung bị từ chối"],
                    "ads_manager_url": "https://adsmanager.facebook.com/adsmanager/manage/ads?act=1&selected_ad_ids=101",
                }
            ],
        }
        with patch("web_app.get_meta_delivery_issues", return_value=safe_result) as report_mock:
            status, result = self.request("/api/meta/delivery-issues")

        self.assertEqual(status, 200)
        self.assertEqual(result["summary"]["action_required"], 1)
        self.assertEqual(result["items"][0]["category"], "error")
        self.assertNotIn("access_token", str(result))
        report_mock.assert_called_once()

    def test_campaign_tracking_endpoint_returns_running_campaign_register(self):
        snapshot = {
            "account_id": "act_1",
            "summary": {"total": 2, "running": 1, "paused": 1},
            "campaigns": [{"id": "1001", "name": "Camp chạy", "is_running": True}],
        }
        with patch("web_app.get_campaign_tracking", return_value=snapshot) as tracking_mock:
            status, result = self.request("/api/meta/campaign-tracking")

        self.assertEqual(status, 200)
        self.assertEqual(result["summary"]["running"], 1)
        self.assertEqual(result["campaigns"][0]["id"], "1001")
        self.assertNotIn("access_token", str(result))
        tracking_mock.assert_called_once()

    def test_campaign_performance_endpoint_returns_read_only_breakdowns(self):
        safe_result = {
            "campaign": {"id": "1001", "name": "Campaign thật"},
            "date_preset": "last_30d",
            "summary": {"spend": 24.9, "impressions": 1000},
            "adsets": [{"id": "2001", "name": "Nhóm ấm"}],
            "ads": [{"id": "3001", "name": "Quảng cáo 1"}],
            "breakdowns": {"age_gender": [{"age": "25-34", "gender": "female"}]},
        }
        with patch("web_app.get_campaign_performance", return_value=safe_result) as performance_mock:
            status, result = self.request(
                "/api/meta/campaign-performance?campaign_id=1001&date_preset=last_30d"
            )

        self.assertEqual(status, 200)
        self.assertEqual(result["summary"]["spend"], 24.9)
        self.assertEqual(result["breakdowns"]["age_gender"][0]["gender"], "female")
        self.assertNotIn("access_token", str(result))
        performance_mock.assert_called_once()
        args, kwargs = performance_mock.call_args
        self.assertEqual(args[1], "1001")
        self.assertEqual(kwargs["date_preset"], "last_30d")

    def test_account_ads_analysis_endpoint_returns_full_read_only_snapshot(self):
        safe_result = {
            "summary": {"campaigns_found": 2, "campaigns_analyzed": 2},
            "campaigns": [{"campaign": {"id": "1001"}, "breakdowns": {"region": []}}],
            "recommendations": [{"action": "KEEP_RUNNING", "requires_human_confirmation": True}],
            "disclaimer": "Tool không tự bật, tắt Meta.",
        }
        with patch("web_app.get_account_ads_analysis", return_value=safe_result) as analysis_mock:
            status, result = self.request(
                "/api/meta/ads-analysis?date_preset=last_14d&campaign_status=ALL"
            )

        self.assertEqual(status, 200)
        self.assertEqual(result["summary"]["campaigns_found"], 2)
        self.assertTrue(result["recommendations"][0]["requires_human_confirmation"])
        self.assertNotIn("access_token", str(result))
        analysis_mock.assert_called_once()
        _, kwargs = analysis_mock.call_args
        self.assertEqual(kwargs["date_preset"], "last_14d")
        self.assertEqual(kwargs["campaign_status"], "ALL")

    def test_campaign_tracking_notion_sync_requires_internal_session(self):
        with patch("web_app.sync_campaign_tracking_to_notion") as sync_mock:
            status, result = self.request("/api/notion/campaign-sync", {})
        self.assertEqual(status, 403)
        self.assertFalse(result["ok"])
        sync_mock.assert_not_called()

        cookie, csrf = self.approver_session()
        headers = {"Cookie": cookie, "X-CSRF-Token": csrf}
        synced = {"configured": True, "created": 1, "updated": 0, "skipped_paused": 0}
        with patch("web_app.sync_campaign_tracking_to_notion", return_value=synced) as sync_mock:
            status, result = self.request("/api/notion/campaign-sync", {}, headers=headers)
        self.assertEqual(status, 200)
        self.assertEqual(result["created"], 1)
        sync_mock.assert_called_once()

    def test_manual_work_item_notion_sync_requires_session_and_queues_exact_flow(self):
        key = "a" * 32 + ":1"
        with patch("web_app.queue_work_item_notion_sync") as queue_mock:
            status, result = self.request(
                "/api/campaign-work-items/sync",
                {"work_item_key": key},
            )
        self.assertEqual(status, 403)
        self.assertFalse(result["ok"])
        queue_mock.assert_not_called()

        cookie, csrf = self.approver_session()
        headers = {"Cookie": cookie, "X-CSRF-Token": csrf}
        with (
            patch(
                "web_app.queue_work_item_notion_sync",
                return_value={"work_item": {"key": key}},
            ) as queue_mock,
            patch(
                "web_app.sync_pending_work_items_to_notion",
                return_value={"ok": True, "configured": True, "created": 1, "updated": 0},
            ) as sync_mock,
        ):
            status, result = self.request(
                "/api/campaign-work-items/sync",
                {"work_item_key": key},
                headers=headers,
            )
        self.assertEqual(status, 200)
        self.assertTrue(result["ok"])
        queue_mock.assert_called_once_with(key)
        sync_mock.assert_called_once()

    def test_attach_campaign_endpoint_requires_session_and_returns_get_only_validation(self):
        key = "a" * 32 + ":1"
        attached = {
            "work_item": {"key": key, "meta_campaign_id": "123456"},
            "warnings": [{"code": "META_PAGE_MISMATCH", "severity": "high"}],
        }
        with patch("web_app.attach_meta_campaign", return_value=attached) as attach_mock:
            status, result = self.request(
                f"/api/campaign-work-items/{key}/attach",
                {"campaign_id": "123456"},
            )
        self.assertEqual(status, 403)
        self.assertFalse(result["ok"])
        attach_mock.assert_not_called()

        cookie, csrf = self.approver_session()
        headers = {"Cookie": cookie, "X-CSRF-Token": csrf}
        with (
            patch("web_app.attach_meta_campaign", return_value=attached) as attach_mock,
            patch("web_app.sync_pending_work_items_to_notion", return_value={"configured": False}),
        ):
            status, result = self.request(
                f"/api/campaign-work-items/{key}/attach",
                {"campaign_id": "123456"},
                headers=headers,
            )
        self.assertEqual(status, 200)
        self.assertEqual(result["work_item"]["meta_campaign_id"], "123456")
        self.assertEqual(result["warnings"][0]["code"], "META_PAGE_MISMATCH")
        attach_mock.assert_called_once()

    def test_complete_work_item_requires_session_and_syncs_notion(self):
        key = "a" * 32 + ":1"
        with patch("web_app.update_work_item_status") as update_mock:
            status, result = self.request(
                f"/api/campaign-work-items/{key}/status",
                {"status": "DONE"},
            )
        self.assertEqual(status, 403)
        self.assertFalse(result["ok"])
        update_mock.assert_not_called()

        cookie, csrf = self.approver_session()
        headers = {"Cookie": cookie, "X-CSRF-Token": csrf}
        updated = {"work_item": {"key": key, "work_status": "DONE"}}
        with (
            patch("web_app.update_work_item_status", return_value=updated) as update_mock,
            patch(
                "web_app.sync_pending_work_items_to_notion",
                return_value={"ok": True, "configured": True, "updated": 1},
            ) as sync_mock,
        ):
            status, result = self.request(
                f"/api/campaign-work-items/{key}/status",
                {"status": "DONE"},
                headers=headers,
            )
        self.assertEqual(status, 200)
        self.assertEqual(result["work_item"]["work_status"], "DONE")
        update_mock.assert_called_once_with(key, "DONE")
        sync_mock.assert_called_once()

    def test_delete_campaign_draft_requires_session_and_deletes_only_local_work_item(self):
        key = "f" * 32 + ":1"
        with patch("web_app.delete_campaign_work_item") as delete_mock:
            status, result = self.request(
                f"/api/campaign-work-items/{key}",
                method="DELETE",
            )
        self.assertEqual(status, 403)
        self.assertFalse(result["ok"])
        delete_mock.assert_not_called()

        cookie, csrf = self.approver_session()
        headers = {"Cookie": cookie, "X-CSRF-Token": csrf}
        with patch(
            "web_app.delete_campaign_work_item",
            return_value={"work_item": {"key": key, "meta_campaign_id": ""}},
        ) as delete_mock:
            status, result = self.request(
                f"/api/campaign-work-items/{key}",
                method="DELETE",
                headers=headers,
            )
        self.assertEqual(status, 200)
        self.assertEqual(result["deleted"]["key"], key)
        delete_mock.assert_called_once_with(key)

    def test_meta_preview_is_read_only_and_direct_create_endpoint_is_removed(self):
        fake_preview = {
            "summary": {"campaigns_count": 1, "adsets_count": 1, "ads_count": 2},
            "write_mode": "PAUSED_ONLY",
        }
        with patch("web_app.preview_meta_plan", return_value=fake_preview):
            status, result = self.request("/api/meta/preview", self.payload())
        self.assertEqual(status, 200)
        self.assertEqual(result["plan"]["write_mode"], "PAUSED_ONLY")

        with patch("web_app.publish_review_to_meta_paused") as create_mock:
            status, result = self.request("/api/meta/drafts", self.payload())
        self.assertEqual(status, 404)
        self.assertFalse(result["ok"])
        create_mock.assert_not_called()

    def test_internal_ai_mutation_endpoints_are_not_exposed(self):
        status, result = self.request("/api/ai/prompt")
        self.assertEqual(status, 404)

        status, result = self.request("/api/ai/prompt", {"prompt": "unsafe"})
        self.assertEqual(status, 404)
        self.assertFalse(result["ok"])

        status, result = self.request("/api/ai/set-ledger-baseline", {"initial_vnd": 1000})
        self.assertEqual(status, 404)
        self.assertFalse(result["ok"])

    def test_creative_preview_endpoint_returns_only_safe_metadata(self):
        fake_result = {
            "previews": [
                {
                    "link": "https://facebook.com/page/posts/123",
                    "status": "ready",
                    "page_name": "Khải Hoàn",
                    "message": "Bài thử",
                    "thumbnail_url": "https://scontent.example.com/a.jpg",
                }
            ],
            "summary": {"total": 1, "ready": 1, "unavailable": 0},
        }
        with patch("web_app.get_creative_previews", return_value=fake_result) as preview_mock:
            status, result = self.request(
                "/api/meta/creative-previews",
                {"links": ["https://facebook.com/page/posts/123"]},
            )

        self.assertEqual(status, 200)
        self.assertEqual(result["summary"]["ready"], 1)
        self.assertNotIn("access_token", result)
        preview_mock.assert_called_once()

    def test_page_posts_endpoint_passes_date_range_and_returns_safe_metadata(self):
        fake_result = {
            "page_id": "111",
            "page_name": "Khải Hoàn",
            "since": "2026-07-01",
            "until": "2026-07-07",
            "posts": [
                {
                    "object_story_id": "111_123",
                    "permalink_url": "https://facebook.com/page/posts/123",
                    "status": "ready",
                }
            ],
            "summary": {"total": 1, "truncated": False, "max_posts": 500},
        }
        with patch(
            "web_app.get_page_posts_by_date", return_value=fake_result
        ) as page_posts_mock:
            status, result = self.request(
                "/api/meta/page-posts?since=2026-07-01&until=2026-07-07"
            )

        self.assertEqual(status, 200)
        self.assertEqual(result["summary"]["total"], 1)
        self.assertNotIn("access_token", str(result))
        page_posts_mock.assert_called_once()
        self.assertEqual(page_posts_mock.call_args.args[:2], ("2026-07-01", "2026-07-07"))

    def test_review_requires_approver_and_publishes_only_after_approval(self):
        status, submitted = self.request("/api/reviews", self.payload())
        self.assertEqual(status, 201)
        review_id = submitted["review"]["id"]
        self.assertEqual(submitted["review"]["status"], "PENDING_REVIEW")

        status, _ = self.request(f"/api/reviews/{review_id}/approve", {"note": ""})
        self.assertEqual(status, 403)

        cookie, csrf = self.approver_session()
        privileged_headers = {"Cookie": cookie, "X-CSRF-Token": csrf}
        status, approved = self.request(
            f"/api/reviews/{review_id}/approve",
            {"note": "Đã kiểm tra"},
            headers=privileged_headers,
        )
        self.assertEqual(status, 200)
        self.assertEqual(approved["review"]["status"], "APPROVED")

        fake_created = {"status": "created", "created": 2, "skipped": 0, "failed": 0}
        fake_review = {
            **approved["review"],
            "status": "META_CREATED",
            "meta_result": fake_created,
        }
        with patch("web_app.publish_review_to_meta_paused", return_value=fake_review):
            status, published = self.request(
                f"/api/reviews/{review_id}/publish",
                {},
                headers=privileged_headers,
            )
        self.assertEqual(status, 200)
        self.assertEqual(published["review"]["status"], "META_CREATED")
        self.assertEqual(published["review"]["meta_result"]["created"], 2)

    def test_review_can_be_deleted_from_local_history(self):
        payload = self.payload()
        payload["ad_name"] = "Delete review API regression"
        status, submitted = self.request("/api/reviews", payload)
        self.assertEqual(status, 201)
        review_id = submitted["review"]["id"]

        status, deleted = self.request(f"/api/reviews/{review_id}", method="DELETE")
        self.assertEqual(status, 200)
        self.assertEqual(deleted["deleted"]["id"], review_id)

        status, missing = self.request(f"/api/reviews/{review_id}")
        self.assertEqual(status, 404)
        self.assertFalse(missing["ok"])

        status, conflict = self.request(f"/api/reviews/{review_id}", method="DELETE")
        self.assertEqual(status, 409)
        self.assertFalse(conflict["ok"])

    def test_approver_cannot_publish_an_approved_review_active(self):
        active_payload = self.payload()
        active_payload["ad_name"] = "Active publish regression"
        _, submitted = self.request("/api/reviews", active_payload)
        review_id = submitted["review"]["id"]
        cookie, csrf = self.approver_session()
        privileged_headers = {"Cookie": cookie, "X-CSRF-Token": csrf}
        self.request(
            f"/api/reviews/{review_id}/approve",
            {"note": "Đã kiểm tra"},
            headers=privileged_headers,
        )
        with patch(
            "web_app.publish_review_to_meta_paused",
            side_effect=MetaValidationError(
                "Tool chỉ được đưa tài sản lên Meta ở trạng thái PAUSED."
            ),
        ) as publish_mock:
            status, published = self.request(
                f"/api/reviews/{review_id}/publish",
                {"publish_mode": "ACTIVE"},
                headers=privileged_headers,
            )

        self.assertEqual(status, 400)
        self.assertFalse(published["ok"])
        self.assertIn("PAUSED", published["error"])
        publish_mock.assert_called_once()


    def test_preset_endpoints(self):
        preset = {"code": "AUD_TEST", "name": "Tệp thử", "summary": "", "notionValues": {"Tuổi min": 18}}
        with patch("web_app.public_catalog", return_value={"audiences": [preset]}):
            status, result = self.request("/api/presets/audiences")
        self.assertEqual(status, 200)
        self.assertEqual(result["presets"][0]["code"], "AUD_TEST")

        with patch("web_app.create_preset", return_value=preset):
            status, result = self.request("/api/presets/audiences", preset)
        self.assertEqual(status, 201)
        self.assertEqual(result["preset"]["name"], "Tệp thử")

        updated = {**preset, "name": "Tệp đã sửa"}
        with patch("web_app.update_preset", return_value=updated):
            status, result = self.request("/api/presets/audiences/AUD_TEST", updated, method="PUT")
        self.assertEqual(status, 200)
        self.assertEqual(result["preset"]["name"], "Tệp đã sửa")

        with patch("web_app.delete_preset", return_value=preset) as delete_mock:
            status, result = self.request(
                "/api/presets/audiences/AUD_TEST",
                method="DELETE",
            )
        self.assertEqual(status, 200)
        self.assertEqual(result["deleted"]["code"], "AUD_TEST")
        delete_mock.assert_called_once_with("audiences", "AUD_TEST")


if __name__ == "__main__":
    unittest.main()
