from __future__ import annotations

import json
import os
import threading
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


DEFAULT_CONTENT_HUB_URL = "http://127.0.0.1:8896"
DEFAULT_FEEDBACK_LEDGER_PATH = (
    Path(__file__).resolve().parent.parent / ".web_state" / "content_hub_feedback_ledger.json"
)
_LOCK = threading.RLock()
_MAX_FEEDBACK = 300
VALID_VERDICTS = {"WINNER", "LOSER", "RUNNING", "PAUSED", "FATIGUED", "TESTING"}


class ContentHubBridgeError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def resolve_content_hub_url(base_url: str | None = None) -> str:
    url = str(base_url or os.environ.get("CONTENT_HUB_URL") or DEFAULT_CONTENT_HUB_URL).strip()
    return url.rstrip("/")


def _resolve_api_token(api_token: str | None = None) -> str:
    return str(api_token if api_token is not None else os.environ.get("CONTENT_HUB_API_TOKEN", "")).strip()


def _default_http_json(
    method: str,
    url: str,
    *,
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 5.0,
) -> tuple[int, Any]:
    req_headers = {"Accept": "application/json", "User-Agent": "KhaiHoan-Ads-AI-Bridge/1.0"}
    if headers:
        req_headers.update(headers)
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req_headers["Content-Type"] = "application/json; charset=utf-8"
    req = Request(url, data=data, headers=req_headers, method=method.upper())
    with urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw) if raw.strip() else {}
        except json.JSONDecodeError:
            body = {"raw": raw[:300]}
        return int(getattr(resp, "status", 200)), body


def get_content_hub_status(
    *,
    base_url: str | None = None,
    timeout: float = 3.0,
    http_client: Callable[..., tuple[int, Any]] = _default_http_json,
) -> dict[str, Any]:
    url = resolve_content_hub_url(base_url)
    for probe in ("/api/health", "/api/state", "/"):
        try:
            status_code, _ = http_client("GET", f"{url}{probe}", timeout=timeout)
            if 200 <= status_code < 400:
                return {
                    "connected": True,
                    "base_url": url,
                    "probe": probe,
                    "status_code": status_code,
                    "checked_at": _now(),
                }
        except (HTTPError, URLError, OSError, TimeoutError):
            continue
    return {
        "connected": False,
        "base_url": url,
        "probe": None,
        "status_code": None,
        "checked_at": _now(),
        "message": "Content Hub chưa chạy hoặc không kết nối được tại địa chỉ cấu hình.",
    }


def _normalize_post(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(item.get("id") or item.get("post_id") or "").strip(),
        "title": str(item.get("title") or item.get("hook") or "").strip()[:200],
        "caption": str(item.get("caption") or item.get("content") or item.get("body") or "").strip()[:2000],
        "post_url": str(
            item.get("post_url") or item.get("published_url") or item.get("url") or item.get("permalink") or ""
        ).strip(),
        "page_id": str(item.get("page_id") or item.get("asset_id") or "").strip(),
        "channel": str(item.get("channel") or item.get("shop") or item.get("brand") or "").strip(),
        "platform": str(item.get("platform") or "fb").strip().lower(),
        "status": str(item.get("status") or "").strip(),
        "funnel_stage": str(item.get("funnel_stage") or item.get("tier") or "").strip(),
        "published_at": str(item.get("published_at") or item.get("scheduled_at") or item.get("date") or "").strip(),
        "media_files": item.get("media_files") if isinstance(item.get("media_files"), list) else [],
    }


