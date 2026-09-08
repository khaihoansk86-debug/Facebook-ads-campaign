import os
import json
import tempfile
import threading
import unittest
from unittest.mock import patch, MagicMock
from pathlib import Path

from ai_core.ai_ledger_service import (
    load_ai_usage_ledger,
    set_ai_usage_baseline,
    record_ai_usage,
    DEFAULT_AI_LEDGER_PATH,
)
from ai_core.ai_client import AIClient, _friendly_ai_error, _offline_chat_response
from ai_core.orchestrator import (
    AIOrchestrator,
    AIValidationError,
    get_system_prompt,
    handle_ai_chat_request,
    infer_ai_scope,
    scoped_catalog,
    quick_chat_response,
)
from ai_core.knowledge_service import (
    KnowledgeValidationError,
    build_knowledge_context,
    get_knowledge_asset,
    get_quick_guide,
    load_business_rules,
    load_quick_guides,
)
from ai_core.ai_creative_service import analyze_creatives_service
from ads_core.meta_service import MetaConfig


class TestAICoreLedger(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp_dir.name) / "ai_usage_ledger.json"

    def tearDown(self):
        self.tmp_dir.cleanup()

    @patch("ai_core.ai_ledger_service._get_ledger_path")
    def test_record_and_load_ai_usage(self, mock_path):
        mock_path.return_value = self.tmp_path

        initial = load_ai_usage_ledger()
        self.assertEqual(initial["total_calls"], 0)

        recorded = record_ai_usage(
            prompt_tokens=100,
            completion_tokens=50,
            cost_usd=0.001,
            cost_vnd=25.4,
            calls=1
        )
        self.assertEqual(recorded["total_calls"], 1)
        self.assertEqual(recorded["total_tokens"], 150)
        self.assertEqual(recorded["total_cost_usd"], 0.001)
        self.assertEqual(recorded["total_cost_vnd"], 25.4)

        loaded = load_ai_usage_ledger()
        self.assertEqual(loaded["total_calls"], 1)
        self.assertEqual(loaded["total_tokens"], 150)

    @patch("ai_core.ai_ledger_service._get_ledger_path")
    def test_set_ai_usage_baseline(self, mock_path):
        mock_path.return_value = self.tmp_path

        updated = set_ai_usage_baseline(initial_vnd=50000.0, initial_calls=10)
        self.assertEqual(updated["initial_offset_vnd"], 50000.0)
        self.assertEqual(updated["initial_offset_calls"], 10)
        self.assertEqual(updated["total_cost_vnd"], 50000.0)

    @patch("ai_core.ai_ledger_service._get_ledger_path")
    def test_concurrent_usage_updates_are_not_lost(self, mock_path):
        mock_path.return_value = self.tmp_path
        workers = [
            threading.Thread(
                target=record_ai_usage,
                kwargs={
                    "prompt_tokens": 10,
                    "completion_tokens": 5,
                    "cost_usd": 0.001,
                    "cost_vnd": 25,
                },
            )
            for _ in range(20)
        ]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join()

        ledger = load_ai_usage_ledger()
        self.assertEqual(ledger["total_calls"], 20)
        self.assertEqual(ledger["total_tokens"], 300)
        self.assertEqual(ledger["total_cost_vnd"], 500)


