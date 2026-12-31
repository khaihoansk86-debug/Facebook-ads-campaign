#!/usr/bin/env python3
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import socket
import sys
import threading
import time
import traceback
import webbrowser
from http.cookies import SimpleCookie
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import bulk_ads_tool as tool
from ads_core.campaign_tracking_service import (
    CampaignTrackingValidationError,
    attach_meta_campaign,
    delete_campaign_work_item,
    get_account_ads_analysis,
    get_campaign_performance,
    get_campaign_tracking,
    list_campaign_work_items,
    queue_work_item_notion_sync,
    record_review_handoff,
    sync_pending_work_items_to_notion,
    sync_campaign_tracking_to_notion,
    update_work_item_status,
)
from ads_core.chatgpt_package_service import (
    ChatGptPackageValidationError,
    build_chatgpt_package,
    import_chatgpt_result,
)
from ads_core.creative_preview_service import get_creative_previews, get_page_posts_by_date
from ads_core.cockpit_service import (
    build_ai_connect_markdown,
    delete_meta_project,
    generate_daily_deep_brief,
    get_camp_watchdog_status,
    get_cockpit_analytics,
    get_cockpit_snapshot,
    get_daily_ops_journal,
    get_latest_daily_deep_brief,
    get_watchdog_policy,
    list_meta_projects,
    resume_watchdog_cooldown_item,
    run_camp_watchdog_check,
    save_meta_project,
    select_cockpit_assets,
    update_meta_object_control,
    update_watchdog_policy,
)
from ads_core.alert_notifier_service import dispatch_watchdog_and_ops_alerts, send_telegram_alert
from ads_core.dom_browser_worker import (
    DomWorkerError,
    attach_post_cta_via_dom,
    check_dom_login_session,
    get_dom_worker_status,
    open_dom_login_session,
    prune_dom_browser_cache,
)
from ads_core.project_module_service import (
    create_or_update_project_module,
    list_project_modules,
    rollback_project_module,
)
from ads_core.messenger_attribution_service import (
    DEFAULT_INBOX_STORE_PATH,
    auto_push_booked_capi_events,
    auto_reply_pending_inbox,
    delete_messenger_script,
    dispatch_silent_lead_followups,
    dispatch_webhook_auto_replies,
    get_messenger_attribution_report,
    get_webhook_verify_token,
    list_messenger_scripts,
    push_capi_candidates_batch,
    record_messenger_webhook_payload,
    save_messenger_script,
    send_messenger_conversion_event,
    send_messenger_reply,
    sync_page_ice_breakers,
    sync_page_inbox_conversations,
    update_conversation_attribution_and_outcome,
)
from ads_core.draft_service import create_drafts_safely
from ads_core.funnel_service import build_funnel_snapshot
from ads_core.export_service import ExportValidationError, export_selected_pages, list_export_candidates
from ads_core.meta_audience_workflow import create_and_save_meta_audience
from ads_core.meta_delivery_service import get_meta_delivery_issues
from ads_core.meta_publish_workflow import publish_review_to_meta_paused
from ads_core.ai_activity_service import (
    DEFAULT_AI_ACTIVITY_PATH,
    AiActivityValidationError,
    compact_ai_playbook,
    list_ai_activities,
    list_ai_decisions,
    list_ai_playbook_items,
    record_ai_decision,
    record_ai_playbook_item,
    update_ai_decision_status,
    update_ai_playbook_status,
)
from ads_core.learning_loop_service import (
    DEFAULT_LEARNING_DIGEST_DIR,
    build_hub_intelligence_packet,
    due_digest_slot,
    execute_quick_repairs,
    get_ads_skill_overview,
    get_daily_learning_schedule,
    get_learning_digest_state,
    is_daily_learning_due,
    run_dual_self_learning_cycle,
    run_inbox_and_content_digest,
    run_scheduled_daily_learning,
    save_daily_learning_schedule,
)
from ads_core.page_workspace_service import (
    DEFAULT_PAGE_WORKSPACES_PATH,
    PageWorkspaceValidationError,
    delete_page_workspace,
    list_page_workspaces,
    select_active_page_workspace,
    upsert_page_workspace,
)
from ads_core.content_hub_bridge import (
    DEFAULT_FEEDBACK_LEDGER_PATH,
    ContentHubBridgeError,
    fetch_content_hub_content_plan,
    fetch_content_hub_posts,
    get_content_hub_status,
    list_content_hub_feedback,
    push_ads_feedback_to_content_hub,
    push_ads_intelligence_to_content_hub,
)
from ads_core.page_audit_service import (
    DEFAULT_PAGE_AUDITS_PATH,
    PageAuditValidationError,
    get_page_audit,
    ingest_page_scan,
    list_page_audits,
    run_page_ocr_and_audit,
    scan_page_via_meta_api,
)
from ads_core.video_storyboard_service import DEFAULT_STORYBOARD_DIR
from ads_core.messenger_knowledge_service import (
    answer_customer_message_from_knowledge,
    generate_ad_welcome_script_from_creative,
    get_project_knowledge_overview,
    synthesize_project_reply_knowledge,
)
from ads_core.inbox_shard_store import read_inbox_manifest
from ads_core.operator_key_service import (
    detect_lan_ipv4,
    get_or_create_operator_key,
    get_or_create_staff_key,
    verify_operator_key,
    verify_staff_key,
)
from ads_core.project_router import get_multi_project_routing_overview
from ads_core.database_registry_service import (
    DatabaseRegistryError,
    build_cockpit_db_backup_zip,
    delete_server_database,
    get_server_databases_snapshot,
    save_server_database,
)
from ai_core.orchestrator import AIValidationError, handle_ai_chat_request
from ai_core.knowledge_service import (
    KnowledgeValidationError,
    get_knowledge_asset,
    get_quick_guide,
)
from ads_core.meta_service import (
    MetaApiError,
    MetaClient,
    MetaConfig,
    MetaValidationError,
    get_meta_audiences,
    get_meta_campaigns,
    get_meta_connection_assets,
    get_meta_pixels,
    get_meta_status,
    page_hints_from_link_metadata,
    preview_meta_plan,
    validate_runtime_meta_access_token,
    validate_runtime_meta_token_for_profile,
)
from ads_core.meta_runtime_credential_service import (
    MetaRuntimeCredentialError,
    activate_runtime_meta_profile,
    delete_runtime_meta_profile,
    list_runtime_meta_profiles,
    runtime_meta_credential_status,
    save_runtime_meta_access_token,
    save_runtime_meta_profile,
)
from ads_core.notion_source_inbox_service import (
    NotionSourceInboxValidationError,
    list_notion_sources,
)
from ads_core.meta_contract_service import build_meta_publish_check, meta_check_unavailable
from ads_core.planner_service import PlannerValidationError, preview_plan, public_catalog
from ads_core.planning_context_service import LivePlannerContextError, get_live_planner_context, save_live_planner_context
from ads_core.preset_service import (
    PresetValidationError,
    create_preset,
    delete_preset,
    update_preset,
)
from ads_core.review_service import (
    DEFAULT_REVIEW_STORE_PATH,
    ReviewValidationError,
    decide_review,
    delete_review,
    get_review,
    list_reviews,
    submit_review,
)


APP_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))
WEB_UI_DIR = RESOURCE_DIR / "web_ui"
ENV_PATH = APP_DIR / ".env"
WEB_READY_STATUS_NAMES = ["Done"]
APPROVER_COOKIE = "kh_ads_approver"
APPROVER_SESSION_SECONDS = 8 * 60 * 60
RUNTIME_SESSION_SECRET = secrets.token_bytes(32)


class AuthorizationError(PermissionError):
    pass


def _review_store_path() -> Path:
    configured = os.environ.get("PLANNER_REVIEW_STORE")
    return Path(configured).resolve() if configured else DEFAULT_REVIEW_STORE_PATH


def _meta_dry_run_enabled_on_submit() -> bool:
    return os.environ.get("PLANNER_META_DRY_RUN_ON_SUBMIT", "1").strip().lower() not in {
        "0",
        "false",
        "no",
        "off",
    }


def _review_meta_check(payload: dict) -> dict:
    if not _meta_dry_run_enabled_on_submit():
        return meta_check_unavailable(
            "Meta dry-run khi gửi duyệt đang tắt trong môi trường này.",
            code="META_DRY_RUN_DISABLED",
        )
    tool.load_env(ENV_PATH, override=True)
    return build_meta_publish_check(payload, MetaConfig.from_env())


def _session_secret() -> bytes:
    secret = os.environ.get("PLANNER_SESSION_SECRET", "").strip()
    return secret.encode("utf-8") if secret else RUNTIME_SESSION_SECRET


def _internal_reviewer_name() -> str:
    return os.environ.get("PLANNER_INTERNAL_REVIEWER_NAME", "Người duyệt nội bộ").strip() or "Người duyệt nội bộ"


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _b64decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _is_loopback_request(handler: SimpleHTTPRequestHandler) -> bool:
    try:
        if not ipaddress.ip_address(handler.client_address[0]).is_loopback:
            return False
    except ValueError:
        return False
    # Guard against Windows portproxy (0.0.0.0:80 -> 127.0.0.1:8897) forwarding LAN clients as 127.0.0.1
    raw_host = str(handler.headers.get("Host") or "").strip().lower()
    if raw_host:
        if raw_host.startswith("["):
            host_only = raw_host[1:].split("]", 1)[0]
        else:
            host_only = raw_host.split(":", 1)[0]
        if host_only not in {"127.0.0.1", "localhost", "::1"}:
            return False
    return True


def _create_session(reviewer: str, *, tier: str = "staff") -> tuple[str, dict]:
    now = int(time.time())
    safe_tier = "admin" if str(tier or "").strip().lower() == "admin" else "staff"
    session = {
        "role": "approver",
        "tier": safe_tier,
        "reviewer": str(reviewer or "IT/Ads Operator").strip()[:100] or "IT/Ads Operator",
        "csrf": secrets.token_urlsafe(24),
        "iat": now,
        "exp": now + APPROVER_SESSION_SECONDS,
    }
    encoded = _b64encode(json.dumps(session, separators=(",", ":")).encode("utf-8"))
    signature = _b64encode(hmac.new(_session_secret(), encoded.encode("ascii"), hashlib.sha256).digest())
    return f"{encoded}.{signature}", session


def _parse_session(handler: SimpleHTTPRequestHandler) -> dict | None:
    if not _session_secret():
        return None
    cookie = SimpleCookie()
    try:
        cookie.load(handler.headers.get("Cookie", ""))
        token = cookie[APPROVER_COOKIE].value
        encoded, supplied_signature = token.split(".", 1)
        expected_signature = _b64encode(
            hmac.new(_session_secret(), encoded.encode("ascii"), hashlib.sha256).digest()
        )
        if not hmac.compare_digest(supplied_signature, expected_signature):
            return None
        session = json.loads(_b64decode(encoded).decode("utf-8"))
        if session.get("role") != "approver" or int(session.get("exp", 0)) <= int(time.time()):
            return None
        return session
    except (KeyError, ValueError, TypeError, json.JSONDecodeError):
        return None


def _has_valid_operator_key(handler: SimpleHTTPRequestHandler) -> bool:
    supplied = handler.headers.get("X-Operator-Key", "")
    return verify_operator_key(supplied)


def _has_valid_staff_key(handler: SimpleHTTPRequestHandler) -> bool:
    supplied = handler.headers.get("X-Staff-Key", "") or handler.headers.get("X-Operator-Key", "")
    return verify_staff_key(supplied)


def _has_valid_hub_token(handler: SimpleHTTPRequestHandler) -> bool:
    expected = str(os.environ.get("CONTENT_HUB_API_TOKEN") or "").strip()
    if not expected:
        return False
    auth_hdr = str(handler.headers.get("Authorization") or "").strip()
    bearer = auth_hdr[7:].strip() if auth_hdr.lower().startswith("bearer ") else ""
    supplied = str(handler.headers.get("X-Hub-Token") or bearer or "").strip()
    return bool(supplied and hmac.compare_digest(supplied, expected))


def _require_approver(handler: SimpleHTTPRequestHandler) -> dict:
    session = _parse_session(handler)
    if session:
        supplied_csrf = handler.headers.get("X-CSRF-Token", "")
        if not hmac.compare_digest(str(session.get("csrf") or ""), supplied_csrf):
            raise AuthorizationError("Phiên xác thực không hợp lệ. Hãy đăng nhập lại.")
        return session
    if _has_valid_operator_key(handler):
        return {"reviewer": "Operator Key", "role": "approver", "operator_key": True}
    raise AuthorizationError("Phiên duyệt nội bộ chưa sẵn sàng. Hãy tải lại trang.")


def _resolve_access_tier(handler: SimpleHTTPRequestHandler, session: dict | None = None) -> str:
    """Return 'admin' for Dev/System access (loopback/OperatorKey/unlocked PIN) or 'staff' for LAN staff/StaffKey."""
    if _has_valid_operator_key(handler):
        return "admin"
    if _has_valid_staff_key(handler):
        return "staff"
    sess = session if session is not None else _parse_session(handler)
    sess_tier = str((sess or {}).get("tier") or "").strip().lower()
    if sess_tier == "admin":
        return "admin"
    if _is_loopback_request(handler) and sess_tier != "staff":
        return "admin"
    return "staff"


