from __future__ import annotations

import hashlib
import json
import os
import threading
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


DEFAULT_NOTION_SOURCE_INBOX_PATH = (
    Path(__file__).resolve().parent.parent / ".web_state" / "notion_source_inbox.json"
)
_INBOX_LOCK = threading.RLock()
_MAX_SOURCES = 500
_FUNNEL_STAGES = {"cold", "warm", "hot", "unknown"}


class NotionSourceInboxValidationError(ValueError):
    pass


def _store_path(store_path: Path | None = None) -> Path:
    if store_path is not None:
        return Path(store_path)
    configured = os.environ.get("NOTION_SOURCE_INBOX_PATH", "").strip()
    return Path(configured).resolve() if configured else DEFAULT_NOTION_SOURCE_INBOX_PATH


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _empty_store() -> dict[str, Any]:
    return {"version": 1, "updated_at": "", "sources": []}


def _read_store(path: Path) -> dict[str, Any]:
    if not path.exists():
        return _empty_store()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _empty_store()
    if data.get("version") != 1 or not isinstance(data.get("sources"), list):
        return _empty_store()
    return data


def _write_store(path: Path, store: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def _clean_text(value: Any, *, limit: int) -> str:
    return str(value or "").strip()[:limit]


def _clean_notion_url(value: Any) -> str:
    url = _clean_text(value, limit=2048).rstrip("/")
    try:
        parsed = urlparse(url)
    except ValueError as exc:
        raise NotionSourceInboxValidationError("Link Notion không hợp lệ.") from exc
    host = (parsed.hostname or "").lower()
    allowed = (
        host == "notion.so"
        or host.endswith(".notion.so")
        or host == "notion.site"
        or host.endswith(".notion.site")
        or host == "app.notion.com"
    )
    if parsed.scheme != "https" or not allowed or not parsed.path.strip("/"):
        raise NotionSourceInboxValidationError("Mỗi nguồn phải có link Notion HTTPS hợp lệ.")
    return url


def _source_key(url: str, page_id: str, page_name: str, funnel_stage: str) -> str:
    page = page_id or page_name.casefold()
    raw = f"{url.casefold()}|{page}|{funnel_stage}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _clean_items(value: Any, source_key: str) -> list[dict[str, str]]:
    if value is None:
        return []
    if not isinstance(value, list) or not 1 <= len(value) <= 100:
        raise NotionSourceInboxValidationError("Mỗi nguồn phải có từ 1 đến 100 bài Notion.")
    items: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    for position, raw in enumerate(value, start=1):
        if not isinstance(raw, dict):
            raise NotionSourceInboxValidationError(f"Bài Notion {position} phải là một object.")
        url = _clean_notion_url(raw.get("url"))
        normalized_url = url.casefold()
        if normalized_url in seen_urls:
            raise NotionSourceInboxValidationError(f"Link bài Notion bị trùng: {url}")
        seen_urls.add(normalized_url)
        item_key = hashlib.sha256(f"{source_key}|{normalized_url}".encode("utf-8")).hexdigest()
        items.append(
            {
                "id": f"notion-item-{item_key[:20]}",
                "content_type": "notion_page",
                "url": url,
                "name": _clean_text(raw.get("name"), limit=200) or f"Bài Notion {position}",
                "summary": _clean_text(raw.get("summary"), limit=1000),
            }
        )
    return items


def _clean_source(value: Any, requested_by: str, timestamp: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise NotionSourceInboxValidationError("Mỗi nguồn Notion phải là một object.")
    url = _clean_notion_url(value.get("url"))
    page_id = _clean_text(value.get("page_id"), limit=80)
    page_name = _clean_text(value.get("page_name"), limit=160)
    funnel_stage = _clean_text(value.get("funnel_stage") or "unknown", limit=20).lower()
    if funnel_stage not in _FUNNEL_STAGES:
        raise NotionSourceInboxValidationError("Tầng phễu phải là cold, warm, hot hoặc unknown.")
    key = _source_key(url, page_id, page_name, funnel_stage)
    return {
        "id": f"notion-{key[:20]}",
        "type": "notion_view",
        "url": url,
        "name": _clean_text(value.get("name"), limit=200) or "Nguồn Notion",
        "page_id": page_id,
        "page_name": page_name,
        "funnel_stage": funnel_stage,
        "scope_note": _clean_text(value.get("scope_note"), limit=1000),
        "items": _clean_items(value.get("items"), key),
        "requested_by": requested_by,
        "source": "mcp_chatgpt",
        "status": "RECEIVED",
        "created_at": timestamp,
        "updated_at": timestamp,
    }


def receive_notion_sources(
    sources: Any,
    *,
    requested_by: Any,
    store_path: Path | None = None,
) -> dict[str, Any]:
    if not isinstance(sources, list) or not 1 <= len(sources) <= 50:
        raise NotionSourceInboxValidationError("Mỗi lần gửi từ 1 đến 50 nguồn Notion.")
    actor = _clean_text(requested_by, limit=100)
    if not actor:
        raise NotionSourceInboxValidationError("Cần tên người hoặc AI gửi nguồn Notion.")
    timestamp = _now()
    cleaned = [_clean_source(item, actor, timestamp) for item in sources]
    if len({item["id"] for item in cleaned}) != len(cleaned):
        raise NotionSourceInboxValidationError("Danh sách gửi có nguồn Notion bị trùng.")

    path = _store_path(store_path)
    with _INBOX_LOCK:
        store = _read_store(path)
        existing = {str(item.get("id") or ""): item for item in store["sources"]}
        created = 0
        updated = 0
        accepted: list[dict[str, Any]] = []
        for item in cleaned:
            previous = existing.get(item["id"])
            if previous:
                item["created_at"] = previous.get("created_at") or timestamp
                updated += 1
            else:
                created += 1
            existing[item["id"]] = item
            accepted.append(item)
        ordered = sorted(existing.values(), key=lambda item: str(item.get("updated_at") or ""), reverse=True)
        store = {"version": 1, "updated_at": timestamp, "sources": ordered[:_MAX_SOURCES]}
        _write_store(path, store)
    return {
        "sources": deepcopy(accepted),
        "summary": {"total": len(store["sources"]), "created": created, "updated": updated},
        "updated_at": timestamp,
    }


def list_notion_sources(*, store_path: Path | None = None, limit: int = 100) -> dict[str, Any]:
    try:
        clean_limit = int(limit)
    except (TypeError, ValueError) as exc:
        raise NotionSourceInboxValidationError("limit phải từ 1 đến 200.") from exc
    if not 1 <= clean_limit <= 200:
        raise NotionSourceInboxValidationError("limit phải từ 1 đến 200.")
    with _INBOX_LOCK:
        store = _read_store(_store_path(store_path))
        sources = deepcopy(store["sources"][:clean_limit])
    return {
        "sources": sources,
        "summary": {"total": len(store["sources"]), "returned": len(sources)},
        "updated_at": str(store.get("updated_at") or ""),
    }
