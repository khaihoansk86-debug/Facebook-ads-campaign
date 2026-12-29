"""Extensible Server Database Registry & Telemetry Service for Xeon / Local Cockpit.

Tracks live health, record counts, storage footprint, and safe ZIP snapshots for
the primary Khai Hoan Ads Cockpit `.web_state` store, while allowing operators to
register and monitor additional databases hosted on the same server (SQLite, JSON
directories, single data files, or external/cloud DB endpoints such as Supabase/Docker).
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import socket
import sqlite3
import threading
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_WEB_STATE_DIR = ROOT_DIR / ".web_state"
DEFAULT_DB_REGISTRY_PATH = DEFAULT_WEB_STATE_DIR / "server_databases.json"

_REGISTRY_LOCK = threading.RLock()

ALLOWED_DB_KINDS = {"sqlite", "json_dir", "file", "service"}

# Core tables inside Khai Hoan Ads Cockpit `.web_state`
COCKPIT_CORE_TABLES: tuple[tuple[str, str, bool], ...] = (
    ("meta_projects.json", "Dự án & KPI", True),
    ("messenger_inbox.json", "Hộp thư Messenger", True),
    ("ai_activity_log.json", "Nhật ký AI", True),
    ("project_reply_knowledge.json", "Tri thức CSKH tự học", False),
    ("project_ads_skills.json", "Kỹ năng Ads tự học", False),
    ("campaign_work_items.json", "Lệnh & Nháp chiến dịch", False),
    ("meta_publish_ledger.json", "Lịch sử Publish Meta", False),
    ("camp_watchdog.json", "Watchdog 24/24", False),
)

BACKUP_EXCLUDED_DIRS = {
    "dom_browser_profile",
    "logs",
    "storyboards",
    "chatgpt_packages",
    "__pycache__",
}

BACKUP_EXCLUDED_FILE_PATTERNS = (
    "ai_operator_key.txt",
    "credential",
    "secret",
    "token",
    ".tmp",
    ".lock",
    ".png",
    ".log",
)


class DatabaseRegistryError(ValueError):
    """Validation error raised when registering or removing a database entry."""


def _utc_iso_from_ts(ts: float | None) -> str:
    if not ts or ts <= 0:
        return ""
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(timespec="seconds")


def _slugify(value: str) -> str:
    clean = re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().lower()).strip("_")
    return clean[:48] or f"db_{int(datetime.now(timezone.utc).timestamp())}"


def _resolve_web_state_dir(web_state_dir: Path | str | None = None) -> Path:
    raw = str(web_state_dir or os.environ.get("KH_WEB_STATE_DIR") or "").strip()
    return Path(raw) if raw else DEFAULT_WEB_STATE_DIR


def _resolve_registry_path(
    registry_path: Path | str | None = None,
    *,
    web_state_dir: Path | str | None = None,
) -> Path:
    raw = str(registry_path or os.environ.get("KH_SERVER_DB_REGISTRY_PATH") or "").strip()
    if raw:
        return Path(raw)
    return _resolve_web_state_dir(web_state_dir) / "server_databases.json"


def _count_json_items(file_path: Path) -> int | None:
    """Safely estimate logical item count in a JSON or JSONL file without crashing on malformed data."""
    if not file_path.is_file():
        return None
    try:
        size = file_path.stat().st_size
        if size == 0:
            return 0
        if file_path.suffix.lower() == ".jsonl":
            with file_path.open("r", encoding="utf-8", errors="ignore") as fh:
                return sum(1 for line in fh if line.strip())
        if size > 15_000_000:
            return None
        doc = json.loads(file_path.read_text(encoding="utf-8"))
        if isinstance(doc, list):
            return len(doc)
        if isinstance(doc, dict):
            for key in (
                "projects",
                "conversations",
                "threads",
                "items",
                "entries",
                "events",
                "records",
                "rules",
                "skills",
                "lessons",
            ):
                val = doc.get(key)
                if isinstance(val, (list, dict)):
                    return len(val)
            return len(doc)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return None


def _inspect_cockpit_builtin(web_state_dir: Path) -> dict[str, Any]:
    tables: list[dict[str, Any]] = []
    data_bytes = 0
    cache_bytes = 0
    latest_mtime = 0.0
    required_present = 0
    required_total = 0

    if web_state_dir.is_dir():
        for root, dirs, files in os.walk(web_state_dir):
            rel_parts = Path(root).relative_to(web_state_dir).parts
            in_cache = bool(rel_parts and rel_parts[0] in BACKUP_EXCLUDED_DIRS)
            for fname in files:
                fpath = Path(root) / fname
                try:
                    st = fpath.stat()
                except OSError:
                    continue
                if in_cache:
                    cache_bytes += st.st_size
                else:
                    data_bytes += st.st_size
                    if st.st_mtime > latest_mtime:
                        latest_mtime = st.st_mtime

    for filename, label, is_required in COCKPIT_CORE_TABLES:
        if is_required:
            required_total += 1
        fpath = web_state_dir / filename
        exists = fpath.is_file()
        size_bytes = 0
        mtime = 0.0
        count: int | None = None
        if exists:
            try:
                st = fpath.stat()
                size_bytes = st.st_size
                mtime = st.st_mtime
            except OSError:
                size_bytes = 0
            if size_bytes > 0 and is_required:
                required_present += 1
            count = _count_json_items(fpath)
        tables.append(
            {
                "name": filename,
                "label": label,
                "required": is_required,
                "exists": exists,
                "size_bytes": size_bytes,
                "record_count": count,
                "updated_at": _utc_iso_from_ts(mtime),
            }
        )

    shard_dir = web_state_dir / "inbox_shards"
    shard_count = 0
    if shard_dir.is_dir():
        shard_count = sum(
            1
            for p in shard_dir.glob("*.json")
            if p.name != "_manifest.json"
        )

    if not web_state_dir.is_dir() or required_present == 0:
        status = "EMPTY"
        status_label = "Chưa có dữ liệu sống"
    elif required_present < required_total:
        status = "DEGRADED"
        status_label = f"Thiếu bảng cốt lõi ({required_present}/{required_total})"
    else:
        status = "ONLINE"
        status_label = "Đang hoạt động 24/24"

    present_tables = sum(1 for t in tables if t["exists"])
    return {
        "id": "khaihoan_ads_cockpit",
        "name": "Khải Hoàn Ads Cockpit",
        "project": "Facebook Ads & Messenger 24/24",
        "kind": "json_dir",
        "engine_label": "JSON State + Inbox Shards",
        "path": str(web_state_dir),
        "url": "",
        "notes": "Kho dữ liệu sống (.web_state): Dự án, Hộp thư, Playbook AI tự học & Watchdog.",
        "builtin": True,
        "backup_supported": True,
        "status": status,
        "status_label": status_label,
        "size_bytes": data_bytes,
        "cache_bytes": cache_bytes,
        "table_count": present_tables,
        "shard_count": shard_count,
        "updated_at": _utc_iso_from_ts(latest_mtime),
        "tables": tables,
    }


def _inspect_sqlite_db(entry: dict[str, Any]) -> dict[str, Any]:
    target = Path(str(entry.get("path") or "").strip())
    if not target.is_file():
        return {
            **entry,
            "builtin": False,
            "backup_supported": False,
            "status": "MISSING",
            "status_label": "Không tìm thấy file SQLite",
            "size_bytes": 0,
            "cache_bytes": 0,
            "table_count": 0,
            "shard_count": 0,
            "updated_at": "",
            "tables": [],
        }

    size_bytes = 0
    latest_mtime = 0.0
    for candidate in (target, Path(f"{target}-wal"), Path(f"{target}-shm")):
        if candidate.is_file():
            try:
                st = candidate.stat()
                size_bytes += st.st_size
                if st.st_mtime > latest_mtime:
                    latest_mtime = st.st_mtime
            except OSError:
                pass

    tables: list[dict[str, Any]] = []
    table_names: list[str] = []
    status = "ONLINE"
    status_label = "SQLite sẵn sàng"
    try:
        uri = target.resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=1.5)
        try:
            cur = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
            table_names = [str(r[0]) for r in cur.fetchall() if r and r[0]]
            for tname in table_names[:12]:
                safe_name = tname.replace('"', '""')
                row_count: int | None = None
                try:
                    rc = conn.execute(f'SELECT COUNT(*) FROM "{safe_name}"').fetchone()
                    row_count = int(rc[0]) if rc else 0
                except sqlite3.Error:
                    row_count = None
                tables.append(
                    {
                        "name": tname,
                        "label": "Bảng SQLite",
                        "required": False,
                        "exists": True,
                        "size_bytes": 0,
                        "record_count": row_count,
                        "updated_at": _utc_iso_from_ts(latest_mtime),
                    }
                )
        finally:
            conn.close()
    except sqlite3.Error as exc:
        status = "DEGRADED"
        status_label = f"Không đọc được schema ({exc})"

    return {
        **entry,
        "builtin": False,
        "backup_supported": False,
        "status": status,
        "status_label": status_label,
        "size_bytes": size_bytes,
        "cache_bytes": 0,
        "table_count": len(table_names),
        "shard_count": 0,
        "updated_at": _utc_iso_from_ts(latest_mtime),
        "tables": tables,
    }


def _inspect_json_dir_db(entry: dict[str, Any]) -> dict[str, Any]:
    target = Path(str(entry.get("path") or "").strip())
    if not target.is_dir():
        return {
            **entry,
            "builtin": False,
            "backup_supported": False,
            "status": "MISSING",
            "status_label": "Không tìm thấy thư mục",
            "size_bytes": 0,
            "cache_bytes": 0,
            "table_count": 0,
            "shard_count": 0,
            "updated_at": "",
            "tables": [],
        }

    total_bytes = 0
    latest_mtime = 0.0
    data_files: list[tuple[int, float, Path]] = []
    skip_dirs = {"node_modules", ".git", "__pycache__", "chrome_worker_profile", "dom_browser_profile", ".venv", "venv"}

    for root, dirs, files in os.walk(target):
        dirs[:] = [d for d in dirs if d not in skip_dirs]
        for fname in files:
            fpath = Path(root) / fname
            if fpath.suffix.lower() not in {".json", ".jsonl", ".db", ".sqlite", ".sqlite3", ".csv"}:
                continue
            try:
                st = fpath.stat()
            except OSError:
                continue
            total_bytes += st.st_size
            if st.st_mtime > latest_mtime:
                latest_mtime = st.st_mtime
            data_files.append((st.st_size, st.st_mtime, fpath))

    data_files.sort(key=lambda item: item[0], reverse=True)
    tables: list[dict[str, Any]] = []
    for sz, mt, fp in data_files[:10]:
        rel_name = str(fp.relative_to(target))
        tables.append(
            {
                "name": rel_name,
                "label": fp.suffix.lower().lstrip(".").upper() or "FILE",
                "required": False,
                "exists": True,
                "size_bytes": sz,
                "record_count": _count_json_items(fp) if fp.suffix.lower() in {".json", ".jsonl"} else None,
                "updated_at": _utc_iso_from_ts(mt),
            }
        )

    status = "ONLINE" if data_files else "EMPTY"
    status_label = f"{len(data_files)} tệp dữ liệu" if data_files else "Thư mục chưa có tệp dữ liệu"
    return {
        **entry,
        "builtin": False,
        "backup_supported": False,
        "status": status,
        "status_label": status_label,
        "size_bytes": total_bytes,
        "cache_bytes": 0,
        "table_count": len(data_files),
        "shard_count": 0,
        "updated_at": _utc_iso_from_ts(latest_mtime),
        "tables": tables,
    }


def _inspect_single_file_db(entry: dict[str, Any]) -> dict[str, Any]:
    target = Path(str(entry.get("path") or "").strip())
    if not target.is_file():
        return {
            **entry,
            "builtin": False,
            "backup_supported": False,
            "status": "MISSING",
            "status_label": "Không tìm thấy tệp dữ liệu",
            "size_bytes": 0,
            "cache_bytes": 0,
            "table_count": 0,
            "shard_count": 0,
            "updated_at": "",
            "tables": [],
        }

    st = target.stat()
    count = _count_json_items(target) if target.suffix.lower() in {".json", ".jsonl"} else None
    return {
        **entry,
        "builtin": False,
        "backup_supported": False,
        "status": "ONLINE" if st.st_size > 0 else "EMPTY",
        "status_label": "Tệp dữ liệu sẵn sàng" if st.st_size > 0 else "Tệp đang rỗng",
        "size_bytes": st.st_size,
        "cache_bytes": 0,
        "table_count": 1,
        "shard_count": 0,
        "updated_at": _utc_iso_from_ts(st.st_mtime),
        "tables": [
            {
                "name": target.name,
                "label": target.suffix.lower().lstrip(".").upper() or "DATA",
                "required": False,
                "exists": True,
                "size_bytes": st.st_size,
                "record_count": count,
                "updated_at": _utc_iso_from_ts(st.st_mtime),
            }
        ],
    }


def _inspect_service_db(entry: dict[str, Any]) -> dict[str, Any]:
    raw_path = str(entry.get("path") or "").strip()
    path_exists = Path(raw_path).exists() if raw_path else True
    status = "ONLINE" if path_exists else "MISSING"
    status_label = "Đã liên kết Cloud / Service DB" if path_exists else "Đường dẫn tham chiếu không tồn tại"
    return {
        **entry,
        "builtin": False,
        "backup_supported": False,
        "status": status,
        "status_label": status_label,
        "size_bytes": 0,
        "cache_bytes": 0,
        "table_count": 0,
        "shard_count": 0,
        "updated_at": str(entry.get("registered_at") or ""),
        "tables": [],
    }


def _load_custom_entries(registry_path: Path) -> list[dict[str, Any]]:
    if not registry_path.is_file():
        return []
    try:
        doc = json.loads(registry_path.read_text(encoding="utf-8"))
        items = doc.get("databases", []) if isinstance(doc, dict) else []
        return [item for item in items if isinstance(item, dict) and item.get("id")]
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return []


def _save_custom_entries(registry_path: Path, entries: list[dict[str, Any]]) -> None:
    registry_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = registry_path.with_suffix(".tmp")
    payload = {
        "version": 1,
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "databases": entries,
    }
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(registry_path)


def discover_local_database_candidates(
    *,
    registered_paths: set[str] | None = None,
    search_roots: list[Path] | None = None,
) -> list[dict[str, Any]]:
    """Auto-detect unregistered SQLite / data folders in sibling projects on this machine."""
    known = {p.lower() for p in (registered_paths or set()) if p}
    roots = search_roots
    if roots is None:
        anchor_drive = Path(ROOT_DIR.anchor) if ROOT_DIR.anchor else Path("C:\\")
        candidates_roots = [anchor_drive, anchor_drive / "Project Anti", Path.home() / ".n8n"]
        roots = [r for r in candidates_roots if r.is_dir()]

    found: list[dict[str, Any]] = []
    seen_real: set[str] = set()

    for base in roots:
        if base.name == ".n8n":
            sqlite_file = base / "database.sqlite"
            if sqlite_file.is_file():
                real = str(sqlite_file.resolve()).lower()
                if real not in known and real not in seen_real:
                    seen_real.add(real)
                    found.append(
                        {
                            "name": "n8n Automation DB",
                            "project": "n8n Workflows",
                            "kind": "sqlite",
                            "engine_label": "SQLite",
                            "path": str(sqlite_file.resolve()),
                            "notes": "Cơ sở dữ liệu workflow & lịch sử chạy n8n trên máy chủ.",
                        }
                    )
            continue

        try:
            children = list(base.iterdir())
        except OSError:
            continue

        for proj_dir in children:
            if not proj_dir.is_dir() or proj_dir.name.startswith(("$", ".", "Windows", "Program Files", "Users")):
                continue
            try:
                proj_real = str(proj_dir.resolve())
            except OSError:
                continue
            if proj_real.lower() == str(ROOT_DIR.resolve()).lower():
                continue

            # Check direct SQLite files inside `proj_dir` or `proj_dir / data` or `proj_dir / .local`
            for sub_name in ("", "data", ".local", "db", "database"):
                sub = proj_dir / sub_name if sub_name else proj_dir
                if not sub.is_dir():
                    continue
                try:
                    sqlite_files = [
                        f
                        for f in sub.iterdir()
                        if f.is_file() and f.suffix.lower() in {".db", ".sqlite", ".sqlite3"}
                    ]
                except OSError:
                    sqlite_files = []

                for sf in sqlite_files[:3]:
                    fname_low = sf.name.lower()
                    if any(skip in fname_low for skip in ("chrome_hist", "cookies_dump", "cookies")):
                        continue
                    try:
                        if sf.stat().st_size <= 0:
                            continue
                    except OSError:
                        continue
                    real = str(sf.resolve()).lower()
                    if real in known or real in seen_real:
                        continue
                    seen_real.add(real)
                    if "content-hub" in proj_dir.name.lower() and fname_low == "content_hub.sqlite":
                        cand_name = "Khải Hoàn Content Hub (khaihoanderma)"
                        cand_proj = "Content Hub · khaihoanderma.com"
                        cand_notes = f"Database trung tâm Content Hub (https://hub.khaihoanderma.com) tại {sub}"
                    else:
                        cand_name = f"{proj_dir.name} ({sf.name})"
                        cand_proj = proj_dir.name
                        cand_notes = f"Phát hiện tự động trong {sub}"
                    found.append(
                        {
                            "name": cand_name,
                            "project": cand_proj,
                            "kind": "sqlite",
                            "engine_label": "SQLite",
                            "path": str(sf.resolve()),
                            "notes": cand_notes,
                        }
                    )

            # Check Supabase / Cloud project markers (e.g. `supabase/` directory)
            supa_dir = proj_dir / "supabase"
            if supa_dir.is_dir():
                real = str(supa_dir.resolve()).lower()
                if real not in known and real not in seen_real:
                    seen_real.add(real)
                    found.append(
                        {
                            "name": f"{proj_dir.name} · Supabase",
                            "project": proj_dir.name,
                            "kind": "service",
                            "engine_label": "Supabase / PostgreSQL",
                            "path": str(supa_dir.resolve()),
                            "notes": f"Dự án dùng Supabase Cloud ({proj_dir.name}).",
                        }
                    )

            if len(found) >= 12:
                return found
    return found


def get_server_databases_snapshot(
    *,
    web_state_dir: Path | str | None = None,
    registry_path: Path | str | None = None,
    include_candidates: bool = True,
    candidate_roots: list[Path] | None = None,
) -> dict[str, Any]:
    """Build full telemetry payload for Cockpit Sidebar DB pill & standalone Server DB Widget."""
    ws_dir = _resolve_web_state_dir(web_state_dir)
    reg_path = _resolve_registry_path(registry_path, web_state_dir=ws_dir)

    builtin_item = _inspect_cockpit_builtin(ws_dir)
    custom_entries = _load_custom_entries(reg_path)

    databases: list[dict[str, Any]] = [builtin_item]
    registered_paths: set[str] = {str(ws_dir).lower()}
    try:
        registered_paths.add(str(ws_dir.resolve()).lower())
    except OSError:
        pass

    for entry in custom_entries:
        raw_path = str(entry.get("path") or "").strip()
        if raw_path:
            registered_paths.add(raw_path.lower())
            try:
                registered_paths.add(str(Path(raw_path).resolve()).lower())
            except OSError:
                pass

        kind = str(entry.get("kind") or "sqlite").strip().lower()
        if kind == "sqlite":
            databases.append(_inspect_sqlite_db(entry))
        elif kind == "json_dir":
            databases.append(_inspect_json_dir_db(entry))
        elif kind == "file":
            databases.append(_inspect_single_file_db(entry))
        else:
            databases.append(_inspect_service_db(entry))

    disk_target = ws_dir if ws_dir.exists() else ROOT_DIR
    disk_info = {"total_bytes": 0, "used_bytes": 0, "free_bytes": 0, "mount": str(disk_target.anchor or disk_target)}
    try:
        usage = shutil.disk_usage(disk_target)
        disk_info = {
            "total_bytes": int(usage.total),
            "used_bytes": int(usage.used),
            "free_bytes": int(usage.free),
            "mount": str(disk_target.anchor or disk_target),
        }
    except OSError:
        pass

    total_bytes = sum(int(d.get("size_bytes") or 0) for d in databases)
    online_count = sum(1 for d in databases if d.get("status") == "ONLINE")
    issue_count = sum(1 for d in databases if d.get("status") in {"EMPTY", "DEGRADED", "MISSING"})

    candidates = (
        discover_local_database_candidates(registered_paths=registered_paths, search_roots=candidate_roots)
        if include_candidates
        else []
    )

    return {
        "ok": True,
        "host": {
            "hostname": socket.gethostname(),
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "registry_path": str(reg_path),
        },
        "disk": disk_info,
        "summary": {
            "total_databases": len(databases),
            "online_databases": online_count,
            "issue_databases": issue_count,
            "total_size_bytes": total_bytes,
            "primary_status": builtin_item["status"],
        },
        "databases": databases,
        "candidates": candidates,
    }


def save_server_database(
    payload: dict[str, Any],
    *,
    web_state_dir: Path | str | None = None,
    registry_path: Path | str | None = None,
) -> dict[str, Any]:
    """Register or update a tracked database on this server."""
    if not isinstance(payload, dict):
        raise DatabaseRegistryError("Dữ liệu cấu hình Database không hợp lệ.")

    name = str(payload.get("name") or "").strip()
    if not name:
        raise DatabaseRegistryError("Hãy nhập tên hiển thị cho Database.")
    if len(name) > 120:
        raise DatabaseRegistryError("Tên Database không được vượt quá 120 ký tự.")

    kind = str(payload.get("kind") or "sqlite").strip().lower()
    if kind not in ALLOWED_DB_KINDS:
        raise DatabaseRegistryError(f"Loại Database không hợp lệ (hỗ trợ: {', '.join(sorted(ALLOWED_DB_KINDS))}).")

    raw_path = str(payload.get("path") or "").strip()
    url = str(payload.get("url") or "").strip()[:400]
    if kind in {"sqlite", "json_dir", "file"} and not raw_path:
        raise DatabaseRegistryError("Hãy nhập đường dẫn file hoặc thư mục Database trên máy chủ.")
    if kind == "service" and not (raw_path or url):
        raise DatabaseRegistryError("Database dạng Cloud/Service cần có đường dẫn thư mục dự án hoặc URL quản trị.")

    default_engine = {
        "sqlite": "SQLite",
        "json_dir": "JSON Data Store",
        "file": "Data File",
        "service": "Cloud / Service DB",
    }[kind]
    engine_label = str(payload.get("engine_label") or default_engine).strip()[:64] or default_engine
    project = str(payload.get("project") or name).strip()[:100]
    notes = str(payload.get("notes") or "").strip()[:300]

    requested_id = str(payload.get("id") or "").strip()
    db_id = _slugify(requested_id or name)
    if db_id == "khaihoan_ads_cockpit":
        raise DatabaseRegistryError("Không thể ghi đè Database mặc định của Khải Hoàn Ads Cockpit.")

    ws_dir = _resolve_web_state_dir(web_state_dir)
    reg_path = _resolve_registry_path(registry_path, web_state_dir=ws_dir)

    with _REGISTRY_LOCK:
        entries = _load_custom_entries(reg_path)
        now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
        record = {
            "id": db_id,
            "name": name,
            "project": project,
            "kind": kind,
            "engine_label": engine_label,
            "path": raw_path,
            "url": url,
            "notes": notes,
            "registered_at": now_iso,
        }
        replaced = False
        for idx, existing in enumerate(entries):
            if existing.get("id") == db_id:
                record["registered_at"] = str(existing.get("registered_at") or now_iso)
                entries[idx] = record
                replaced = True
                break
        if not replaced:
            entries.append(record)
        _save_custom_entries(reg_path, entries)

    return get_server_databases_snapshot(web_state_dir=ws_dir, registry_path=reg_path)


def delete_server_database(
    db_id: str,
    *,
    web_state_dir: Path | str | None = None,
    registry_path: Path | str | None = None,
) -> dict[str, Any]:
    """Unregister a custom database from the Server DB Widget (never deletes underlying files)."""
    clean_id = str(db_id or "").strip()
    if not clean_id:
        raise DatabaseRegistryError("Thiếu mã `id` của Database cần gỡ khỏi Widget.")
    if clean_id == "khaihoan_ads_cockpit":
        raise DatabaseRegistryError("Database chính của Khải Hoàn Ads Cockpit luôn được giữ cố định.")

    ws_dir = _resolve_web_state_dir(web_state_dir)
    reg_path = _resolve_registry_path(registry_path, web_state_dir=ws_dir)

    with _REGISTRY_LOCK:
        entries = _load_custom_entries(reg_path)
        remaining = [item for item in entries if item.get("id") != clean_id]
        if len(remaining) == len(entries):
            raise DatabaseRegistryError(f"Không tìm thấy Database '{clean_id}' trong danh sách.")
        _save_custom_entries(reg_path, remaining)

    return get_server_databases_snapshot(web_state_dir=ws_dir, registry_path=reg_path)


def _is_excluded_from_backup(rel_path: Path) -> bool:
    if any(part in BACKUP_EXCLUDED_DIRS for part in rel_path.parts):
        return True
    low_name = rel_path.name.lower()
    return any(tok in low_name for tok in BACKUP_EXCLUDED_FILE_PATTERNS)


def build_cockpit_db_backup_zip(
    *,
    web_state_dir: Path | str | None = None,
) -> tuple[str, bytes]:
    """Build an in-memory ZIP snapshot of `.web_state` (excluding secrets and browser caches)."""
    ws_dir = _resolve_web_state_dir(web_state_dir)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    filename = f"khaihoan_cockpit_db_{stamp}.zip"

    buf = io.BytesIO()
    file_count = 0
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        if ws_dir.is_dir():
            for root, dirs, files in os.walk(ws_dir):
                dirs[:] = [d for d in dirs if d not in BACKUP_EXCLUDED_DIRS]
                for fname in sorted(files):
                    fpath = Path(root) / fname
                    rel = fpath.relative_to(ws_dir)
                    if _is_excluded_from_backup(rel):
                        continue
                    try:
                        data = fpath.read_bytes()
                    except OSError:
                        continue
                    zf.writestr(f".web_state/{rel.as_posix()}", data)
                    file_count += 1
        manifest = {
            "service": "Khai Hoan Ads Cockpit",
            "hostname": socket.gethostname(),
            "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "file_count": file_count,
            "note": "Giải nén thư mục .web_state vào Notion-facebook-ads-Khai-Hoan-1.1.0 (không chứa .env và token bí mật).",
        }
        zf.writestr("backup_manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))

    return filename, buf.getvalue()