class TestAIClient(unittest.TestCase):
    def test_winerror_10013_has_actionable_server_restart_message(self):
        message = _friendly_ai_error(
            OSError(10013, "An attempt was made to access a socket in a way forbidden by its access permissions")
        )
        self.assertIn("run_web_lan.bat", message)
        self.assertIn("TCP 443", message)
        self.assertNotIn("API key", message)

    def test_network_block_fallback_is_explicit_and_cannot_mutate_plan(self):
        result = _offline_chat_response()
        self.assertEqual(result["action"], "CHAT")
        self.assertTrue(result["payload"]["offline"])
        self.assertIn("ngoại tuyến", result["message"])
        self.assertIn("không tự điền flow", result["message"])

    def test_mock_mode_default_without_api_key(self):
        with patch.dict(os.environ, {}, clear=True):
            client = AIClient()
            self.assertTrue(client.mock_mode)
            res = client.call_ai_structured("system", "user request")
            self.assertEqual(res["status"], "success")

    def test_mock_mode_analyze_creative(self):
        with patch.dict(os.environ, {}, clear=True):
            client = AIClient()
            res = client.analyze_creative([])
            self.assertEqual(res["type"], "carousel")

    @patch("urllib.request.urlopen")
    def test_structured_response_accepts_json_wrapped_by_gemini_text(self, mock_urlopen):
        response_payload = {
            "candidates": [{
                "content": {
                    "parts": [{
                        "text": (
                            "Đây là kết quả theo yêu cầu:\n"
                            "```JSON\n"
                            '{"message":"Đã hiểu.","action":"CHAT","payload":{}}\n'
                            "```\n"
                            "Bạn hãy kiểm tra lại trước khi lưu."
                        )
                    }]
                },
                "finishReason": "STOP",
            }],
        }
        response = MagicMock()
        response.read.return_value = json.dumps(response_payload).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = response

        with patch.dict(os.environ, {"AI_API_KEY": "test-key", "GEMINI_MODEL": "gemini-test"}, clear=True):
            result = AIClient().call_ai_structured(
                "system",
                "user request",
                expected_schema={"type": "object"},
            )

        self.assertNotIn("error", result)
        self.assertEqual(result["action"], "CHAT")
        request_payload = json.loads(mock_urlopen.call_args.args[0].data.decode("utf-8"))
        self.assertEqual(request_payload["generationConfig"]["responseMimeType"], "application/json")
        self.assertEqual(request_payload["generationConfig"]["responseJsonSchema"], {"type": "object"})
        self.assertEqual(request_payload["generationConfig"]["maxOutputTokens"], 4096)

    @patch("urllib.request.urlopen")
    def test_structured_response_joins_all_text_parts(self, mock_urlopen):
        response_payload = {
            "candidates": [{
                "content": {
                    "parts": [
                        {"text": '{"message":"Đã hiểu.",' },
                        {"text": '"action":"CHAT","payload":{}}'},
                    ]
                },
                "finishReason": "STOP",
            }],
        }
        response = MagicMock()
        response.read.return_value = json.dumps(response_payload).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = response

        with patch.dict(os.environ, {"AI_API_KEY": "test-key", "GEMINI_MODEL": "gemini-test"}, clear=True):
            result = AIClient().call_ai_structured(
                "system",
                "user request",
                expected_schema={"type": "object"},
            )

        self.assertNotIn("error", result)
        self.assertEqual(result["action"], "CHAT")

    @patch("urllib.request.urlopen")
    def test_truncated_structured_response_returns_safe_actionable_error(self, mock_urlopen):
        response_payload = {
            "candidates": [{
                "content": {"parts": [{"text": '{"message":"Phản hồi đang bị cắt"'}]},
                "finishReason": "MAX_TOKENS",
            }],
        }
        response = MagicMock()
        response.read.return_value = json.dumps(response_payload).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = response

        with patch.dict(os.environ, {"AI_API_KEY": "test-key", "GEMINI_MODEL": "gemini-test"}, clear=True):
            result = AIClient().call_ai_structured(
                "system",
                "user request",
                expected_schema={"type": "object"},
            )

        self.assertIn("quá dài", result["error"])
        self.assertIn("chưa thay đổi kế hoạch", result["error"])
        self.assertNotIn("raw_response", result)


