import unittest
from unittest.mock import MagicMock

from ads_core.meta_delivery_service import get_meta_delivery_issues
from ads_core.meta_service import MetaApiError, MetaConfig, MetaValidationError


def config():
    return MetaConfig(
        access_token="secret-token",
        api_version="v25.0",
        ad_account_id="act_1",
        page_id="page-1",
        adset_template_map={},
        default_adset_template_id="",
        allow_default_template=False,
        test_mode=True,
    )


class MetaDeliveryServiceTests(unittest.TestCase):
    def test_groups_errors_review_and_paused_ads(self):
        client = MagicMock()
        client.get.return_value = {
            "data": [
                {
                    "id": "101",
                    "name": "Rejected ad",
                    "status": "ACTIVE",
                    "effective_status": "WITH_ISSUES",
                    "issues_info": [
                        {
                            "error_summary": "Không thể chạy quảng cáo",
                            "error_message": "Nội dung bị từ chối",
                        }
                    ],
                    "campaign": {"id": "201", "name": "Messages", "effective_status": "ACTIVE"},
                    "adset": {"id": "301", "name": "Warm", "effective_status": "ACTIVE"},
                    "creative": {"id": "401", "effective_object_story_id": "page_1"},
                },
                {
                    "id": "102",
                    "name": "Pending ad",
                    "status": "ACTIVE",
                    "effective_status": "PENDING_REVIEW",
                    "campaign": {"id": "201", "name": "Messages"},
                    "adset": {"id": "302", "name": "Hot"},
                },
                {
                    "id": "103",
                    "name": "Paused ad",
                    "status": "PAUSED",
                    "configured_status": "PAUSED",
                    "effective_status": "PAUSED",
                    "campaign": {"id": "202", "name": "Awareness"},
                    "adset": {"id": "303", "name": "Cold"},
                },
                {
                    "id": "104",
                    "name": "Healthy ad",
                    "status": "ACTIVE",
                    "effective_status": "ACTIVE",
                    "campaign": {"id": "202", "name": "Awareness"},
                    "adset": {"id": "303", "name": "Cold"},
                },
            ]
        }

        result = get_meta_delivery_issues(config(), client)

        self.assertEqual(result["summary"]["scanned"], 4)
        self.assertEqual(result["summary"]["delivering"], 1)
        self.assertEqual(result["summary"]["action_required"], 1)
        self.assertEqual(
            [item["category"] for item in result["items"]],
            ["error", "review", "paused"],
        )
        self.assertIn("Nội dung bị từ chối", result["items"][0]["issues"])
        self.assertIn("selected_ad_ids=101", result["items"][0]["ads_manager_url"])
        self.assertNotIn("access_token", str(result))

    def test_follows_cursor_without_using_paging_url(self):
        client = MagicMock()
        client.get.side_effect = [
            {
                "data": [{"id": "101", "name": "One", "effective_status": "ACTIVE"}],
                "paging": {
                    "cursors": {"after": "safe-cursor"},
                    "next": "https://graph.example/with-token",
                },
            },
            {"data": [{"id": "102", "name": "Two", "effective_status": "DISAPPROVED"}]},
        ]

        result = get_meta_delivery_issues(config(), client)

        self.assertEqual(result["summary"]["scanned"], 2)
        self.assertEqual(result["items"][0]["id"], "102")
        second_call = client.get.call_args_list[1]
        self.assertEqual(second_call.args[0], "act_1/ads")
        self.assertEqual(second_call.kwargs["after"], "safe-cursor")

    def test_rejects_scan_limit_before_calling_meta(self):
        client = MagicMock()
        with self.assertRaisesRegex(MetaValidationError, "1 đến 5000"):
            get_meta_delivery_issues(config(), client, max_ads=0)
        client.get.assert_not_called()

    def test_rejects_malformed_ads_collection(self):
        client = MagicMock()
        client.get.return_value = {"data": {"id": "not-a-list"}}
        with self.assertRaisesRegex(MetaApiError, "danh sách quảng cáo"):
            get_meta_delivery_issues(config(), client)


if __name__ == "__main__":
    unittest.main()
