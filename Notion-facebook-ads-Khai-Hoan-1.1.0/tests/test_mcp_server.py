import io
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

import mcp_server
from ads_core.mcp_auth_policy import TOOL_AUTH_POLICY
from ads_core.mcp_http_transport import (
    McpHttpConfigError,
    bind_authenticated_actor,
    create_mcp_http_server,
    load_allowed_origins,
    load_identities,
)
from ads_core.mcp_oauth import (
    McpOAuthAccessError,
    McpOAuthConfig,
    McpOAuthIdentity,
    McpOAuthJwtVerifier,
    load_mcp_auth_mode,
)


def _oauth_config() -> McpOAuthConfig:
    return McpOAuthConfig.from_env(
        {
            "MCP_OAUTH_RESOURCE_URL": "https://ads-mcp.example",
            "MCP_OAUTH_ISSUER": "https://khaihoan-test.auth0.com/",
            "MCP_OAUTH_AUDIENCE": "https://ads-mcp.example",
            "MCP_OAUTH_JWKS_URI": "https://khaihoan-test.auth0.com/.well-known/jwks.json",
            "MCP_OAUTH_REQUIRED_ORG_ID": "org_khaihoan",
            "MCP_OAUTH_ACTOR_CLAIMS": "name,preferred_username,email",
        }
    )