def fetch_content_hub_posts(
    *,
    page_id: str = "",
    channel: str = "",
    status: str = "",
    limit: int = 30,
    base_url: str | None = None,
    api_token: str | None = None,
    timeout: float = 6.0,
    http_client: Callable[..., tuple[int, Any]] = _default_http_json,
) -> dict[str, Any]:
    url = resolve_content_hub_url(base_url)
    token = _resolve_api_token(api_token)
    capped = max(1, min(int(limit or 30), 100))
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    params = {}
    if channel:
        params["channel"] = channel.strip()
    if status:
        params["status"] = status.strip()
    if page_id:
        params["page_id"] = page_id.strip()
    qs = f"?{urlencode(params)}" if params else ""

    raw_posts: list[dict[str, Any]] = []
    source_endpoint = ""
    last_error = ""
    for endpoint in ("/api/posts", "/api/state"):
        try:
            code, body = http_client("GET", f"{url}{endpoint}{qs}", headers=headers, timeout=timeout)
            if 200 <= code < 300:
                source_endpoint = endpoint
                if isinstance(body, list):
                    raw_posts = [p for p in body if isinstance(p, dict)]
                elif isinstance(body, dict):
                    candidates = body.get("posts") or body.get("items") or body.get("data") or []
                    if isinstance(candidates, list):
                        raw_posts = [p for p in candidates if isinstance(p, dict)]
                break
        except (HTTPError, URLError, OSError, TimeoutError) as exc:
            last_error = str(exc)
            continue

    if not source_endpoint:
        return {
            "connected": False,
            "base_url": url,
            "count": 0,
            "posts": [],
            "message": f"Không thể kéo bài từ Content Hub ({url}). {last_error[:180]}".strip(),
        }

    normalized = [_normalize_post(p) for p in raw_posts]
    if page_id:
        pid = page_id.strip()
        normalized = [p for p in normalized if not p["page_id"] or p["page_id"] == pid]
    if channel:
        ch = channel.strip().casefold()
        normalized = [p for p in normalized if not p["channel"] or ch in p["channel"].casefold()]
    if status:
        st = status.strip().casefold()
        normalized = [p for p in normalized if p["status"].casefold() == st]

    return {
        "connected": True,
        "base_url": url,
        "source_endpoint": source_endpoint,
        "count": min(len(normalized), capped),
        "total_fetched": len(normalized),
        "posts": normalized[:capped],
    }


def _read_ledger(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"version": 1, "items": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"version": 1, "items": []}
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("items"), list):
        return {"version": 1, "items": []}
    return data


