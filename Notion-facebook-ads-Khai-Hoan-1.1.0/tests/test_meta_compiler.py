import unittest

from ads_core.meta_compiler import MetaCompilerError, bind_meta_templates, compile_tool_plan


def planned_flow(code="ENG_POST_COLD", goal="Tối đa hóa lượt tương tác với bài viết"):
    return {
        "position": 1,
        "campaign_code": "ENG_BASE",
        "campaign_name": "Lượt tương tác",
        "campaign_mode": "new",
        "meta_campaign_id": None,
        "adset_code": code,
        "adset_name": "Nhóm thử",
        "conversion_location": "Trên quảng cáo của bạn",
        "performance_goal": goal,
        "custom_budget_values": {"Ngân sách/ngày": "50"},
        "budget_level": "Ad set",
        "bid_strategy": "Mức cao nhất (Highest volume)",
        "frequency_count": None,
        "frequency_window_days": None,
        "placement_note": "",
        "audience_note": "",
        "notion_values": {},
        "start_time": "2026-08-21T09:00+07:00",
        "end_time": None,
    }


class MetaCompilerTests(unittest.TestCase):
    def compile(self, flow=None, template_map=None):
        return compile_tool_plan(
            {"flows": [flow or planned_flow()]},
            currency="USD",
            template_map=template_map or {"ENG_POST_COLD": "template-1"},
            minor_amount=lambda value, _currency: int(float(value) * 100),
            targeting_translator=lambda _values: {"publisher_platforms": ["facebook"]},
        )

    def test_compiles_tool_language_to_versioned_meta_ir(self):
        result = self.compile()
        flow = result["flows"][0]
        self.assertEqual(result["compiler_version"], "1.0.0")
        self.assertEqual(flow["objective"], "OUTCOME_ENGAGEMENT")
        self.assertEqual(flow["contract"]["optimization_goals"], ["POST_ENGAGEMENT"])
        self.assertEqual(flow["meta_bid_strategy"], "LOWEST_COST_WITHOUT_CAP")
        self.assertEqual(flow["budget_minor"], 5000)

    def test_rejects_performance_goal_drift_from_catalog_contract(self):
        with self.assertRaisesRegex(MetaCompilerError, "hợp đồng chuẩn"):
            self.compile(planned_flow(goal="Tối đa hóa số lượt xem ThruPlay"))

    def test_rejects_unapproved_adset_contract(self):
        with self.assertRaisesRegex(MetaCompilerError, "chưa có hợp đồng Meta"):
            self.compile(
                planned_flow(code="UNKNOWN", goal="Không rõ"),
                template_map={"UNKNOWN": "template-x"},
            )

    def test_best_effort_keeps_valid_flow_and_hands_off_unapproved_flow(self):
        valid = planned_flow()
        blocked = planned_flow(code="UNKNOWN", goal="Không rõ")
        blocked["position"] = 2

        result = compile_tool_plan(
            {"flows": [valid, blocked]},
            currency="USD",
            template_map={"ENG_POST_COLD": "template-1", "UNKNOWN": "template-x"},
            minor_amount=lambda value, _currency: int(float(value) * 100),
            targeting_translator=lambda _values: {},
            allow_partial=True,
        )

        self.assertEqual([flow["position"] for flow in result["flows"]], [1])
        self.assertEqual([flow["position"] for flow in result["blocked_flows"]], [2])
        self.assertEqual(result["blocked_flows"][0]["publish_level"], "campaign")
        self.assertEqual(result["issues"][0]["code"], "ADSET_CONTRACT_MISSING")

    def test_rejects_advanced_bid_strategy_until_mapping_is_approved(self):
        flow = planned_flow()
        flow["bid_strategy"] = "Giới hạn giá thầu"
        with self.assertRaisesRegex(MetaCompilerError, "chưa có mapping Meta"):
            self.compile(flow)

    def test_binding_rejects_thruplay_template_for_post_engagement(self):
        compiled = self.compile()
        templates = {
            "template-1": {
                "id": "template-1",
                "name": "Video ThruPlay",
                "create_spec": {
                    "optimization_goal": "THRUPLAY",
                    "billing_event": "IMPRESSIONS",
                    "destination_type": "ON_VIDEO",
                },
            }
        }
        with self.assertRaisesRegex(MetaCompilerError, "cần mục tiêu tối ưu POST_ENGAGEMENT"):
            bind_meta_templates(compiled, templates)

    def test_binding_normalizes_highest_volume_without_copying_bid_amount(self):
        compiled = self.compile()
        templates = {
            "template-1": {
                "id": "template-1",
                "name": "Post Engagement",
                "create_spec": {
                    "optimization_goal": "POST_ENGAGEMENT",
                    "billing_event": "IMPRESSIONS",
                    "destination_type": "ON_POST",
                    "bid_strategy": "COST_CAP",
                    "bid_amount": 5,
                },
            }
        }
        result = bind_meta_templates(compiled, templates)
        spec = result["flows"][0]["source_adset"]["create_spec"]
        self.assertEqual(result["status"], "READY_FOR_META_REVIEW")
        self.assertEqual(spec["bid_strategy"], "LOWEST_COST_WITHOUT_CAP")
        self.assertNotIn("bid_amount", spec)

    def test_binding_removes_accelerated_delivery_for_automatic_bidding(self):
        compiled = self.compile()
        templates = {
            "template-1": {
                "id": "template-1",
                "name": "Post Engagement",
                "create_spec": {
                    "optimization_goal": "POST_ENGAGEMENT",
                    "billing_event": "IMPRESSIONS",
                    "destination_type": "ON_POST",
                    "pacing_type": ["standard", "accelerated"],
                },
            }
        }
        result = bind_meta_templates(compiled, templates)
        spec = result["flows"][0]["source_adset"]["create_spec"]
        self.assertEqual(spec["bid_strategy"], "LOWEST_COST_WITHOUT_CAP")
        self.assertNotIn("pacing_type", spec)

    def test_lead_messenger_contract_overrides_messenger_template_semantics(self):
        flow = planned_flow(
            code="LEAD_MESSENGER",
            goal="Tối đa hóa số khách hàng tiềm năng",
        )
        flow["campaign_code"] = "LEADS_BASE"
        flow["conversion_location"] = "Messenger"
        compiled = self.compile(flow, template_map={"LEAD_MESSENGER": "template-msg"})
        templates = {
            "template-msg": {
                "id": "template-msg",
                "name": "Messenger Conversations",
                "create_spec": {
                    "optimization_goal": "CONVERSATIONS",
                    "billing_event": "IMPRESSIONS",
                    "destination_type": "MESSENGER",
                    "promoted_object": {"page_id": "492651163923601"},
                    "targeting": {"geo_locations": {"countries": ["VN"]}},
                },
            }
        }

        result = bind_meta_templates(compiled, templates)

        ready = result["flows"][0]
        spec = ready["source_adset"]["create_spec"]
        self.assertEqual(ready["objective"], "OUTCOME_LEADS")
        self.assertEqual(spec["optimization_goal"], "LEAD_GENERATION")
        self.assertEqual(spec["billing_event"], "IMPRESSIONS")
        self.assertEqual(spec["destination_type"], "MESSENGER")
        self.assertEqual(spec["promoted_object"]["page_id"], "492651163923601")
        self.assertIn("geo_locations", spec["targeting"])


if __name__ == "__main__":
    unittest.main()