class McpServerTests(unittest.TestCase):
    def test_mcp_does_not_expose_meta_publish_without_web_approver_csrf_gate(self):
        listed = mcp_server.handle_request(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
        )

        names = {item["name"] for item in listed["result"]["tools"]}
        self.assertNotIn("publish_approved_review_to_meta", names)

    def test_initialize_and_tool_list_expose_planning_and_handoff_actions(self):
        initialized = mcp_server.handle_request(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
        )
        listed = mcp_server.handle_request(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
        )

        self.assertEqual(initialized["result"]["serverInfo"]["name"], "khai-hoan-ads-planner")
        names = {item["name"] for item in listed["result"]["tools"]}
        self.assertIn("get_planning_context", names)
        self.assertIn("get_page_posts", names)
        self.assertIn("get_creative_previews", names)
        self.assertIn("preview_meta_publish_contract", names)
        self.assertIn("submit_planner_review", names)
        self.assertNotIn("publish_approved_review_to_meta", names)
        self.assertIn("create_budget_preset", names)
        self.assertIn("update_saved_preset", names)
        self.assertIn("list_meta_errors", names)
        self.assertIn("create_improvement_suggestion", names)
        self.assertIn("list_improvement_suggestions", names)
        self.assertNotIn("approve_review", names)
        self.assertNotIn("activate_ad", names)
        self.assertNotIn("delete_ad", names)
        submit = next(item for item in listed["result"]["tools"] if item["name"] == "submit_planner_review")
        self.assertEqual(submit["title"], "Gửi phiếu cho Ads thủ")
        self.assertFalse(submit["annotations"]["destructiveHint"])
        self.assertFalse(submit["annotations"]["readOnlyHint"])
        self.assertNotIn("securitySchemes", submit)
        list_errors = next(item for item in listed["result"]["tools"] if item["name"] == "list_meta_errors")
        self.assertTrue(list_errors["annotations"]["readOnlyHint"])
        suggestion = next(item for item in listed["result"]["tools"] if item["name"] == "create_improvement_suggestion")
        self.assertFalse(suggestion["annotations"]["readOnlyHint"])
        context = next(item for item in listed["result"]["tools"] if item["name"] == "get_planning_context")
        self.assertTrue(context["annotations"]["readOnlyHint"])
        creative = next(item for item in listed["result"]["tools"] if item["name"] == "get_creative_previews")
        self.assertTrue(creative["annotations"]["readOnlyHint"])
        dry_run = next(item for item in listed["result"]["tools"] if item["name"] == "preview_meta_publish_contract")
        self.assertTrue(dry_run["annotations"]["readOnlyHint"])

    def test_stdio_protocol_returns_initialize_and_ignores_notifications(self):
        source = io.StringIO(
            "\n".join(
                [
                    json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
                    json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}),
                    json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping", "params": {}}),
                ]
            )
            + "\n"
        )
        destination = io.StringIO()

        mcp_server.serve_stdio(source, destination)

        responses = [json.loads(line) for line in destination.getvalue().splitlines()]
        self.assertEqual([item["id"] for item in responses], [1, 2])
        self.assertEqual(responses[1]["result"], {})

    def test_page_posts_are_limited_and_secrets_are_removed(self):
        fake = {
            "page_id": "111",
            "posts": [
                {"permalink_url": f"https://facebook.com/page/posts/{index}"}
                for index in range(3)
            ],
            "summary": {"total": 3, "truncated": False},
            "access_token": "must-not-leak",
        }
        with patch("mcp_server._load_meta_config"), patch(
            "mcp_server.get_page_posts_by_date", return_value=fake
        ):
            result = mcp_server.call_tool(
                "get_page_posts",
                {"since": "2026-07-01", "until": "2026-07-02", "limit": 2},
            )["structuredContent"]

        self.assertEqual(len(result["posts"]), 2)
        self.assertTrue(result["summary"]["limited_for_chat"])
        self.assertNotIn("access_token", result)
        self.assertNotIn("must-not-leak", str(result))

    def test_creative_previews_accept_explicit_links_and_strip_secrets(self):
        fake = {
            "previews": [
                {
                    "link": "https://facebook.com/page/posts/1",
                    "status": "ready",
                    "message": "Creative",
                    "media_items": ["https://scontent.xx.fbcdn.net/a.jpg"],
                    "access_token": "must-not-leak",
                }
            ],
            "summary": {"total": 1, "ready": 1, "unavailable": 0},
        }
        with patch("mcp_server._load_meta_config"), patch(
            "mcp_server.get_creative_previews", return_value=fake
        ) as previews_mock:
            result = mcp_server.call_tool(
                "get_creative_previews",
                {"links": ["https://facebook.com/page/posts/1"]},
            )["structuredContent"]

        previews_mock.assert_called_once()
        self.assertEqual(result["source"]["links_source"], "arguments")
        self.assertEqual(result["summary"]["ready"], 1)
        self.assertNotIn("access_token", str(result))
        self.assertNotIn("must-not-leak", str(result))

    def test_creative_previews_can_fallback_to_live_context_selection(self):
        with patch(
            "mcp_server.get_live_planner_context",
            return_value={
                "available": True,
                "session_id": "browser-1",
                "selected_links": ["https://facebook.com/page/posts/2"],
                "links": ["https://facebook.com/page/posts/2", "https://facebook.com/page/posts/3"],
            },
        ), patch("mcp_server._load_meta_config"), patch(
            "mcp_server.get_creative_previews",
            return_value={"previews": [], "summary": {"total": 1, "ready": 0, "unavailable": 1}},
        ) as previews_mock:
            result = mcp_server.call_tool(
                "get_creative_previews",
                {"live_session_id": "browser-1"},
            )["structuredContent"]

        self.assertEqual(previews_mock.call_args.args[0], ["https://facebook.com/page/posts/2"])
        self.assertEqual(result["source"]["links_source"], "live_context")

    def test_preview_meta_publish_contract_is_read_only(self):
        meta_check = {"status": "META_READY", "ok": True, "can_publish": True}
        with patch("mcp_server._load_meta_config"), patch(
            "mcp_server.build_meta_publish_check", return_value=meta_check
        ) as check_mock:
            result = mcp_server.call_tool(
                "preview_meta_publish_contract",
                {
                    "links": ["https://facebook.com/page/posts/1"],
                    "flows": [
                        {
                            "campaign_code": "ENG_BASE",
                            "adset_code": "ENG_POST_COLD",
                            "audience_codes": ["AUD_BROAD_PHAN_THIET"],
                            "placement_code": "PLC_FB_MSG_MOBILE",
                        }
                    ],
                },
            )["structuredContent"]

        self.assertEqual(result["meta_check"], meta_check)
        self.assertEqual(result["write_mode"], "READ_ONLY")
        self.assertFalse(result["safety"]["creates_meta_assets"])
        check_mock.assert_called_once()

    def test_planning_context_tool_returns_read_only_guidance(self):
        with patch(
            "mcp_server.get_planning_context",
            return_value={
                "focus": ["audience", "funnel"],
                "knowledge_version": "1.4.2",
                "tool_capabilities": {"can_activate_or_delete_meta_assets": False},
            },
        ) as context_mock:
            result = mcp_server.call_tool(
                "get_planning_context",
                {
                    "intent": "Tạo tệp khách lạnh nữ Phan Thiết và phễu remarketing",
                    "catalog_limit": 5,
                    "live_session_id": "browser-1",
                },
            )["structuredContent"]

        self.assertEqual(result["knowledge_version"], "1.4.2")
        self.assertFalse(result["tool_capabilities"]["can_activate_or_delete_meta_assets"])
        context_mock.assert_called_once_with(
            intent="Tạo tệp khách lạnh nữ Phan Thiết và phễu remarketing",
            focus=None,
            catalog_limit=5,
            live_session_id="browser-1",
        )

    def test_create_preset_records_audit_without_secret_data(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            audit_path = Path(temp_dir) / "audit.jsonl"
            previous = os.environ.get("MCP_AUDIT_LOG")
            os.environ["MCP_AUDIT_LOG"] = str(audit_path)
            try:
                with patch(
                    "mcp_server.create_preset",
                    return_value={
                        "code": "AUD_TEST",
                        "name": "Test",
                        "access_token": "must-not-leak",
                    },
                ) as create_mock:
                    result = mcp_server.call_tool(
                        "create_audience_preset",
                        {
                            "code": "AUD_TEST",
                            "name": "Test",
                            "summary": "Audience test",
                            "notion_values": {
                                "Loại tệp đối tượng": "Tệp rộng",
                                "Vị trí địa lý": "Phan Thiết",
                                "Giới tính": "Nữ",
                            },
                            "requested_by": "Content A",
                        },
                    )["structuredContent"]
                audit = audit_path.read_text(encoding="utf-8")
            finally:
                if previous is None:
                    os.environ.pop("MCP_AUDIT_LOG", None)
                else:
                    os.environ["MCP_AUDIT_LOG"] = previous

        create_mock.assert_called_once_with(
            "audiences",
            {
                "code": "AUD_TEST",
                "name": "Test",
                "summary": "Audience test",
                "notionValues": {
                    "Loại tệp đối tượng": "Tệp rộng",
                    "Vị trí địa lý": "Phan Thiết",
                    "Giới tính": "Nữ",
                },
            },
            strict=True,
        )
        self.assertTrue(result["saved"])
        self.assertNotIn("access_token", str(result))
        self.assertIn('"actor":"Content A"', audit)
        self.assertNotIn("must-not-leak", audit)

    def test_submit_review_is_pending_only_and_audited(self):
        review = {"id": "a" * 32, "status": "PENDING_REVIEW", "summary": {"ads_count": 2}}
        with tempfile.TemporaryDirectory() as temp_dir:
            audit_path = Path(temp_dir) / "audit.jsonl"
            previous = os.environ.get("MCP_AUDIT_LOG")
            os.environ["MCP_AUDIT_LOG"] = str(audit_path)
            try:
                with patch("mcp_server.submit_review", return_value=(review, False)) as submit_mock:
                    result = mcp_server.call_tool(
                        "submit_planner_review",
                        {
                            "links": ["https://facebook.com/page/posts/1"],
                            "flows": [{"campaign_code": "ENG_BASE"}],
                            "submitted_by": "Content B",
                        },
                    )["structuredContent"]
                audit = audit_path.read_text(encoding="utf-8")
            finally:
                if previous is None:
                    os.environ.pop("MCP_AUDIT_LOG", None)
                else:
                    os.environ["MCP_AUDIT_LOG"] = previous

        self.assertEqual(result["review"]["status"], "PENDING_REVIEW")
        self.assertFalse(result["deduplicated"])
        self.assertEqual(submit_mock.call_args.args[0]["submitted_by"], "Content B")
        self.assertEqual(submit_mock.call_args.args[0]["submission_source"], "mcp_chatgpt")
        self.assertIn("meta_preview_func", submit_mock.call_args.kwargs)
        self.assertIn('"actor":"Content B"', audit)

    def test_budget_create_and_preset_update_use_strict_shared_service(self):
        budget_arguments = {
            "code": "BUD_TEST_30D",
            "name": "Ngân sách nhóm 30 ngày",
            "summary": "Giá trị này sẽ được backend dựng lại từ chi tiết.",
            "notion_values": {
                "Cấp ngân sách": "Ad set",
                "Loại ngân sách": "Daily",
                "Ngân sách/ngày": 50,
                "Đơn vị tiền tệ": "Theo tiền tệ tài khoản",
                "Số ngày chạy": 30,
                "Chiến lược giá thầu": "Mức cao nhất (Highest volume)",
                "Chia sẻ ngân sách nhóm": "Không bật",
                "Kiểm soát tần suất": "Không áp dụng",
                "Ghi chú ngân sách": "Ads thủ kiểm tra tiền tệ TKQC trước khi chạy.",
            },
            "requested_by": "Codex máy chủ",
        }
        with patch(
            "mcp_server.create_preset",
            return_value={"code": "BUD_TEST_30D", "name": "Ngân sách nhóm 30 ngày"},
        ) as create_mock:
            created = mcp_server.call_tool("create_budget_preset", budget_arguments)["structuredContent"]

        create_mock.assert_called_once()
        self.assertEqual(create_mock.call_args.args[0], "budgets")
        self.assertTrue(create_mock.call_args.kwargs["strict"])
        self.assertTrue(created["saved"])

        with patch(
            "mcp_server.update_preset",
            return_value={"code": "BUD_TEST_30D", "name": "Ngân sách nhóm 30 ngày đã sửa"},
        ) as update_mock:
            updated = mcp_server.call_tool(
                "update_saved_preset",
                {**budget_arguments, "name": "Ngân sách nhóm 30 ngày đã sửa", "kind": "budgets"},
            )["structuredContent"]

        update_mock.assert_called_once()
        self.assertTrue(update_mock.call_args.kwargs["strict"])
        self.assertTrue(updated["updated"])

    def test_preset_rejects_unknown_or_nested_notion_fields(self):
        with self.assertRaisesRegex(mcp_server.McpToolError, "không được hỗ trợ"):
            mcp_server.call_tool(
                "create_audience_preset",
                {
                    "code": "AUD_TEST",
                    "name": "Test",
                    "summary": "Test",
                    "notion_values": {"META_ACCESS_TOKEN": "secret"},
                    "requested_by": "Content",
                },
            )
        with self.assertRaisesRegex(mcp_server.McpToolError, "chuỗi, số hoặc boolean"):
            mcp_server.call_tool(
                "create_placement_preset",
                {
                    "code": "PLC_TEST",
                    "name": "Test",
                    "summary": "Test",
                    "notion_values": {"Vị trí Facebook": {"feed": True}},
                    "requested_by": "Content",
                },
            )

    def test_validation_errors_are_returned_as_tool_errors(self):
        response = mcp_server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {"name": "get_page_posts", "arguments": {"limit": 101}},
            }
        )

        self.assertTrue(response["result"]["isError"])
        self.assertIn("1 đến 100", response["result"]["content"][0]["text"])

        oversized = mcp_server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 8,
                "method": "tools/call",
                "params": {
                    "name": "preview_planner_plan",
                    "arguments": {"links": ["https://facebook.com/post"], "flows": [{}] * 101},
                },
            }
        )
        self.assertTrue(oversized["result"]["isError"])
        self.assertIn("1 đến 100 cách chạy", oversized["result"]["content"][0]["text"])

    def test_ops_insight_tools_list_errors_and_create_suggestions(self):
        with patch(
            "mcp_server.list_meta_errors",
            return_value={"errors": [{"id": "err-1", "category": "META_CREATIVE"}], "summary": {"matched": 1}},
        ) as list_errors_mock:
            listed = mcp_server.call_tool(
                "list_meta_errors",
                {"status": "OPEN", "category": "META_CREATIVE", "limit": 5},
            )["structuredContent"]
        self.assertEqual(listed["summary"]["matched"], 1)
        list_errors_mock.assert_called_once_with(status="OPEN", category="META_CREATIVE", limit=5)

        with tempfile.TemporaryDirectory() as temp_dir:
            audit_path = Path(temp_dir) / "audit.jsonl"
            previous = os.environ.get("MCP_AUDIT_LOG")
            os.environ["MCP_AUDIT_LOG"] = str(audit_path)
            try:
                with patch(
                    "mcp_server.create_improvement_suggestion",
                    return_value={"id": "sug-1", "status": "PROPOSED", "title": "Dịch lỗi rõ hơn"},
                ) as create_mock:
                    created = mcp_server.call_tool(
                        "create_improvement_suggestion",
                        {
                            "area": "compiler",
                            "priority": "P1",
                            "title": "Dịch lỗi rõ hơn",
                            "problem": "GPT không biết ad nào lỗi.",
                            "proposed_change": "Ghi lỗi theo stage.",
                            "requested_by": "GPT",
                        },
                    )["structuredContent"]
                audit = audit_path.read_text(encoding="utf-8")
            finally:
                if previous is None:
                    os.environ.pop("MCP_AUDIT_LOG", None)
                else:
                    os.environ["MCP_AUDIT_LOG"] = previous

        self.assertTrue(created["saved"])
        self.assertEqual(create_mock.call_args.args[0]["requested_by"], "GPT")
        self.assertIn('"tool":"create_improvement_suggestion"', audit)

        with patch(
            "mcp_server.list_improvement_suggestions",
            return_value={"suggestions": [{"id": "sug-1"}], "summary": {"matched": 1}},
        ) as list_suggestions_mock:
            suggestions = mcp_server.call_tool(
                "list_improvement_suggestions",
                {"status": "PROPOSED", "limit": 3},
            )["structuredContent"]
        self.assertEqual(suggestions["summary"]["matched"], 1)
        list_suggestions_mock.assert_called_once_with(status="PROPOSED", limit=3)

    def test_http_identity_configuration_requires_unique_strong_tokens(self):
        identities = load_identities(json.dumps({"Content A": "a" * 32, "Content B": "b" * 32}))
        self.assertEqual([identity.name for identity in identities], ["Content A", "Content B"])
        self.assertEqual(load_allowed_origins("null,http://192.168.1.98:8000"), frozenset({"null", "http://192.168.1.98:8000"}))
        with self.assertRaises(McpHttpConfigError):
            load_identities(json.dumps({"Content A": "short"}))
        with self.assertRaises(McpHttpConfigError):
            load_identities(json.dumps({"Content A": "x" * 32, "Content B": "x" * 32}))

    def test_authenticated_identity_overrides_untrusted_actor_on_write(self):
        identity = load_identities(json.dumps({"Content A": "a" * 32}))[0]
        request = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "create_audience_preset",
                "arguments": {"requested_by": "Giả mạo", "code": "AUD_TEST"},
            },
        }
        clean = bind_authenticated_actor(request, identity)
        self.assertEqual(clean["params"]["arguments"]["requested_by"], "Content A")
        self.assertEqual(request["params"]["arguments"]["requested_by"], "Giả mạo")

    def test_oauth_config_metadata_and_tool_security_schemes_are_explicit(self):
        config = _oauth_config()
        self.assertEqual(load_mcp_auth_mode("OAUTH"), "oauth")
        self.assertEqual(load_mcp_auth_mode("NONE"), "none")
        with self.assertRaisesRegex(ValueError, "static, oauth hoặc none"):
            load_mcp_auth_mode("hybrid")
        self.assertEqual(
            config.resource_metadata_url,
            "https://ads-mcp.example/.well-known/oauth-protected-resource",
        )
        metadata = config.protected_resource_metadata()
        self.assertEqual(metadata["resource"], "https://ads-mcp.example")
        self.assertEqual(metadata["authorization_servers"], ["https://khaihoan-test.auth0.com/"])
        self.assertEqual(metadata["scopes_supported"], ["planner:read", "planner:write"])
        with self.assertRaisesRegex(ValueError, "query"):
            McpOAuthConfig.from_env(
                {
                    "MCP_OAUTH_RESOURCE_URL": "https://ads-mcp.example/mcp?token=unsafe",
                    "MCP_OAUTH_ISSUER": "https://khaihoan-test.auth0.com/",
                    "MCP_OAUTH_AUDIENCE": "https://ads-mcp.example",
                }
            )
        with self.assertRaisesRegex(ValueError, "khớp chính xác"):
            McpOAuthConfig.from_env(
                {
                    "MCP_OAUTH_RESOURCE_URL": "https://ads-mcp.example",
                    "MCP_OAUTH_ISSUER": "https://khaihoan-test.auth0.com/",
                    "MCP_OAUTH_AUDIENCE": "https://another-api.example",
                }
            )

        listed = mcp_server.handle_request(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            advertise_oauth=True,
            oauth_config=config,
        )
        tools = {item["name"]: item for item in listed["result"]["tools"]}
        self.assertEqual(set(tools), set(TOOL_AUTH_POLICY))
        for tool_name, definition in tools.items():
            policy = TOOL_AUTH_POLICY[tool_name]
            expected_scopes = ["planner:read", *( ["planner:write"] if policy.is_write else [])]
            self.assertEqual(
                definition["securitySchemes"],
                [{"type": "oauth2", "scopes": expected_scopes}],
            )
            self.assertEqual(definition["annotations"]["readOnlyHint"], not policy.is_write)
            self.assertIs(definition["annotations"]["destructiveHint"], False)
            self.assertIsInstance(definition["annotations"]["openWorldHint"], bool)
            if not policy.is_write:
                self.assertIs(definition["annotations"]["idempotentHint"], True)
        self.assertEqual(
            tools["get_planner_catalog"]["securitySchemes"],
            [{"type": "oauth2", "scopes": ["planner:read"]}],
        )
        self.assertEqual(
            tools["create_budget_preset"]["securitySchemes"],
            [{"type": "oauth2", "scopes": ["planner:read", "planner:write"]}],
        )
        self.assertEqual(
            tools["submit_planner_review"]["_meta"]["securitySchemes"],
            tools["submit_planner_review"]["securitySchemes"],
        )
        with self.assertRaisesRegex(McpHttpConfigError, "Không được trộn"):
            create_mcp_http_server(
                "127.0.0.1",
                0,
                identities=load_identities(json.dumps({"Content A": "a" * 32})),
                auth_mode="oauth",
                oauth_verifier=SimpleNamespace(config=config),
                allowed_origins=load_allowed_origins("null"),
                request_handler=mcp_server.handle_request,
            )

    def test_oauth_jwt_verifier_uses_mocked_jwks_and_signed_claims(self):
        config = _oauth_config()
        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        claims = {
            "iss": config.issuer,
            "aud": config.audience,
            "exp": int(time.time()) + 300,
            "sub": "auth0|content-a",
            "name": "Content OAuth A",
            "scope": "planner:read",
            "permissions": ["planner:write"],
            "org_id": "org_khaihoan",
        }
        token = jwt.encode(claims, private_key, algorithm="RS256", headers={"kid": "test-key"})
        jwks_client = MagicMock()
        jwks_client.get_signing_key_from_jwt.return_value = SimpleNamespace(key=private_key.public_key())
        verifier = McpOAuthJwtVerifier(config, jwks_client=jwks_client)

        identity = verifier.verify_authorization(
            f"Bearer {token}",
            required_scopes={"planner:read", "planner:write"},
        )

        self.assertEqual(identity.name, "Content OAuth A")
        self.assertEqual(identity.subject, "auth0|content-a")
        self.assertEqual(identity.organization_id, "org_khaihoan")
        self.assertNotIn(token, repr(identity))
        jwks_client.get_signing_key_from_jwt.assert_called_once_with(token)

        read_only_claims = {**claims, "permissions": []}
        read_only_token = jwt.encode(
            read_only_claims,
            private_key,
            algorithm="RS256",
            headers={"kid": "test-key"},
        )
        with self.assertRaises(McpOAuthAccessError) as insufficient:
            verifier.verify_authorization(
                f"Bearer {read_only_token}",
                required_scopes={"planner:read", "planner:write"},
            )
        self.assertEqual(insufficient.exception.error_code, "insufficient_scope")

        wrong_org_token = jwt.encode(
            {**claims, "org_id": "org_other"},
            private_key,
            algorithm="RS256",
            headers={"kid": "test-key"},
        )
        with self.assertRaises(McpOAuthAccessError) as invalid:
            verifier.verify_authorization(f"Bearer {wrong_org_token}", required_scopes={"planner:read"})
        self.assertEqual(invalid.exception.error_code, "invalid_token")

        expired_token = jwt.encode(
            {**claims, "exp": int(time.time()) - 1},
            private_key,
            algorithm="RS256",
            headers={"kid": "test-key"},
        )
        with self.assertRaises(McpOAuthAccessError) as expired:
            verifier.verify_authorization(f"Bearer {expired_token}", required_scopes={"planner:read"})
        self.assertEqual(expired.exception.error_code, "invalid_token")

    def test_oauth_http_metadata_challenge_scope_and_actor_binding(self):
        config = _oauth_config()

        class FakeVerifier:
            def __init__(self) -> None:
                self.config = config

            def verify_authorization(self, authorization, *, required_scopes=()):
                token = str(authorization or "").removeprefix("Bearer ")
                scopes = {
                    "read-token": frozenset({config.read_scope}),
                    "write-token": frozenset({config.read_scope, config.write_scope}),
                }.get(token)
                if scopes is None:
                    raise McpOAuthAccessError("invalid_token")
                if not frozenset(required_scopes).issubset(scopes):
                    raise McpOAuthAccessError("insufficient_scope")
                return McpOAuthIdentity(
                    name="Content OAuth",
                    subject="auth0|content-oauth",
                    scopes=scopes,
                    organization_id="org_khaihoan",
                )

        captured = []

        def request_handler(request):
            captured.append(request)
            if request.get("method") in {"initialize", "tools/list"}:
                return mcp_server.handle_request(
                    request,
                    advertise_oauth=True,
                    oauth_config=config,
                )
            return {"jsonrpc": "2.0", "id": request.get("id"), "result": {}}

        server = create_mcp_http_server(
            "127.0.0.1",
            0,
            auth_mode="oauth",
            oauth_verifier=FakeVerifier(),
            allowed_origins=load_allowed_origins("null"),
            request_handler=request_handler,
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base_url = f"http://127.0.0.1:{server.server_address[1]}"
        endpoint = f"{base_url}/mcp"
        initialize_request = json.dumps(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
        ).encode()
        tools_list_request = json.dumps(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
        ).encode()
        write_request = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {
                    "name": "create_audience_preset",
                    "arguments": {"requested_by": "Giả mạo", "code": "AUD_TEST"},
                },
            }
        ).encode()
        try:
            with urlopen(
                f"{base_url}{urlsplit(config.resource_metadata_url).path}",
                timeout=3,
            ) as response:
                metadata = json.loads(response.read().decode("utf-8"))
            self.assertEqual(metadata["resource"], config.resource_url)

            with self.assertRaises(HTTPError) as transport_challenge:
                urlopen(endpoint, timeout=3)
            self.assertEqual(transport_challenge.exception.code, 401)
            self.assertIn(
                f'resource_metadata="{config.resource_metadata_url}"',
                transport_challenge.exception.headers["WWW-Authenticate"],
            )
            transport_challenge.exception.close()

            with urlopen(
                Request(endpoint, data=initialize_request, headers={"Content-Type": "application/json"}),
                timeout=3,
            ) as response:
                initialized = json.loads(response.read().decode("utf-8"))
            self.assertEqual(initialized["result"]["serverInfo"]["name"], "khai-hoan-ads-planner")
            self.assertEqual(captured[-1]["method"], "initialize")

            with urlopen(
                Request(endpoint, data=tools_list_request, headers={"Content-Type": "application/json"}),
                timeout=3,
            ) as response:
                listed = json.loads(response.read().decode("utf-8"))
            listed_tools = {item["name"]: item for item in listed["result"]["tools"]}
            self.assertEqual(
                listed_tools["get_planner_catalog"]["securitySchemes"],
                [{"type": "oauth2", "scopes": ["planner:read"]}],
            )
            self.assertEqual(captured[-1]["method"], "tools/list")

            captured_before_auth_error = len(captured)
            with urlopen(
                Request(endpoint, data=write_request, headers={"Content-Type": "application/json"}),
                timeout=3,
            ) as response:
                unauthorized_payload = json.loads(response.read().decode("utf-8"))
            self.assertTrue(unauthorized_payload["result"]["isError"])
            unauthorized_challenges = unauthorized_payload["result"]["_meta"]["mcp/www_authenticate"]
            self.assertIsInstance(unauthorized_challenges, list)
            self.assertEqual(len(unauthorized_challenges), 1)
            self.assertIn(f'resource_metadata="{config.resource_metadata_url}"', unauthorized_challenges[0])
            self.assertIn('scope="planner:read planner:write"', unauthorized_challenges[0])
            self.assertIn('error="invalid_token"', unauthorized_challenges[0])
            self.assertIn(
                'error_description="Authentication required: no access token provided."',
                unauthorized_challenges[0],
            )
            self.assertEqual(len(captured), captured_before_auth_error)

            with urlopen(
                Request(
                    endpoint,
                    data=write_request,
                    headers={"Authorization": "Bearer read-token", "Content-Type": "application/json"},
                ),
                timeout=3,
            ) as response:
                forbidden_payload = json.loads(response.read().decode("utf-8"))
            self.assertTrue(forbidden_payload["result"]["isError"])
            forbidden_challenge = forbidden_payload["result"]["_meta"]["mcp/www_authenticate"][0]
            self.assertIn('error="insufficient_scope"', forbidden_challenge)
            self.assertIn(
                'error_description="The access token does not grant the required scope."',
                forbidden_challenge,
            )
            self.assertIn('scope="planner:read planner:write"', forbidden_challenge)
            self.assertEqual(len(captured), captured_before_auth_error)

            with urlopen(
                Request(
                    endpoint,
                    data=write_request,
                    headers={"Authorization": "Bearer write-token", "Content-Type": "application/json"},
                ),
                timeout=3,
            ) as response:
                self.assertEqual(response.status, 200)
            self.assertEqual(captured[-1]["params"]["arguments"]["requested_by"], "Content OAuth")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

    def test_oauth_identity_is_the_stable_source_for_write_audit(self):
        identity = McpOAuthIdentity(
            name="Content OAuth",
            subject="auth0|content-stable-id",
            scopes=frozenset({"planner:read", "planner:write"}),
            organization_id="org_khaihoan",
        )
        request = bind_authenticated_actor(
            {
                "jsonrpc": "2.0",
                "id": "oauth-write-1",
                "method": "tools/call",
                "params": {
                    "name": "create_audience_preset",
                    "arguments": {
                        "code": "AUD_OAUTH_TEST",
                        "name": "Audience OAuth",
                        "summary": "Audience test",
                        "notion_values": {
                            "Loại tệp đối tượng": "Tệp rộng",
                            "Vị trí địa lý": "Phan Thiết",
                            "Giới tính": "Nữ",
                        },
                        "requested_by": "Tên giả mạo",
                    },
                },
            },
            identity,
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            audit_path = Path(temp_dir) / "audit.jsonl"
            previous = os.environ.get("MCP_AUDIT_LOG")
            os.environ["MCP_AUDIT_LOG"] = str(audit_path)
            try:
                with patch(
                    "mcp_server.create_preset",
                    return_value={"code": "AUD_OAUTH_TEST", "name": "Audience OAuth"},
                ):
                    response = mcp_server.handle_request(request)
                audit = json.loads(audit_path.read_text(encoding="utf-8").strip())
            finally:
                if previous is None:
                    os.environ.pop("MCP_AUDIT_LOG", None)
                else:
                    os.environ["MCP_AUDIT_LOG"] = previous

        self.assertFalse(response["result"]["isError"])
        self.assertEqual(response["result"]["structuredContent"]["requested_by"], "Content OAuth")
        self.assertEqual(audit["actor"], "Content OAuth")
        self.assertEqual(audit["auth_mode"], "oauth")
        self.assertEqual(audit["actor_subject"], "auth0|content-stable-id")
        self.assertEqual(audit["organization_id"], "org_khaihoan")
        self.assertEqual(audit["request_id"], "oauth-write-1")
        self.assertNotIn("access_token", audit)

    def test_http_transport_requires_bearer_and_serves_mcp_json_rpc(self):
        identities = load_identities(json.dumps({"Content A": "a" * 32}))
        server = create_mcp_http_server(
            "127.0.0.1",
            0,
            identities=identities,
            allowed_origins=load_allowed_origins("null"),
            request_handler=mcp_server.handle_request,
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        endpoint = f"http://127.0.0.1:{server.server_address[1]}/mcp"
        initialize = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}).encode()
        try:
            with self.assertRaises(HTTPError) as unauthorized:
                urlopen(Request(endpoint, data=initialize, headers={"Content-Type": "application/json"}), timeout=3)
            self.assertEqual(unauthorized.exception.code, 401)
            unauthorized.exception.close()

            request = Request(
                endpoint,
                data=initialize,
                headers={
                    "Authorization": f"Bearer {'a' * 32}",
                    "Content-Type": "application/json",
                    "Accept": "application/json, text/event-stream",
                },
            )
            with urlopen(request, timeout=3) as response:
                payload = json.loads(response.read().decode("utf-8"))
            self.assertEqual(payload["result"]["serverInfo"]["name"], "khai-hoan-ads-planner")

            blocked_origin = Request(
                endpoint,
                data=initialize,
                headers={
                    "Authorization": f"Bearer {'a' * 32}",
                    "Content-Type": "application/json",
                    "Origin": "https://attacker.example",
                },
            )
            with self.assertRaises(HTTPError) as forbidden:
                urlopen(blocked_origin, timeout=3)
            self.assertEqual(forbidden.exception.code, 403)
            forbidden.exception.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

    def test_no_auth_http_transport_allows_chatgpt_without_bearer_token(self):
        server = create_mcp_http_server(
            "127.0.0.1",
            0,
            auth_mode="none",
            allowed_origins=load_allowed_origins("null"),
            request_handler=mcp_server.handle_request,
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        endpoint = f"http://127.0.0.1:{server.server_address[1]}/mcp"
        try:
            request = Request(
                endpoint,
                data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}).encode(),
                headers={"Content-Type": "application/json"},
            )
            with urlopen(request, timeout=3) as response:
                payload = json.loads(response.read().decode("utf-8"))
            names = {item["name"] for item in payload["result"]["tools"]}
            self.assertIn("get_planner_catalog", names)
            self.assertIn("submit_planner_review", names)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)


if __name__ == "__main__":
    unittest.main()
