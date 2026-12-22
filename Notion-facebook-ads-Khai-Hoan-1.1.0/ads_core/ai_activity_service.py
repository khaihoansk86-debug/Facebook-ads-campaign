from __future__ import annotations

import json
import re
import threading
import uuid
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


DEFAULT_AI_ACTIVITY_PATH = (
    Path(__file__).resolve().parent.parent / ".web_state" / "ai_activity_log.json"
)
_LOCK = threading.RLock()
_MAX_ACTIVITIES = 400
_MAX_DECISIONS = 200
_MAX_PLAYBOOK_ITEMS = 200

VALID_DECISION_TYPES = {
    "SELECT_POSTS",
    "FUNNEL_PLAN",
    "SCALE",
    "PAUSE",
    "REFRESH",
    "BUDGET_SHIFT",
    "AUDIT",
    "GENERAL",
}
VALID_DECISION_STATUSES = {"PROPOSED", "ACKNOWLEDGED", "APPLIED", "DISMISSED"}
VALID_PLAYBOOK_KINDS = {"RULE", "CHECKPOINT", "HANDOFF"}
VALID_PLAYBOOK_STATUSES = {"ACTIVE", "OPEN", "DONE", "ARCHIVED"}


class AiActivityValidationError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean_text(value: Any, *, limit: int = 800) -> str:
    text = str(value or "").strip()
    text = re.sub(
        r"(?i)(access[_ -]?token|bearer|secret|api[_ -]?key|authorization)\s*[=:]?\s*\S+",
        r"\1=[đã ẩn]",
        text,
    )
    return text[:limit]


def _empty_store() -> dict[str, Any]:
    return {"version": 1, "activities": [], "decisions": [], "playbook_items": []}


def _read_store(path: Path) -> dict[str, Any]:
    if not path.exists():
        return _empty_store()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _empty_store()
    if not isinstance(data, dict) or data.get("version") != 1:
        return _empty_store()
    if not isinstance(data.get("activities"), list):
        data["activities"] = []
    if not isinstance(data.get("decisions"), list):
        data["decisions"] = []
    if not isinstance(data.get("playbook_items"), list):
        data["playbook_items"] = []
    return data