class TestAIOrchestrator(unittest.TestCase):
    @patch("ai_core.orchestrator.public_catalog")
    @patch.object(AIClient, "call_ai_structured")
    def test_build_funnel_empty_payload_is_blocked_before_frontend(self, mock_call, mock_catalog):
        mock_catalog.return_value = {
            "campaigns": [], "adsets": [], "audiences": [],
            "datasets": [], "budgets": [], "placements": [],
        }
        mock_call.return_value = {
            "action": "BUILD_FUNNEL",
            "message": "Đã tạo flow.",
            "payload": {},
        }

        result = AIOrchestrator().handle_user_command(
            "Tạo một flow ThruPlay",
            context={"activeTab": "planner"},
        )

        self.assertEqual(result["action"], "CHAT")
        self.assertEqual(result["data"], {})
        self.assertIn("chưa trả về flow", result["message"])

    @patch("ai_core.orchestrator.public_catalog")
    @patch.object(AIClient, "call_ai_structured")
    def test_build_funnel_uses_nested_schema_and_keeps_catalog_codes(self, mock_call, mock_catalog):
        mock_catalog.return_value = {
            "campaigns": [{"code": "ENG_BASE"}],
            "adsets": [{"code": "ENG_VIDEO_COLD", "campaignBundleCode": "ENG_BASE"}],
            "audiences": [{"code": "AUD_BROAD_PHAN_THIET"}],
            "datasets": [{"code": "DATASET_NONE"}],
            "budgets": [{"code": "BUD_TEST"}],
            "placements": [{"code": "PLC_TEST"}],
        }
        flow = {
            "campaign_code": "ENG_BASE",
            "adset_code": "ENG_VIDEO_COLD",
            "audience_codes": ["AUD_BROAD_PHAN_THIET"],
            "dataset_code": "DATASET_NONE",
            "budget_code": "BUD_TEST",
            "placement_code": "PLC_TEST",
        }
        mock_call.return_value = {
            "action": "BUILD_FUNNEL",
            "message": "Đã tạo một flow.",
            "payload": {"flows": [flow], "plan_note": "Ca thử"},
        }

        result = AIOrchestrator().handle_user_command(
            "Tạo một flow ThruPlay",
            context={"activeTab": "planner"},
        )

        self.assertEqual(result["action"], "BUILD_FUNNEL")
        self.assertEqual(result["data"]["flows"], [flow])
        schema = mock_call.call_args.kwargs["expected_schema"]
        flow_schema = schema["properties"]["payload"]["properties"]["flows"]
        self.assertEqual(flow_schema["minItems"], 1)
        self.assertIn("placement_code", flow_schema["items"]["required"])

    @patch.object(AIClient, "call_ai_structured")
    def test_explicit_feed_and_stories_override_wrong_ai_placement_defaults(self, mock_call):
        mock_call.return_value = {
            "action": "CREATE_PLACEMENT",
            "message": "Đã tạo Feed và Stories.",
            "payload": {
                "code": "PLC_AI_TEST",
                "name": "Feed và Stories",
                "notionValues": {
                    "Nền tảng quảng cáo": "Facebook",
                    "Thiết bị": "Di động",
                    "Ghi chú thiết bị": "iOS 18",
                    "Vị trí Facebook": "feed, facebook_reels, search",
                },
            },
        }
        result = AIOrchestrator().handle_user_command(
            "Tạo vị trí Facebook di động iOS 18 chỉ Feed và Stories",
            context={"activeTab": "placements"},
        )
        self.assertEqual(result["action"], "CREATE_PLACEMENT")
        self.assertEqual(result["data"]["notionValues"]["Vị trí Facebook"], "feed, story")

    @patch.object(AIClient, "call_ai_structured")
    def test_incomplete_ai_placement_is_changed_to_question(self, mock_call):
        mock_call.return_value = {
            "action": "CREATE_PLACEMENT",
            "message": "Đã tạo.",
            "payload": {"code": "PLC_AI_TEST", "name": "Thiếu dữ liệu", "notionValues": {}},
        }
        result = AIOrchestrator().handle_user_command(
            "Tạo bundle vị trí quảng cáo",
            context={"activeTab": "placements"},
        )
        self.assertEqual(result["action"], "CHAT")
        self.assertIn("hãy bổ sung", result["message"].casefold())

    @patch.object(AIClient, "call_ai_structured")
    def test_complete_ai_budget_keeps_authoritative_details(self, mock_call):
        mock_call.return_value = {
            "action": "CREATE_BUDGET",
            "message": "Đã tạo ngân sách nhóm.",
            "payload": {
                "code": "BUD_ADSET_DAILY_50",
                "name": "Ngân sách nhóm 50 mỗi ngày",
                "summary": "Không dùng mô tả này làm nguồn chuẩn",
                "notionValues": {
                    "Cấp ngân sách": "Ad set",
                    "Loại ngân sách": "Daily",
                    "Ngân sách/ngày": 50,
                    "Đơn vị tiền tệ": "Theo tiền tệ tài khoản",
                    "Số ngày chạy": 30,
                    "Chiến lược giá thầu": "Mức cao nhất (Highest volume)",
                    "Chia sẻ ngân sách nhóm": "Không bật",
                    "Ghi chú ngân sách": "Ads thủ kiểm tra lịch trước khi chạy.",
                },
            },
        }
        result = AIOrchestrator().handle_user_command(
            "Tạo ngân sách nhóm 50 mỗi ngày trong 30 ngày, không chia sẻ, mức cao nhất",
            context={"activeTab": "budgets"},
        )
        self.assertEqual(result["action"], "CREATE_BUDGET")
        self.assertEqual(result["data"]["notionValues"]["Cấp ngân sách"], "Ad set")
        self.assertEqual(result["data"]["notionValues"]["Ngân sách/ngày"], 50)

    @patch.object(AIClient, "call_ai_structured")
    def test_incomplete_ai_budget_is_changed_to_question(self, mock_call):
        mock_call.return_value = {
            "action": "CREATE_BUDGET",
            "message": "Đã tạo.",
            "payload": {
                "code": "BUD_INCOMPLETE",
                "name": "Thiếu thời gian",
                "notionValues": {
                    "Cấp ngân sách": "Ad set",
                    "Loại ngân sách": "Daily",
                    "Ngân sách/ngày": 50,
                },
            },
        }
        result = AIOrchestrator().handle_user_command(
            "Tạo bundle ngân sách nhóm 50 mỗi ngày",
            context={"activeTab": "budgets"},
        )
        self.assertEqual(result["action"], "CHAT")
        self.assertIn("chiến lược giá thầu", result["message"].casefold())
        self.assertEqual(result["data"], {})

    @patch.object(AIClient, "call_ai_structured")
    def test_ai_budget_without_duration_is_kept_with_a_soft_warning(self, mock_call):
        mock_call.return_value = {
            "action": "CREATE_BUDGET",
            "message": "Đã soạn ngân sách.",
            "payload": {
                "code": "BUD_DAILY_OPTIONAL_DURATION",
                "name": "Ngân sách ngày không chốt lịch",
                "notionValues": {
                    "Cấp ngân sách": "Ad set",
                    "Loại ngân sách": "Daily",
                    "Ngân sách/ngày": 50,
                    "Chiến lược giá thầu": "Mức cao nhất (Highest volume)",
                },
            },
        }

        result = AIOrchestrator().handle_user_command(
            "Tạo ngân sách nhóm 50 mỗi ngày, lịch để Ads thủ chọn sau",
            context={"activeTab": "budgets"},
        )

        self.assertEqual(result["action"], "CREATE_BUDGET")
        self.assertIn("cảnh báo", result["message"].casefold())
        self.assertIn("số ngày", result["message"].casefold())

    def test_intent_scope_routes_without_an_extra_ai_call(self):
        self.assertEqual(infer_ai_scope("so sánh ngân sách chiến dịch và nhóm", "planner"), "budgets")
        self.assertEqual(infer_ai_scope("chọn vị trí feed reels trên mobile", "planner"), "placements")
        self.assertEqual(infer_ai_scope("tạo tệp đối tượng tùy chỉnh", "planner"), "audiences")

    def test_scoped_catalog_omits_unrelated_sections(self):
        scoped = scoped_catalog({"audiencePresets": [1], "budgetPresets": [2], "placementPresets": [3]}, "budgets")
        self.assertEqual(scoped, {"budgetPresets": [2]})

    def test_scoped_catalog_accepts_the_public_catalog_shape_used_by_copilot(self):
        catalog = {
            "campaigns": [{"code": "ENG_BASE"}],
            "adsets": [{"code": "ENG_POST_COLD"}],
            "audiences": [{"code": "AUD_USER_REMARKETING"}],
            "datasets": [],
            "budgets": [{"code": "BUD_USER"}],
            "placements": [{"code": "PLC_USER"}],
        }

        scoped = scoped_catalog(catalog, "planner")

        self.assertEqual(scoped["campaigns"][0]["code"], "ENG_BASE")
        self.assertEqual(scoped["audiences"][0]["code"], "AUD_USER_REMARKETING")

    def test_greeting_is_answered_without_calling_gemini(self):
        result = quick_chat_response("xin chào")
        self.assertEqual(result["action"], "CHAT")
        self.assertIn("Xin chào", result["message"])
        self.assertIsNone(quick_chat_response("lập phễu ba tầng"))

    def test_versioned_meta_ads_rules_are_loadable(self):
        rules = load_business_rules()
        self.assertEqual(rules["knowledge_version"], "1.4.2")
        self.assertIn("custom_audience", rules["audience_builder"]["create_new_options"])
        self.assertIn("lookalike_audience", rules["audience_builder"]["create_new_options"])
        self.assertEqual(rules["lookalike_audience"]["size_range_percent"], {"min": 0, "max": 10})
        self.assertEqual(rules["budget_and_bidding"]["budget_scopes"], ["campaign", "adset"])
        self.assertEqual(
            rules["budget_and_bidding"]["adset_budget_sharing"]["maximum_share_percent_described_by_ui"],
            20,
        )
        frequency = rules["budget_and_bidding"]["campaign_frequency_control"]
        self.assertEqual(frequency["observed_objectives"], ["awareness", "engagement"])
        self.assertEqual(frequency["modes"], ["target", "cap"])
        self.assertFalse(
            rules["budget_and_bidding"]["implementation_status"]["campaign_frequency_control_publish"]
        )
        self.assertEqual(
            rules["placement_planning"]["layers"],
            ["device", "platform", "position", "operating_system_handoff_note"],
        )

    def test_quick_guides_share_versioned_knowledge_and_safe_assets(self):
        for tab in ("planner", "audiences", "placements", "budgets", "reviews", "delivery"):
            with self.subTest(tab=tab):
                result = get_quick_guide(tab)
                self.assertEqual(result["knowledge_version"], "1.4.2")
                self.assertTrue(result["guide"]["reasoning_steps"])
                self.assertTrue(result["guide"]["illustrations"])
                self.assertTrue(result["guide"]["illustrations"][0]["asset_url"].startswith("/api/knowledge/assets/"))
        asset = get_knowledge_asset("06-placement-planning.png")
        self.assertEqual(asset["content_type"], "image/png")
        self.assertTrue(asset["content"].startswith(b"\x89PNG"))
        with self.assertRaises(KnowledgeValidationError):
            get_knowledge_asset("../.env")

    def test_human_quick_guides_contain_meta_training_only(self):
        training_text = json.dumps(load_quick_guides()["guides"], ensure_ascii=False).casefold()
        prohibited_tool_terms = (
            "csrf",
            "ledger",
            "snapshot",
            "backend",
            "meta_partial",
            "tool chưa publish",
            "approver",
        )
        for term in prohibited_tool_terms:
            with self.subTest(term=term):
                self.assertNotIn(term, training_text)

    def test_budget_knowledge_separates_scope_type_and_bid_strategy(self):
        knowledge = build_knowledge_context({"activeTab": "budgets"})
        self.assertIn("Ngân sách chiến dịch", knowledge)
        self.assertIn("Ngân sách nhóm quảng cáo", knowledge)
        self.assertIn("tối đa `20%`", knowledge)
        self.assertIn("Mục tiêu chi phí trên mỗi kết quả", knowledge)
        self.assertIn("Lựa chọn khác → Giới hạn giá thầu", knowledge)
        self.assertIn("Kiểm soát tần suất chiến dịch", knowledge)
        self.assertIn("mục tiêu phân phối trung bình", knowledge)
        self.assertIn("`2 lần / 7 ngày`", knowledge)
        self.assertIn("Backend chưa nhận hoặc publish kiểm soát tần suất", knowledge)
        self.assertIn("Backend chưa nhận lựa chọn cấp ngân sách", knowledge)

    def test_audience_knowledge_describes_meta_builder_hierarchy(self):
        knowledge = build_knowledge_context({"activeTab": "audiences"})
        self.assertIn("Nguồn của bạn", knowledge)
        self.assertIn("Nguồn trên Meta", knowledge)
        self.assertIn("Việc thêm một Custom Audience để loại trừ", knowledge)
        self.assertIn("không phải ba cấu trúc loại trừ nhau", knowledge)
        self.assertIn("không phải mức tương đồng 1%", knowledge)
        self.assertIn("tạo Custom Audience từ người tương tác Trang", knowledge)
        self.assertIn("vị trí không còn chọn lúc tạo Lookalike", knowledge)

    def test_placement_knowledge_requires_layered_reasoning_and_operator_confirmation(self):
        knowledge = build_knowledge_context({"activeTab": "placements"})
        self.assertIn("Thiết bị", knowledge)
        self.assertIn("Nền tảng", knowledge)
        self.assertIn("Ghi chú hệ điều hành", knowledge)
        self.assertIn("CẦN ADS THỦ XÁC NHẬN", knowledge)
        self.assertIn("PLC-003", knowledge)

    def test_get_system_prompt_returns_valid_string(self):
        prompt = get_system_prompt()
        self.assertIsInstance(prompt, str)
        self.assertIn("Trợ lý AI Khải Hoàn Ads", prompt)

    @patch.object(AIClient, "call_ai_structured")
    def test_handle_user_command_success(self, mock_call):
        mock_call.return_value = {
            "action": "CHAT",
            "message": "Xin chào! Em có thể giúp gì cho anh?",
            "payload": {}
        }
        orchestrator = AIOrchestrator()
        result = orchestrator.handle_user_command("Chào em", context={})
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["action"], "CHAT")
        self.assertEqual(result["message"], "Xin chào! Em có thể giúp gì cho anh?")

    @patch.object(AIClient, "call_ai_structured")
    def test_context_includes_plan_and_flow_handoff_notes(self, mock_call):
        mock_call.return_value = {"action": "CHAT", "message": "Đã hiểu", "payload": {}}
        context = {
            "activeTab": "planner",
            "planNote": "Ưu tiên phễu khách lạnh",
            "selectedPosts": [{"link": "https://facebook.com/a", "message": "Creative A"}],
            "flows": [{"content_note": "Bài chứng thực", "handoff_status": "DRAFT"}],
        }

        AIOrchestrator().handle_user_command("Đề xuất tiếp", context=context)

        system_prompt = mock_call.call_args.args[0]
        self.assertIn("Ưu tiên phễu khách lạnh", system_prompt)
        self.assertIn("Bài chứng thực", system_prompt)
        self.assertIn("Phễu nghiệp vụ Khải Hoàn", system_prompt)
        self.assertIn("AUD-002", system_prompt)

    def test_chat_request_rejects_oversized_user_input(self):
        with self.assertRaisesRegex(AIValidationError, "4000"):
            handle_ai_chat_request({"message": "x" * 4001, "context": {}})