def _require_local_machine(handler: SimpleHTTPRequestHandler) -> None:
    if _is_loopback_request(handler):
        return
    raise AuthorizationError(
        "Chỉ được thay Access Token ngay trên máy đang chạy Khải Hoàn Ads."
    )


def _require_operator_access(handler: SimpleHTTPRequestHandler) -> None:
    """Allow loopback callers OR cross-machine Antigravity callers carrying valid `X-Operator-Key`."""
    if _is_loopback_request(handler) or _has_valid_operator_key(handler):
        return
    raise AuthorizationError(
        "Truy cập từ máy khác cần header `X-Operator-Key` từ file Connect AI (.md)."
    )


def _require_staff_or_admin_access(handler: SimpleHTTPRequestHandler) -> dict:
    """Allow LAN Staff (authenticated UI session + CSRF), X-Staff-Key, loopback callers, or X-Operator-Key."""
    if _has_valid_operator_key(handler):
        return {"reviewer": "Operator Key", "role": "approver", "tier": "admin", "operator_key": True}
    if _has_valid_staff_key(handler):
        return {"reviewer": "Staff Key", "role": "approver", "tier": "staff", "staff_key": True}
    sess = _parse_session(handler)
    if sess:
        supplied_csrf = handler.headers.get("X-CSRF-Token", "")
        if not hmac.compare_digest(str(sess.get("csrf") or ""), supplied_csrf):
            raise AuthorizationError("Phiên xác thực không hợp lệ. Hãy tải lại trang.")
        return sess
    if _is_loopback_request(handler):
        return _require_approver(handler)
    raise AuthorizationError("Phiên làm việc chưa sẵn sàng. Hãy tải lại trang.")


def _require_admin_access(handler: SimpleHTTPRequestHandler) -> dict:
    """Restrict core system / token / Meta mutation / destructive operations to Admin / Dev only."""
    if _has_valid_operator_key(handler):
        return {"reviewer": "Operator Key", "role": "approver", "tier": "admin", "operator_key": True}
    sess = _require_approver(handler)
    if _resolve_access_tier(handler, sess) != "admin":
        raise AuthorizationError(
            "Chỉ Admin / Dev mới có quyền thao tác cấu hình lõi hệ thống này (bấm Mở khóa Admin)."
        )
    return sess