def _write_store(path: Path, store: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def record_ai_activity(
    tool_name: str,
    *,
    actor: str = "AI / MCP",
    summary: str = "",
    status: str = "OK",
    access: str = "read",
    page_id: str = "",
    review_id: str = "",
    duration_ms: int | None = None,
    error_message: str = "",
    metadata: dict[str, Any] | None = None,
    store_path: Path = DEFAULT_AI_ACTIVITY_PATH,
) -> dict[str, Any]:
    clean_tool = _clean_text(tool_name, limit=120)
    if not clean_tool:
        raise AiActivityValidationError("Thiếu tên tool khi ghi nhật ký AI.")
    normalized_status = str(status or "OK").strip().upper()
    if normalized_status not in {"OK", "ERROR", "PENDING_APPROVAL"}:
        normalized_status = "OK"
    safe_meta: dict[str, Any] = {}
    if isinstance(metadata, dict):
        for k, v in list(metadata.items())[:12]:
            key = _clean_text(k, limit=60)
            if not key or any(s in key.lower() for s in ("token", "secret", "password", "key")):
                continue
            if isinstance(v, (int, float, bool)) or v is None:
                safe_meta[key] = v
            else:
                safe_meta[key] = _clean_text(v, limit=240)
    entry = {
        "id": uuid.uuid4().hex[:16],
        "timestamp": _now(),
        "tool_name": clean_tool,
        "actor": _clean_text(actor or "AI / MCP", limit=80),
        "access": "write" if str(access).lower() == "write" else "read",
        "status": normalized_status,
        "summary": _clean_text(summary or f"AI gọi {clean_tool}", limit=400),
        "page_id": _clean_text(page_id, limit=64),
        "review_id": _clean_text(review_id, limit=64),
        "duration_ms": int(duration_ms) if isinstance(duration_ms, (int, float)) and duration_ms >= 0 else None,
        "error_message": _clean_text(error_message, limit=400),
        "metadata": safe_meta,
    }
    with _LOCK:
        store = _read_store(store_path)
        store["activities"].insert(0, entry)
        store["activities"] = store["activities"][:_MAX_ACTIVITIES]
        _write_store(store_path, store)
    return deepcopy(entry)


def list_ai_activities(
    *,
    limit: int = 50,
    page_id: str = "",
    status: str = "ALL",
    tool_name: str = "",
    access: str = "ALL",
    store_path: Path = DEFAULT_AI_ACTIVITY_PATH,
) -> dict[str, Any]:
    capped = max(1, min(int(limit or 50), 200))
    page_filter = _clean_text(page_id, limit=64)
    status_filter = str(status or "ALL").strip().upper()
    tool_filter = _clean_text(tool_name, limit=120).lower()
    access_filter = str(access or "ALL").strip().lower()
    cutoff_24h = datetime.now(timezone.utc) - timedelta(hours=24)

    with _LOCK:
        store = _read_store(store_path)
        raw_items = list(store["activities"])

    last_24h_count = 0
    write_24h_count = 0
    error_24h_count = 0
    for item in raw_items:
        ts_raw = str(item.get("timestamp") or "")
        try:
            ts = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
        except ValueError:
            ts = None
        if ts and ts >= cutoff_24h:
            last_24h_count += 1
            if item.get("access") == "write":
                write_24h_count += 1
            if item.get("status") == "ERROR":
                error_24h_count += 1

    filtered = []
    for item in raw_items:
        if page_filter and str(item.get("page_id") or "") != page_filter:
            continue
        if status_filter != "ALL" and str(item.get("status") or "").upper() != status_filter:
            continue
        if access_filter in {"read", "write"} and str(item.get("access") or "").lower() != access_filter:
            continue
        if tool_filter and tool_filter not in str(item.get("tool_name") or "").lower():
            continue
        filtered.append(deepcopy(item))
        if len(filtered) >= capped:
            break

    return {
        "count": len(filtered),
        "total": len(raw_items),
        "summary": {
            "last_24h_total": last_24h_count,
            "last_24h_writes": write_24h_count,
            "last_24h_errors": error_24h_count,
        },
        "activities": filtered,
    }


def record_ai_decision(
    *,
    title: str,
    summary: str,
    decision_type: str = "GENERAL",
    page_id: str = "",
    campaign_id: str = "",
    review_id: str = "",
    confidence: str = "MEDIUM",
    rationale: str = "",
    recommended_actions: list[str] | None = None,
    metrics_snapshot: dict[str, Any] | None = None,
    requested_by: str = "AI / MCP",
    store_path: Path = DEFAULT_AI_ACTIVITY_PATH,
) -> dict[str, Any]:
    clean_title = _clean_text(title, limit=200)
    clean_summary = _clean_text(summary, limit=1500)
    if not clean_title:
        raise AiActivityValidationError("Thiếu tiêu đề khuyến nghị AI (title).")
    if not clean_summary:
        raise AiActivityValidationError("Thiếu nội dung tóm tắt khuyến nghị AI (summary).")

    norm_type = str(decision_type or "GENERAL").strip().upper()
    if norm_type not in VALID_DECISION_TYPES:
        raise AiActivityValidationError(
            f"decision_type không hợp lệ. Chọn một trong: {', '.join(sorted(VALID_DECISION_TYPES))}."
        )
    norm_conf = str(confidence or "MEDIUM").strip().upper()
    if norm_conf not in {"HIGH", "MEDIUM", "LOW"}:
        norm_conf = "MEDIUM"

    actions = []
    if isinstance(recommended_actions, list):
        for act in recommended_actions[:15]:
            txt = _clean_text(act, limit=300)
            if txt:
                actions.append(txt)

    safe_metrics: dict[str, Any] = {}
    if isinstance(metrics_snapshot, dict):
        for k, v in list(metrics_snapshot.items())[:20]:
            key = _clean_text(k, limit=60)
            if not key or any(s in key.lower() for s in ("token", "secret", "password")):
                continue
            safe_metrics[key] = v if isinstance(v, (int, float, bool)) or v is None else _clean_text(v, limit=200)

    now = _now()
    decision = {
        "id": uuid.uuid4().hex[:16],
        "created_at": now,
        "updated_at": now,
        "status": "PROPOSED",
        "decision_type": norm_type,
        "confidence": norm_conf,
        "title": clean_title,
        "summary": clean_summary,
        "rationale": _clean_text(rationale, limit=1500),
        "recommended_actions": actions,
        "metrics_snapshot": safe_metrics,
        "page_id": _clean_text(page_id, limit=64),
        "campaign_id": _clean_text(campaign_id, limit=64),
        "review_id": _clean_text(review_id, limit=64),
        "requested_by": _clean_text(requested_by or "AI / MCP", limit=80),
        "operator_note": "",
        "updated_by": "",
    }
    with _LOCK:
        store = _read_store(store_path)
        store["decisions"].insert(0, decision)
        store["decisions"] = store["decisions"][:_MAX_DECISIONS]
        _write_store(store_path, store)
    return deepcopy(decision)


def list_ai_decisions(
    *,
    status: str = "ALL",
    page_id: str = "",
    limit: int = 30,
    store_path: Path = DEFAULT_AI_ACTIVITY_PATH,
) -> dict[str, Any]:
    capped = max(1, min(int(limit or 30), 100))
    status_filter = str(status or "ALL").strip().upper()
    page_filter = _clean_text(page_id, limit=64)
    with _LOCK:
        store = _read_store(store_path)
        raw = list(store["decisions"])

    proposed_count = sum(1 for item in raw if str(item.get("status") or "").upper() == "PROPOSED")
    items = []
    for item in raw:
        if status_filter != "ALL" and str(item.get("status") or "").upper() != status_filter:
            continue
        if page_filter and str(item.get("page_id") or "") != page_filter:
            continue
        items.append(deepcopy(item))
        if len(items) >= capped:
            break
    return {
        "count": len(items),
        "total": len(raw),
        "proposed_count": proposed_count,
        "decisions": items,
    }


def update_ai_decision_status(
    decision_id: str,
    status: str,
    *,
    note: str = "",
    updated_by: str = "Operator",
    store_path: Path = DEFAULT_AI_ACTIVITY_PATH,
) -> dict[str, Any]:
    target_id = _clean_text(decision_id, limit=64)
    norm_status = str(status or "").strip().upper()
    if norm_status not in VALID_DECISION_STATUSES:
        raise AiActivityValidationError(
            f"Trạng thái không hợp lệ. Chọn một trong: {', '.join(sorted(VALID_DECISION_STATUSES))}."
        )
    with _LOCK:
        store = _read_store(store_path)
        for item in store["decisions"]:
            if item.get("id") == target_id:
                item["status"] = norm_status
                item["operator_note"] = _clean_text(note, limit=600)
                item["updated_by"] = _clean_text(updated_by or "Operator", limit=80)
                item["updated_at"] = _now()
                _write_store(store_path, store)
                return deepcopy(item)
    raise AiActivityValidationError("Không tìm thấy khuyến nghị AI theo decision_id đã cung cấp.")


def record_ai_playbook_item(
    *,
    title: str,
    content: str,
    kind: str = "RULE",
    project_id: str = "",
    page_id: str = "",
    account_id: str = "",
    due_at: str = "",
    actor: str = "Operator / AI",
    tags: list[str] | None = None,
    store_path: Path = DEFAULT_AI_ACTIVITY_PATH,
) -> dict[str, Any]:
    """Store a shared team playbook lesson, pending checkpoint, or shift handoff note."""
    clean_title = _clean_text(title, limit=200)
    clean_content = _clean_text(content, limit=1800)
    if not clean_title:
        raise AiActivityValidationError("Thiếu tiêu đề bài học hoặc ghi chú bàn giao (title).")
    if not clean_content:
        raise AiActivityValidationError("Thiếu nội dung chi tiết bài học / bàn giao (content).")

    norm_kind = str(kind or "RULE").strip().upper()
    if norm_kind not in VALID_PLAYBOOK_KINDS:
        raise AiActivityValidationError(
            f"Loại ghi chú không hợp lệ. Chọn một trong: {', '.join(sorted(VALID_PLAYBOOK_KINDS))}."
        )

    clean_tags: list[str] = []
    if isinstance(tags, list):
        for raw_tag in tags[:8]:
            t = _clean_text(raw_tag, limit=40)
            if t and t not in clean_tags:
                clean_tags.append(t)

    now = _now()
    default_status = "ACTIVE" if norm_kind == "RULE" else "OPEN"
    item = {
        "id": uuid.uuid4().hex[:16],
        "created_at": now,
        "updated_at": now,
        "kind": norm_kind,
        "status": default_status,
        "title": clean_title,
        "content": clean_content,
        "project_id": _clean_text(project_id, limit=80),
        "page_id": _clean_text(page_id, limit=64),
        "account_id": _clean_text(account_id, limit=64),
        "due_at": _clean_text(due_at, limit=40),
        "actor": _clean_text(actor or "Operator / AI", limit=80),
        "tags": clean_tags,
        "resolution_note": "",
        "updated_by": "",
    }
    with _LOCK:
        store = _read_store(store_path)
        store["playbook_items"].insert(0, item)
        store["playbook_items"] = store["playbook_items"][:_MAX_PLAYBOOK_ITEMS]
        _write_store(store_path, store)
    return deepcopy(item)


def list_ai_playbook_items(
    *,
    kind: str = "ALL",
    status: str = "ALL",
    project_id: str = "",
    page_id: str = "",
    include_global: bool = True,
    limit: int = 50,
    store_path: Path = DEFAULT_AI_ACTIVITY_PATH,
) -> dict[str, Any]:
    """List shared team playbook rules, pending checkpoints, and handoff notes."""
    capped = max(1, min(int(limit or 50), 200))
    kind_filter = str(kind or "ALL").strip().upper()
    status_filter = str(status or "ALL").strip().upper()
    proj_filter = _clean_text(project_id, limit=80)
    page_filter = _clean_text(page_id, limit=64)

    with _LOCK:
        store = _read_store(store_path)
        raw = list(store["playbook_items"])

    open_checkpoints = sum(
        1
        for it in raw
        if str(it.get("kind") or "").upper() in {"CHECKPOINT", "HANDOFF"}
        and str(it.get("status") or "").upper() == "OPEN"
    )
    active_rules = sum(
        1
        for it in raw
        if str(it.get("kind") or "").upper() == "RULE"
        and str(it.get("status") or "").upper() == "ACTIVE"
    )

    items: list[dict[str, Any]] = []
    for it in raw:
        if kind_filter != "ALL" and str(it.get("kind") or "").upper() != kind_filter:
            continue
        if status_filter != "ALL" and str(it.get("status") or "").upper() != status_filter:
            continue
        it_proj = str(it.get("project_id") or "")
        if proj_filter and proj_filter.upper() != "ALL":
            if it_proj and it_proj != proj_filter:
                continue
            if not it_proj and not include_global:
                continue
        if page_filter and str(it.get("page_id") or "") not in ("", page_filter):
            continue
        items.append(deepcopy(it))
        if len(items) >= capped:
            break

    return {
        "count": len(items),
        "total": len(raw),
        "open_checkpoints_count": open_checkpoints,
        "active_rules_count": active_rules,
        "items": items,
    }


def update_ai_playbook_status(
    item_id: str,
    status: str,
    *,
    note: str = "",
    updated_by: str = "Operator",
    store_path: Path = DEFAULT_AI_ACTIVITY_PATH,
) -> dict[str, Any]:
    """Update status of a shared playbook rule or checkpoint (ACTIVE|OPEN|DONE|ARCHIVED)."""
    target_id = _clean_text(item_id, limit=64)
    norm_status = str(status or "").strip().upper()
    if norm_status not in VALID_PLAYBOOK_STATUSES:
        raise AiActivityValidationError(
            f"Trạng thái Playbook không hợp lệ. Chọn một trong: {', '.join(sorted(VALID_PLAYBOOK_STATUSES))}."
        )
    with _LOCK:
        store = _read_store(store_path)
        for item in store["playbook_items"]:
            if item.get("id") == target_id:
                item["status"] = norm_status
                if note:
                    item["resolution_note"] = _clean_text(note, limit=600)
                item["updated_by"] = _clean_text(updated_by or "Operator", limit=80)
                item["updated_at"] = _now()
                _write_store(store_path, store)
                return deepcopy(item)
    raise AiActivityValidationError("Không tìm thấy mục Playbook / Bàn giao theo ID đã cung cấp.")


def compact_ai_playbook(
    *,
    max_active_rules: int = 10,
    max_done_history: int = 15,
    stale_days: int = 14,
    store_path: Path = DEFAULT_AI_ACTIVITY_PATH,
) -> dict[str, Any]:
    """Deduplicate similar/older Playbook rules & trim old resolved checkpoints to keep AI context lean."""
    now = datetime.now(timezone.utc)
    cutoff_stale = now - timedelta(days=max(1, int(stale_days)))
    rule_cap = max(3, int(max_active_rules))
    history_cap = max(5, int(max_done_history))

    def _sig(item: dict[str, Any]) -> str:
        raw = f"{item.get('project_id', '')} {item.get('title', '')}".lower()
        words = re.findall(r"[a-z0-9àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]+", raw)
        stop = {
            "va", "và", "cho", "cua", "của", "voi", "với", "khi", "cac", "các",
            "nhom", "nhóm", "bai", "bài", "chay", "chạy", "trong", "khai", "hoan", "skincare",
            "la", "là", "bi", "bị", "do", "tu", "từ", "ra", "ve", "về", "co", "có", "da", "đã",
        }
        core = sorted({w for w in words if w not in stop})[:6]
        return "|".join(core)

    with _LOCK:
        store = _read_store(store_path)
        items = list(store["playbook_items"])
        archived_dups = 0
        archived_excess = 0
        trimmed_history = 0

        seen_sigs: set[str] = set()
        active_rules: list[dict[str, Any]] = []
        open_cps: list[dict[str, Any]] = []
        done_items: list[dict[str, Any]] = []

        for it in items:
            kd = str(it.get("kind") or "").upper()
            st = str(it.get("status") or "").upper()
            if kd == "RULE" and st == "ACTIVE":
                s = _sig(it)
                if s and s in seen_sigs:
                    it["status"] = "ARCHIVED"
                    it["resolution_note"] = "Tự gộp bởi cơ chế chống phình Playbook (trùng quy tắc mới hơn)."
                    it["updated_at"] = _now()
                    done_items.append(it)
                    archived_dups += 1
                    continue
                if s:
                    seen_sigs.add(s)
                if len(active_rules) >= rule_cap:
                    it["status"] = "ARCHIVED"
                    it["resolution_note"] = "Tự lưu trữ vì vượt trần quy tắc active."
                    it["updated_at"] = _now()
                    done_items.append(it)
                    archived_excess += 1
                    continue
                active_rules.append(it)
            elif st == "OPEN":
                open_cps.append(it)
            else:
                ts_raw = str(it.get("updated_at") or it.get("created_at") or "")
                try:
                    dt = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                except ValueError:
                    dt = now
                if dt < cutoff_stale:
                    trimmed_history += 1
                    continue
                done_items.append(it)

        if len(done_items) > history_cap:
            trimmed_history += len(done_items) - history_cap
            done_items = done_items[:history_cap]

        store["playbook_items"] = open_cps + active_rules + done_items
        _write_store(store_path, store)

    return {
        "active_rules": len(active_rules),
        "open_checkpoints": len(open_cps),
        "history_kept": len(done_items),
        "archived_duplicates": archived_dups,
        "archived_excess": archived_excess,
        "trimmed_history": trimmed_history,
    }
