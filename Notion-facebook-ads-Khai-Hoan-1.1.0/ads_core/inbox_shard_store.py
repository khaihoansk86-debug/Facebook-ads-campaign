"""Page-Sharded Inbox Store with Per-Page Locks & Manifest Index.

Eliminates monolithic JSON lock contention and O(all_pages) I/O as the system scales
to dozens of Projects × 10+ Fanpages each (300+ Pages / tens of thousands of threads).

In production (`DEFAULT_INBOX_STORE_PATH`), conversations are automatically sharded into:
  .web_state/inbox_shards/<page_id>.json
  .web_state/inbox_shards/_manifest.json   # conv_id -> page_id + per-page stats

Custom single-file paths passed by isolated unit tests work seamlessly without sharding
unless `<store_path.parent>/inbox_shards/` is initialized.
"""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any, Callable

DEFAULT_INBOX_STORE_PATH = Path(__file__).resolve().parent.parent / ".web_state" / "messenger_inbox.json"

_REGISTRY_LOCK = threading.RLock()
_PAGE_LOCKS: dict[str, threading.RLock] = {}
_MANIFEST_LOCK = threading.RLock()
_LEGACY_FALLBACK_LOCK = threading.RLock()


def _safe_page_filename(page_id: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9_.-]+", "_", str(page_id or "").strip())
    return clean or "_unknown_page"


def shard_dir_for(store_path: Path) -> Path:
    return Path(store_path).parent / "inbox_shards"


def is_sharded_store(store_path: Path) -> bool:
    p = Path(store_path)
    if shard_dir_for(p).is_dir():
        return True
    try:
        return p.resolve() == DEFAULT_INBOX_STORE_PATH.resolve()
    except OSError:
        return False


def _get_page_lock(sdir: Path, page_id: str) -> threading.RLock:
    key = f"{sdir}::{page_id}"
    with _REGISTRY_LOCK:
        lk = _PAGE_LOCKS.get(key)
        if lk is None:
            lk = threading.RLock()
            _PAGE_LOCKS[key] = lk
        return lk


def _read_json_safe(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}


def _write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _compute_page_stats(convs_map: dict[str, Any]) -> dict[str, Any]:
    total = 0
    needs_reply = 0
    latest_updated = ""
    for c in convs_map.values():
        if not isinstance(c, dict):
            continue
        total += 1
        if c.get("needs_reply"):
            needs_reply += 1
        u = str(c.get("updated_time") or "")
        if u > latest_updated:
            latest_updated = u
    return {"count": total, "needs_reply": needs_reply, "updated_at": latest_updated}


def ensure_sharded_migrated(store_path: Path) -> Path:
    """Ensure shard directory + `_manifest.json` exist, migrating legacy monolithic JSON once if present."""
    p = Path(store_path)
    sdir = shard_dir_for(p)
    manifest_path = sdir / "_manifest.json"
    if manifest_path.is_file():
        return sdir

    with _MANIFEST_LOCK:
        if manifest_path.is_file():
            return sdir
        sdir.mkdir(parents=True, exist_ok=True)
        legacy = _read_json_safe(p)
        legacy_convs = legacy.get("conversations") if isinstance(legacy.get("conversations"), dict) else {}
        by_page: dict[str, dict[str, Any]] = {}
        conv_index: dict[str, str] = {}
        for cid, conv in legacy_convs.items():
            if not isinstance(conv, dict):
                continue
            pg = str(conv.get("page_id") or "_unknown_page").strip() or "_unknown_page"
            by_page.setdefault(pg, {})[cid] = conv
            conv_index[str(cid)] = pg

        page_stats: dict[str, Any] = {}
        last_synced = str(legacy.get("last_synced_at") or "")
        for pg, cmap in by_page.items():
            shard_file = sdir / f"{_safe_page_filename(pg)}.json"
            _write_json_atomic(shard_file, {"page_id": pg, "last_synced_at": last_synced, "conversations": cmap})
            page_stats[pg] = _compute_page_stats(cmap)

        _write_json_atomic(
            manifest_path,
            {
                "version": 1,
                "last_synced_at": last_synced,
                "conv_index": conv_index,
                "page_stats": page_stats,
            },
        )
        return sdir


