from __future__ import annotations

import hashlib
import json
import threading
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from ads_core.ops_insight_service import record_meta_publish_exception, record_meta_publish_result
from ads_core.meta_contract_service import meta_check_unavailable
from ads_core.planner_service import preview_plan


DEFAULT_REVIEW_STORE_PATH = Path(__file__).resolve().parent.parent / ".web_state" / "planner_reviews.json"
REVIEW_STATUSES = {
    "PENDING_REVIEW",
    "APPROVED",
    "REJECTED",
    "PUBLISHING",
    "META_PARTIAL",
    "META_CREATED",
}
_STORE_LOCK = threading.RLock()
PAGE_ID_MAX_LENGTH = 80
PAGE_NAME_MAX_LENGTH = 160


class ReviewValidationError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean_link_metadata(raw_metadata: Any, links: Any) -> dict[str, dict[str, str]]:
    if not isinstance(raw_metadata, dict):
        return {}
    allowed_links = [str(link or "").strip() for link in links if str(link or "").strip()] if isinstance(links, list) else []
    result: dict[str, dict[str, str]] = {}
    for link in allowed_links:
        raw_entry = raw_metadata.get(link)
        if not isinstance(raw_entry, dict):
            continue
        page_id = str(raw_entry.get("page_id") or "").strip()[:PAGE_ID_MAX_LENGTH]
        page_name = str(raw_entry.get("page_name") or "").strip()[:PAGE_NAME_MAX_LENGTH]
        if page_id or page_name:
            result[link] = {
                "page_id": page_id,
                "page_name": page_name,
            }
    return result


def _snapshot(payload: dict[str, Any]) -> dict[str, Any]:
    links = deepcopy(payload.get("links") or [])
    return {
        "links": links,
        "content_refs": deepcopy(payload.get("content_refs") or []),
        "flows": deepcopy(payload.get("flows") or []),
        "ad_name": str(payload.get("ad_name") or "").strip(),
        **({"plan_name": payload["plan_name"]} if payload.get("plan_name") else {}),
        **({"plan_destination": deepcopy(payload["plan_destination"])} if payload.get("plan_destination") else {}),
        "plan_note": str(payload.get("plan_note") or "").strip(),
        "link_metadata": _clean_link_metadata(payload.get("link_metadata"), links),
    }


def _apply_normalized_handoff(snapshot: dict[str, Any], plan: dict[str, Any]) -> None:
    if plan.get("plan_destination"):
        snapshot["plan_destination"] = deepcopy(plan["plan_destination"])
    else:
        snapshot.pop("plan_destination", None)
    if plan.get("plan_name"):
        snapshot["plan_name"] = plan["plan_name"]
    else:
        snapshot.pop("plan_name", None)
    snapshot["plan_note"] = plan.get("plan_note", "")
    for source_flow, normalized_flow in zip(snapshot["flows"], plan["flows"]):
        for key in ("content_note", "ai_note", "operator_note", "handoff_status"):
            source_flow[key] = normalized_flow[key]


