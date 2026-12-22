from __future__ import annotations

import json
import os
import threading
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


DEFAULT_PAGE_WORKSPACES_PATH = (
    Path(__file__).resolve().parent.parent / ".web_state" / "page_workspaces.json"
)
_LOCK = threading.RLock()


class PageWorkspaceValidationError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean_id(value: Any, *, prefix: str = "") -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    if prefix and not raw.startswith(prefix) and raw.isdigit():
        return f"{prefix}{raw}"
    return raw[:80]


def _empty_store() -> dict[str, Any]:
    return {"version": 1, "active_page_id": "", "pages": []}


def _read_store(path: Path) -> dict[str, Any]:
    if not path.exists():
        return _empty_store()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _empty_store()
    if not isinstance(data, dict) or data.get("version") != 1:
        return _empty_store()
    if not isinstance(data.get("pages"), list):
        data["pages"] = []
    data["active_page_id"] = str(data.get("active_page_id") or "")
    return data


def _write_store(path: Path, store: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _env_default_page() -> dict[str, Any] | None:
    page_id = str(os.environ.get("META_PAGE_ID") or "").strip()
    ad_account_id = _clean_id(os.environ.get("META_AD_ACCOUNT_ID"), prefix="act_")
    if not page_id and not ad_account_id:
        return None
    return {
        "page_id": page_id or "default",
        "page_name": str(os.environ.get("META_PAGE_NAME") or "Page mặc định (.env)").strip(),
        "ad_account_id": ad_account_id,
        "pixel_id": str(os.environ.get("META_PIXEL_ID") or "").strip(),
        "content_hub_channel": str(os.environ.get("CONTENT_HUB_DEFAULT_CHANNEL") or "").strip(),
        "daily_budget_cap": 0,
        "default_geo": "",
        "funnel_notes": "Tự động đồng bộ từ cấu hình .env hiện tại.",
        "status": "ACTIVE",
        "source": "env_default",
        "updated_at": _now(),
        "updated_by": "system",
    }


def list_page_workspaces(*, store_path: Path = DEFAULT_PAGE_WORKSPACES_PATH) -> dict[str, Any]:
    with _LOCK:
        store = _read_store(store_path)
        pages = [deepcopy(p) for p in store["pages"] if isinstance(p, dict)]
        active_page_id = store["active_page_id"]

    if not pages:
        default_page = _env_default_page()
        if default_page:
            pages = [default_page]
            active_page_id = default_page["page_id"]

    if not active_page_id and pages:
        active_page_id = str(pages[0].get("page_id") or "")

    return {
        "count": len(pages),
        "active_page_id": active_page_id,
        "pages": pages,
    }


def upsert_page_workspace(
    payload: dict[str, Any],
    *,
    requested_by: str = "AI / MCP",
    store_path: Path = DEFAULT_PAGE_WORKSPACES_PATH,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise PageWorkspaceValidationError("Payload Page Workspace phải là JSON object.")
    page_id = str(payload.get("page_id") or "").strip()
    page_name = str(payload.get("page_name") or "").strip()
    if not page_id:
        raise PageWorkspaceValidationError("Thiếu page_id của Facebook Page.")
    if not page_name:
        raise PageWorkspaceValidationError("Thiếu page_name (tên hiển thị của Page).")

    ad_account_id = _clean_id(payload.get("ad_account_id"), prefix="act_")
    pixel_id = str(payload.get("pixel_id") or "").strip()[:64]
    content_hub_channel = str(payload.get("content_hub_channel") or "").strip()[:120]
    default_geo = str(payload.get("default_geo") or "").strip()[:200]
    funnel_notes = str(payload.get("funnel_notes") or "").strip()[:1000]
    status = str(payload.get("status") or "ACTIVE").strip().upper()
    if status not in {"ACTIVE", "PAUSED", "ARCHIVED"}:
        raise PageWorkspaceValidationError("status phải là ACTIVE, PAUSED hoặc ARCHIVED.")

    raw_cap = payload.get("daily_budget_cap", 0)
    try:
        daily_budget_cap = float(raw_cap or 0)
    except (TypeError, ValueError) as exc:
        raise PageWorkspaceValidationError("daily_budget_cap phải là số không âm.") from exc
    if daily_budget_cap < 0:
        raise PageWorkspaceValidationError("daily_budget_cap phải là số không âm.")

    now = _now()
    record = {
        "page_id": page_id[:64],
        "page_name": page_name[:160],
        "ad_account_id": ad_account_id,
        "pixel_id": pixel_id,
        "content_hub_channel": content_hub_channel,
        "daily_budget_cap": daily_budget_cap,
        "default_geo": default_geo,
        "funnel_notes": funnel_notes,
        "status": status,
        "source": "workspace",
        "updated_at": now,
        "updated_by": str(requested_by or "AI / MCP").strip()[:80],
    }

    with _LOCK:
        store = _read_store(store_path)
        replaced = False
        for idx, existing in enumerate(store["pages"]):
            if str(existing.get("page_id") or "") == record["page_id"]:
                store["pages"][idx] = record
                replaced = True
                break
        if not replaced:
            store["pages"].append(record)
        if payload.get("set_active") or not store["active_page_id"]:
            store["active_page_id"] = record["page_id"]
        _write_store(store_path, store)
        active_page_id = store["active_page_id"]

    return {
        "page": deepcopy(record),
        "active_page_id": active_page_id,
        "created": not replaced,
    }


def select_active_page_workspace(
    page_id: str,
    *,
    store_path: Path = DEFAULT_PAGE_WORKSPACES_PATH,
) -> dict[str, Any]:
    target = str(page_id or "").strip()
    if not target:
        raise PageWorkspaceValidationError("Thiếu page_id cần chuyển đổi.")
    with _LOCK:
        store = _read_store(store_path)
        found = next(
            (p for p in store["pages"] if str(p.get("page_id") or "") == target),
            None,
        )
        if found is None:
            env_page = _env_default_page()
            if env_page and env_page["page_id"] == target:
                found = env_page
            else:
                raise PageWorkspaceValidationError(
                    f"Không tìm thấy Page Workspace '{target}'. Hãy đăng ký bằng upsert_page_workspace trước."
                )
        store["active_page_id"] = target
        _write_store(store_path, store)
    return {"active_page_id": target, "page": deepcopy(found)}


def delete_page_workspace(
    page_id: str,
    *,
    store_path: Path = DEFAULT_PAGE_WORKSPACES_PATH,
) -> dict[str, Any]:
    target = str(page_id or "").strip()
    if not target:
        raise PageWorkspaceValidationError("Thiếu page_id cần xóa.")
    with _LOCK:
        store = _read_store(store_path)
        before = len(store["pages"])
        store["pages"] = [p for p in store["pages"] if str(p.get("page_id") or "") != target]
        if len(store["pages"]) == before:
            raise PageWorkspaceValidationError(f"Không tìm thấy Page Workspace '{target}'.")
        if store["active_page_id"] == target:
            store["active_page_id"] = str(store["pages"][0]["page_id"]) if store["pages"] else ""
        _write_store(store_path, store)
        active_page_id = store["active_page_id"]
    return {"deleted_page_id": target, "active_page_id": active_page_id}
