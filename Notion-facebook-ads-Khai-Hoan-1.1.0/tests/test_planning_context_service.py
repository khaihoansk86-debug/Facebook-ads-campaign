import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ads_core.planning_context_service import (
    PlanningContextError,
    get_live_planner_context,
    get_planning_context,
    save_live_planner_context,
)


class PlanningContextServiceTests(unittest.TestCase):
    def _rules_path(self, temp_dir: str) -> Path:
        path = Path(temp_dir) / "rules.json"
        path.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "knowledge_version": "test-1",
                    "reviewed_at": "2026-08-21",
                    "budget_and_bidding": {
                        "implementation_status": {
                            "campaign_budget_publish": False,
                            "adset_budget_publish": True,
                            "advanced_bid_strategy_mapping": False,
                            "campaign_frequency_control_publish": False,
                        }
                    },
                    "placement_planning": {"operating_system_note_publish": False},
                    "inference_rules": [
                        {"id": "AUD-001", "rule": "Audience rule"},
                        {"id": "BUD-001", "rule": "Budget rule"},
                        {"id": "PLC-001", "rule": "Placement rule"},
                        {"id": "SAFE-001", "rule": "Safe rule"},
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        return path

    def test_context_derives_focus_and_returns_relevant_rules_and_catalog(self):
        fake_catalog = {
            "campaigns": [{"code": "ENG_BASE", "name": "Tương tác", "objectiveName": "Lượt tương tác"}],
            "adsets": [{"code": "ENG_VIDEO_COLD", "name": "Video lạnh", "performanceGoal": "ThruPlay", "funnelStage": "cold"}],
            "audiences": [{"code": "AUD_COLD", "name": "Nữ Phan Thiết", "originLabel": "Preset do người dùng tạo", "funnelStage": "cold"}],
            "budgets": [{"code": "BUD_50", "name": "50 USD/ngày", "summary": "Ad set daily"}],
            "placements": [{"code": "PLC_FB", "name": "Facebook Feed/Reels", "summary": "Mobile"}],
        }
        with tempfile.TemporaryDirectory() as temp_dir, patch(
            "ads_core.planning_context_service.public_catalog",
            return_value=fake_catalog,
        ):
            context = get_planning_context(
                intent="Tạo tệp khách lạnh Phan Thiết, ngân sách nhóm và chạy mobile Facebook reels",
                catalog_limit=3,
                rules_path=self._rules_path(temp_dir),
            )

        self.assertEqual(context["knowledge_version"], "test-1")
        self.assertIn("audience", context["focus"])
        self.assertIn("budget", context["focus"])
        self.assertIn("placement", context["focus"])
        rule_ids = {item["id"] for item in context["selected_rules"]}
        self.assertIn("AUD-001", rule_ids)
        self.assertIn("BUD-001", rule_ids)
        self.assertIn("PLC-001", rule_ids)
        self.assertTrue(context["tool_capabilities"]["adset_budget_publish"])
        self.assertFalse(context["tool_capabilities"]["campaign_budget_publish"])
        self.assertEqual(context["catalog_summary"]["counts"]["audiences"], 1)
        self.assertEqual(context["catalog_summary"]["adsets"][0]["funnelStage"], "cold")
        self.assertEqual(context["catalog_summary"]["audiences"][0]["funnelStage"], "cold")
        funnel_policy = " ".join(context["next_action_policy"])
        self.assertIn("get_funnel_map", funnel_policy)
        self.assertIn("gaps", funnel_policy)
        self.assertIn("overlaps", funnel_policy)

    def test_context_validates_limit_and_rules_file(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaises(PlanningContextError):
                get_planning_context(catalog_limit=0, rules_path=self._rules_path(temp_dir))
            bad_path = Path(temp_dir) / "bad.json"
            bad_path.write_text("[]", encoding="utf-8")
            with self.assertRaises(PlanningContextError):
                get_planning_context(rules_path=bad_path)

    def test_live_planner_context_is_saved_and_returned_to_gpt_context(self):
        fake_catalog = {
            "campaigns": [],
            "adsets": [],
            "audiences": [],
            "budgets": [],
            "placements": [],
        }
        with tempfile.TemporaryDirectory() as temp_dir, patch(
            "ads_core.planning_context_service.public_catalog",
            return_value=fake_catalog,
        ):
            live_path = Path(temp_dir) / "live.json"
            saved = save_live_planner_context(
                {
                    "session_id": "browser-1",
                    "active_tab": "planner",
                    "planner_mode": "funnel",
                    "links": ["https://facebook.com/post-a", "https://facebook.com/post-b"],
                    "selected_links": ["https://facebook.com/post-b"],
                    "link_metadata": {
                        "https://facebook.com/post-b": {
                            "page_id": "222",
                            "page_name": "Khai Hoan Spa",
                        },
                        "https://facebook.com/not-in-plan": {
                            "page_id": "999",
                            "page_name": "Ignored",
                        },
                    },
                    "creative_previews": {
                        "https://facebook.com/post-b": {
                            "status": "ready",
                            "message": "Bài trị mụn tuổi dậy thì",
                            "media_type": "photo",
                        }
                    },
                    "flows": [
                        {
                            "id": "flow-1",
                            "campaign_code": "ENG_BASE",
                            "adset_code": "ENG_POST_COLD",
                            "link_urls": ["https://facebook.com/post-b"],
                        }
                    ],
                    "plan_note": "Ưu tiên tầng lạnh",
                },
                store_path=live_path,
            )
            context = get_planning_context(
                rules_path=self._rules_path(temp_dir),
                live_session_id="browser-1",
                live_context_path=live_path,
            )
            direct = get_live_planner_context(session_id="browser-1", store_path=live_path)

        self.assertEqual(saved["summary"]["selected_count"], 1)
        self.assertEqual(saved["planner_mode"], "funnel")
        self.assertEqual(direct["selected_posts"][0]["page_name"], "Khai Hoan Spa")
        self.assertNotIn("https://facebook.com/not-in-plan", direct["link_metadata"])
        self.assertTrue(context["live_planner_context"]["available"])
        self.assertEqual(
            context["live_planner_context"]["selected_posts"][0]["message"],
            "Bài trị mụn tuổi dậy thì",
        )


    def test_live_planner_context_normalizes_unknown_planner_mode_to_free(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            saved = save_live_planner_context(
                {"session_id": "browser-mode", "planner_mode": "invalid", "links": [], "flows": []},
                store_path=Path(temp_dir) / "live.json",
            )

        self.assertEqual(saved["planner_mode"], "free")


if __name__ == "__main__":
    unittest.main()