def _payload_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _build_tree(plan: dict[str, Any], link_metadata: dict[str, dict[str, str]] | None = None) -> list[dict[str, Any]]:
    metadata = link_metadata or {}
    campaigns: list[dict[str, Any]] = []
    by_campaign: dict[str, dict[str, Any]] = {}
    for flow in plan["flows"]:
        campaign_code = flow["campaign_code"]
        campaign_key = (
            f"existing:{flow.get('meta_campaign_id')}"
            if flow.get("campaign_mode") == "existing"
            else f"new:{campaign_code}"
        )
        campaign = by_campaign.get(campaign_key)
        if campaign is None:
            campaign = {
                "code": campaign_code,
                "name": flow["campaign_name"],
                "campaign_mode": flow.get("campaign_mode") or "new",
                "meta_campaign_id": flow.get("meta_campaign_id"),
                "adsets": [],
            }
            by_campaign[campaign_key] = campaign
            campaigns.append(campaign)
        campaign["adsets"].append(
            {
                "position": flow["position"],
                "code": flow["adset_code"],
                "name": flow["adset_name"],
                "conversion_location": flow["conversion_location"],
                "performance_goal": flow["performance_goal"],
                "audiences": flow["audiences"],
                "audience_source": flow.get("audience_source", ""),
                "audience_note": flow.get("audience_note", ""),
                "placement_note": flow.get("placement_note", ""),
                "dataset": flow["dataset"],
                "budget": flow["budget"],
                "budget_type": flow["budget_type"],
                "custom_budget_values": flow["custom_budget_values"],
                "start_time": flow["start_time"],
                "end_time": flow["end_time"],
                "placement": flow["placement"],
                "content_note": flow["content_note"],
                "ai_note": flow["ai_note"],
                "operator_note": flow["operator_note"],
                "handoff_status": flow["handoff_status"],
                "ads": [
                    {
                        "position": index,
                        "name": f"Bài {index}",
                        "link": link,
                        "source_type": "facebook_post",
                        "page_id": metadata.get(link, {}).get("page_id", ""),
                        "page_name": metadata.get(link, {}).get("page_name", ""),
                        "creative_mode": flow["creative_mode"],
                    }
                    for index, link in enumerate(flow["links"], start=1)
                ]
                + [
                    {
                        "position": len(flow["links"]) + index,
                        "name": ref["name"],
                        "link": ref["url"],
                        "source_type": ref.get("type") or "notion_view",
                        "source_id": ref["id"],
                        "source_url": ref.get("source_url", ""),
                        "source_name": ref.get("source_name", ""),
                        "summary": ref.get("summary", ""),
                        "scope_note": ref.get("scope_note", ""),
                        "funnel_stage": ref.get("funnel_stage", "unknown"),
                        "page_id": ref.get("page_id", ""),
                        "page_name": ref.get("page_name", ""),
                        "creative_mode": "new_creative",
                    }
                    for index, ref in enumerate(flow.get("content_refs") or [], start=1)
                ],
            }
        )
    for campaign in campaigns:
        campaign_pages: dict[str, dict[str, str]] = {}
        for adset in campaign["adsets"]:
            adset_pages: dict[str, dict[str, str]] = {}
            for ad in adset["ads"]:
                page_id = str(ad.get("page_id") or "")
                page_name = str(ad.get("page_name") or "")
                key = page_id or page_name
                if key:
                    adset_pages[key] = {"page_id": page_id, "page_name": page_name}
                    campaign_pages[key] = {"page_id": page_id, "page_name": page_name}
            adset["pages"] = list(adset_pages.values())
        campaign["pages"] = list(campaign_pages.values())
    return campaigns


def _empty_store() -> dict[str, Any]:
    return {"version": 1, "reviews": []}


def _read_store(path: Path) -> dict[str, Any]:
    if not path.exists():
        return _empty_store()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ReviewValidationError("Không thể đọc kho kế hoạch duyệt.") from exc
    if data.get("version") != 1 or not isinstance(data.get("reviews"), list):
        raise ReviewValidationError("Kho kế hoạch duyệt không đúng định dạng.")
    return data


