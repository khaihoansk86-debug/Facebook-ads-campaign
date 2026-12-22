"""O(1) Multi-Project × Multi-Page Router, Cursor Page Discovery & Watchdog Batch Partitioning.

Designed to scale cleanly across dozens of Projects with 10+ Fanpages each (300–1,000+ Pages):
- Paginated Graph API `me/accounts` traversal (never truncated at 30/40/100 Pages).
- Mtime-cached O(1) lookup tables (`page_id -> project`, `page_id -> branch override`).
- Persistent round-robin batching so Watchdog polling respects Meta rate limits while Webhook handles real-time traffic.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from ads_core.cockpit_service import DEFAULT_PROJECTS_PATH, list_meta_projects
from ads_core.meta_service import MetaApiError, MetaClient

DEFAULT_SYNC_CURSOR_PATH = Path(__file__).resolve().parent.parent / ".web_state" / "sync_cursor.json"

_CACHE_LOCK = threading.RLock()
_ROUTE_CACHE: dict[str, tuple[int, dict[str, Any]]] = {}
_PAGES_TTL_CACHE: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_CURSOR_LOCK = threading.RLock()


def fetch_all_managed_pages(
    api: Any,
    *,
    fields: str = "id,name,access_token,tasks",
    limit_per_page: int = 100,
    max_pages: int = 50,
    ttl_seconds: float = 0.0,
) -> list[dict[str, Any]]:
    """Fetch ALL managed Fanpages via Meta cursor pagination (no 30/100-page truncation)."""
    use_cache = isinstance(api, MetaClient) and ttl_seconds > 0
    cache_key = ""
    if use_cache:
        cache_key = f"{getattr(api.config, 'access_token', '')[:16]}:{fields}"
        now_ts = time.monotonic()
        with _CACHE_LOCK:
            cached = _PAGES_TTL_CACHE.get(cache_key)
            if cached and now_ts - cached[0] < ttl_seconds:
                return [dict(x) for x in cached[1]]

    collected: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    after_cursor = ""
    seen_cursors: set[str] = set()

    for _ in range(max(1, max_pages)):
        params: dict[str, Any] = {"fields": fields, "limit": limit_per_page}
        if after_cursor:
            params["after"] = after_cursor
        resp = api.get("me/accounts", **params)
        batch = resp.get("data") if isinstance(resp, dict) else []
        if not isinstance(batch, list) or not batch:
            break
        for row in batch:
            if not isinstance(row, dict):
                continue
            pid = str(row.get("id") or "").strip()
            if pid and pid not in seen_ids:
                seen_ids.add(pid)
                collected.append(row)

        paging = resp.get("paging") if isinstance(resp, dict) else None
        if not isinstance(paging, dict):
            break
        next_cursor = str((paging.get("cursors") or {}).get("after") or "").strip()
        if not next_cursor and paging.get("next"):
            qs = parse_qs(urlparse(str(paging["next"])).query)
            next_cursor = str((qs.get("after") or [""])[0]).strip()
        if not next_cursor or next_cursor in seen_cursors:
            break
        seen_cursors.add(next_cursor)
        after_cursor = next_cursor

    if use_cache and cache_key:
        with _CACHE_LOCK:
            _PAGES_TTL_CACHE[cache_key] = (time.monotonic(), [dict(x) for x in collected])
    return collected


def build_routing_table(*, projects_path: Path = DEFAULT_PROJECTS_PATH) -> dict[str, Any]:
    """Build or return an mtime-cached O(1) routing index across all configured Projects & Pages."""
    p = Path(projects_path)
    try:
        mtime_ns = p.stat().st_mtime_ns if p.is_file() else -1
    except OSError:
        mtime_ns = -1
    key = str(p.resolve()) if p.exists() else str(p)

    with _CACHE_LOCK:
        cached = _ROUTE_CACHE.get(key)
        if cached and cached[0] == mtime_ns:
            return cached[1]

    projects = list_meta_projects(projects_path=p)
    by_id: dict[str, dict[str, Any]] = {}
    page_to_project: dict[str, dict[str, Any]] = {}
    page_to_override: dict[str, dict[str, Any]] = {}
    ad_account_to_project: dict[str, dict[str, Any]] = {}

    for proj in projects:
        if not isinstance(proj, dict):
            continue
        pid = str(proj.get("project_id") or "")
        if not pid:
            continue
        by_id[pid] = proj
        overrides = proj.get("page_overrides") if isinstance(proj.get("page_overrides"), dict) else {}
        for pg in proj.get("page_ids") or []:
            pg_str = str(pg).strip()
            if not pg_str:
                continue
            page_to_project[pg_str] = proj
            if isinstance(overrides.get(pg_str), dict):
                page_to_override[pg_str] = dict(overrides[pg_str])
        for pg_k, ov in overrides.items():
            pg_str = str(pg_k).strip()
            if pg_str and isinstance(ov, dict) and pg_str not in page_to_override:
                page_to_override[pg_str] = dict(ov)
                page_to_project.setdefault(pg_str, proj)
        for acc in proj.get("ad_account_ids") or []:
            acc_str = str(acc).strip()
            if acc_str:
                ad_account_to_project[acc_str] = proj

    table = {
        "projects": projects,
        "by_id": by_id,
        "page_to_project": page_to_project,
        "page_to_override": page_to_override,
        "ad_account_to_project": ad_account_to_project,
    }
    with _CACHE_LOCK:
        _ROUTE_CACHE[key] = (mtime_ns, table)
    return table


def resolve_page_route(
    page_id: str = "",
    *,
    project_id: str = "",
    projects_path: Path = DEFAULT_PROJECTS_PATH,
) -> dict[str, Any]:
    """Resolve owning Project + optional Branch/Page overrides in O(1)."""
    table = build_routing_table(projects_path=projects_path)
    pid = str(project_id or "").strip()
    pg = str(page_id or "").strip()
    proj = table["by_id"].get(pid) if pid and pid != "ALL" else None
    if proj is None and pg:
        proj = table["page_to_project"].get(pg)
    ov = dict(table["page_to_override"].get(pg) or {}) if pg else {}
    pixels = [str(x).strip() for x in ((proj or {}).get("pixel_ids") or []) if str(x).strip().isdigit()]
    dataset_id = str(ov.get("dataset_id") or "").strip() or (pixels[0] if pixels else "")
    return {
        "project": proj,
        "project_id": str((proj or {}).get("project_id") or pid or ""),
        "project_name": str((proj or {}).get("name") or ""),
        "model": str((proj or {}).get("model") or "SPA_MESSAGING").upper(),
        "page_id": pg,
        "page_override": ov,
        "dataset_id": dataset_id,
        "auto_reply_enabled": bool(ov.get("auto_reply_enabled", True)),
        "silent_followup_enabled": bool(ov.get("silent_followup_enabled", True)),
    }


def select_round_robin_page_batch(
    pages: list[dict[str, Any]],
    *,
    batch_size: int = 15,
    cursor_path: Path = DEFAULT_SYNC_CURSOR_PATH,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Slice a deterministic rotating batch of Pages across Watchdog cycles to avoid Meta rate bursts."""
    total = len(pages or [])
    if total == 0:
        return [], {"total_pages": 0, "batch_size": batch_size, "offset": 0, "next_offset": 0}
    effective_batch = max(1, min(100, int(batch_size or 15)))
    if total <= effective_batch:
        return list(pages), {"total_pages": total, "batch_size": effective_batch, "offset": 0, "next_offset": 0}

    ordered = sorted(pages, key=lambda x: str(x.get("id") or ""))
    with _CURSOR_LOCK:
        cur_doc: dict[str, Any] = {}
        if cursor_path.is_file():
            try:
                cur_doc = json.loads(cursor_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                cur_doc = {}
        offset = int(cur_doc.get("offset") or 0) % total
        selected: list[dict[str, Any]] = []
        for idx in range(effective_batch):
            selected.append(ordered[(offset + idx) % total])
        next_offset = (offset + effective_batch) % total
        cursor_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = cursor_path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps({"offset": next_offset, "total_pages": total, "batch_size": effective_batch}, indent=2),
            encoding="utf-8",
        )
        tmp.replace(cursor_path)
    return selected, {
        "total_pages": total,
        "batch_size": effective_batch,
        "offset": offset,
        "next_offset": next_offset,
    }