def read_inbox_manifest(store_path: Path) -> dict[str, Any]:
    if not is_sharded_store(store_path):
        with _LEGACY_FALLBACK_LOCK:
            doc = _read_json_safe(Path(store_path))
        convs = doc.get("conversations") if isinstance(doc.get("conversations"), dict) else {}
        page_stats: dict[str, Any] = {}
        conv_index: dict[str, str] = {}
        by_pg: dict[str, dict[str, Any]] = {}
        for cid, c in convs.items():
            if not isinstance(c, dict):
                continue
            pg = str(c.get("page_id") or "_unknown_page")
            conv_index[str(cid)] = pg
            by_pg.setdefault(pg, {})[cid] = c
        for pg, cmap in by_pg.items():
            page_stats[pg] = _compute_page_stats(cmap)
        return {"last_synced_at": str(doc.get("last_synced_at") or ""), "conv_index": conv_index, "page_stats": page_stats}

    sdir = ensure_sharded_migrated(store_path)
    with _MANIFEST_LOCK:
        return _read_json_safe(sdir / "_manifest.json")


def get_active_page_ids_needing_reply(store_path: Path, *, allowed_page_ids: set[str] | None = None) -> list[str]:
    manifest = read_inbox_manifest(store_path)
    stats = manifest.get("page_stats") if isinstance(manifest.get("page_stats"), dict) else {}
    out: list[str] = []
    for pg, st in stats.items():
        if allowed_page_ids and pg not in allowed_page_ids:
            continue
        if isinstance(st, dict) and int(st.get("needs_reply") or 0) > 0:
            out.append(pg)
    return out