def _write_store(path: Path, store: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def _find(store: dict[str, Any], review_id: str) -> dict[str, Any]:
    review = next((item for item in store["reviews"] if item.get("id") == review_id), None)
    if not review:
        raise ReviewValidationError("Không tìm thấy kế hoạch cần duyệt.")
    return review


def _public_review(review: dict[str, Any], include_payload: bool = True) -> dict[str, Any]:
    result = deepcopy(review)
    if not include_payload:
        result.pop("payload", None)
        result.pop("tree", None)
        result.pop("meta_result", None)
    return result


def _duplicate_review(store: dict[str, Any], digest: str) -> dict[str, Any] | None:
    return next(
        (
            item
            for item in store["reviews"]
            if item.get("payload_hash") == digest
            and item.get("status")
            in {"PENDING_REVIEW", "APPROVED", "PUBLISHING", "META_PARTIAL", "META_CREATED"}
        ),
        None,
    )


def _clean_review_source(payload: dict[str, Any]) -> str:
    source = str(payload.get("submission_source") or payload.get("source") or "web").strip()[:80]
    return source or "web"


def _run_meta_check(
    snapshot: dict[str, Any],
    meta_preview_func: Callable[[dict[str, Any]], dict[str, Any]] | None,
) -> dict[str, Any]:
    if snapshot.get("content_refs"):
        return meta_check_unavailable(
            "Phiếu dùng bài Notion do người dùng đã chọn để Ads thủ hoàn thiện creative; không gọi Meta resolver hoặc creative preview.",
            code="META_CHECK_NOT_APPLICABLE_NOTION_SOURCE",
        )
    if meta_preview_func is None:
        return meta_check_unavailable(
            "Chưa chạy kiểm tra Meta dry-run ở kênh gửi này.",
            code="META_CHECK_NOT_CONFIGURED",
        )
    try:
        result = meta_preview_func(deepcopy(snapshot))
    except Exception as exc:
        return meta_check_unavailable(
            f"Không thể chạy Meta dry-run khi gửi duyệt: {exc}",
            code="META_CHECK_EXCEPTION",
        )
    if not isinstance(result, dict):
        return meta_check_unavailable(
            "Hàm kiểm tra Meta dry-run trả về dữ liệu không hợp lệ.",
            code="META_CHECK_INVALID_RESULT",
        )
    normalized = deepcopy(result)
    normalized.setdefault("status", "META_CHECK_UNAVAILABLE")
    normalized.setdefault("ok", normalized.get("status") == "META_READY")
    normalized.setdefault("checked_at", _now())
    normalized.setdefault("can_publish", normalized.get("status") == "META_READY")
    return normalized


def submit_review(
    payload: dict[str, Any],
    store_path: Path = DEFAULT_REVIEW_STORE_PATH,
    meta_preview_func: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], bool]:
    snapshot = _snapshot(payload)
    plan = preview_plan(snapshot)
    _apply_normalized_handoff(snapshot, plan)
    digest = _payload_hash(snapshot)
    path = Path(store_path)
    with _STORE_LOCK:
        store = _read_store(path)
        existing = _duplicate_review(store, digest)
        if existing:
            return _public_review(existing), True

    meta_check = _run_meta_check(snapshot, meta_preview_func)

    with _STORE_LOCK:
        store = _read_store(path)
        existing = _duplicate_review(store, digest)
        if existing:
            return _public_review(existing), True
        created_at = _now()
        review = {
            "id": uuid.uuid4().hex,
            "status": "PENDING_REVIEW",
            "payload_hash": digest,
            "plan_name": plan.get("plan_name", ""),
            "submitted_by": str(payload.get("submitted_by") or "Content").strip()[:100] or "Content",
            "source": _clean_review_source(payload),
            "submitted_at": created_at,
            "updated_at": created_at,
            "reviewed_at": None,
            "reviewed_by": None,
            "reviewer_note": "",
            "summary": {
                **plan["summary"],
                "campaigns_count": len({
                    ("existing", flow.get("meta_campaign_id"))
                    if flow.get("campaign_mode") == "existing"
                    else ("new", flow["campaign_code"])
                    for flow in plan["flows"]
                }),
                "adsets_count": len(plan["flows"]),
                "ads_count": len(plan["items"]),
                "pages": list(
                    {
                        str(entry.get("page_id") or entry.get("page_name")): {
                            "page_id": str(entry.get("page_id") or ""),
                            "page_name": str(entry.get("page_name") or ""),
                        }
                        for entry in (snapshot.get("link_metadata") or {}).values()
                        if isinstance(entry, dict)
                        and str(entry.get("page_id") or entry.get("page_name") or "")
                    }.values()
                ),
            },
            "payload": snapshot,
            "tree": _build_tree(plan, snapshot.get("link_metadata")),
            "meta_check": meta_check,
            "meta_result": None,
        }
        store["reviews"].insert(0, review)
        _write_store(path, store)
        return _public_review(review), False