class TestAICreativeService(unittest.TestCase):
    @patch("ai_core.ai_creative_service.get_creative_previews")
    @patch("ai_core.ai_creative_service.record_ai_usage")
    @patch.object(AIClient, "analyze_creative")
    def test_analyze_creatives_service(self, mock_analyze, mock_record, mock_previews):
        mock_previews.return_value = {
            "previews": [
                {"link": "https://fb.com/post/1", "thumbnail_url": "https://example.com/thumb.jpg", "media_items": []}
            ]
        }
        mock_analyze.return_value = {
            "type": "before_after",
            "reasoning": "Ảnh so sánh trước sau",
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 50,
                "total_tokens": 150,
                "cost_usd": 0.0001,
                "cost_vnd": 2.54
            }
        }
        mock_record.return_value = {"total_calls": 1}

        config = MetaConfig(
            access_token="token_test",
            api_version="v25.0",
            ad_account_id="act_12345",
            page_id="12345",
            adset_template_map={},
            default_adset_template_id="",
            allow_default_template=False,
            test_mode=True
        )
        res = analyze_creatives_service(["https://fb.com/post/1"], config)

        self.assertTrue(res["ok"])
        self.assertEqual(len(res["creative_analysis"]), 1)
        self.assertEqual(res["creative_analysis"][0]["type"], "before_after")
        self.assertEqual(res["usage"]["total_tokens"], 150)


if __name__ == "__main__":
    unittest.main()
