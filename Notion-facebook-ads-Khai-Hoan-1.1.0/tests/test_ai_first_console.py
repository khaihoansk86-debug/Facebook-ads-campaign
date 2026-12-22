import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import mcp_server
import web_app
from ads_core.ai_activity_service import (
    list_ai_activities,
    list_ai_decisions,
    record_ai_activity,
    record_ai_decision,
    update_ai_decision_status,
)
from ads_core.content_hub_bridge import (
    fetch_content_hub_posts,
    list_content_hub_feedback,
    push_ads_feedback_to_content_hub,
)
from ads_core.page_workspace_service import (
    delete_page_workspace,
    list_page_workspaces,
    select_active_page_workspace,
    upsert_page_workspace,
)
from ads_core.page_audit_service import (
    get_page_audit,
    ingest_page_scan,
    list_page_audits,
    run_page_ocr_and_audit,
    scan_page_via_meta_api,
)


class AiFirstServicesTests(unittest.TestCase):
    def test_activity_service_redacts_secrets_and_tracks_decisions(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / "ai_activity.json"
            entry = record_ai_activity(
                "get_meta_ads_analysis",
                actor="Antigravity",
                summary="Đọc phân tích với access_token=EAAB123456secret",
                status="OK",
                access="read",
                page_id="page_1",
                duration_ms=42,
                store_path=store,
            )
            self.assertNotIn("EAAB123456secret", entry["summary"])
            self.assertIn("[đã ẩn]", entry["summary"])

            listed = list_ai_activities(page_id="page_1", store_path=store)
            self.assertEqual(listed["count"], 1)
            self.assertEqual(listed["summary"]["last_24h_total"], 1)

            dec = record_ai_decision(
                title="Chọn 3 bài Reel cho T1 Lạnh",
                summary="3 bài có hook mạnh và tương tác tự nhiên tốt.",
                decision_type="SELECT_POSTS",
                confidence="HIGH",
                recommended_actions=["Đưa 3 bài vào T1 Video/ThruPlay"],
                page_id="page_1",
                store_path=store,
            )
            self.assertEqual(dec["status"], "PROPOSED")
            updated = update_ai_decision_status(
                dec["id"], "APPLIED", note="Đã duyệt chạy", updated_by="Danny", store_path=store
            )
            self.assertEqual(updated["status"], "APPLIED")
            self.assertEqual(list_ai_decisions(status="APPLIED", store_path=store)["count"], 1)

    def test_page_workspace_multi_page_crud(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / "pages.json"
            r1 = upsert_page_workspace(
                {
                    "page_id": "111222333",
                    "page_name": "Khải Hoàn Skincare",
                    "ad_account_id": "999888777",
                    "pixel_id": "px_1",
                    "daily_budget_cap": 1500000,
                    "set_active": True,
                },
                store_path=store,
            )
            self.assertTrue(r1["created"])
            self.assertEqual(r1["page"]["ad_account_id"], "act_999888777")

            upsert_page_workspace(
                {"page_id": "444555666", "page_name": "Khải Hoàn Pharma", "ad_account_id": "act_222"},
                store_path=store,
            )
            listed = list_page_workspaces(store_path=store)
            self.assertEqual(listed["count"], 2)
            self.assertEqual(listed["active_page_id"], "111222333")

            switched = select_active_page_workspace("444555666", store_path=store)
            self.assertEqual(switched["active_page_id"], "444555666")

            deleted = delete_page_workspace("444555666", store_path=store)
            self.assertEqual(deleted["deleted_page_id"], "444555666")
            self.assertEqual(deleted["active_page_id"], "111222333")

    def test_content_hub_bridge_fetch_and_feedback_ledger(self):
        def fake_http(method, url, **kwargs):
            if method == "GET" and "/api/posts" in url:
                return 200, {
                    "posts": [
                        {
                            "id": "post_1",
                            "title": "Reel chăm da chuẩn y khoa",
                            "caption": "Nội dung mẫu",
                            "post_url": "https://facebook.com/reel/123",
                            "page_id": "111222333",
                            "channel": "khai-hoan-spa",
                            "status": "posted",
                        }
                    ]
                }
            if method == "POST" and "/api/ads-feedback" in url:
                return 200, {"ok": True}
            return 404, {}

        fetched = fetch_content_hub_posts(
            page_id="111222333",
            base_url="http://127.0.0.1:8896",
            http_client=fake_http,
        )
        self.assertTrue(fetched["connected"])
        self.assertEqual(fetched["count"], 1)
        self.assertEqual(fetched["posts"][0]["post_url"], "https://facebook.com/reel/123")

        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "feedback.json"
            rec = push_ads_feedback_to_content_hub(
                verdict="WINNER",
                summary="Giá tin nhắn 18k, CTR 4.2%",
                post_id="post_1",
                page_id="111222333",
                spend=500000,
                cost_per_result=18000,
                ctr=4.2,
                base_url="http://127.0.0.1:8896",
                http_client=fake_http,
                ledger_path=ledger,
            )
            self.assertTrue(rec["delivered_to_hub"])
            saved = list_content_hub_feedback(page_id="111222333", ledger_path=ledger)
            self.assertEqual(saved["count"], 1)

    def test_page_audit_ingest_ocr_and_funnel_strategy(self):
        with tempfile.TemporaryDirectory() as tmp:
            audit_store = Path(tmp) / "page_audits.json"
            activity_store = Path(tmp) / "ai_activity.json"

            scan = ingest_page_scan(
                {
                    "page_id": "pg_kh_01",
                    "page_name": "Khải Hoàn Skincare",
                    "page_url": "https://www.facebook.com/khaihoanskincare",
                    "followers": 12500,
                    "source": "chrome_extension",
                    "posts": [
                        {
                            "post_url": "https://www.facebook.com/reel/1001/",
                            "post_id": "1001",
                            "video_id": "1001",
                            "media_type": "reel",
                            "caption": "Bí quyết phục hồi da chuẩn y khoa sau 7 ngày",
                            "image_urls": ["https://cdn.example.com/thumb1.jpg"],
                            "reactions": 85,
                            "comments": 14,
                            "shares": 9,
                            "views": 6400,
                        },
                        {
                            "post_url": "https://www.facebook.com/khaihoanskincare/posts/pfbid02abc",
                            "post_id": "pfbid02abc",
                            "media_type": "photo",
                            "caption": "Feedback khách hàng điều trị mụn tại Khải Hoàn",
                            "image_urls": ["https://cdn.example.com/fb2.jpg"],
                            "reactions": 42,
                            "comments": 11,
                            "shares": 3,
                        },
                    ],
                },
                store_path=audit_store,
            )
            self.assertEqual(scan["status"], "SCANNED")
            self.assertEqual(scan["post_count"], 2)

            def fake_ocr(urls, caption):
                if "thumb1" in urls[0]:
                    return {
                        "ocr_mode": "gemini_vision",
                        "ocr_text": "PHỤC HỒI DA SAU 7 NGÀY - ƯU ĐÃI TƯ VẤN MIỄN PHÍ",
                        "creative_angle": "before_after",
                        "visual_score": 9,
                    }
                return {
                    "ocr_mode": "gemini_vision",
                    "ocr_text": "CA THỰC TẾ KHÁCH HÀNG PHAN THIẾT",
                    "creative_angle": "review_feedback",
                    "visual_score": 8,
                }

            analyzed = run_page_ocr_and_audit(
                scan["id"],
                store_path=audit_store,
                activity_store_path=activity_store,
                ocr_fn=fake_ocr,
            )
            self.assertEqual(analyzed["status"], "ANALYZED")
            self.assertTrue(analyzed["ocr_completed"])
            self.assertEqual(analyzed["analysis"]["ocr_extracted_count"], 2)
            self.assertGreaterEqual(analyzed["analysis"]["run_now_count"], 1)
            self.assertIn("PHỤC HỒI DA", analyzed["posts"][0]["ocr_text"])

            # Automatically logged to AI Console decisions
            decisions = list_ai_decisions(page_id="pg_kh_01", store_path=activity_store)
            self.assertEqual(decisions["count"], 1)
            self.assertEqual(decisions["decisions"][0]["decision_type"], "SELECT_POSTS")
            self.assertEqual(get_page_audit(scan["id"], store_path=audit_store)["status"], "ANALYZED")
            self.assertEqual(list_page_audits(page_id="pg_kh_01", store_path=audit_store)["count"], 1)

    def test_scan_page_via_meta_api_extracts_all_subattachments_and_videos(self):
        class FakePageClient:
            def with_access_token(self, token):
                return self

            def get(self, path, **params):
                if path == "me/accounts":
                    return {"data": [{"id": "pg_123", "name": "Khải Hoàn", "access_token": "tok_page"}]}
                if path == "pg_123":
                    return {"id": "pg_123", "name": "Khải Hoàn Skincare", "followers_count": 7200, "fan_count": 7000}
                if path in {"pg_123/published_posts", "pg_123/posts"}:
                    return {
                        "data": [
                            {
                                "id": "pg_123_post1",
                                "message": "Feedback khách hàng trị mụn chuẩn y khoa - ưu đãi đón Tết!",
                                "permalink_url": "https://www.facebook.com/pg_123/posts/1",
                                "reactions": {"summary": {"total_count": 25}},
                                "comments": {"summary": {"total_count": 8}},
                                "shares": {"count": 4},
                                "attachments": {
                                    "data": [
                                        {
                                            "media_type": "album",
                                            "subattachments": {
                                                "data": [
                                                    {"media": {"image": {"src": f"https://img.example.com/{i}.jpg"}}}
                                                    for i in range(1, 6)
                                                ]
                                            },
                                        }
                                    ]
                                },
                            }
                        ]
                    }
                if path == "pg_123/videos":
                    return {
                        "data": [
                            {
                                "id": "vid_999",
                                "description": "Reel Detox CO2 làm sạch da mụn ẩn",
                                "source": "https://video.example.com/999.mp4",
                                "picture": "https://img.example.com/vid999.jpg",
                                "length": 28.5,
                                "views": 4200,
                                "permalink_url": "/reel/vid_999/",
                            }
                        ]
                    }
                return {"data": []}

        class FakeConfig:
            page_id = "pg_123"
            page_access_token = "tok_page"

        with tempfile.TemporaryDirectory() as tmp:
            audit_store = Path(tmp) / "audits.json"
            activity_store = Path(tmp) / "activity.json"
            scan = scan_page_via_meta_api(
                page_id="pg_123",
                limit=10,
                auto_analyze=True,
                store_path=audit_store,
                activity_store_path=activity_store,
                config=FakeConfig(),
                client=FakePageClient(),
                ocr_fn=lambda imgs, cap: {
                    "ocr_mode": "gemini_vision:test",
                    "ocr_text": f"Đọc được {len(imgs)} ảnh",
                    "creative_angle": "before_after",
                    "visual_score": 9,
                },
            )
            self.assertEqual(scan["source"], "meta_graph_api")
            self.assertEqual(scan["post_count"], 2)
            album_post = next(p for p in scan["posts"] if p["post_id"] == "pg_123_post1")
            self.assertEqual(album_post["image_count"], 5)
            self.assertIn("5 ảnh", album_post["tactical_plan"]["mobile_layout_tip"])
            vid_post = next(p for p in scan["posts"] if p["video_id"] == "vid_999")
            self.assertEqual(vid_post["video_source_url"], "https://video.example.com/999.mp4")
            self.assertEqual(vid_post["views"], 4200)

    def test_video_storyboard_5s_jump_creates_timestamped_jpeg(self):
        import cv2
        import numpy as np
        from ads_core.video_storyboard_service import build_video_storyboard

        with tempfile.TemporaryDirectory() as tmp:
            vid_path = Path(tmp) / "sample.mp4"
            out_dir = Path(tmp) / "storyboards"
            fourcc = cv2.VideoWriter_fourcc(*"mp4v")
            writer = cv2.VideoWriter(str(vid_path), fourcc, 10.0, (160, 280))
            for i in range(120):  # 12 seconds @ 10fps
                frame = np.full((280, 160, 3), (i * 2 % 255, 80, 140), dtype=np.uint8)
                writer.write(frame)
            writer.release()

            res = build_video_storyboard(
                str(vid_path),
                video_id="reel_test_12s",
                interval_seconds=5,
                transcribe=False,
                output_dir=out_dir,
            )
            self.assertTrue(res["ok"])
            self.assertGreaterEqual(res["duration_seconds"], 11.5)
            self.assertEqual(res["interval_seconds"], 5)
            self.assertIn("00:01", res["timestamps"])
            self.assertIn("00:03", res["timestamps"])
            self.assertIn("00:05", res["timestamps"])
            self.assertIn("00:10", res["timestamps"])
            self.assertTrue((out_dir / "reel_test_12s.jpg").is_file())


class AiFirstMcpAndWebTests(unittest.TestCase):
    def test_mcp_exposes_ai_first_tools_and_logs_activity(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {
                "AI_ACTIVITY_STORE_PATH": str(Path(tmp) / "activity.json"),
                "PAGE_WORKSPACES_STORE_PATH": str(Path(tmp) / "pages.json"),
                "CONTENT_HUB_FEEDBACK_STORE_PATH": str(Path(tmp) / "feedback.json"),
                "PAGE_AUDITS_STORE_PATH": str(Path(tmp) / "page_audits.json"),
            }
            with patch.dict(os.environ, env, clear=False):
                listed = mcp_server.handle_request(
                    {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
                )
                names = {t["name"] for t in listed["result"]["tools"]}
                for expected in (
                    "list_page_workspaces",
                    "upsert_page_workspace",
                    "select_active_page_workspace",
                    "get_content_hub_posts",
                    "push_ads_feedback_to_content_hub",
                    "get_ai_activity_log",
                    "log_ai_decision",
                    "ingest_page_scan",
                    "run_page_ocr_and_audit",
                    "scan_page_via_meta_api",
                    "get_page_audits",
                ):
                    self.assertIn(expected, names)

                res_page = mcp_server.call_tool(
                    "upsert_page_workspace",
                    {"page_id": "pg_01", "page_name": "Page Test 1", "set_active": True},
                )
                self.assertFalse(res_page["isError"])

                res_dec = mcp_server.call_tool(
                    "log_ai_decision",
                    {
                        "title": "Tăng ngân sách Ad Set T2",
                        "summary": "CPA đang rẻ hơn 30% so với trung bình 14 ngày.",
                        "decision_type": "SCALE",
                        "page_id": "pg_01",
                    },
                )
                self.assertFalse(res_dec["isError"])

                res_log = mcp_server.call_tool("get_ai_activity_log", {"page_id": "pg_01"})
                self.assertFalse(res_log["isError"])
                sc = res_log["structuredContent"]
                self.assertGreaterEqual(sc["activity"]["count"], 2)
                self.assertEqual(sc["decisions"]["count"], 1)

    def test_web_app_ai_console_routes_and_csrf_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {
                "AI_ACTIVITY_STORE_PATH": str(Path(tmp) / "activity.json"),
                "PAGE_WORKSPACES_STORE_PATH": str(Path(tmp) / "pages.json"),
                "CONTENT_HUB_FEEDBACK_STORE_PATH": str(Path(tmp) / "feedback.json"),
            }
            with patch.dict(os.environ, env, clear=False):
                server = ThreadingHTTPServer(("127.0.0.1", 0), web_app.ApiHandler)
                port = server.server_address[1]
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    base = f"http://127.0.0.1:{port}"
                    with urlopen(f"{base}/ai", timeout=5) as resp:
                        self.assertEqual(resp.status, 200)
                        html = resp.read().decode("utf-8")
                        self.assertIn("AI Ads Operations Console", html)

                    # POST decision
                    req_dec = Request(
                        f"{base}/api/ai/decisions",
                        data=json.dumps({"title": "Đề xuất AI", "summary": "Tóm tắt"}).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urlopen(req_dec, timeout=5) as resp:
                        self.assertEqual(resp.status, 201)
                        dec_id = json.loads(resp.read().decode("utf-8"))["decision"]["id"]

                    # Status update without CSRF must fail 403
                    req_unauth = Request(
                        f"{base}/api/ai/decisions/{dec_id}/status",
                        data=json.dumps({"status": "APPLIED"}).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with self.assertRaises(HTTPError) as ctx:
                        urlopen(req_unauth, timeout=5)
                    self.assertEqual(ctx.exception.code, 403)

                    # Fetch approver session + CSRF, then update succeeds
                    with urlopen(f"{base}/api/auth/me", timeout=5) as resp:
                        cookie = resp.headers.get("Set-Cookie", "").split(";", 1)[0]
                        csrf = json.loads(resp.read().decode("utf-8"))["csrf_token"]
                    req_auth = Request(
                        f"{base}/api/ai/decisions/{dec_id}/status",
                        data=json.dumps({"status": "APPLIED"}).encode("utf-8"),
                        headers={
                            "Content-Type": "application/json",
                            "Cookie": cookie,
                            "X-CSRF-Token": csrf,
                        },
                        method="POST",
                    )
                    with urlopen(req_auth, timeout=5) as resp:
                        self.assertEqual(resp.status, 200)
                        body = json.loads(resp.read().decode("utf-8"))
                        self.assertEqual(body["decision"]["status"], "APPLIED")
                finally:
                    server.shutdown()
                    server.server_close()
                    thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