def read_inbox_view(
    store_path: Path,
    *,
    page_ids: set[str] | list[str] | tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Read inbox conversations scoped ONLY to `page_ids` (or all shards when omitted)."""
    p = Path(store_path)
    wanted = {str(x).strip() for x in (page_ids or []) if str(x).strip()} if page_ids else None
    if not is_sharded_store(p):
        with _LEGACY_FALLBACK_LOCK:
            doc = _read_json_safe(p)
        convs = doc.get("conversations") if isinstance(doc.get("conversations"), dict) else {}
        if wanted is not None:
            convs = {cid: c for cid, c in convs.items() if isinstance(c, dict) and str(c.get("page_id") or "") in wanted}
        return {"last_synced_at": str(doc.get("last_synced_at") or ""), "conversations": dict(convs)}

    sdir = ensure_sharded_migrated(p)
    manifest = read_inbox_manifest(p)
    known_pages = list((manifest.get("page_stats") or {}).keys())
    target_pages = [pg for pg in known_pages if wanted is None or pg in wanted]
    merged: dict[str, Any] = {}
    for pg in target_pages:
        lk = _get_page_lock(sdir, pg)
        with lk:
            sdoc = _read_json_safe(sdir / f"{_safe_page_filename(pg)}.json")
        cmap = sdoc.get("conversations") if isinstance(sdoc.get("conversations"), dict) else {}
        merged.update(cmap)
    return {"last_synced_at": str(manifest.get("last_synced_at") or ""), "conversations": merged}


def read_single_conversation(store_path: Path, conv_id: str) -> dict[str, Any] | None:
    cid = str(conv_id or "").strip()
    if not cid:
        return None
    p = Path(store_path)
    if not is_sharded_store(p):
        with _LEGACY_FALLBACK_LOCK:
            doc = _read_json_safe(p)
        convs = doc.get("conversations") if isinstance(doc.get("conversations"), dict) else {}
        c = convs.get(cid)
        return dict(c) if isinstance(c, dict) else None

    sdir = ensure_sharded_migrated(p)
    manifest = read_inbox_manifest(p)
    pg = str((manifest.get("conv_index") or {}).get(cid) or "")
    if pg:
        with _get_page_lock(sdir, pg):
            sdoc = _read_json_safe(sdir / f"{_safe_page_filename(pg)}.json")
        c = (sdoc.get("conversations") or {}).get(cid)
        return dict(c) if isinstance(c, dict) else None
    return None


def upsert_page_conversations(
    store_path: Path,
    page_id: str,
    updates: dict[str, dict[str, Any]],
    *,
    synced_at: str = "",
) -> None:
    """Atomically merge conversations for ONE `page_id` under its per-Page lock and refresh manifest."""
    pg = str(page_id or "_unknown_page").strip() or "_unknown_page"
    p = Path(store_path)
    if not is_sharded_store(p):
        with _LEGACY_FALLBACK_LOCK:
            doc = _read_json_safe(p)
            convs = dict(doc.get("conversations") or {})
            convs.update(updates)
            doc["conversations"] = convs
            if synced_at:
                doc["last_synced_at"] = synced_at
            _write_json_atomic(p, doc)
        return

    sdir = ensure_sharded_migrated(p)
    shard_file = sdir / f"{_safe_page_filename(pg)}.json"
    with _get_page_lock(sdir, pg):
        sdoc = _read_json_safe(shard_file)
        convs = dict(sdoc.get("conversations") or {})
        convs.update(updates)
        sdoc = {
            "page_id": pg,
            "last_synced_at": synced_at or str(sdoc.get("last_synced_at") or ""),
            "conversations": convs,
        }
        _write_json_atomic(shard_file, sdoc)
        stats = _compute_page_stats(convs)

    with _MANIFEST_LOCK:
        mpath = sdir / "_manifest.json"
        mdoc = _read_json_safe(mpath)
        cidx = dict(mdoc.get("conv_index") or {})
        for cid in updates:
            cidx[str(cid)] = pg
        pstats = dict(mdoc.get("page_stats") or {})
        pstats[pg] = stats
        mdoc["version"] = 1
        mdoc["conv_index"] = cidx
        mdoc["page_stats"] = pstats
        if synced_at:
            mdoc["last_synced_at"] = synced_at
        _write_json_atomic(mpath, mdoc)


def update_single_conversation(
    store_path: Path,
    conv_id: str,
    mutator: Callable[[dict[str, Any]], dict[str, Any] | None],
) -> dict[str, Any] | None:
    """Mutate a single conversation under only its owning Page lock."""
    cid = str(conv_id or "").strip()
    if not cid:
        return None
    p = Path(store_path)
    if not is_sharded_store(p):
        with _LEGACY_FALLBACK_LOCK:
            doc = _read_json_safe(p)
            convs = dict(doc.get("conversations") or {})
            cur = convs.get(cid)
            if not isinstance(cur, dict):
                return None
            updated = mutator(dict(cur))
            if updated is None:
                return dict(cur)
            convs[cid] = updated
            doc["conversations"] = convs
            _write_json_atomic(p, doc)
            return updated

    sdir = ensure_sharded_migrated(p)
    manifest = read_inbox_manifest(p)
    pg = str((manifest.get("conv_index") or {}).get(cid) or "")
    if not pg:
        return None
    shard_file = sdir / f"{_safe_page_filename(pg)}.json"
    with _get_page_lock(sdir, pg):
        sdoc = _read_json_safe(shard_file)
        convs = dict(sdoc.get("conversations") or {})
        cur = convs.get(cid)
        if not isinstance(cur, dict):
            return None
        updated = mutator(dict(cur))
        if updated is None:
            return dict(cur)
        convs[cid] = updated
        sdoc["conversations"] = convs
        _write_json_atomic(shard_file, sdoc)
        stats = _compute_page_stats(convs)

    with _MANIFEST_LOCK:
        mpath = sdir / "_manifest.json"
        mdoc = _read_json_safe(mpath)
        pstats = dict(mdoc.get("page_stats") or {})
        pstats[pg] = stats
        mdoc["page_stats"] = pstats
        _write_json_atomic(mpath, mdoc)
    return updated