def _write_ledger(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def list_content_hub_feedback(
    *,
    limit: int = 30,
    page_id: str = "",
    ledger_path: Path = DEFAULT_FEEDBACK_LEDGER_PATH,
) -> dict[str, Any]:
    capped = max(1, min(int(limit or 30), 100))
    pid = str(page_id or "").strip()
    with _LOCK:
        items = list(_read_ledger(ledger_path)["items"])
    if pid:
        items = [x for x in items if str(x.get("page_id") or "") == pid]
    return {"count": min(len(items), capped), "total": len(items), "items": deepcopy(items[:capped])}


def push_ads_feedback_to_content_hub(
    *,
    verdict: str,
    summary: str,
    post_id: str = "",
    post_url: str = "",
    page_id: str = "",
    campaign_id: str = "",
    ad_id: str = "",
    ad_name: str = "",
    spend: float | None = None,
    cost_per_result: float | None = None,
    ctr: float | None = None,
    requested_by: str = "AI / MCP",
    base_url: str | None = None,
    api_token: str | None = None,
    timeout: float = 5.0,
    push_http: bool = True,
    http_client: Callable[..., tuple[int, Any]] = _default_http_json,
    ledger_path: Path = DEFAULT_FEEDBACK_LEDGER_PATH,
) -> dict[str, Any]:
    norm_verdict = str(verdict or "").strip().upper()
    if norm_verdict not in VALID_VERDICTS:
        raise ContentHubBridgeError(
            f"verdict không hợp lệ. Chọn một trong: {', '.join(sorted(VALID_VERDICTS))}."
        )
    clean_post_id = str(post_id or "").strip()[:120]
    clean_post_url = str(post_url or "").strip()[:500]
    clean_summary = str(summary or "").strip()[:1000]
    if not clean_post_id and not clean_post_url:
        raise ContentHubBridgeError("Cần ít nhất post_id hoặc post_url để gắn kết quả Ads về Content Hub.")
    if not clean_summary:
        raise ContentHubBridgeError("Thiếu summary tóm tắt kết quả Ads.")

    record = {
        "id": uuid.uuid4().hex[:16],
        "created_at": _now(),
        "post_id": clean_post_id,
        "post_url": clean_post_url,
        "page_id": str(page_id or "").strip()[:64],
        "campaign_id": str(campaign_id or "").strip()[:64],
        "ad_id": str(ad_id or "").strip()[:64],
        "ad_name": str(ad_name or "").strip()[:200],
        "verdict": norm_verdict,
        "summary": clean_summary,
        "spend": float(spend) if isinstance(spend, (int, float)) else None,
        "cost_per_result": float(cost_per_result) if isinstance(cost_per_result, (int, float)) else None,
        "ctr": float(ctr) if isinstance(ctr, (int, float)) else None,
        "requested_by": str(requested_by or "AI / MCP").strip()[:80],
        "delivered_to_hub": False,
        "hub_delivery_note": "",
    }

    url = resolve_content_hub_url(base_url)
    token = _resolve_api_token(api_token)
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    if not push_http:
        record["hub_delivery_note"] = "Lưu nội bộ trên Cockpit (chưa bật đồng bộ HTTP sang Content Hub)."
    else:
        try:
            code, _ = http_client(
                "POST",
                f"{url}/api/ads-feedback",
                payload=record,
                headers=headers,
                timeout=timeout,
            )
            if 200 <= code < 300:
                record["delivered_to_hub"] = True
                record["hub_delivery_note"] = f"Đã đồng bộ tới Content Hub ({code})."
            else:
                record["hub_delivery_note"] = f"Content Hub trả mã {code}; đã lưu cục bộ vào ledger."
        except (HTTPError, URLError, OSError, TimeoutError) as exc:
            record["hub_delivery_note"] = f"Content Hub chưa nhận ({str(exc)[:120]}); đã lưu cục bộ vào ledger."

    with _LOCK:
        ledger = _read_ledger(ledger_path)
        ledger["items"].insert(0, record)
        ledger["items"] = ledger["items"][:_MAX_FEEDBACK]
        _write_ledger(ledger_path, ledger)

    return deepcopy(record)


def push_ads_intelligence_to_content_hub(
    packet: dict[str, Any],
    *,
    base_url: str | None = None,
    api_token: str | None = None,
    timeout: float = 6.0,
    push_http: bool = True,
    http_client: Callable[..., tuple[int, Any]] = _default_http_json,
) -> dict[str, Any]:
    """Push merged Ads + Inbox + Closing-Gap + Playbook intelligence per Project to Content Hub."""
    if not isinstance(packet, dict):
        raise ContentHubBridgeError("packet phải là dict hợp lệ để đồng bộ sang Content Hub.")
    url = resolve_content_hub_url(base_url)
    token = _resolve_api_token(api_token)
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    projects_count = len(packet.get("projects") or [])
    if not push_http:
        return {
            "ok": True,
            "delivered_to_hub": False,
            "status_code": None,
            "projects_count": projects_count,
            "hub_delivery_note": "Tắt đồng bộ HTTP sang Content Hub.",
        }
    try:
        code, body = http_client(
            "POST",
            f"{url}/api/ads-intelligence",
            payload=packet,
            headers=headers,
            timeout=timeout,
        )
        ok_http = 200 <= code < 300
        return {
            "ok": ok_http,
            "delivered_to_hub": ok_http,
            "status_code": code,
            "projects_count": projects_count,
            "hub_delivery_note": (
                f"Đã đồng bộ {projects_count} Dự án sang Content Hub ({code})."
                if ok_http
                else f"Content Hub trả mã {code}."
            ),
            "hub_response": body if isinstance(body, dict) else {},
        }
    except (HTTPError, URLError, OSError, TimeoutError) as exc:
        return {
            "ok": False,
            "delivered_to_hub": False,
            "status_code": None,
            "projects_count": projects_count,
            "hub_delivery_note": f"Content Hub chưa nhận ({str(exc)[:140]}).",
        }


def fetch_content_hub_content_plan(
    *,
    project_id: str = "",
    profile_id: str = "",
    page_id: str = "",
    channel_id: str = "",
    platform: str = "fb",
    days_ahead: int = 35,
    days_back: int = 14,
    base_url: str | None = None,
    api_token: str | None = None,
    timeout: float = 8.0,
    http_client: Callable[..., tuple[int, Any]] = _default_http_json,
) -> dict[str, Any]:
    """Passively pull upcoming planned posts + recent posted FB posts from Content Hub for pre-month Ads planning."""
    url = resolve_content_hub_url(base_url)
    token = _resolve_api_token(api_token)
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    params = {
        "project_id": project_id.strip(),
        "profile_id": profile_id.strip(),
        "page_id": page_id.strip(),
        "channel_id": channel_id.strip(),
        "platform": (platform or "fb").strip().lower(),
        "days_ahead": str(max(7, min(int(days_ahead or 35), 90))),
        "days_back": str(max(3, min(int(days_back or 14), 60))),
    }
    qs = urlencode({k: v for k, v in params.items() if v})
    endpoint = f"/api/analytics/content-plan?{qs}" if qs else "/api/analytics/content-plan"
    try:
        code, body = http_client("GET", f"{url}{endpoint}", headers=headers, timeout=timeout)
        if 200 <= code < 300 and isinstance(body, dict):
            return {"connected": True, "base_url": url, **body}
        return {
            "connected": False,
            "base_url": url,
            "ok": False,
            "upcoming_planned_posts": [],
            "recent_posted_posts": [],
            "message": f"Content Hub trả mã {code}.",
        }
    except (HTTPError, URLError, OSError, TimeoutError) as exc:
        return {
            "connected": False,
            "base_url": url,
            "ok": False,
            "upcoming_planned_posts": [],
            "recent_posted_posts": [],
            "message": f"Không thể kéo kế hoạch từ Content Hub ({url}): {str(exc)[:160]}",
        }