def _read_json(handler: SimpleHTTPRequestHandler) -> dict:
    try:
        size = int(handler.headers.get("Content-Length", "0"))
    except ValueError as exc:
        raise PlannerValidationError("Dung lượng yêu cầu không hợp lệ.") from exc
    if size <= 0 or size > 2_000_000:
        raise PlannerValidationError("Yêu cầu trống hoặc vượt quá dung lượng cho phép.")
    try:
        data = json.loads(handler.rfile.read(size).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PlannerValidationError("Dữ liệu JSON không hợp lệ.") from exc
    if not isinstance(data, dict):
        raise PlannerValidationError("Nội dung yêu cầu phải là một đối tượng JSON.")
    return data


def _send_extra_headers(
    handler: SimpleHTTPRequestHandler,
    headers: dict[str, str] | None,
) -> None:
    for name, value in (headers or {}).items():
        handler.send_header(name, value)


def _meta_api_error_payload(exc: MetaApiError) -> dict:
    payload = {
        "ok": False,
        "error": str(exc),
        "error_code": exc.category,
        "user_action": exc.user_action,
        "retryable": bool(exc.retryable),
    }
    if exc.code is not None:
        payload["meta_code"] = exc.code
    if exc.subcode is not None:
        payload["meta_subcode"] = exc.subcode
    return payload


class ExclusiveThreadingHTTPServer(ThreadingHTTPServer):
    """Reject a second backend instead of sharing port 8000 on Windows."""

    allow_reuse_address = False

    def server_bind(self) -> None:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class ApiHandler(SimpleHTTPRequestHandler):
    server_version = "KhaiHoanLocalWeb/1.0"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(WEB_UI_DIR), **kwargs)

    def guess_type(self, path: str) -> str:
        content_type = super().guess_type(path)
        if content_type.startswith("text/") and "charset=" not in content_type:
            return f"{content_type}; charset=utf-8"
        return content_type

    def _json(self, status: int, data: dict, extra_headers: dict[str, str] | None = None) -> None:
        payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        _send_extra_headers(self, extra_headers)
        try:
            self.end_headers()
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            self.close_connection = True

    def _error(self, status: int, message: str) -> None:
        self._json(status, {"ok": False, "error": message})

    def _text(self, status: int, body: str) -> None:
        payload = str(body or "").encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        try:
            self.end_headers()
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            self.close_connection = True

    def _meta_error(self, exc: MetaApiError) -> None:
        self._json(502, _meta_api_error_payload(exc))

    def _binary_download(
        self,
        content: bytes,
        filename: str,
        content_type: str,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        _send_extra_headers(self, extra_headers)
        self.end_headers()
        self.wfile.write(content)

    def _binary_asset(self, content: bytes, content_type: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(content)

    def end_headers(self) -> None:
        request_path = urlparse(self.path).path
        if request_path == "/" or Path(request_path).suffix.lower() in {".html", ".css", ".js"}:
            self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Content-Security-Policy",
            "frame-ancestors 'self' https://hub.khaihoanderma.com http://127.0.0.1:* http://localhost:* http://192.168.1.* http://192.168.1.*:* http://adsfacebook.kh",
        )
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()

    def do_GET(self) -> None:
        parsed_url = urlparse(self.path)
        path = parsed_url.path
        if path == "/api/health":
            self._json(200, {"ok": True, "mode": "local", "service": "Khai Hoan Ads"})
            return
        if path == "/api/planner/catalog":
            self._json(200, {"ok": True, "catalog": public_catalog()})
            return
        if path == "/api/planner/notion-sources":
            try:
                query = parse_qs(parsed_url.query)
                limit = int(query.get("limit", ["100"])[0])
                self._json(200, {"ok": True, **list_notion_sources(limit=limit)})
            except (ValueError, NotionSourceInboxValidationError) as exc:
                self._error(400, str(exc))
            return
        if path == "/api/planner/funnel-map":
            tool.load_env(ENV_PATH, override=True)
            context = get_live_planner_context(
                session_id=parse_qs(parsed_url.query).get("session_id", [""])[0] or None
            )
            result = build_funnel_snapshot(
                context.get("flows") or [], public_catalog(), MetaConfig.from_env(),
                campaign_reader=get_meta_campaigns, audience_reader=get_meta_audiences,
            )
            self._json(200, {"ok": True, **result})
            return
        if path == "/api/knowledge/quick-guide":
            try:
                tab = parse_qs(parsed_url.query).get("tab", ["planner"])[0]
                self._json(200, {"ok": True, **get_quick_guide(tab)})
            except KnowledgeValidationError as exc:
                self._error(404, str(exc))
            return
        if path.startswith("/api/knowledge/assets/"):
            try:
                filename = unquote(path.removeprefix("/api/knowledge/assets/"))
                asset = get_knowledge_asset(filename)
                self._binary_asset(asset["content"], asset["content_type"])
            except KnowledgeValidationError as exc:
                self._error(404, str(exc))
            return
        if path == "/api/auth/me":
            tool.load_env(ENV_PATH, override=True)
            session = _parse_session(self)
            response_headers = None
            default_tier = "admin" if _is_loopback_request(self) else "staff"
            if not session:
                token, session = _create_session(_internal_reviewer_name(), tier=default_tier)
                secure = self.headers.get("X-Forwarded-Proto", "").lower() == "https"
                cookie = (
                    f"{APPROVER_COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax; "
                    f"Max-Age={APPROVER_SESSION_SECONDS}"
                )
                if secure:
                    cookie += "; Secure"
                response_headers = {"Set-Cookie": cookie}
            tier = _resolve_access_tier(self, session)
            pin_configured = bool(str(os.environ.get("KH_ADMIN_PIN") or "").strip())
            self._json(
                200,
                {
                    "ok": True,
                    "configured": True,
                    "authenticated": True,
                    "role": session["role"],
                    "access_tier": tier,
                    "admin_pin_configured": pin_configured,
                    "is_loopback": _is_loopback_request(self),
                    "reviewer": session["reviewer"],
                    "csrf_token": session["csrf"],
                },
                response_headers,
            )
            return
        if path == "/api/system/staff-link-installer":
            lan_ip = detect_lan_ipv4() or "192.168.1.140"
            hostname = "adsfacebook.kh"
            ps_one = (
                "$hp = Join-Path $env:SystemRoot 'System32\\drivers\\etc\\hosts'; "
                "$lines = @(Get-Content -LiteralPath $hp -Encoding UTF8 -ErrorAction SilentlyContinue | "
                "Where-Object { $_ -notmatch '(^|\\s)(adsfacebook\\.kh|ads\\.khaihoan\\.local)(\\s|$)' }); "
                f"$lines += '{lan_ip} {hostname}'; $lines += '{lan_ip} ads.khaihoan.local'; "
                "Set-Content -LiteralPath $hp -Value $lines -Encoding ASCII; ipconfig /flushdns | Out-Null; "
                "foreach ($rb in @('HKLM:\\SOFTWARE\\Policies\\Google\\Chrome\\HttpAllowlist', 'HKLM:\\SOFTWARE\\Policies\\Microsoft\\Edge\\HttpAllowlist')) { "
                f"New-Item -Path $rb -Force | Out-Null; New-ItemProperty -Path $rb -Name '1' -Value '{hostname}' -PropertyType String -Force | Out-Null; "
                "New-ItemProperty -Path $rb -Name '2' -Value 'ads.khaihoan.local' -PropertyType String -Force | Out-Null; "
                "New-ItemProperty -Path $rb -Name '3' -Value 'n8npc.local' -PropertyType String -Force | Out-Null }; "
                "$sc = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Khai Hoan Ads Cockpit.url'; "
                f"$body = '[InternetShortcut]' + [Environment]::NewLine + 'URL=http://{hostname}/' + [Environment]::NewLine; "
                "Set-Content -LiteralPath $sc -Value $body -Encoding ASCII; "
                f"Write-Host '[OK] Da co dinh http://{hostname}/ ({lan_ip}) & tao shortcut ngoai Desktop!' -ForegroundColor Green"
            )
            cmd_body = (
                "@echo off\r\n"
                "net session >nul 2>&1 || (powershell -NoProfile -Command \"Start-Process '%~f0' -Verb RunAs\" & exit /b)\r\n"
                f"powershell -NoProfile -ExecutionPolicy Bypass -Command \"{ps_one}\"\r\n"
                "pause\r\n"
            )
            self._binary_download(cmd_body.encode("ascii", errors="ignore"), "Cai_Link_KhaiHoanAds.cmd", "application/octet-stream")
            return
        if path == "/api/system/architecture":
            tool.load_env(ENV_PATH, override=True)
            tier = _resolve_access_tier(self)
            self._json(
                200,
                {
                    "ok": True,
                    "access_tier": tier,
                    "dev_core_locked": ["ads_core/*", "web_app.py", "web_ui/*", "mcp_server.py", "scripts/*"],
                    "staff_editable_data": [
                        "projects/<project_id>/manifest.json",
                        "projects/<project_id>/knowledge_manual.md",
                        "projects/<project_id>/voice_learned.md",
                        "projects/<project_id>/ads_playbook.md",
                        ".web_state/meta_projects.json",
                        ".web_state/messenger_scripts.json",
                        ".web_state/ai_activity_log.json (playbook_items)",
                    ],
                },
            )
            return
        if path == "/api/reviews":
            self._json(200, {"ok": True, "reviews": list_reviews(_review_store_path())})
            return
        if path.startswith("/api/reviews/"):
            review_id = unquote(path.removeprefix("/api/reviews/")).strip("/")
            try:
                self._json(200, {"ok": True, "review": get_review(review_id, _review_store_path())})
            except ReviewValidationError as exc:
                self._error(404, str(exc))
            return
        if path.startswith("/api/presets/"):
            kind = path.removeprefix("/api/presets/").strip("/")
            try:
                catalog_key = {"audiences": "audiences", "placements": "placements", "budgets": "budgets"}.get(kind)
                if not catalog_key:
                    raise PresetValidationError("Loại bundle không hợp lệ.")
                presets = public_catalog().get(catalog_key, [])
                self._json(200, {"ok": True, "kind": kind, "presets": presets})
            except PresetValidationError as exc:
                self._error(404, str(exc))
            return
        if path == "/api/config/status":
            tool.load_env(ENV_PATH, override=True)
            meta_config = MetaConfig.from_env()
            self._json(
                200,
                {
                    "ok": True,
                    "configured": {
                        "notion": bool(os.environ.get("NOTION_TOKEN")),
                        "data_source": bool(
                            os.environ.get("NOTION_DATA_SOURCE_ID") or os.environ.get("NOTION_DATABASE_ID")
                        ),
                        "telegram": bool(
                            os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID")
                        ),
                        "meta": bool(meta_config.access_token and meta_config.ad_account_id),
                    },
                },
            )
            return
        if path == "/api/meta/cockpit":
            try:
                tool.load_env(ENV_PATH, override=True)
                self._json(200, {"ok": True, **get_cockpit_snapshot(MetaConfig.from_env())})
            except MetaValidationError as exc:
                self._error(400, str(exc))
            except MetaApiError as exc:
                self._meta_error(exc)
            return
        if path == "/api/meta/status":
            try:
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                verify = parse_qs(parsed_url.query).get("verify", ["false"])[0].lower() in {"1", "true", "yes"}
                self._json(200, {"ok": True, **get_meta_status(config, verify=verify)})
            except MetaValidationError as exc:
                self._error(400, str(exc))
            except MetaApiError as exc:
                self._meta_error(exc)
            return
        if path == "/api/meta/connection-assets":
            try:
                tool.load_env(ENV_PATH, override=True)
                self._json(200, {"ok": True, **get_meta_connection_assets(MetaConfig.from_env())})
            except MetaValidationError as exc:
                self._error(400, str(exc))
            except MetaApiError as exc:
                self._meta_error(exc)
            return
        if path == "/api/meta/credentials":
            tool.load_env(ENV_PATH, override=True)
            status = runtime_meta_credential_status(
                env_token_configured=bool(os.environ.get("META_ACCESS_TOKEN", "").strip())
            )
            self._json(
                200,
                {
                    "ok": True,
                    "credential": status,
                    "can_update": ipaddress.ip_address(self.client_address[0]).is_loopback,
                },
            )
            return
        if path == "/api/meta/audiences":
            try:
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                self._json(200, {"ok": True, **get_meta_audiences(config)})
            except MetaValidationError as exc:
                self._error(400, str(exc))
            except MetaApiError as exc:
                self._meta_error(exc)
            return
        if path == "/api/meta/pixels":
            try:
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                self._json(200, {"ok": True, **get_meta_pixels(config)})
            except MetaValidationError as exc:
                self._error(400, str(exc))
            except MetaApiError as exc:
                self._meta_error(exc)
            return
        if path == "/api/meta/pages":
            try:
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                from ads_core.meta_service import get_meta_pages
                self._json(200, {"ok": True, **get_meta_pages(config)})
            except MetaValidationError as exc:
                self._error(400, str(exc))
            except MetaApiError as exc:
                self._meta_error(exc)
            return
        if path == "/api/meta/campaigns":
            try:
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                self._json(200, {"ok": True, **get_meta_campaigns(config)})
            except MetaValidationError as exc:
                self._error(400, str(exc))
            except MetaApiError as exc:
                self._meta_error(exc)
            return
        if path == "/api/meta/delivery-issues":
            try:
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                self._json(200, {"ok": True, **get_meta_delivery_issues(config)})
            except MetaValidationError as exc:
                self._error(400, str(exc))
            except MetaApiError as exc:
                self._meta_error(exc)
            return
        if path == "/api/meta/campaign-tracking":
            try:
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                self._json(
                    200,
                    {"ok": True, **get_campaign_tracking(config, _review_store_path())},
                )
            except MetaValidationError as exc:
                self._error(400, str(exc))
            except MetaApiError as exc:
                self._meta_error(exc)
            return
        if path == "/api/meta/campaign-performance":
            try:
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                query = parse_qs(parsed_url.query)
                campaign_id = query.get("campaign_id", [""])[0]
                date_preset = query.get("date_preset", ["last_30d"])[0]
                self._json(
                    200,
                    {
                        "ok": True,
                        **get_campaign_performance(
                            config,
                            campaign_id,
                            date_preset=date_preset,
                        ),
                    },
                )
            except (MetaValidationError, CampaignTrackingValidationError) as exc:
                self._error(400, str(exc))
            except MetaApiError as exc:
                self._meta_error(exc)
            return
        if path == "/api/meta/ads-analysis":
            try:
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                query = parse_qs(parsed_url.query)
                date_preset = query.get("date_preset", ["last_30d"])[0]
                campaign_status = query.get("campaign_status", ["ACTIVE"])[0]
                self._json(
                    200,
                    {
                        "ok": True,
                        **get_account_ads_analysis(
                            config,
                            date_preset=date_preset,
                            campaign_status=campaign_status,
                        ),
                    },
                )
            except (MetaValidationError, CampaignTrackingValidationError) as exc:
                self._error(400, str(exc))
            except MetaApiError as exc:
                self._meta_error(exc)
            return
        if path == "/api/meta/projects":
            self._json(200, {"ok": True, "projects": list_meta_projects()})
            return
        if path == "/api/meta/projects/modules":
            self._json(200, list_project_modules())
            return
        if path == "/api/meta/cockpit-analytics":
            try:
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                query = parse_qs(parsed_url.query)
                date_preset = query.get("date_preset", ["last_14d"])[0]
                campaign_status = query.get("campaign_status", ["ALL"])[0]
                ad_account_id = query.get("ad_account_id", [""])[0]
                project_id = query.get("project_id", [""])[0]
                self._json(
                    200,
                    {
                        "ok": True,
                        **get_cockpit_analytics(
                            config,
                            date_preset=date_preset,
                            campaign_status=campaign_status,
                            ad_account_id=ad_account_id,
                            project_id=project_id,
                        ),
                    },
                )
            except MetaValidationError as exc:
                self._error(400, str(exc))
            except MetaApiError as exc:
                self._meta_error(exc)
            return
        if path == "/api/meta/ai-connect-pack":
            query = parse_qs(parsed_url.query)
            req_tier = str(query.get("tier", [""])[0] or "").strip().lower()
            caller_tier = _resolve_access_tier(self)
            if req_tier == "admin" and caller_tier != "admin":
                self._error(403, "Chỉ Admin / Dev mới được tải Connect AI (Admin) chứa X-Operator-Key.")
                return
            pack_tier = req_tier if req_tier in {"admin", "staff"} else caller_tier
            try:
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                date_preset = query.get("date_preset", ["last_7d"])[0]
                campaign_status = query.get("campaign_status", ["ALL"])[0]
                ad_account_id = query.get("ad_account_id", [""])[0]
                project_id = query.get("project_id", [""])[0]
                fmt = query.get("format", ["download"])[0].lower()
                from concurrent.futures import ThreadPoolExecutor

                def _safe_snapshot():
                    try:
                        return get_cockpit_snapshot(config)
                    except (MetaApiError, MetaValidationError):
                        return None

                with ThreadPoolExecutor(max_workers=2) as _pool:
                    _fut_an = _pool.submit(
                        get_cockpit_analytics,
                        config,
                        date_preset=date_preset,
                        campaign_status=campaign_status,
                        ad_account_id=ad_account_id,
                        project_id=project_id,
                    )
                    _fut_snap = _pool.submit(_safe_snapshot)
                    analytics = _fut_an.result()
                    snap = _fut_snap.result()
                host = str(self.headers.get("Host") or "127.0.0.1:8897").strip()
                store_override = str(os.environ.get("AI_ACTIVITY_STORE_PATH") or "").strip()
                act_store = Path(store_override) if store_override else DEFAULT_AI_ACTIVITY_PATH
                playbook_items = list_ai_playbook_items(
                    project_id=project_id,
                    limit=30,
                    store_path=act_store,
                ).get("items") or []
                _noise_tools = {
                    "submit_planner_review",
                    "delete_saved_preset",
                    "create_placement_preset",
                    "create_audience_preset",
                    "send_notion_sources_to_planner",
                    "create_improvement_suggestion",
                }
                _noise_actors = {"Content A", "Content B", "Content OAuth", "Content", "Content Notion", "ChatGPT MCP", "GPT"}
                raw_acts = list_ai_activities(
                    limit=60,
                    access="write",
                    store_path=act_store,
                ).get("activities") or []
                recent_acts = [
                    a for a in raw_acts
                    if str(a.get("tool_name") or "") not in _noise_tools
                    and str(a.get("actor") or "") not in _noise_actors
                ][:15]
                creative_notes: dict[str, str] = {}
                try:
                    audits_file = Path(APP_DIR) / ".web_state" / "page_audits.json"
                    if audits_file.is_file():
                        aud_doc = json.loads(audits_file.read_text(encoding="utf-8"))
                        for rev in aud_doc.get("reviews") or []:
                            for post in rev.get("posts") or []:
                                pid = str(post.get("post_id") or "")
                                if pid and pid not in creative_notes:
                                    cap = " ".join(str(post.get("caption") or "").split())[:90]
                                    ocr = " ".join(str(post.get("ocr_text") or "").split())[:100]
                                    creative_notes[pid] = f"[{post.get('media_type', '')} · score {post.get('ads_score', '—')}] {cap}" + (f" | OCR: {ocr}" if ocr else "")
                except Exception:
                    pass
                digest_override = str(os.environ.get("LEARNING_DIGEST_DIR") or "").strip()
                digest_dir = Path(digest_override) if digest_override else DEFAULT_LEARNING_DIGEST_DIR
                pub_base = str(os.environ.get("KH_PUBLIC_BASE_URL") or "").strip().rstrip("/")
                resolved_base = pub_base or f"http://{host}"
                port_part = resolved_base.rsplit(":", 1)[-1] if ":" in resolved_base.split("//", 1)[-1] else "8897"
                lan_ip = detect_lan_ipv4()
                lan_url = f"http://{lan_ip}:{port_part}" if lan_ip else ""
                pack_key = get_or_create_staff_key() if pack_tier == "staff" else get_or_create_operator_key()
                md = build_ai_connect_markdown(
                    analytics,
                    snapshot=snap,
                    base_url=resolved_base,
                    lan_url=lan_url,
                    operator_key=pack_key,
                    pack_tier=pack_tier,
                    playbook_items=playbook_items,
                    recent_activities=recent_acts,
                    creative_notes=creative_notes,
                    learning_digest=get_learning_digest_state(digest_dir=digest_dir),
                    watchdog_doc=get_camp_watchdog_status(),
                    routing_overview=get_multi_project_routing_overview(),
                    inbox_manifest=read_inbox_manifest(DEFAULT_INBOX_STORE_PATH),
                )
                stamp = time.strftime("%Y%m%d-%H%M")
                fname = f"khaihoan-staff-connect-{stamp}.md" if pack_tier == "staff" else f"khaihoan-ads-connect-{stamp}.md"
                if fmt == "json":
                    self._json(200, {"ok": True, "pack_tier": pack_tier, "filename": fname, "markdown": md})
                else:
                    self._binary_download(md.encode("utf-8"), fname, "text/markdown; charset=utf-8")
            except MetaValidationError as exc:
                self._error(400, str(exc))
            except MetaApiError as exc:
                self._meta_error(exc)
            return
        if path == "/api/meta/dom-worker":
            self._json(200, get_dom_worker_status())
            return
        if path == "/api/system/databases":
            if _resolve_access_tier(self) != "admin":
                self._error(403, "Chỉ Admin / Dev mới xem được Database hệ thống.")
                return
            self._json(200, get_server_databases_snapshot())
            return
        if path == "/api/system/hub-intelligence":
            tool.load_env(ENV_PATH, override=True)
            allowed = (
                _is_loopback_request(self)
                or _has_valid_operator_key(self)
                or _has_valid_staff_key(self)
                or _has_valid_hub_token(self)
                or bool(_parse_session(self))
            )
            if not allowed:
                self._error(403, "Cần token Content Hub (`CONTENT_HUB_API_TOKEN`), Operator/Staff Key hoặc phiên nội bộ.")
                return
            query = parse_qs(parsed_url.query)
            pid = query.get("project_id", ["ALL"])[0]
            pg_id = query.get("page_id", [""])[0]
            ch_id = query.get("channel_id", [""])[0]
            try:
                days_n = int(query.get("days", ["7"])[0])
            except ValueError:
                days_n = 7
            live_flag = query.get("live", ["0"])[0] == "1"
            cfg = MetaConfig.from_env() if live_flag else None
            digest_override = str(os.environ.get("LEARNING_DIGEST_DIR") or "").strip()
            digest_dir = Path(digest_override) if digest_override else DEFAULT_LEARNING_DIGEST_DIR
            store_override = str(os.environ.get("AI_ACTIVITY_STORE_PATH") or "").strip()
            act_store = Path(store_override) if store_override else DEFAULT_AI_ACTIVITY_PATH
            pkt = build_hub_intelligence_packet(
                project_id=pid,
                page_id=pg_id,
                channel_id=ch_id,
                days=days_n,
                config=cfg,
                live=live_flag,
                digest_dir=digest_dir,
                activity_store=act_store,
            )
            self._json(200, pkt)
            return
        if path == "/api/system/databases/backup":
            if _resolve_access_tier(self) != "admin":
                self._error(403, "Chỉ Admin / Dev mới tải được bản backup Database hệ thống.")
                return
            fname, zip_bytes = build_cockpit_db_backup_zip()
            self._binary_download(zip_bytes, fname, "application/zip")
            return
        if path == "/api/meta/watchdog":
            try:
                query = parse_qs(parsed_url.query)
                force_run = query.get("run", ["0"])[0] == "1"
                doc = get_camp_watchdog_status()
                if force_run or not doc.get("last_checked_at"):
                    tool.load_env(ENV_PATH, override=True)
                    config = MetaConfig.from_env()
                    doc = run_camp_watchdog_check(config, inbox_store=DEFAULT_INBOX_STORE_PATH)
                self._json(200, {"ok": True, **doc})
            except MetaValidationError as exc:
                self._error(400, str(exc))
            except MetaApiError as exc:
                self._meta_error(exc)
            return
        if path == "/api/meta/ops-journal":
            try:
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                query = parse_qs(parsed_url.query)
                date_filter = query.get("date_filter", ["7d"])[0]
                self._json(200, {"ok": True, **get_daily_ops_journal(config, date_filter=date_filter)})
            except MetaValidationError as exc:
                self._error(400, str(exc))
            except MetaApiError as exc:
                self._meta_error(exc)
            return
        if path == "/api/meta/daily-brief":
            try:
                query = parse_qs(parsed_url.query)
                force_refresh = query.get("refresh", ["0"])[0] == "1"
                brief = get_latest_daily_deep_brief()
                if force_refresh or brief is None:
                    tool.load_env(ENV_PATH, override=True)
                    config = MetaConfig.from_env()
                    brief = generate_daily_deep_brief(config)
                self._json(200, {"ok": True, **brief})
            except MetaValidationError as exc:
                self._error(400, str(exc))
            except MetaApiError as exc:
                self._meta_error(exc)
            return
        if path == "/api/meta/messenger-webhook":
            query = parse_qs(parsed_url.query)
            mode = query.get("hub.mode", [""])[0]
            token = query.get("hub.verify_token", [""])[0]
            challenge = query.get("hub.challenge", [""])[0]
            expected = get_webhook_verify_token()
            if mode == "subscribe" and expected and hmac.compare_digest(token, expected):
                self._text(200, challenge)
            else:
                self._error(403, "Verify token Messenger Webhook không khớp.")
            return
        if path == "/api/meta/messenger-report":
            try:
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                query = parse_qs(parsed_url.query)
                req_pid = query.get("project_id", [""])[0]
                report = get_messenger_attribution_report(
                    config,
                    page_id=query.get("page_id", [""])[0],
                    date_preset=query.get("date_preset", ["last_7d"])[0],
                    ad_account_id=query.get("ad_account_id", [""])[0],
                    project_id=req_pid,
                )
                pb_items = get_project_knowledge_overview(project_id=req_pid or "ALL").get("items") or []
                report["closing_playbooks"] = [
                    {
                        "project_id": it.get("project_id") or "",
                        "project_name": it.get("project_name") or "",
                        "sales_closing_playbook": it.get("sales_closing_playbook") or [],
                    }
                    for it in pb_items
                ]
                self._json(200, {"ok": True, **report})
            except MetaValidationError as exc:
                self._error(400, str(exc))
            except MetaApiError as exc:
                self._meta_error(exc)
            return
        if path == "/api/meta/messenger-scripts":
            query = parse_qs(parsed_url.query)
            pid_q = query.get("project_id", [""])[0]
            self._json(200, {"ok": True, **list_messenger_scripts(project_id=pid_q)})
            return
        if path == "/api/meta/project-reply-knowledge":
            query = parse_qs(parsed_url.query)
            pid = query.get("project_id", ["ALL"])[0]
            self._json(200, {"ok": True, **get_project_knowledge_overview(project_id=pid)})
            return
        if path == "/api/meta/routing-overview":
            ov = get_multi_project_routing_overview()
            manifest = read_inbox_manifest(DEFAULT_INBOX_STORE_PATH)
            ov["inbox_shards"] = {
                "last_synced_at": manifest.get("last_synced_at") or "",
                "total_conversations": len(manifest.get("conv_index") or {}),
                "pages_indexed": len(manifest.get("page_stats") or {}),
                "page_stats": manifest.get("page_stats") or {},
            }
            self._json(200, ov)
            return
        if path == "/api/meta/ads-skill-knowledge":
            query = parse_qs(parsed_url.query)
            pid = query.get("project_id", ["ALL"])[0]
            self._json(
                200,
                {
                    "ok": True,
                    "ads_skills": get_ads_skill_overview(project_id=pid),
                    "voices": get_project_knowledge_overview(project_id=pid),
                    "schedule": get_daily_learning_schedule(),
                },
            )
            return
        if path == "/api/campaign-work-items":
            query = parse_qs(parsed_url.query)
            self._json(
                200,
                {
                    "ok": True,
                    **list_campaign_work_items(review_id=query.get("review_id", [""])[0]),
                },
            )
            return
        if path == "/api/ai/usage-summary":
            from ai_core.ai_ledger_service import load_ai_usage_ledger
            ledger = load_ai_usage_ledger()
            self._json(200, {"ok": True, "ledger": ledger})
            return
        if path == "/api/meta/page-posts":
            try:
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                query = parse_qs(parsed_url.query)
                requested_page_id = query.get("page_id", [""])[0]
                result = get_page_posts_by_date(
                    query.get("since", [""])[0],
                    query.get("until", [""])[0],
                    config,
                    page_id=requested_page_id,
                )
                self._json(200, {"ok": True, **result})
            except MetaValidationError as exc:
                self._error(400, str(exc))
            except MetaApiError as exc:
                self._meta_error(exc)
            return
        if path == "/api/export/candidates":
            try:
                tool.load_env(ENV_PATH, override=True)
                database_id = (
                    os.environ.get("NOTION_DATA_SOURCE_ID")
                    or os.environ.get("NOTION_DATABASE_ID")
                    or tool.DEFAULT_DATA_SOURCE_ID
                )
                candidates = list_export_candidates(
                    database_id,
                    tool.query_ready_pages,
                    tool.notion_page_to_values,
                    ready_names=WEB_READY_STATUS_NAMES,
                )
                self._json(200, {"ok": True, "candidates": candidates})
            except Exception as exc:
                traceback.print_exc()
                self._error(500, f"Không thể đọc danh sách Notion: {exc}")
            return
        if path.startswith("/api/storyboards/"):
            file_name = Path(unquote(path.removeprefix("/api/storyboards/"))).name
            sb_dir = DEFAULT_STORYBOARD_DIR.resolve()
            file_path = (sb_dir / file_name).resolve()
            if file_path.parent != sb_dir or not file_path.is_file() or file_path.suffix.lower() != ".jpg":
                self._error(404, "Không tìm thấy ảnh storyboard.")
                return
            self._binary_asset(file_path.read_bytes(), "image/jpeg")
            return
        if path.startswith("/api/exports/"):
            file_name = Path(unquote(path.removeprefix("/api/exports/"))).name
            export_dir = (APP_DIR / "exports").resolve()
            file_path = (export_dir / file_name).resolve()
            if file_path.parent != export_dir or not file_path.is_file() or file_path.suffix.lower() != ".csv":
                self._error(404, "Không tìm thấy file CSV.")
                return
            payload = file_path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-16")
            self.send_header("Content-Disposition", f'attachment; filename="{file_path.name}"')
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        if path == "/":
            self.path = "/cockpit.html"
            super().do_GET()
            return
        if path in {"/ai", "/ai/"}:
            self.path = "/ai_console.html"
            super().do_GET()
            return
        if path in {"/db-widget", "/db-widget/"}:
            self.path = "/db_widget.html"
            super().do_GET()
            return
        if path == "/api/ai/activity":
            query = parse_qs(parsed_url.query)
            try:
                limit = int(query.get("limit", ["50"])[0])
            except ValueError:
                limit = 50
            store_override = str(os.environ.get("AI_ACTIVITY_STORE_PATH") or "").strip()
            store = Path(store_override) if store_override else DEFAULT_AI_ACTIVITY_PATH
            self._json(
                200,
                {
                    "ok": True,
                    **list_ai_activities(
                        limit=limit,
                        page_id=query.get("page_id", [""])[0],
                        status=query.get("status", ["ALL"])[0],
                        tool_name=query.get("tool_name", [""])[0],
                        store_path=store,
                    ),
                },
            )
            return
        if path == "/api/ai/decisions":
            query = parse_qs(parsed_url.query)
            try:
                limit = int(query.get("limit", ["30"])[0])
            except ValueError:
                limit = 30
            store_override = str(os.environ.get("AI_ACTIVITY_STORE_PATH") or "").strip()
            store = Path(store_override) if store_override else DEFAULT_AI_ACTIVITY_PATH
            self._json(
                200,
                {
                    "ok": True,
                    **list_ai_decisions(
                        status=query.get("status", ["ALL"])[0],
                        page_id=query.get("page_id", [""])[0],
                        limit=limit,
                        store_path=store,
                    ),
                },
            )
            return
        if path == "/api/ai/playbook":
            query = parse_qs(parsed_url.query)
            try:
                limit = int(query.get("limit", ["50"])[0])
            except ValueError:
                limit = 50
            store_override = str(os.environ.get("AI_ACTIVITY_STORE_PATH") or "").strip()
            store = Path(store_override) if store_override else DEFAULT_AI_ACTIVITY_PATH
            self._json(
                200,
                {
                    "ok": True,
                    **list_ai_playbook_items(
                        kind=query.get("kind", ["ALL"])[0],
                        status=query.get("status", ["ALL"])[0],
                        project_id=query.get("project_id", [""])[0],
                        page_id=query.get("page_id", [""])[0],
                        limit=limit,
                        store_path=store,
                    ),
                },
            )
            return
        if path == "/api/ai/learning-digest":
            digest_override = str(os.environ.get("LEARNING_DIGEST_DIR") or "").strip()
            digest_dir = Path(digest_override) if digest_override else DEFAULT_LEARNING_DIGEST_DIR
            self._json(200, {"ok": True, **get_learning_digest_state(digest_dir=digest_dir)})
            return
        if path == "/api/pages/workspaces":
            tool.load_env(ENV_PATH, override=True)
            store_override = str(os.environ.get("PAGE_WORKSPACES_STORE_PATH") or "").strip()
            store = Path(store_override) if store_override else DEFAULT_PAGE_WORKSPACES_PATH
            self._json(200, {"ok": True, **list_page_workspaces(store_path=store)})
            return
        if path == "/api/content-hub/status":
            tool.load_env(ENV_PATH, override=True)
            self._json(200, {"ok": True, **get_content_hub_status()})
            return
        if path == "/api/content-hub/posts":
            tool.load_env(ENV_PATH, override=True)
            query = parse_qs(parsed_url.query)
            try:
                limit = int(query.get("limit", ["30"])[0])
            except ValueError:
                limit = 30
            self._json(
                200,
                {
                    "ok": True,
                    **fetch_content_hub_posts(
                        page_id=query.get("page_id", [""])[0],
                        channel=query.get("channel", [""])[0],
                        status=query.get("status", [""])[0],
                        limit=limit,
                    ),
                },
            )
            return
        if path == "/api/content-hub/plan":
            tool.load_env(ENV_PATH, override=True)
            query = parse_qs(parsed_url.query)
            try:
                days_ahead = int(query.get("days_ahead", ["35"])[0])
            except ValueError:
                days_ahead = 35
            try:
                days_back = int(query.get("days_back", ["14"])[0])
            except ValueError:
                days_back = 14
            self._json(
                200,
                {
                    "ok": True,
                    **fetch_content_hub_content_plan(
                        project_id=query.get("project_id", [""])[0],
                        profile_id=query.get("profile_id", [""])[0],
                        page_id=query.get("page_id", [""])[0],
                        channel_id=query.get("channel_id", [""])[0],
                        platform=query.get("platform", ["fb"])[0],
                        days_ahead=days_ahead,
                        days_back=days_back,
                    ),
                },
            )
            return
        if path == "/api/content-hub/feedback":
            query = parse_qs(parsed_url.query)
            try:
                limit = int(query.get("limit", ["30"])[0])
            except ValueError:
                limit = 30
            ledger_override = str(os.environ.get("CONTENT_HUB_FEEDBACK_STORE_PATH") or "").strip()
            ledger = Path(ledger_override) if ledger_override else DEFAULT_FEEDBACK_LEDGER_PATH
            self._json(
                200,
                {
                    "ok": True,
                    **list_content_hub_feedback(
                        limit=limit,
                        page_id=query.get("page_id", [""])[0],
                        ledger_path=ledger,
                    ),
                },
            )
            return
        if path == "/api/page-audits":
            query = parse_qs(parsed_url.query)
            try:
                limit = int(query.get("limit", ["15"])[0])
            except ValueError:
                limit = 15
            store_override = str(os.environ.get("PAGE_AUDITS_STORE_PATH") or "").strip()
            store = Path(store_override) if store_override else DEFAULT_PAGE_AUDITS_PATH
            scan_id = query.get("scan_id", [""])[0].strip()
            try:
                if scan_id:
                    self._json(200, {"ok": True, "scan": get_page_audit(scan_id, store_path=store)})
                else:
                    self._json(
                        200,
                        {
                            "ok": True,
                            **list_page_audits(
                                page_id=query.get("page_id", [""])[0],
                                limit=limit,
                                store_path=store,
                            ),
                        },
                    )
            except PageAuditValidationError as exc:
                self._error(404, str(exc))
            return

        if path.startswith("/api/"):
            self._error(404, "Không tìm thấy API.")
            return
        super().do_GET()

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            if path == "/api/meta/credentials":
                _require_local_machine(self)
                _require_approver(self)
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                base_config = MetaConfig.from_env(use_runtime_token=False)
                result = save_runtime_meta_access_token(
                    payload.get("access_token"),
                    validate_func=lambda token: validate_runtime_meta_access_token(base_config, token),
                )
                self._json(200, {"ok": True, "credential": result})
                return
            if path == "/api/meta/bm-profiles/save":
                _require_local_machine(self)
                _require_approver(self)
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                base_config = MetaConfig.from_env(use_runtime_token=False)
                result = save_runtime_meta_profile(
                    payload.get("access_token"),
                    label=str(payload.get("label") or ""),
                    validate_func=lambda token: validate_runtime_meta_token_for_profile(base_config, token),
                )
                prof = result.get("profile") or {}
                if prof.get("default_account_id") or prof.get("default_page_id"):
                    select_cockpit_assets(
                        {
                            "ad_account_id": prof.get("default_account_id") or "",
                            "page_id": prof.get("default_page_id") or "",
                        },
                        env_path=ENV_PATH,
                    )
                self._json(200, {"ok": True, **result})
                return
            if path == "/api/meta/bm-profiles/activate":
                _require_local_machine(self)
                _require_approver(self)
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                result = activate_runtime_meta_profile(payload.get("profile_id"))
                prof = result.get("profile") or {}
                if prof.get("default_account_id") or prof.get("default_page_id"):
                    select_cockpit_assets(
                        {
                            "ad_account_id": prof.get("default_account_id") or "",
                            "page_id": prof.get("default_page_id") or "",
                        },
                        env_path=ENV_PATH,
                    )
                self._json(200, {"ok": True, **result})
                return
            if path == "/api/meta/bm-profiles/delete":
                _require_local_machine(self)
                _require_approver(self)
                payload = _read_json(self)
                result = delete_runtime_meta_profile(payload.get("profile_id"))
                self._json(200, {"ok": True, **result})
                return
            if path == "/api/meta/dom-worker/test":
                _require_admin_access(self)
                res = check_dom_login_session()
                self._json(200, {**res, "status": get_dom_worker_status()})
                return
            if path == "/api/meta/dom-worker/login":
                _require_admin_access(self)
                payload = _read_json(self)
                res = open_dom_login_session(
                    target_url=str(payload.get("url") or "https://business.facebook.com/latest/inbox/all")
                )
                self._json(200, {**res, "status": get_dom_worker_status()})
                return
            if path == "/api/meta/dom-worker/attach-cta":
                _require_admin_access(self)
                payload = _read_json(self)
                post_id = str(payload.get("post_id") or payload.get("object_story_id") or "").strip()
                if not post_id:
                    self._error(400, "Thiếu `post_id` để gắn nút Gửi tin nhắn qua DOM.")
                    return
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                act_id = str(payload.get("account_id") or payload.get("ad_account_id") or config.ad_account_id or "").strip()
                adset_id = str(payload.get("adset_id") or "").strip()
                business_id = str(payload.get("business_id") or "").strip()
                if not adset_id and act_id:
                    try:
                        client = MetaClient(config)
                        norm_act = act_id if act_id.startswith("act_") else f"act_{act_id}"
                        adsets = (client.request("GET", f"{norm_act}/adsets", params={
                            "fields": "id,status,destination_type,optimization_goal",
                            "limit": 30,
                        }).get("data") or [])
                        msg_paused = [
                            a["id"] for a in adsets
                            if str(a.get("status") or "").upper() == "PAUSED"
                            and (
                                "MESSAG" in str(a.get("destination_type") or "").upper()
                                or str(a.get("optimization_goal") or "").upper() == "CONVERSATIONS"
                            )
                        ]
                        any_paused = [a["id"] for a in adsets if str(a.get("status") or "").upper() == "PAUSED"]
                        msg_any = [
                            a["id"] for a in adsets
                            if "MESSAG" in str(a.get("destination_type") or "").upper()
                            or str(a.get("optimization_goal") or "").upper() == "CONVERSATIONS"
                        ]
                        adset_id = (msg_paused or any_paused or msg_any or ([adsets[0]["id"]] if adsets else [""]))[0]
                    except MetaApiError:
                        adset_id = str(config.default_adset_template_id or "").strip()
                if not adset_id:
                    adset_id = str(config.default_adset_template_id or "").strip()
                if not bool(payload.get("force", False)) and "_" in post_id:
                    try:
                        p_client = MetaClient(config)
                        page_part = post_id.split("_", 1)[0]
                        ptok = (p_client.request("GET", page_part, params={"fields": "access_token"}) or {}).get("access_token") or ""
                        pinfo = p_client.request(
                            "GET",
                            post_id,
                            params={"fields": "id,call_to_action", **({"access_token": ptok} if ptok else {})},
                        )
                        cur_type = str(((pinfo.get("call_to_action") or {}).get("type")) or "").strip()
                        if cur_type == "MESSAGE_PAGE":
                            self._json(200, {
                                "ok": True,
                                "post_id": post_id,
                                "short_id": post_id.rsplit("_", 1)[-1],
                                "cta_type": "MESSAGE_PAGE",
                                "already_ready": True,
                                "draft_cleaned": False,
                                "source": "graph_api_precheck",
                                "status": get_dom_worker_status(),
                            })
                            return
                    except MetaApiError:
                        pass
                try:
                    res = attach_post_cta_via_dom(
                        post_id,
                        ad_account_id=act_id,
                        adset_id=adset_id,
                        business_id=business_id,
                        cleanup_draft=bool(payload.get("cleanup_draft", True)),
                    )
                    self._json(200, {**res, "status": get_dom_worker_status()})
                except DomWorkerError as exc:
                    self._json(400, {"ok": False, "error": str(exc), "code": exc.code, "needs_login": exc.needs_login, "status": get_dom_worker_status()})
                return
            if path == "/api/system/databases":
                _require_admin_access(self)
                payload = _read_json(self)
                snap = save_server_database(payload)
                self._json(200, snap)
                return
            if path == "/api/system/hub-intelligence/push":
                tool.load_env(ENV_PATH, override=True)
                if not (_has_valid_operator_key(self) or _has_valid_hub_token(self)):
                    _require_staff_or_admin_access(self)
                payload = _read_json(self)
                pid = str(payload.get("project_id") or "ALL")
                pg_id = str(payload.get("page_id") or "")
                ch_id = str(payload.get("channel_id") or "")
                live_flag = bool(payload.get("live", False))
                cfg = MetaConfig.from_env() if live_flag else None
                pkt = build_hub_intelligence_packet(
                    project_id=pid,
                    page_id=pg_id,
                    channel_id=ch_id,
                    days=int(payload.get("days") or 7),
                    config=cfg,
                    live=live_flag,
                )
                sync_res = push_ads_intelligence_to_content_hub(pkt, timeout=6.0, push_http=True)
                self._json(200, {"ok": True, "sync": sync_res, "packet": pkt})
                return
            if path == "/api/system/databases/delete":
                _require_admin_access(self)
                payload = _read_json(self)
                snap = delete_server_database(str(payload.get("id") or ""))
                self._json(200, snap)
                return
            if path == "/api/meta/watchdog/run":
                _require_operator_access(self)
                _require_approver(self)
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                doc = run_camp_watchdog_check(config, inbox_store=DEFAULT_INBOX_STORE_PATH)
                self._json(200, {"ok": True, **doc})
                return
            if path == "/api/meta/watchdog/policy":
                _require_admin_access(self)
                payload = _read_json(self)
                pol = update_watchdog_policy(payload)
                self._json(200, {"ok": True, "policy": pol})
                return
            if path == "/api/meta/watchdog/resume":
                _require_admin_access(self)
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                res = resume_watchdog_cooldown_item(config, str(payload.get("object_id") or ""))
                self._json(200, {"ok": True, **res})
                return
            if path == "/api/auth/admin-unlock":
                tool.load_env(ENV_PATH, override=True)
                sess = _require_approver(self)
                payload = _read_json(self)
                configured_pin = str(os.environ.get("KH_ADMIN_PIN") or "").strip()
                supplied_pin = str(payload.get("pin") or "").strip()
                if not _is_loopback_request(self):
                    if not configured_pin:
                        raise AuthorizationError("Server chưa đặt KH_ADMIN_PIN trong .env để mở khóa qua LAN.")
                    if not supplied_pin or not hmac.compare_digest(supplied_pin, configured_pin):
                        raise AuthorizationError("Mã PIN Admin / Dev không đúng.")
                token, new_sess = _create_session("Admin / Dev", tier="admin")
                secure = self.headers.get("X-Forwarded-Proto", "").lower() == "https"
                cookie = f"{APPROVER_COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={APPROVER_SESSION_SECONDS}"
                if secure:
                    cookie += "; Secure"
                self._json(
                    200,
                    {"ok": True, "access_tier": "admin", "reviewer": "Admin / Dev", "csrf_token": new_sess["csrf"]},
                    {"Set-Cookie": cookie},
                )
                return
            if path == "/api/auth/admin-lock":
                _require_approver(self)
                token, new_sess = _create_session("Nhân viên · Vận hành", tier="staff")
                secure = self.headers.get("X-Forwarded-Proto", "").lower() == "https"
                cookie = f"{APPROVER_COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={APPROVER_SESSION_SECONDS}"
                if secure:
                    cookie += "; Secure"
                self._json(
                    200,
                    {"ok": True, "access_tier": "staff", "reviewer": "Nhân viên · Vận hành", "csrf_token": new_sess["csrf"]},
                    {"Set-Cookie": cookie},
                )
                return
            if path == "/api/meta/projects":
                _require_staff_or_admin_access(self)
                payload = _read_json(self)
                res = save_meta_project(payload)
                self._json(200, {"ok": True, **res})
                return
            if path == "/api/meta/projects/delete":
                _require_admin_access(self)
                payload = _read_json(self)
                res = delete_meta_project(str(payload.get("project_id") or ""))
                self._json(200, {"ok": True, **res})
                return
            if path == "/api/meta/projects/module":
                sess = _require_staff_or_admin_access(self)
                payload = _read_json(self)
                if not payload.get("actor"):
                    payload["actor"] = "Admin / Dev" if _resolve_access_tier(self, sess) == "admin" else "Nhân viên · Vận hành"
                try:
                    res = create_or_update_project_module(payload)
                    self._json(200, res)
                except (ValueError, MetaValidationError) as exc:
                    self._error(400, str(exc))
                return
            if path == "/api/meta/projects/rollback":
                sess = _require_staff_or_admin_access(self)
                payload = _read_json(self)
                actor_name = "Admin / Dev" if _resolve_access_tier(self, sess) == "admin" else "Nhân viên · Vận hành"
                try:
                    res = rollback_project_module(
                        str(payload.get("project_id") or ""),
                        str(payload.get("snapshot_id") or ""),
                        actor=actor_name,
                    )
                    self._json(200, res)
                except (ValueError, MetaValidationError) as exc:
                    self._error(400, str(exc))
                return
            if path == "/api/meta/alerts/test":
                _require_admin_access(self)
                tool.load_env(ENV_PATH, override=True)
                payload = _read_json(self)
                msg = str(payload.get("message") or "[Khải Hoàn Ads 24/24] Kiểm tra kết nối cảnh báo Telegram từ Cockpit Xeon thành công.").strip()
                res = send_telegram_alert(msg)
                self._json(200 if res.get("ok") else 400, res)
                return
            if path == "/api/meta/dom-worker/prune-cache":
                _require_admin_access(self)
                payload = _read_json(self)
                min_days = int(payload.get("min_age_days") or 0)
                res = prune_dom_browser_cache(min_age_days=min_days)
                self._json(200, {**res, "status": get_dom_worker_status()})
                return
            if path == "/api/meta/daily-brief/generate":
                _require_operator_access(self)
                _require_approver(self)
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                brief = generate_daily_deep_brief(config)
                self._json(200, {"ok": True, **brief})
                return
            if path == "/api/meta/messenger-webhook":
                tool.load_env(ENV_PATH, override=True)
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    self._error(400, "Content-Length không hợp lệ.")
                    return
                if size <= 0 or size > 2_000_000:
                    self._error(400, "Payload webhook rỗng hoặc vượt giới hạn.")
                    return
                raw_body = self.rfile.read(size)
                app_secret = os.environ.get("META_APP_SECRET", "").strip()
                if app_secret:
                    sig_hdr = str(self.headers.get("X-Hub-Signature-256") or "")
                    expected_sig = "sha256=" + hmac.new(app_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
                    if not hmac.compare_digest(sig_hdr, expected_sig):
                        raise AuthorizationError("Chữ ký webhook Meta không hợp lệ.")
                try:
                    payload = json.loads(raw_body.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    self._error(400, "Payload JSON webhook không hợp lệ.")
                    return
                if not isinstance(payload, dict):
                    self._error(400, "Payload webhook phải là JSON object.")
                    return
                res = record_messenger_webhook_payload(payload)
                try:
                    config = MetaConfig.from_env()
                    if config.access_token:
                        auto_res = dispatch_webhook_auto_replies(payload, config=config)
                        if auto_res.get("sent_count"):
                            res["auto_replies_sent"] = auto_res["sent_count"]
                except Exception:
                    pass
                self._json(200, {"ok": True, **res})
                return
            if path == "/api/meta/messenger-sync":
                _require_staff_or_admin_access(self)
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                try:
                    limit = int(payload.get("limit") or 30)
                except (TypeError, ValueError):
                    limit = 30
                try:
                    batch_sz = int(payload.get("batch_size") or 0)
                except (TypeError, ValueError):
                    batch_sz = 0
                res = sync_page_inbox_conversations(
                    config,
                    page_id=str(payload.get("page_id") or ""),
                    limit=max(1, min(100, limit)),
                    ad_account_id=str(payload.get("ad_account_id") or ""),
                    project_id=str(payload.get("project_id") or ""),
                    round_robin=bool(payload.get("round_robin", False)),
                    batch_size=batch_sz,
                )
                self._json(200, {"ok": True, **res})
                return
            if path == "/api/meta/messenger-conversation":
                _require_staff_or_admin_access(self)
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                conv_id = str(payload.get("conv_id") or "").strip()
                if not conv_id:
                    self._error(400, "Thiếu conv_id để cập nhật hội thoại.")
                    return
                res = update_conversation_attribution_and_outcome(conv_id, payload, config=config)
                self._json(200, {"ok": True, **res})
                return
            if path == "/api/meta/messenger-capi":
                _require_staff_or_admin_access(self)
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                conv_id = str(payload.get("conv_id") or "").strip()
                if not conv_id:
                    self._error(400, "Thiếu conv_id để gửi sự kiện CAPI.")
                    return
                res = send_messenger_conversion_event(conv_id, payload, config=config)
                self._json(200, {"ok": True, **res})
                return
            if path == "/api/meta/messenger-capi-batch":
                _require_staff_or_admin_access(self)
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                store_override = str(os.environ.get("AI_ACTIVITY_STORE_PATH") or "").strip()
                act_store = Path(store_override) if store_override else DEFAULT_AI_ACTIVITY_PATH
                cids = payload.get("conv_ids") if isinstance(payload.get("conv_ids"), list) else None
                res = push_capi_candidates_batch(
                    config,
                    conv_ids=cids,
                    dataset_id=str(payload.get("dataset_id") or ""),
                    project_id=str(payload.get("project_id") or ""),
                    only_hot=bool(payload.get("only_hot", True)),
                    force=bool(payload.get("force", False)),
                    test_event_code=str(payload.get("test_event_code") or ""),
                    activity_store=act_store,
                )
                self._json(200, res)
                return
            if path == "/api/meta/messenger-silent-followup":
                _require_staff_or_admin_access(self)
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                store_override = str(os.environ.get("AI_ACTIVITY_STORE_PATH") or "").strip()
                act_store = Path(store_override) if store_override else DEFAULT_AI_ACTIVITY_PATH
                cids = payload.get("conv_ids") if isinstance(payload.get("conv_ids"), list) else None
                custom_msgs = payload.get("custom_messages") if isinstance(payload.get("custom_messages"), dict) else None
                try:
                    min_h = float(payload.get("min_silence_hours") or 2.0)
                except (TypeError, ValueError):
                    min_h = 2.0
                try:
                    warm_mins = float(
                        payload.get("warm_close_minutes")
                        or payload.get("min_missing_close_minutes")
                        or (get_watchdog_policy().get("warm_close_minutes") or 10.0)
                    )
                except (TypeError, ValueError):
                    warm_mins = 10.0
                res = dispatch_silent_lead_followups(
                    config,
                    conv_ids=cids,
                    custom_messages=custom_msgs,
                    project_id=str(payload.get("project_id") or ""),
                    min_silence_hours=min_h,
                    min_missing_close_minutes=warm_mins,
                    dry_run=bool(payload.get("dry_run", False)),
                    use_llm=bool(payload.get("use_llm", True)),
                    activity_store=act_store,
                )
                self._json(200, res)
                return
            if path == "/api/meta/messenger-scripts":
                _require_staff_or_admin_access(self)
                payload = _read_json(self)
                store_override = str(os.environ.get("AI_ACTIVITY_STORE_PATH") or "").strip()
                act_store = Path(store_override) if store_override else DEFAULT_AI_ACTIVITY_PATH
                res = save_messenger_script(payload, activity_store=act_store)
                self._json(200, {"ok": True, **res})
                return
            if path == "/api/meta/messenger-scripts/delete":
                _require_staff_or_admin_access(self)
                payload = _read_json(self)
                res = delete_messenger_script(payload)
                self._json(200, {"ok": True, **res})
                return
            if path == "/api/meta/messenger-reply":
                _require_staff_or_admin_access(self)
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                store_override = str(os.environ.get("AI_ACTIVITY_STORE_PATH") or "").strip()
                act_store = Path(store_override) if store_override else DEFAULT_AI_ACTIVITY_PATH
                res = send_messenger_reply(
                    str(payload.get("conv_id") or ""),
                    str(payload.get("message_text") or payload.get("text") or ""),
                    quick_replies=payload.get("quick_replies") if isinstance(payload.get("quick_replies"), list) else None,
                    config=config,
                    activity_store=act_store,
                )
                self._json(200, {"ok": True, **res})
                return
            if path == "/api/meta/messenger-auto-reply":
                _require_staff_or_admin_access(self)
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                store_override = str(os.environ.get("AI_ACTIVITY_STORE_PATH") or "").strip()
                act_store = Path(store_override) if store_override else DEFAULT_AI_ACTIVITY_PATH
                try:
                    max_age = int(payload.get("max_age_minutes") or 120)
                except (TypeError, ValueError):
                    max_age = 120
                res = auto_reply_pending_inbox(
                    config,
                    max_age_minutes=max_age,
                    dry_run=bool(payload.get("dry_run", False)),
                    activity_store=act_store,
                )
                self._json(200, res)
                return
            if path == "/api/meta/messenger-ice-breakers":
                _require_staff_or_admin_access(self)
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                store_override = str(os.environ.get("AI_ACTIVITY_STORE_PATH") or "").strip()
                act_store = Path(store_override) if store_override else DEFAULT_AI_ACTIVITY_PATH
                res = sync_page_ice_breakers(
                    str(payload.get("page_id") or ""),
                    payload.get("ice_breakers") if isinstance(payload.get("ice_breakers"), list) else [],
                    config=config,
                    activity_store=act_store,
                )
                self._json(200, {"ok": True, **res})
                return
            if path == "/api/meta/project-reply-knowledge/build":
                _require_staff_or_admin_access(self)
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                store_override = str(os.environ.get("AI_ACTIVITY_STORE_PATH") or "").strip()
                act_store = Path(store_override) if store_override else DEFAULT_AI_ACTIVITY_PATH
                req_pid = str(payload.get("project_id") or "ALL").strip()
                use_llm = bool(payload.get("use_llm", True))
                built_items = []
                targets = (
                    [p["project_id"] for p in list_meta_projects()]
                    if not req_pid or req_pid == "ALL"
                    else [req_pid]
                )
                for pid in targets:
                    built_items.append(
                        synthesize_project_reply_knowledge(
                            pid,
                            activity_store=act_store,
                            use_llm=use_llm,
                        )
                    )
                generated_ads = []
                if bool(payload.get("auto_scan_ads", False)):
                    config = MetaConfig.from_env()
                    if config.access_token:
                        analytics = get_cockpit_analytics(config, project_id=req_pid if req_pid != "ALL" else "")
                        for ad in (analytics.get("ads") or [])[:12]:
                            if ad.get("purpose_tag") in {"T2_MESSAGES", "T3_RETARGET"} or str(ad.get("status") or "").upper() == "ACTIVE":
                                if int(ad.get("messages") or 0) > 0 or ad.get("purpose_tag") != "T1_VIDEO":
                                    try:
                                        generated_ads.append(
                                            generate_ad_welcome_script_from_creative(
                                                ad_id=str(ad["ad_id"]),
                                                ad_name=str(ad.get("ad_name") or ""),
                                                campaign_name=str(ad.get("campaign_name") or ""),
                                                project_id=str(ad.get("project_id") or req_pid),
                                                config=config,
                                                activity_store=act_store,
                                            )
                                        )
                                    except Exception:
                                        continue
                self._json(200, {"ok": True, "built": built_items, "generated_ads": generated_ads})
                return
            if path == "/api/meta/messenger-test-reply":
                _require_staff_or_admin_access(self)
                tool.load_env(ENV_PATH, override=True)
                payload = _read_json(self)
                q_text = str(payload.get("question") or payload.get("text") or "").strip()
                if not q_text:
                    self._error(400, "Nhập câu hỏi giả lập của khách để thử AI trả lời.")
                    return
                pid = str(payload.get("project_id") or "").strip()
                pg_id = str(payload.get("page_id") or "").strip()
                if not pg_id and pid:
                    projs = list_meta_projects()
                    matched_p = next((p for p in projs if p.get("project_id") == pid), None)
                    if matched_p and (matched_p.get("page_ids") or []):
                        pg_id = str(matched_p["page_ids"][0])
                ans = answer_customer_message_from_knowledge(
                    q_text,
                    page_id=pg_id,
                    ad_id=str(payload.get("ad_id") or "").strip(),
                    history_messages=[],
                    customer_name="Khách test",
                )
                self._json(
                    200,
                    {
                        "ok": True,
                        "dry_run": True,
                        "question": q_text,
                        "answered": bool((ans or {}).get("reply_text")),
                        "reply_text": str((ans or {}).get("reply_text") or ""),
                        "source": str((ans or {}).get("source") or "escalate_human"),
                        "closing_stage": str((ans or {}).get("closing_stage") or ""),
                        "topic_key": str((ans or {}).get("topic_key") or ""),
                        "project_id": str((ans or {}).get("project_id") or pid),
                    },
                )
                return
            if path == "/api/meta/ad-auto-script":
                _require_staff_or_admin_access(self)
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                store_override = str(os.environ.get("AI_ACTIVITY_STORE_PATH") or "").strip()
                act_store = Path(store_override) if store_override else DEFAULT_AI_ACTIVITY_PATH
                res = generate_ad_welcome_script_from_creative(
                    ad_id=str(payload.get("ad_id") or ""),
                    ad_name=str(payload.get("ad_name") or ""),
                    post_id=str(payload.get("post_id") or ""),
                    post_url=str(payload.get("post_url") or ""),
                    page_id=str(payload.get("page_id") or ""),
                    campaign_name=str(payload.get("campaign_name") or ""),
                    project_id=str(payload.get("project_id") or ""),
                    auto_enable=bool(payload.get("auto_enable", True)),
                    save_to_scripts=bool(payload.get("save_to_scripts", True)),
                    analyze_video=bool(payload.get("analyze_video", True)),
                    config=config,
                    activity_store=act_store,
                )
                self._json(200, res)
                return
            if path == "/api/meta/ads-skill-knowledge/schedule":
                _require_admin_access(self)
                payload = _read_json(self)
                try:
                    sched = save_daily_learning_schedule(payload)
                except ValueError as exc:
                    self._error(400, str(exc))
                    return
                self._json(200, {"ok": True, "schedule": sched})
                return
            if path == "/api/meta/ads-skill-knowledge/learn":
                _require_staff_or_admin_access(self)
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                store_override = str(os.environ.get("AI_ACTIVITY_STORE_PATH") or "").strip()
                act_store = Path(store_override) if store_override else DEFAULT_AI_ACTIVITY_PATH
                req_pid = str(payload.get("project_id") or "ALL").strip() or "ALL"
                use_llm = bool(payload.get("use_llm", True))
                if req_pid == "ALL":
                    res = run_scheduled_daily_learning(
                        config=config if config.access_token else None,
                        force=True,
                        trigger="manual",
                        sync_inbox=bool(payload.get("sync_inbox", False)),
                        use_llm=use_llm,
                        activity_store=act_store,
                    )
                else:
                    res = run_dual_self_learning_cycle(
                        config=config if config.access_token else None,
                        project_id=req_pid,
                        activity_store=act_store,
                        auto_distill_playbook=bool(payload.get("auto_distill_playbook", True)),
                        use_llm=use_llm,
                    )
                self._json(200, res)
                return
            if path == "/api/meta/reveal-token":
                _require_local_machine(self)
                _require_approver(self)
                tool.load_env(ENV_PATH, override=True)
                cfg = MetaConfig.from_env()
                if not cfg.access_token:
                    self._error(400, "Chưa cấu hình Access Token Meta.")
                    return
                self._json(200, {"ok": True, "access_token": cfg.access_token})
                return
            if path == "/api/meta/select-assets":
                _require_admin_access(self)
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                result = select_cockpit_assets(payload, env_path=ENV_PATH)
                self._json(200, {"ok": True, "updated": result})
                return
            if path == "/api/meta/object-control":
                _require_admin_access(self)
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                result = update_meta_object_control(payload, MetaConfig.from_env())
                self._json(200, {"ok": True, **result})
                return
            if path == "/api/reviews":
                review, deduplicated = submit_review(
                    _read_json(self),
                    _review_store_path(),
                    meta_preview_func=_review_meta_check,
                )
                work_order_sync = record_review_handoff(review)
                self._json(
                    200 if deduplicated else 201,
                    {
                        "ok": True,
                        "review": review,
                        "deduplicated": deduplicated,
                        "work_order_sync": work_order_sync,
                    },
                )
                return
            if path == "/api/ai/analyze-creative":
                payload = _read_json(self)
                links = payload.get("links", [])
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                from ai_core.ai_creative_service import analyze_creatives_service
                result = analyze_creatives_service(links, config)
                self._json(200, result)
                return
            if path == "/api/chatgpt/export-package":
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                artifact = build_chatgpt_package(
                    payload.get("links"),
                    MetaConfig.from_env(),
                    page_hints=page_hints_from_link_metadata(
                        payload.get("link_metadata"),
                        payload.get("links") or [],
                    ),
                )
                self._binary_download(
                    artifact.content,
                    artifact.filename,
                    "application/zip",
                    {
                        "X-KH-Posts": str(artifact.posts_count),
                        "X-KH-Media-Warnings": str(artifact.media_warning_count),
                    },
                )
                return
            if path == "/api/chatgpt/import-result":
                imported = import_chatgpt_result(_read_json(self).get("result"))
                self._json(200, {"ok": True, **imported})
                return
            if path == "/api/meta/delivery-issues":
                _require_approver(self)
                _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                self._json(200, {"ok": True, **get_meta_delivery_issues(config)})
                return
            if path == "/api/notion/campaign-sync":
                _require_approver(self)
                _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                result = sync_campaign_tracking_to_notion(
                    MetaConfig.from_env(),
                    _review_store_path(),
                )
                self._json(200, {"ok": True, **result})
                return
            if path == "/api/campaign-work-items/sync":
                _require_approver(self)
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                queue_work_item_notion_sync(payload.get("work_item_key"))
                result = sync_pending_work_items_to_notion()
                self._json(200, {"ok": True, **result})
                return
            work_item_parts = path.strip("/").split("/")
            if (
                len(work_item_parts) == 4
                and work_item_parts[:2] == ["api", "campaign-work-items"]
                and work_item_parts[3] == "attach"
            ):
                _require_approver(self)
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                result = attach_meta_campaign(
                    unquote(work_item_parts[2]),
                    payload.get("campaign_id"),
                    MetaConfig.from_env(),
                )
                notion = sync_pending_work_items_to_notion()
                self._json(200, {"ok": True, **result, "notion": notion})
                return
            if (
                len(work_item_parts) == 4
                and work_item_parts[:2] == ["api", "campaign-work-items"]
                and work_item_parts[3] == "status"
            ):
                _require_approver(self)
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                result = update_work_item_status(
                    unquote(work_item_parts[2]),
                    payload.get("status"),
                )
                notion = sync_pending_work_items_to_notion()
                self._json(200, {"ok": True, **result, "notion": notion})
                return
            review_parts = path.strip("/").split("/")
            if len(review_parts) == 4 and review_parts[:2] == ["api", "reviews"]:
                _, _, review_id, action = review_parts
                session = _require_approver(self)
                action_payload = _read_json(self)
                if action in {"approve", "reject"}:
                    decision = "APPROVED" if action == "approve" else "REJECTED"
                    review = decide_review(
                        unquote(review_id),
                        decision,
                        session["reviewer"],
                        action_payload.get("note") or "",
                        _review_store_path(),
                    )
                    self._json(200, {"ok": True, "review": review})
                    return
                if action == "publish":
                    tool.load_env(ENV_PATH, override=True)
                    review = publish_review_to_meta_paused(
                        unquote(review_id),
                        action_payload,
                        MetaConfig.from_env(),
                        _review_store_path(),
                    )
                    self._json(200, {"ok": True, "review": review})
                    return
            if path.startswith("/api/presets/"):
                kind = path.removeprefix("/api/presets/").strip("/")
                preset = create_preset(kind, _read_json(self), strict=True)
                self._json(201, {"ok": True, "preset": preset})
                return
            if path == "/api/meta/audiences/create":
                _require_approver(self)
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                result = create_and_save_meta_audience(payload, MetaConfig.from_env())
                self._json(201, {"ok": True, **result})
                return
            if path == "/api/planner/preview":
                result = preview_plan(_read_json(self))
                self._json(200, {"ok": True, "plan": result})
                return
            if path == "/api/planner/live-context":
                context = save_live_planner_context(_read_json(self))
                self._json(200, {"ok": True, "context": context})
                return
            if path == "/api/meta/creative-previews":
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                result = get_creative_previews(
                    payload.get("links"),
                    config,
                    refresh=payload.get("refresh") is True,
                    page_hints=page_hints_from_link_metadata(
                        payload.get("link_metadata"),
                        payload.get("links") or [],
                    ),
                )
                self._json(200, {"ok": True, **result})
                return
            if path == "/api/meta/preview":
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                result = preview_meta_plan(payload, config)
                self._json(200, {"ok": True, "plan": result})
                return
            if path == "/api/planner/drafts":
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                data_source_id = (
                    os.environ.get("NOTION_DATA_SOURCE_ID")
                    or os.environ.get("NOTION_DATABASE_ID")
                    or tool.DEFAULT_DATA_SOURCE_ID
                )
                result = create_drafts_safely(
                    payload,
                    data_source_id,
                    tool.create_notion_ad_drafts_from_bundles,
                )
                self._json(200, {"ok": True, **result})
                return
            if path == "/api/export":
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                database_id = (
                    os.environ.get("NOTION_DATA_SOURCE_ID")
                    or os.environ.get("NOTION_DATABASE_ID")
                    or tool.DEFAULT_DATA_SOURCE_ID
                )
                sample_csv = Path(
                    os.environ.get("SAMPLE_CSV")
                    or RESOURCE_DIR / "sample" / "facebook_ads_template.csv"
                )
                if not sample_csv.is_absolute():
                    sample_csv = (APP_DIR / sample_csv).resolve()
                if not sample_csv.exists():
                    bundled_sample = RESOURCE_DIR / "sample" / "facebook_ads_template.csv"
                    if bundled_sample.exists():
                        sample_csv = bundled_sample
                result = export_selected_pages(
                    database_id=database_id,
                    selected_page_ids=payload.get("page_ids") or [],
                    sample_csv=sample_csv,
                    template_row_index=int(os.environ.get("TEMPLATE_ROW_INDEX", "0")),
                    output_dir=APP_DIR / "exports",
                    mapping=tool.load_mapping(None),
                    query_func=tool.query_ready_pages,
                    build_rows_func=tool.build_facebook_rows,
                    mark_exported_func=tool.update_exported,
                    ready_names=WEB_READY_STATUS_NAMES,
                    sync_func=tool.sync_export_to_supabase,
                )
                result["download_url"] = f"/api/exports/{result['file_name']}"
                self._json(200, {"ok": True, **result})
                return
            if path == "/api/ai-chat":
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                result = handle_ai_chat_request(payload)
                self._json(200, {"ok": True, **result})
                return
            if path == "/api/ai/decisions":
                payload = _read_json(self)
                store_override = str(os.environ.get("AI_ACTIVITY_STORE_PATH") or "").strip()
                store = Path(store_override) if store_override else DEFAULT_AI_ACTIVITY_PATH
                decision = record_ai_decision(
                    title=str(payload.get("title") or ""),
                    summary=str(payload.get("summary") or ""),
                    decision_type=str(payload.get("decision_type") or "GENERAL"),
                    confidence=str(payload.get("confidence") or "MEDIUM"),
                    rationale=str(payload.get("rationale") or ""),
                    recommended_actions=payload.get("recommended_actions"),
                    metrics_snapshot=payload.get("metrics_snapshot"),
                    page_id=str(payload.get("page_id") or ""),
                    campaign_id=str(payload.get("campaign_id") or ""),
                    review_id=str(payload.get("review_id") or ""),
                    requested_by=str(payload.get("requested_by") or "AI / MCP"),
                    store_path=store,
                )
                self._json(201, {"ok": True, "decision": decision})
                return
            if path.startswith("/api/ai/decisions/") and path.endswith("/status"):
                actor = _require_approver(self)
                decision_id = unquote(path.removeprefix("/api/ai/decisions/").removesuffix("/status")).strip("/")
                payload = _read_json(self)
                store_override = str(os.environ.get("AI_ACTIVITY_STORE_PATH") or "").strip()
                store = Path(store_override) if store_override else DEFAULT_AI_ACTIVITY_PATH
                decision = update_ai_decision_status(
                    decision_id,
                    str(payload.get("status") or ""),
                    note=str(payload.get("note") or ""),
                    updated_by=actor,
                    store_path=store,
                )
                self._json(200, {"ok": True, "decision": decision})
                return
            if path == "/api/ai/playbook":
                payload = _read_json(self)
                sess = _parse_session(self)
                actor_name = str(payload.get("actor") or (sess or {}).get("reviewer") or "Operator / AI")
                store_override = str(os.environ.get("AI_ACTIVITY_STORE_PATH") or "").strip()
                store = Path(store_override) if store_override else DEFAULT_AI_ACTIVITY_PATH
                tags = payload.get("tags") if isinstance(payload.get("tags"), list) else None
                item = record_ai_playbook_item(
                    title=str(payload.get("title") or ""),
                    content=str(payload.get("content") or ""),
                    kind=str(payload.get("kind") or "RULE"),
                    project_id=str(payload.get("project_id") or ""),
                    page_id=str(payload.get("page_id") or ""),
                    account_id=str(payload.get("account_id") or ""),
                    due_at=str(payload.get("due_at") or ""),
                    actor=actor_name,
                    tags=tags,
                    store_path=store,
                )
                self._json(201, {"ok": True, "item": item})
                return
            if path.startswith("/api/ai/playbook/") and path.endswith("/status"):
                sess = _require_approver(self)
                item_id = unquote(path.removeprefix("/api/ai/playbook/").removesuffix("/status")).strip("/")
                payload = _read_json(self)
                store_override = str(os.environ.get("AI_ACTIVITY_STORE_PATH") or "").strip()
                store = Path(store_override) if store_override else DEFAULT_AI_ACTIVITY_PATH
                item = update_ai_playbook_status(
                    item_id,
                    str(payload.get("status") or ""),
                    note=str(payload.get("note") or ""),
                    updated_by=str(sess.get("reviewer") or "Operator"),
                    store_path=store,
                )
                self._json(200, {"ok": True, "item": item})
                return
            if path == "/api/ai/playbook/compact":
                payload = _read_json(self)
                store_override = str(os.environ.get("AI_ACTIVITY_STORE_PATH") or "").strip()
                store = Path(store_override) if store_override else DEFAULT_AI_ACTIVITY_PATH
                summary = compact_ai_playbook(
                    max_active_rules=int(payload.get("max_active_rules") or 10),
                    max_done_history=int(payload.get("max_done_history") or 15),
                    store_path=store,
                )
                self._json(200, {"ok": True, **summary})
                return
            if path == "/api/ai/learning-digest/run":
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                store_override = str(os.environ.get("AI_ACTIVITY_STORE_PATH") or "").strip()
                act_store = Path(store_override) if store_override else DEFAULT_AI_ACTIVITY_PATH
                digest_override = str(os.environ.get("LEARNING_DIGEST_DIR") or "").strip()
                digest_dir = Path(digest_override) if digest_override else DEFAULT_LEARNING_DIGEST_DIR
                result = run_inbox_and_content_digest(
                    config,
                    slot_label=str(payload.get("slot") or "manual"),
                    page_id=str(payload.get("page_id") or ""),
                    project_id=str(payload.get("project_id") or ""),
                    ad_account_id=str(payload.get("ad_account_id") or ""),
                    sync_inbox=bool(payload.get("sync_inbox", True)),
                    sync_content_hub=bool(payload.get("sync_content_hub", True)),
                    auto_distill_playbook=bool(payload.get("auto_distill_playbook", True)),
                    auto_fix_disapproved=bool(payload.get("auto_fix_disapproved", False)),
                    digest_dir=digest_dir,
                    activity_store=act_store,
                )
                self._json(200, {"ok": True, **result})
                return
            if path == "/api/ai/learning-digest/quick-repair":
                _require_approver(self)
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                config = MetaConfig.from_env()
                store_override = str(os.environ.get("AI_ACTIVITY_STORE_PATH") or "").strip()
                act_store = Path(store_override) if store_override else DEFAULT_AI_ACTIVITY_PATH
                digest_override = str(os.environ.get("LEARNING_DIGEST_DIR") or "").strip()
                digest_dir = Path(digest_override) if digest_override else DEFAULT_LEARNING_DIGEST_DIR
                obj_ids = payload.get("object_ids") if isinstance(payload.get("object_ids"), list) else None
                res = execute_quick_repairs(
                    config,
                    object_ids=obj_ids,
                    digest_dir=digest_dir,
                    activity_store=act_store,
                )
                self._json(200, {"ok": True, **res})
                return
            if path == "/api/pages/workspaces":
                actor = _require_approver(self)
                payload = _read_json(self)
                store_override = str(os.environ.get("PAGE_WORKSPACES_STORE_PATH") or "").strip()
                store = Path(store_override) if store_override else DEFAULT_PAGE_WORKSPACES_PATH
                result = upsert_page_workspace(payload, requested_by=actor, store_path=store)
                self._json(201 if result.get("created") else 200, {"ok": True, **result})
                return
            if path == "/api/pages/workspaces/select":
                payload = _read_json(self)
                store_override = str(os.environ.get("PAGE_WORKSPACES_STORE_PATH") or "").strip()
                store = Path(store_override) if store_override else DEFAULT_PAGE_WORKSPACES_PATH
                result = select_active_page_workspace(str(payload.get("page_id") or ""), store_path=store)
                self._json(200, {"ok": True, **result})
                return
            if path == "/api/content-hub/feedback":
                actor = _require_approver(self)
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                ledger_override = str(os.environ.get("CONTENT_HUB_FEEDBACK_STORE_PATH") or "").strip()
                ledger = Path(ledger_override) if ledger_override else DEFAULT_FEEDBACK_LEDGER_PATH
                record = push_ads_feedback_to_content_hub(
                    verdict=str(payload.get("verdict") or ""),
                    summary=str(payload.get("summary") or ""),
                    post_id=str(payload.get("post_id") or ""),
                    post_url=str(payload.get("post_url") or ""),
                    page_id=str(payload.get("page_id") or ""),
                    campaign_id=str(payload.get("campaign_id") or ""),
                    ad_id=str(payload.get("ad_id") or ""),
                    spend=payload.get("spend"),
                    cost_per_result=payload.get("cost_per_result"),
                    ctr=payload.get("ctr"),
                    requested_by=actor,
                    ledger_path=ledger,
                )
                self._json(201, {"ok": True, "feedback": record})
                return
            if path == "/api/page-audits/ingest":
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                store_override = str(os.environ.get("PAGE_AUDITS_STORE_PATH") or "").strip()
                store = Path(store_override) if store_override else DEFAULT_PAGE_AUDITS_PATH
                activity_override = str(os.environ.get("AI_ACTIVITY_STORE_PATH") or "").strip()
                activity_store = Path(activity_override) if activity_override else DEFAULT_AI_ACTIVITY_PATH
                scan = ingest_page_scan(
                    payload,
                    requested_by=str(payload.get("requested_by") or "Chrome Extension"),
                    store_path=store,
                )
                if payload.get("auto_analyze"):
                    scan = run_page_ocr_and_audit(
                        scan["id"],
                        run_vision_ocr=bool(payload.get("run_vision_ocr", True)),
                        requested_by=str(payload.get("requested_by") or "Chrome Extension"),
                        store_path=store,
                        activity_store_path=activity_store,
                    )
                self._json(201, {"ok": True, "scan": scan})
                return
            if path.startswith("/api/page-audits/") and path.endswith("/analyze"):
                actor = _require_approver(self)
                scan_id = unquote(path.removeprefix("/api/page-audits/").removesuffix("/analyze")).strip("/")
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                store_override = str(os.environ.get("PAGE_AUDITS_STORE_PATH") or "").strip()
                store = Path(store_override) if store_override else DEFAULT_PAGE_AUDITS_PATH
                activity_override = str(os.environ.get("AI_ACTIVITY_STORE_PATH") or "").strip()
                activity_store = Path(activity_override) if activity_override else DEFAULT_AI_ACTIVITY_PATH
                scan = run_page_ocr_and_audit(
                    scan_id,
                    max_ocr_posts=int(payload.get("max_ocr_posts", 15)),
                    run_vision_ocr=bool(payload.get("run_vision_ocr", True)),
                    requested_by=actor,
                    store_path=store,
                    activity_store_path=activity_store,
                )
                self._json(200, {"ok": True, "scan": scan})
                return
            if path == "/api/page-audits/scan-meta":
                actor = _require_approver(self)
                payload = _read_json(self)
                tool.load_env(ENV_PATH, override=True)
                store_override = str(os.environ.get("PAGE_AUDITS_STORE_PATH") or "").strip()
                store = Path(store_override) if store_override else DEFAULT_PAGE_AUDITS_PATH
                activity_override = str(os.environ.get("AI_ACTIVITY_STORE_PATH") or "").strip()
                activity_store = Path(activity_override) if activity_override else DEFAULT_AI_ACTIVITY_PATH
                scan = scan_page_via_meta_api(
                    page_id=str(payload.get("page_id") or ""),
                    limit=int(payload.get("limit") or 20),
                    auto_analyze=bool(payload.get("auto_analyze", True)),
                    max_ocr_posts=int(payload.get("max_ocr_posts", 10)),
                    run_vision_ocr=bool(payload.get("run_vision_ocr", True)),
                    requested_by=actor,
                    store_path=store,
                    activity_store_path=activity_store,
                )
                self._json(201, {"ok": True, "scan": scan})
                return
            self._error(404, "Không tìm thấy API.")
        except PlannerValidationError as exc:
            self._error(400, str(exc))
        except AiActivityValidationError as exc:
            self._error(400, str(exc))
        except PageWorkspaceValidationError as exc:
            self._error(400, str(exc))
        except ContentHubBridgeError as exc:
            self._error(400, str(exc))
        except PageAuditValidationError as exc:
            self._error(400, str(exc))

        except LivePlannerContextError as exc:
            self._error(400, str(exc))

        except ChatGptPackageValidationError as exc:
            self._error(400, str(exc))
        except CampaignTrackingValidationError as exc:
            self._error(400, str(exc))

        except AIValidationError as exc:
            self._error(400, str(exc))

        except ExportValidationError as exc:
            self._error(400, str(exc))

        except PresetValidationError as exc:
            self._error(400, str(exc))
        except MetaValidationError as exc:
            self._error(400, str(exc))
        except MetaRuntimeCredentialError as exc:
            self._error(400, str(exc))
        except DatabaseRegistryError as exc:
            self._error(400, str(exc))
        except MetaApiError as exc:
            self._meta_error(exc)
        except ReviewValidationError as exc:
            self._error(409, str(exc))
        except AuthorizationError as exc:
            self._error(403, str(exc))
        except Exception as exc:
            traceback.print_exc()
            self._error(500, f"Không thể hoàn tất yêu cầu: {exc}")

    def do_DELETE(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/auth/session":
            self._json(
                200,
                {"ok": True, "authenticated": False},
                {
                    "Set-Cookie": (
                        f"{APPROVER_COOKIE}=; Path=/; HttpOnly; SameSite=Strict; "
                        "Max-Age=0"
                    )
                },
            )
            return
        try:
            parts = path.strip("/").split("/")
            if len(parts) == 3 and parts[:2] == ["api", "campaign-work-items"]:
                _require_approver(self)
                deleted = delete_campaign_work_item(unquote(parts[2]))
                self._json(200, {"ok": True, "deleted": deleted["work_item"]})
                return
            if len(parts) == 3 and parts[:2] == ["api", "reviews"]:
                deleted = delete_review(unquote(parts[2]), _review_store_path())
                self._json(200, {"ok": True, "deleted": deleted})
                return
            if len(parts) == 4 and parts[:2] == ["api", "presets"]:
                _, _, kind, code = parts
                deleted = delete_preset(kind, unquote(code))
                self._json(200, {"ok": True, "deleted": deleted})
                return
            self._error(404, "Không tìm thấy API.")
        except PresetValidationError as exc:
            self._error(400, str(exc))
        except CampaignTrackingValidationError as exc:
            self._error(409, str(exc))
        except ReviewValidationError as exc:
            self._error(409, str(exc))
        except AuthorizationError as exc:
            self._error(403, str(exc))
        except Exception as exc:
            traceback.print_exc()
            self._error(500, f"Không thể hoàn tất yêu cầu: {exc}")

    def do_PUT(self) -> None:
        path = urlparse(self.path).path
        try:
            parts = path.strip("/").split("/")
            if len(parts) == 4 and parts[:2] == ["api", "presets"]:
                _, _, kind, code = parts
                preset = update_preset(kind, unquote(code), _read_json(self), strict=True)
                self._json(200, {"ok": True, "preset": preset})
                return
            self._error(404, "Không tìm thấy API.")
        except (PlannerValidationError, PresetValidationError) as exc:
            self._error(400, str(exc))
        except Exception as exc:
            traceback.print_exc()
            self._error(500, f"Không thể hoàn tất yêu cầu: {exc}")

    def log_message(self, fmt: str, *args) -> None:
        print(f"{self.address_string()} - {fmt % args}")


def _start_camp_watchdog_daemon(stop_event: threading.Event, *, interval_seconds: int = 300) -> None:
    try:
        fast_env = int(os.environ.get("KH_FAST_LOOP_SECONDS") or 45)
        fast_interval = max(30, min(600, fast_env))
    except ValueError:
        fast_interval = 45
    try:
        slow_env = int(os.environ.get("KH_WATCHDOG_INTERVAL_SECONDS") or interval_seconds)
        slow_interval = max(120, min(3600, slow_env))
    except ValueError:
        slow_interval = 300

    def _fast_inbox_loop() -> None:
        if stop_event.wait(8):
            return
        while not stop_event.is_set():
            try:
                tool.load_env(ENV_PATH, override=True)
                cfg = MetaConfig.from_env()
                if cfg.access_token:
                    sync_page_inbox_conversations(cfg, limit=25, round_robin=True)
                    if str(os.environ.get("KH_AUTO_POLL_REPLY", "1")).strip() != "0":
                        auto_reply_pending_inbox(cfg, max_age_minutes=120)
                    wd_pol = get_watchdog_policy()
                    if str(os.environ.get("KH_AUTO_SILENT_FOLLOWUP", "1")).strip() != "0" and bool(wd_pol.get("auto_silent_followup", True)):
                        dispatch_silent_lead_followups(
                            cfg,
                            min_silence_hours=float(wd_pol.get("silent_min_hours") or 2.0),
                            min_missing_close_minutes=float(wd_pol.get("warm_close_minutes") or 10.0),
                            respect_active_hours=True,
                            max_per_cycle=3,
                            dry_run=False,
                            use_llm=True,
                        )
                    auto_push_booked_capi_events(cfg, store_path=DEFAULT_INBOX_STORE_PATH)
            except Exception as exc:
                print(f"[Inbox FastLoop 24/24] Lỗi lượt quét: {exc}", flush=True)
            if stop_event.wait(fast_interval):
                return

    def _slow_watchdog_loop() -> None:
        if stop_event.wait(15):
            return
        last_cache_prune = 0.0
        while not stop_event.is_set():
            try:
                tool.load_env(ENV_PATH, override=True)
                cfg = MetaConfig.from_env()
                if cfg.access_token and cfg.ad_account_id:
                    try:
                        wd_doc = run_camp_watchdog_check(cfg, inbox_store=DEFAULT_INBOX_STORE_PATH)
                        dispatch_watchdog_and_ops_alerts(wd_doc, dom_status=get_dom_worker_status())
                    except Exception as exc:
                        print(f"[Watchdog SlowLoop 24/24] Lỗi watchdog check: {exc}", flush=True)
                    slot = ""
                    try:
                        latest = get_latest_daily_deep_brief()
                        today_vn = time.strftime("%Y-%m-%d")
                        slot = due_digest_slot()
                        if not latest or latest.get("date") != today_vn or slot:
                            generate_daily_deep_brief(cfg)
                    except Exception as exc:
                        print(f"[Watchdog SlowLoop 24/24] Lỗi deep brief: {exc}", flush=True)
                    if slot:
                        try:
                            run_inbox_and_content_digest(
                                cfg,
                                slot_label=slot,
                                sync_inbox=True,
                                sync_content_hub=True,
                                auto_distill_playbook=True,
                                auto_fix_disapproved=True,
                            )
                        except Exception as exc:
                            print(f"[Watchdog SlowLoop 24/24] Lỗi inbox/content digest ({slot}): {exc}", flush=True)
                    try:
                        if is_daily_learning_due():
                            run_scheduled_daily_learning(cfg, sync_inbox=False, use_llm=True)
                    except Exception as exc:
                        print(f"[Watchdog SlowLoop 24/24] Lỗi daily learning 21h: {exc}", flush=True)
                now_m = time.monotonic()
                if now_m - last_cache_prune >= 86400:
                    prune_dom_browser_cache(min_age_days=7)
                    last_cache_prune = now_m
            except Exception as exc:
                print(f"[Watchdog SlowLoop 24/24] Lỗi lượt quét: {exc}", flush=True)
            if stop_event.wait(slow_interval):
                return

    threading.Thread(target=_fast_inbox_loop, name="Inbox-FastLoop", daemon=True).start()
    threading.Thread(target=_slow_watchdog_loop, name="Watchdog-SlowLoop", daemon=True).start()


def main() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
        sys.stderr.reconfigure(encoding="utf-8", line_buffering=True)
    except Exception:
        pass
    parser = argparse.ArgumentParser(description="Chạy Khải Hoàn Ads trên trình duyệt của máy hiện tại.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    tool.load_env(ENV_PATH, override=True)
    try:
        server = ExclusiveThreadingHTTPServer((args.host, args.port), ApiHandler)
    except OSError as exc:
        raise SystemExit(
            f"Không thể khởi động Khải Hoàn Ads tại {args.host}:{args.port}. "
            "Cổng đang được backend khác sử dụng; hãy đóng server cũ rồi mở lại tool. "
            f"Chi tiết hệ thống: {exc}"
        ) from exc
    stop_event = threading.Event()
    _start_camp_watchdog_daemon(stop_event, interval_seconds=900)
    url = f"http://{args.host}:{args.port}"
    print(f"Khải Hoàn Ads đang chạy tại {url}")
    print("Nhấn Ctrl+C để dừng.")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nĐã dừng máy chủ.")
    finally:
        stop_event.set()
        server.server_close()


if __name__ == "__main__":
    main()
