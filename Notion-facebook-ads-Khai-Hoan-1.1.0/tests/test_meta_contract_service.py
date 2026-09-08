import unittest

from ads_core.meta_contract_service import (
    META_BLOCKED,
    META_CHECK_UNAVAILABLE,
    META_READY,
    META_READY_WITH_HANDOFF,
    build_meta_publish_check,
)
from ads_core.meta_service import MetaApiError, MetaConfig, MetaValidationError


class MetaContractServiceTests(unittest.TestCase):
    def config(self):
        return MetaConfig(
            access_token="token",
            api_version="v25.0",
            ad_account_id="act_1",
            page_id="123",
            adset_template_map={},
            default_adset_template_id="",
            allow_default_template=False,
            test_mode=True,
        )

    def test_build_meta_publish_check_returns_compact_ready_result(self):
        def fake_preview(payload, config):
            return {
                "write_mode": "PAUSED_ONLY",
                "publish_status": "PAUSED",
                "account": {"id": "act_1", "currency": "USD"},
                "summary": {"ads_count": 2},
                "compiler": {
                    "version": "1.0.0",
                    "knowledge_version": "1.4.2",
                    "status": "READY_FOR_META_REVIEW",
                    "checks": [{"field": "optimization_goal", "status": "MATCHED"}],
                    "warnings": [],
                },
                "links": [{"url": "https://facebook.com/post/1", "object_story_id": "123_456"}],
                "flows": [
                    {
                        "position": 1,
                        "campaign_code": "ENG_BASE",
                        "campaign_name": "Engagement",
                        "adset_code": "ENG_POST_COLD",
                        "adset_name": "Cold",
                        "objective": "OUTCOME_ENGAGEMENT",
                        "performance_goal": "Post engagement",
                        "source_adset_id": "111",
                        "source_adset": {"name": "Template"},
                        "links": [{"url": "https://facebook.com/post/1"}],
                    }
                ],
            }

        result = build_meta_publish_check({"links": []}, self.config(), preview_func=fake_preview)

        self.assertEqual(result["status"], META_READY)
        self.assertTrue(result["can_publish"])
        self.assertEqual(result["compiler"]["checks"][0]["status"], "MATCHED")
        self.assertEqual(result["flows"][0]["source_adset_name"], "Template")
        self.assertNotIn("access_token", str(result))

    def test_build_meta_publish_check_converts_missing_config_to_unavailable(self):
        def missing_config(_payload, _config):
            raise MetaValidationError("Thiếu cấu hình Meta backend: META_ACCESS_TOKEN.")

        result = build_meta_publish_check({}, self.config(), preview_func=missing_config)

        self.assertEqual(result["status"], META_CHECK_UNAVAILABLE)
        self.assertFalse(result["can_publish"])
        self.assertEqual(result["issues"][0]["code"], "META_CONFIG_UNAVAILABLE")

    def test_network_category_is_preserved_for_reviewer_diagnostics(self):
        def blocked_network(_payload, _config):
            raise MetaApiError(
                "[META_SOCKET_BLOCKED] Python bị Windows chặn kết nối HTTPS tới Meta.",
                category="META_SOCKET_BLOCKED",
                user_action="Cho phép Python truy cập TCP 443.",
                retryable=True,
            )

        result = build_meta_publish_check({}, self.config(), preview_func=blocked_network)

        self.assertEqual(result["status"], META_CHECK_UNAVAILABLE)
        self.assertEqual(result["issues"][0]["code"], "META_SOCKET_BLOCKED")

    def test_partial_preview_remains_publishable_and_exposes_operator_handoff(self):
        def partial_preview(_payload, _config):
            return {
                "write_mode": "PAUSED_ONLY",
                "publish_status": "PAUSED",
                "account": {"id": "act_1", "currency": "USD"},
                "summary": {"ads_count": 2},
                "compiler": {
                    "version": "1.0.0",
                    "knowledge_version": "1.4.2",
                    "status": "READY_WITH_HANDOFF",
                    "checks": [],
                    "warnings": [],
                    "issues": [{
                        "code": "PAGES_MESSAGING_MISSING",
                        "message": "Ads thủ cần hoàn thiện quảng cáo Messenger.",
                        "flow_position": 2,
                    }],
                },
                "links": [],
                "flows": [{"position": 1, "objective": "OUTCOME_ENGAGEMENT", "links": []}],
                "blocked_flows": [{
                    "position": 2,
                    "objective": "OUTCOME_ENGAGEMENT",
                    "publish_level": "campaign",
                    "issues": [{"code": "ADSET_CONTRACT_MISSING", "message": "Cần Ads thủ hoàn thiện."}],
                    "links": [],
                }],
            }

        result = build_meta_publish_check({}, self.config(), preview_func=partial_preview)

        self.assertEqual(result["status"], META_READY_WITH_HANDOFF)
        self.assertTrue(result["can_publish"])
        self.assertEqual(len(result["issues"]), 2)
        self.assertEqual(result["blocked_flows"][0]["publish_level"], "campaign")

    def test_mixed_page_flow_is_blocked_before_meta_preview(self):
        called = False

        def should_not_run(_payload, _config):
            nonlocal called
            called = True
            return {}

        links = ["https://facebook.com/a", "https://facebook.com/b"]
        result = build_meta_publish_check(
            {
                "links": links,
                "flows": [{"link_urls": links}],
                "link_metadata": {
                    links[0]: {"page_id": "111"},
                    links[1]: {"page_id": "222"},
                },
            },
            self.config(),
            preview_func=should_not_run,
        )

        self.assertEqual(result["status"], META_BLOCKED)
        self.assertEqual(result["issues"][0]["code"], "FLOW_MIXED_PAGES")
        self.assertFalse(result["can_publish"])
        self.assertFalse(called)


if __name__ == "__main__":
    unittest.main()
