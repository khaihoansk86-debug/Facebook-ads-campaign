from __future__ import annotations

import json
import re
import threading
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


DEFAULT_OPS_INSIGHT_PATH = Path(__file__).resolve().parent.parent / ".web_state" / "ops_insight_ledger.json"
_OPS_LOCK = threading.RLock()
_MAX_META_ERRORS = 500
_MAX_SUGGESTIONS = 300


class OpsInsightValidationError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _empty_store() -> dict[str, Any]:
    return {"version": 1, "meta_errors": [], "improvement_suggestions": []}


def _read_store(path: Path) -> dict[str, Any]:
    if not path.exists():
        return _empty_store()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _empty_store()
    if data.get("version") != 1:
        return _empty_store()
    if not isinstance(data.get("meta_errors"), list):
        data["meta_errors"] = []
    if not isinstance(data.get("improvement_suggestions"), list):
        data["improvement_suggestions"] = []
    return data


def _write_store(path: Path, store: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def _clean_text(value: Any, *, limit: int = 1000) -> str:
    text = str(value or "").strip()
    text = re.sub(
        r"(?i)(access[_ -]?token|bearer|secret|api[_ -]?key)\s*[=:]?\s*\S+",
        r"\1=[đã ẩn]",
        text,
    )
    return text[:limit]


def _classify_meta_failure(failure: dict[str, Any]) -> str:
    message = _clean_text(failure.get("message"), limit=2000).casefold()
    stage = str(failure.get("stage") or "").casefold()
    if "không thể kết nối meta api" in message or "khong the ket noi meta api" in message or "connect" in message:
        return "META_CONNECTION"
    if (
        "phân phối tăng tốc" in message
        or "phan phoi tang toc" in message
        or "accelerated delivery" in message
        or "pacing" in message
    ):
        return "META_DELIVERY_CONFIG"
    if "quyền" in message or "quyen" in message or "permission" in message or "oauth" in message:
        return "META_PERMISSION"
    if (
        "template" in message
        or "mẫu" in message
        or "mau" in message
        or "hợp đồng meta" in message
        or "hop dong meta" in message
    ):
        return "META_TEMPLATE"
    if stage in {"creative", "ad"}:
        return "META_CREATIVE"
    if stage == "adset":
        return "META_ADSET"
    if stage == "campaign":
        return "META_CAMPAIGN"
    return "META_PUBLISH"


def _public_meta_error(item: dict[str, Any]) -> dict[str, Any]:
    return deepcopy(item)


def record_meta_publish_result(
    review: dict[str, Any],
    result: dict[str, Any],
    *,
    store_path: Path = DEFAULT_OPS_INSIGHT_PATH,
) -> list[dict[str, Any]]:
    """Persist failed Meta publish items for GPT/operator follow-up.

    Successful publishes are intentionally not stored here; the publish ledger is
    already the source of truth for created Meta object IDs.
    """
    failures = result.get("failures") or []
    if not isinstance(failures, list) or not failures:
        return []
    review_id = _clean_text(review.get("id"), limit=64)
    payload = review.get("payload") if isinstance(review.get("payload"), dict) else {}
    account = result.get("account") if isinstance(result.get("account"), dict) else {}
    created: list[dict[str, Any]] = []
    timestamp = _now()
    for failure in failures:
        if not isinstance(failure, dict):
            continue
        item = {
            "id": uuid.uuid4().hex,
            "created_at": timestamp,
            "source": "meta_publish",
            "status": "OPEN",
            "severity": "ERROR",
            "category": _classify_meta_failure(failure),
            "review_id": review_id,
            "review_status": _clean_text(review.get("status"), limit=50),
            "campaign_name": _clean_text(failure.get("campaign_name"), limit=300),
            "adset_name": _clean_text(failure.get("adset_name"), limit=300),
            "stage": _clean_text(failure.get("stage"), limit=50),
            "flow_position": failure.get("flow_position"),
            "link": _clean_text(failure.get("link"), limit=2048),
            "object_story_id": _clean_text(failure.get("object_story_id"), limit=100),
            "message": _clean_text(failure.get("message"), limit=1000),
            "code": failure.get("code"),
            "subcode": failure.get("subcode"),
            "account_id": _clean_text(account.get("id"), limit=50),
            "write_mode": _clean_text(result.get("write_mode"), limit=50),
            "plan_note": _clean_text(payload.get("plan_note"), limit=500),
        }
        created.append(item)
    if not created:
        return []
    with _OPS_LOCK:
        path = Path(store_path)
        store = _read_store(path)
        store["meta_errors"] = (created + store["meta_errors"])[:_MAX_META_ERRORS]
        _write_store(path, store)
    return [_public_meta_error(item) for item in created]


def record_meta_publish_exception(
    review: dict[str, Any],
    exc: Exception,
    *,
    store_path: Path = DEFAULT_OPS_INSIGHT_PATH,
) -> dict[str, Any]:
    result = {
        "failures": [
            {
                "stage": "publish",
                "message": str(exc),
                "campaign_name": "",
                "adset_name": "",
                "link": "",
            }
        ],
        "account": {},
        "write_mode": "",
    }
    recorded = record_meta_publish_result(review, result, store_path=store_path)
    if not recorded:
        raise OpsInsightValidationError("Không thể ghi lỗi publish Meta.")
    return recorded[0]


def list_meta_errors(
    *,
    status: str = "OPEN",
    category: str = "ALL",
    limit: int = 20,
    store_path: Path = DEFAULT_OPS_INSIGHT_PATH,
) -> dict[str, Any]:
    clean_status = str(status or "OPEN").upper()
    clean_category = str(category or "ALL").upper()
    if clean_status not in {"ALL", "OPEN", "ACKNOWLEDGED", "RESOLVED"}:
        raise OpsInsightValidationError("Trạng thái lỗi không hợp lệ.")
    try:
        clean_limit = int(limit)
    except (TypeError, ValueError) as exc:
        raise OpsInsightValidationError("limit phải từ 1 đến 100.") from exc
    if not 1 <= clean_limit <= 100:
        raise OpsInsightValidationError("limit phải từ 1 đến 100.")
    with _OPS_LOCK:
        errors = list(_read_store(Path(store_path)).get("meta_errors") or [])
    if clean_status != "ALL":
        errors = [item for item in errors if str(item.get("status") or "").upper() == clean_status]
    if clean_category != "ALL":
        errors = [item for item in errors if str(item.get("category") or "").upper() == clean_category]
    categories: dict[str, int] = {}
    for item in errors:
        key = str(item.get("category") or "UNKNOWN")
        categories[key] = categories.get(key, 0) + 1
    return {
        "status": clean_status,
        "category": clean_category,
        "errors": [_public_meta_error(item) for item in errors[:clean_limit]],
        "summary": {"matched": len(errors), "returned": min(len(errors), clean_limit), "categories": categories},
    }


def create_improvement_suggestion(
    payload: dict[str, Any],
    *,
    store_path: Path = DEFAULT_OPS_INSIGHT_PATH,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise OpsInsightValidationError("Đề xuất cải tiến không hợp lệ.")
    area = _clean_text(payload.get("area"), limit=40).lower()
    if area not in {"ui", "meta", "compiler", "mcp", "workflow", "knowledge", "ops"}:
        raise OpsInsightValidationError("Nhóm cải tiến phải là ui, meta, compiler, mcp, workflow, knowledge hoặc ops.")
    priority = _clean_text(payload.get("priority") or "P2", limit=10).upper()
    if priority not in {"P0", "P1", "P2", "P3"}:
        raise OpsInsightValidationError("Mức ưu tiên phải là P0, P1, P2 hoặc P3.")
    title = _clean_text(payload.get("title"), limit=160)
    problem = _clean_text(payload.get("problem"), limit=1500)
    proposed_change = _clean_text(payload.get("proposed_change"), limit=1500)
    requested_by = _clean_text(payload.get("requested_by"), limit=100)
    if not title or not problem or not proposed_change or not requested_by:
        raise OpsInsightValidationError("Cần đủ title, problem, proposed_change và requested_by.")
    suggestion = {
        "id": uuid.uuid4().hex,
        "created_at": _now(),
        "status": "PROPOSED",
        "area": area,
        "priority": priority,
        "title": title,
        "problem": problem,
        "proposed_change": proposed_change,
        "evidence_review_id": _clean_text(payload.get("evidence_review_id"), limit=64),
        "evidence_error_id": _clean_text(payload.get("evidence_error_id"), limit=64),
        "requested_by": requested_by,
    }
    with _OPS_LOCK:
        path = Path(store_path)
        store = _read_store(path)
        store["improvement_suggestions"] = [suggestion, *(store.get("improvement_suggestions") or [])][:_MAX_SUGGESTIONS]
        _write_store(path, store)
    return deepcopy(suggestion)


def list_improvement_suggestions(
    *,
    status: str = "ALL",
    limit: int = 20,
    store_path: Path = DEFAULT_OPS_INSIGHT_PATH,
) -> dict[str, Any]:
    clean_status = str(status or "ALL").upper()
    if clean_status not in {"ALL", "PROPOSED", "ACCEPTED", "DONE", "REJECTED"}:
        raise OpsInsightValidationError("Trạng thái đề xuất không hợp lệ.")
    try:
        clean_limit = int(limit)
    except (TypeError, ValueError) as exc:
        raise OpsInsightValidationError("limit phải từ 1 đến 100.") from exc
    if not 1 <= clean_limit <= 100:
        raise OpsInsightValidationError("limit phải từ 1 đến 100.")
    with _OPS_LOCK:
        suggestions = list(_read_store(Path(store_path)).get("improvement_suggestions") or [])
    if clean_status != "ALL":
        suggestions = [item for item in suggestions if str(item.get("status") or "").upper() == clean_status]
    return {
        "status": clean_status,
        "suggestions": [deepcopy(item) for item in suggestions[:clean_limit]],
        "summary": {"matched": len(suggestions), "returned": min(len(suggestions), clean_limit)},
    }