def list_reviews(store_path: Path = DEFAULT_REVIEW_STORE_PATH) -> list[dict[str, Any]]:
    with _STORE_LOCK:
        store = _read_store(Path(store_path))
        return [_public_review(item, include_payload=False) for item in store["reviews"]]


def get_review(review_id: str, store_path: Path = DEFAULT_REVIEW_STORE_PATH) -> dict[str, Any]:
    with _STORE_LOCK:
        return _public_review(_find(_read_store(Path(store_path)), review_id))


def delete_review(
    review_id: str,
    store_path: Path = DEFAULT_REVIEW_STORE_PATH,
) -> dict[str, Any]:
    """Delete only the local review snapshot; never touch any Meta asset."""
    path = Path(store_path)
    with _STORE_LOCK:
        store = _read_store(path)
        review = _find(store, review_id)
        if review.get("status") == "PUBLISHING":
            raise ReviewValidationError("Không thể xóa kế hoạch khi đang tạo tài sản trên Meta.")
        store["reviews"].remove(review)
        _write_store(path, store)
        return _public_review(review)


def decide_review(
    review_id: str,
    decision: str,
    reviewer: str,
    note: str = "",
    store_path: Path = DEFAULT_REVIEW_STORE_PATH,
) -> dict[str, Any]:
    if decision not in {"APPROVED", "REJECTED"}:
        raise ReviewValidationError("Quyết định duyệt không hợp lệ.")
    clean_note = str(note or "").strip()[:1000]
    if decision == "REJECTED" and not clean_note:
        raise ReviewValidationError("Cần nhập lý do từ chối.")
    path = Path(store_path)
    with _STORE_LOCK:
        store = _read_store(path)
        review = _find(store, review_id)
        if review["status"] != "PENDING_REVIEW":
            raise ReviewValidationError("Chỉ kế hoạch đang chờ duyệt mới có thể duyệt hoặc từ chối.")
        timestamp = _now()
        review.update(
            {
                "status": decision,
                "reviewed_at": timestamp,
                "reviewed_by": str(reviewer or "IT/Ads Operator").strip()[:100] or "IT/Ads Operator",
                "reviewer_note": clean_note,
                "updated_at": timestamp,
            }
        )
        _write_store(path, store)
        return _public_review(review)


def publish_review(
    review_id: str,
    publish_func: Callable[[dict[str, Any]], dict[str, Any]],
    store_path: Path = DEFAULT_REVIEW_STORE_PATH,
) -> dict[str, Any]:
    path = Path(store_path)
    with _STORE_LOCK:
        store = _read_store(path)
        review = _find(store, review_id)
        if review["status"] == "META_CREATED":
            return _public_review(review)
        previous_status = review["status"]
        if previous_status not in {"APPROVED", "META_PARTIAL"}:
            raise ReviewValidationError("Kế hoạch phải được duyệt trước khi tạo trên Meta.")
        review["status"] = "PUBLISHING"
        review["updated_at"] = _now()
        payload = deepcopy(review["payload"])
        _write_store(path, store)
    try:
        result = publish_func(payload)
    except Exception as exc:
        with _STORE_LOCK:
            store = _read_store(path)
            review = _find(store, review_id)
            if review["status"] == "PUBLISHING":
                review["status"] = previous_status
                review["updated_at"] = _now()
                _write_store(path, store)
            review_snapshot = _public_review(review)
        try:
            record_meta_publish_exception(review_snapshot, exc, store_path=path.with_name("ops_insight_ledger.json"))
        except Exception:
            pass
        raise
    with _STORE_LOCK:
        store = _read_store(path)
        review = _find(store, review_id)
        final_status = "META_PARTIAL" if int(result.get("failed") or 0) > 0 else "META_CREATED"
        review.update(
            {
                "status": final_status,
                "meta_result": deepcopy(result),
                "published_at": _now(),
                "updated_at": _now(),
            }
        )
        _write_store(path, store)
        review_snapshot = _public_review(review)
    if int(result.get("failed") or 0) > 0:
        try:
            record_meta_publish_result(review_snapshot, result, store_path=path.with_name("ops_insight_ledger.json"))
        except Exception:
            pass
    return review_snapshot
