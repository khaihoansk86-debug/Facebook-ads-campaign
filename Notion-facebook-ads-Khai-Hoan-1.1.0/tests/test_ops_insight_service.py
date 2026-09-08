import json
import tempfile
import unittest
from pathlib import Path

from ads_core.ops_insight_service import (
    OpsInsightValidationError,
    create_improvement_suggestion,
    list_improvement_suggestions,
    list_meta_errors,
    record_meta_publish_exception,
    record_meta_publish_result,
)


class OpsInsightServiceTests(unittest.TestCase):
    def test_record_meta_publish_result_stores_only_failures_and_sanitizes_secret_text(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store_path = Path(temp_dir) / "ops.json"
            created = record_meta_publish_result(
                {
                    "id": "review-1",
                    "status": "META_PARTIAL",
                    "payload": {"plan_note": "Test plan"},
                },
                {
                    "created": 1,
                    "failed": 2,
                    "write_mode": "PAUSED_ONLY",
                    "account": {"id": "act_123"},
                    "failures": [
                        {
                            "stage": "adset",
                            "campaign_name": "Camp A",
                            "adset_name": "Adset A",
                            "message": "Thiếu quyền ads_management access_token=secret-token",
                            "code": 100,
                            "subcode": 33,
                        },
                        {
                            "stage": "creative",
                            "campaign_name": "Camp B",
                            "message": "Creative không hợp lệ bearer abc",
                        },
                    ],
                },
                store_path=store_path,
            )
            empty = record_meta_publish_result(
                {"id": "review-2"},
                {"created": 1, "failed": 0, "failures": []},
                store_path=store_path,
            )
            listed = list_meta_errors(status="OPEN", limit=10, store_path=store_path)

        self.assertEqual(len(created), 2)
        self.assertEqual(empty, [])
        self.assertEqual(listed["summary"]["matched"], 2)
        self.assertEqual(listed["errors"][0]["category"], "META_PERMISSION")
        self.assertEqual(listed["errors"][1]["category"], "META_CREATIVE")
        serialized = json.dumps(listed, ensure_ascii=False)
        self.assertNotIn("secret-token", serialized)
        self.assertNotIn("bearer abc", serialized.casefold())
        self.assertIn("đã ẩn", serialized)

    def test_list_meta_errors_filters_category_and_validates_limit(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store_path = Path(temp_dir) / "ops.json"
            record_meta_publish_result(
                {"id": "review-1"},
                {
                    "failed": 2,
                    "failures": [
                        {"stage": "campaign", "message": "Campaign lỗi"},
                        {"stage": "publish", "message": "Không thể kết nối Meta API"},
                    ],
                },
                store_path=store_path,
            )

            connection = list_meta_errors(category="META_CONNECTION", store_path=store_path)

        self.assertEqual(connection["summary"]["matched"], 1)
        self.assertEqual(connection["errors"][0]["category"], "META_CONNECTION")
        with self.assertRaises(OpsInsightValidationError):
            list_meta_errors(limit=0, store_path=store_path)

    def test_record_meta_publish_exception_creates_open_publish_error(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store_path = Path(temp_dir) / "ops.json"
            item = record_meta_publish_exception(
                {"id": "review-1", "status": "APPROVED"},
                RuntimeError("Meta connect timeout"),
                store_path=store_path,
            )

        self.assertEqual(item["category"], "META_CONNECTION")
        self.assertEqual(item["status"], "OPEN")

    def test_create_and_list_improvement_suggestions(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store_path = Path(temp_dir) / "ops.json"
            suggestion = create_improvement_suggestion(
                {
                    "area": "compiler",
                    "priority": "P1",
                    "title": "Dịch lỗi Meta rõ hơn",
                    "problem": "GPT không biết ad nào lỗi.",
                    "proposed_change": "Ghi stage, campaign, adset và message vào sổ lỗi.",
                    "requested_by": "GPT MCP",
                },
                store_path=store_path,
            )
            listed = list_improvement_suggestions(status="PROPOSED", store_path=store_path)

        self.assertEqual(suggestion["status"], "PROPOSED")
        self.assertEqual(listed["summary"]["matched"], 1)
        self.assertEqual(listed["suggestions"][0]["title"], "Dịch lỗi Meta rõ hơn")

    def test_create_improvement_suggestion_requires_core_fields(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store_path = Path(temp_dir) / "ops.json"
            with self.assertRaises(OpsInsightValidationError):
                create_improvement_suggestion(
                    {
                        "area": "unknown",
                        "title": "Thiếu",
                        "problem": "Thiếu",
                        "proposed_change": "Thiếu",
                        "requested_by": "GPT",
                    },
                    store_path=store_path,
                )
            with self.assertRaises(OpsInsightValidationError):
                create_improvement_suggestion(
                    {"area": "ui", "title": "Thiếu", "problem": "Thiếu", "requested_by": "GPT"},
                    store_path=store_path,
                )


if __name__ == "__main__":
    unittest.main()
