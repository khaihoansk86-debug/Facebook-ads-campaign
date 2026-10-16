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
from ads_core.draft_service import create_drafts_safely
from ads_core.funnel_service import build_funnel_snapshot
from ads_core.export_service import ExportValidationError, export_selected_pages, list_export_candidates
from ads_core.meta_audience_workflow import create_and_save_meta_audience
from ads_core.meta_delivery_service import get_meta_delivery_issues
from ads_core.meta_publish_workflow import publish_review_to_meta_paused
from ai_core.orchestrator import AIValidationError, handle_ai_chat_request
from ai_core.knowledge_service import (
    KnowledgeValidationError,
    get_knowledge_asset,
    get_quick_guide,
)
from ads_core.meta_service import (
    MetaApiError,
    MetaConfig,
    MetaValidationError,
    get_meta_audiences,
    get_meta_campaigns,
    get_meta_pixels,
    get_meta_status,
    page_hints_from_link_metadata,
    preview_meta_plan,
    validate_runtime_meta_access_token,
)
from ads_core.meta_runtime_credential_service import (
    MetaRuntimeCredentialError,
    runtime_meta_credential_status,
    save_runtime_meta_access_token,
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


def _create_session(reviewer: str) -> tuple[str, dict]:
    now = int(time.time())
    session = {
        "role": "approver",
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


def _require_approver(handler: SimpleHTTPRequestHandler) -> dict:
    session = _parse_session(handler)
    if not session:
        raise AuthorizationError("Phiên duyệt nội bộ chưa sẵn sàng. Hãy tải lại trang.")
    supplied_csrf = handler.headers.get("X-CSRF-Token", "")
    if not hmac.compare_digest(str(session.get("csrf") or ""), supplied_csrf):
        raise AuthorizationError("Phiên xác thực không hợp lệ. Hãy đăng nhập lại.")
    return session


def _require_local_machine(handler: SimpleHTTPRequestHandler) -> None:
    try:
        if ipaddress.ip_address(handler.client_address[0]).is_loopback:
            return
    except ValueError:
        pass
    raise AuthorizationError(
        "Chỉ được thay Access Token ngay trên máy đang chạy Khải Hoàn Ads."
    )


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
        self.send_header("X-Frame-Options", "DENY")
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
            if not session:
                token, session = _create_session(_internal_reviewer_name())
                secure = self.headers.get("X-Forwarded-Proto", "").lower() == "https"
                cookie = (
                    f"{APPROVER_COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; "
                    f"Max-Age={APPROVER_SESSION_SECONDS}"
                )
                if secure:
                    cookie += "; Secure"
                response_headers = {"Set-Cookie": cookie}
            self._json(
                200,
                {
                    "ok": True,
                    "configured": True,
                    "authenticated": True,
                    "role": session["role"],
                    "reviewer": session["reviewer"],
                    "csrf_token": session["csrf"],
                },
                response_headers,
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
            self._error(404, "Không tìm thấy API.")
        except PlannerValidationError as exc:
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


def main() -> None:
    parser = argparse.ArgumentParser(description="Chạy Khải Hoàn Ads trên trình duyệt của máy hiện tại.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    try:
        server = ExclusiveThreadingHTTPServer((args.host, args.port), ApiHandler)
    except OSError as exc:
        raise SystemExit(
            f"Không thể khởi động Khải Hoàn Ads tại {args.host}:{args.port}. "
            "Cổng đang được backend khác sử dụng; hãy đóng server cũ rồi mở lại tool. "
            f"Chi tiết hệ thống: {exc}"
        ) from exc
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
        server.server_close()


if __name__ == "__main__":
    main()