def get_multi_project_routing_overview(
    *,
    projects_path: Path = DEFAULT_PROJECTS_PATH,
    sync_batch_size: int | None = None,
) -> dict[str, Any]:
    """Summarize multi-project × multi-page routing topology & rate-batch settings."""
    table = build_routing_table(projects_path=projects_path)
    if sync_batch_size is None:
        try:
            sync_batch_size = max(1, int(os.environ.get("KH_SYNC_BATCH_SIZE") or 15))
        except ValueError:
            sync_batch_size = 15

    proj_rows: list[dict[str, Any]] = []
    total_pages = 0
    for p in table["projects"]:
        pg_ids = list(p.get("page_ids") or [])
        total_pages += len(pg_ids)
        ovs = p.get("page_overrides") if isinstance(p.get("page_overrides"), dict) else {}
        proj_rows.append({
            "project_id": p.get("project_id") or "",
            "name": p.get("name") or "",
            "model": p.get("model") or "HYBRID",
            "page_count": len(pg_ids),
            "page_ids": pg_ids,
            "pixel_ids": list(p.get("pixel_ids") or []),
            "ad_account_ids": list(p.get("ad_account_ids") or []),
            "branch_overrides_count": len(ovs),
        })
    return {
        "ok": True,
        "project_count": len(proj_rows),
        "routed_pages_count": total_pages,
        "sync_batch_size": sync_batch_size,
        "projects": proj_rows,
    }
