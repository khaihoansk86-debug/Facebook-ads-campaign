import json
import os
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from ads_core.planner_catalog import load_planner_bundles
from ads_core.review_service import (
    ReviewValidationError,
    decide_review,
    delete_review,
    get_review,
    list_reviews,
    publish_review,
    submit_review,
)


class ReviewServiceTests(unittest.TestCase):
    def setUp(self):
        self.previous_user_bundles_path = os.environ.get("PLANNER_USER_BUNDLES_PATH")
        os.environ["PLANNER_USER_BUNDLES_PATH"] = "disabled"
        self.temp_dir = tempfile.TemporaryDirectory()
        self.store_path = Path(self.temp_dir.name) / "reviews.json"
        self.payload = {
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
            "submitted_by": "Content A",
        }

    def tearDown(self):
        self.temp_dir.cleanup()
        if self.previous_user_bundles_path is None:
            os.environ.pop("PLANNER_USER_BUNDLES_PATH", None)
        else:
            os.environ["PLANNER_USER_BUNDLES_PATH"] = self.previous_user_bundles_path

    def test_plan_name_survives_snapshot_and_deduplicates(self):
        self.payload['plan_name'] = 'Tu do | KH | Tin nhan | Cham soc da | 2026-10-16'
        review, _ = submit_review(self.payload, self.store_path)
        self.assertEqual(review['payload']['plan_name'], self.payload['plan_name'])
        self.assertEqual(review['plan_name'], self.payload['plan_name'])
        self.assertEqual(list_reviews(self.store_path)[0]['plan_name'], self.payload['plan_name'])
        _, duplicate = submit_review(self.payload, self.store_path)
        self.assertTrue(duplicate)

    def test_plan_destination_survives_snapshot_and_changes_hash(self):
        self.payload['plan_destination'] = {'account_id':'act_123','account_name':'Account A','page_id':'456','page_name':'Page A'}
        review, _ = submit_review(self.payload, self.store_path)
        self.assertEqual(review['payload']['plan_destination'], self.payload['plan_destination'])
        _, duplicate = submit_review(self.payload, self.store_path)
        self.assertTrue(duplicate)
        self.payload['plan_destination']['account_id'] = 'act_789'
        other, duplicate = submit_review(self.payload, self.store_path)
        self.assertFalse(duplicate)
        self.assertNotEqual(other['id'],review['id'])

    def test_submit_builds_meta_style_tree_and_deduplicates(self):
        review, duplicate = submit_review(self.payload, self.store_path)
        second, second_duplicate = submit_review(self.payload, self.store_path)

        self.assertFalse(duplicate)
        self.assertTrue(second_duplicate)
        self.assertEqual(second["id"], review["id"])
        self.assertEqual(review["status"], "PENDING_REVIEW")
        self.assertEqual(review["summary"]["campaigns_count"], 1)
        self.assertEqual(review["summary"]["adsets_count"], 1)
        self.assertEqual(review["summary"]["ads_count"], 2)
        self.assertEqual(len(review["tree"][0]["adsets"][0]["ads"]), 2)
        self.assertEqual(review["source"], "web")
        self.assertEqual(review["meta_check"]["status"], "META_CHECK_UNAVAILABLE")
        self.assertNotIn("payload", list_reviews(self.store_path)[0])

    def test_submit_stores_meta_dry_run_check_without_changing_dedup_hash(self):
        calls = []

        def fake_meta_check(snapshot):
            calls.append(snapshot)
            return {
                "status": "META_READY",
                "ok": True,
                "checked_at": "2026-08-23T00:00:00+00:00",
                "can_publish": True,
                "compiler": {"version": "1.0.0", "checks": [{"status": "MATCHED"}]},
            }

        review, duplicate = submit_review(
            {**self.payload, "submission_source": "mcp_chatgpt"},
            self.store_path,
            meta_preview_func=fake_meta_check,
        )
        second, second_duplicate = submit_review(
            {**self.payload, "submission_source": "mcp_chatgpt"},
            self.store_path,
            meta_preview_func=fake_meta_check,
        )

        self.assertFalse(duplicate)
        self.assertTrue(second_duplicate)
        self.assertEqual(second["id"], review["id"])
        self.assertEqual(review["source"], "mcp_chatgpt")
        self.assertEqual(review["meta_check"]["status"], "META_READY")
        self.assertEqual(len(calls), 1)

    def test_notion_only_review_keeps_source_and_skips_meta_preview(self):
        notion_payload = deepcopy(self.payload)
        notion_payload["links"] = []
        notion_payload["content_refs"] = [
            {
                "type": "notion_view",
                "id": "notion-hot-content",
                "url": "https://www.notion.so/khai-hoan/hot-content-123",
                "name": "Tầng 3 — Nội dung khách nóng",
                "page_id": "492651163923601",
                "page_name": "Khải Hoàn Skincare",
                "funnel_stage": "hot",
                "scope_note": "Chọn nội dung đã hoàn thành.",
            }
        ]
        notion_payload["flows"][0]["link_urls"] = []
        notion_payload["flows"][0]["content_ref_ids"] = ["notion-hot-content"]
        notion_payload["flows"][0]["creative_mode"] = "new_creative"
        calls = []

        review, duplicate = submit_review(
            notion_payload,
            self.store_path,
            meta_preview_func=lambda snapshot: calls.append(snapshot) or {"status": "META_READY"},
        )
        second, second_duplicate = submit_review(
            notion_payload,
            self.store_path,
            meta_preview_func=lambda snapshot: calls.append(snapshot) or {"status": "META_READY"},
        )

        ad = review["tree"][0]["adsets"][0]["ads"][0]
        self.assertFalse(duplicate)
        self.assertTrue(second_duplicate)
        self.assertEqual(second["id"], review["id"])
        self.assertEqual(review["payload"]["content_refs"][0]["id"], "notion-hot-content")
        self.assertEqual(ad["source_type"], "notion_view")
        self.assertEqual(ad["funnel_stage"], "hot")
        self.assertEqual(review["meta_check"]["code"], "META_CHECK_NOT_APPLICABLE_NOTION_SOURCE")
        self.assertEqual(calls, [])

    def test_notion_article_review_keeps_article_and_parent_source_links(self):
        payload = deepcopy(self.payload)
        payload["links"] = []
        payload["content_refs"] = [{
            "type": "notion_page",
            "id": "notion-item-one",
            "url": "https://app.notion.com/p/article-one",
            "name": "Article one",
            "source_url": "https://app.notion.com/p/warm-source",
            "source_name": "Warm source",
            "funnel_stage": "warm",
            "summary": "Video testimonial",
        }]
        payload["flows"][0]["link_urls"] = []
        payload["flows"][0]["content_ref_ids"] = ["notion-item-one"]
        payload["flows"][0]["creative_mode"] = "new_creative"

        review, _ = submit_review(payload, self.store_path)
        ad = review["tree"][0]["adsets"][0]["ads"][0]

        self.assertEqual(ad["source_type"], "notion_page")
        self.assertEqual(ad["link"], "https://app.notion.com/p/article-one")
        self.assertEqual(ad["source_url"], "https://app.notion.com/p/warm-source")
        self.assertEqual(ad["source_name"], "Warm source")

    def test_snapshot_and_review_tree_keep_planner_handoff_notes(self):
        self.payload["plan_note"] = "  Content cần duyệt hướng phễu.  "
        self.payload["flows"][0].update(
            {
                "content_note": "  Bài chứng thực khách hàng.  ",
                "ai_note": "  Ưu tiên retarget người xem video.  ",
                "operator_note": "  Chờ kiểm tra ngân sách.  ",
                "handoff_status": "READY_FOR_REVIEW",
            }
        )

        review, _ = submit_review(self.payload, self.store_path)
        adset = review["tree"][0]["adsets"][0]

        self.assertEqual(review["payload"]["plan_note"], "Content cần duyệt hướng phễu.")
        self.assertEqual(review["payload"]["flows"][0]["content_note"], "Bài chứng thực khách hàng.")
        self.assertEqual(adset["ai_note"], "Ưu tiên retarget người xem video.")
        self.assertEqual(adset["operator_note"], "Chờ kiểm tra ngân sách.")
        self.assertEqual(adset["handoff_status"], "READY_FOR_REVIEW")

    def test_snapshot_and_review_tree_keep_page_labels(self):
        self.payload["link_metadata"] = {
            self.payload["links"][0]: {"page_id": "111", "page_name": "Khai Hoan Main Page"},
            self.payload["links"][1]: {"page_id": "222", "page_name": "Khai Hoan Spa Page"},
            "https://facebook.com/not-in-plan": {"page_id": "999", "page_name": "Ignored Page"},
        }

        review, _ = submit_review(self.payload, self.store_path)
        ads = review["tree"][0]["adsets"][0]["ads"]

        self.assertEqual(
            review["payload"]["link_metadata"][self.payload["links"][0]]["page_name"],
            "Khai Hoan Main Page",
        )
        self.assertNotIn("https://facebook.com/not-in-plan", review["payload"]["link_metadata"])
        self.assertEqual(ads[0]["page_id"], "111")
        self.assertEqual(ads[0]["page_name"], "Khai Hoan Main Page")
        self.assertEqual(ads[1]["page_id"], "222")
        self.assertEqual(ads[1]["page_name"], "Khai Hoan Spa Page")

    def test_review_tree_shows_custom_audience_handoff_note(self):
        catalog = deepcopy(load_planner_bundles())
        audience = next(
            item for item in catalog["audiencePresets"] if item["code"] == "AUD_ENGAGED_PAGE_365D"
        )
        audience["notionValues"].pop("Đối tượng tuỳ chỉnh", None)
        audience["notionValues"]["Nguồn đối tượng"] = "Trang Facebook"
        audience["notionValues"]["Ghi chú đối tượng"] = "Người đã nhắn tin Page 365 ngày."
        self.payload["flows"][0]["audience_codes"] = [audience["code"]]

        with patch("ads_core.planner_service.load_planner_bundles", return_value=catalog):
            review, _ = submit_review(self.payload, self.store_path)

        self.assertEqual(
            review["tree"][0]["adsets"][0]["audience_source"],
            "Trang Facebook",
        )
        self.assertEqual(
            review["tree"][0]["adsets"][0]["audience_note"],
            "Người đã nhắn tin Page 365 ngày.",
        )

    def test_review_tree_shows_device_handoff_note(self):
        catalog = deepcopy(load_planner_bundles())
        placement = next(
            item for item in catalog["placementPresets"] if item["code"] == "PLC_FB_MSG_MOBILE"
        )
        placement["notionValues"]["Ghi chú thiết bị"] = "Ưu tiên Android."

        with patch("ads_core.planner_service.load_planner_bundles", return_value=catalog):
            review, _ = submit_review(self.payload, self.store_path)

        self.assertEqual(review["tree"][0]["adsets"][0]["placement_note"], "Ưu tiên Android.")

    def test_note_change_creates_a_new_review_instead_of_deduplicating(self):
        self.payload["plan_note"] = "Phương án A"
        first, _ = submit_review(self.payload, self.store_path)
        self.payload["plan_note"] = "Phương án B"
        second, duplicate = submit_review(self.payload, self.store_path)

        self.assertFalse(duplicate)
        self.assertNotEqual(first["id"], second["id"])

    def test_delete_review_removes_only_local_snapshot(self):
        review, _ = submit_review(self.payload, self.store_path)

        deleted = delete_review(review["id"], self.store_path)

        self.assertEqual(deleted["id"], review["id"])
        self.assertEqual(list_reviews(self.store_path), [])
        with self.assertRaises(ReviewValidationError):
            delete_review(review["id"], self.store_path)

    def test_delete_review_refuses_while_publishing(self):
        review, _ = submit_review(self.payload, self.store_path)
        store = json.loads(self.store_path.read_text(encoding="utf-8"))
        store["reviews"][0]["status"] = "PUBLISHING"
        self.store_path.write_text(
            json.dumps(store, ensure_ascii=False),
            encoding="utf-8",
        )

        with self.assertRaisesRegex(ReviewValidationError, "đang tạo tài sản"):
            delete_review(review["id"], self.store_path)
        self.assertEqual(get_review(review["id"], self.store_path)["status"], "PUBLISHING")

    def test_approval_is_required_before_publish(self):
        review, _ = submit_review(self.payload, self.store_path)
        with self.assertRaises(ReviewValidationError):
            publish_review(review["id"], lambda _payload: {"created": 2}, self.store_path)

        approved = decide_review(review["id"], "APPROVED", "IT A", "Đã kiểm tra", self.store_path)
        published = publish_review(
            review["id"],
            lambda payload: {"created": len(payload["links"]), "status": "created"},
            self.store_path,
        )

        self.assertEqual(approved["status"], "APPROVED")
        self.assertEqual(published["status"], "META_CREATED")
        self.assertEqual(published["meta_result"]["created"], 2)
        self.assertEqual(get_review(review["id"], self.store_path)["status"], "META_CREATED")

    def test_rejection_requires_reason(self):
        review, _ = submit_review(self.payload, self.store_path)
        with self.assertRaises(ReviewValidationError):
            decide_review(review["id"], "REJECTED", "IT A", "", self.store_path)

    def test_partial_publish_can_retry_only_unfinished_ads(self):
        review, _ = submit_review(self.payload, self.store_path)
        decide_review(review["id"], "APPROVED", "IT A", "", self.store_path)

        partial = publish_review(
            review["id"],
            lambda _payload: {
                "status": "partial",
                "created": 1,
                "skipped": 0,
                "failed": 1,
                "failures": [{"stage": "ad", "link": self.payload["links"][1], "message": "Rejected"}],
            },
            self.store_path,
        )
        completed = publish_review(
            review["id"],
            lambda _payload: {"status": "created", "created": 1, "skipped": 1, "failed": 0},
            self.store_path,
        )

        self.assertEqual(partial["status"], "META_PARTIAL")
        self.assertEqual(partial["meta_result"]["failures"][0]["stage"], "ad")
        self.assertEqual(completed["status"], "META_CREATED")
        self.assertEqual(completed["meta_result"]["skipped"], 1)


if __name__ == "__main__":
    unittest.main()
