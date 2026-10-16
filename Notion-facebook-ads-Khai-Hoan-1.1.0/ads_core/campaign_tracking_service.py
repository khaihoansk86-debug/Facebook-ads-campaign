from __future__ import annotations

import json
import os
import threading
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import urlencode

from .meta_service import MetaApiError, MetaClient, MetaConfig
from .notion_api import notion_request, property_payload, property_value
from .review_service import get_review, list_reviews
from .settings import NOTION_DATA_SOURCE_VERSION, NOTION_VERSION


NotionRequest = Callable[..., dict[str, Any]]


DEFAULT_CAMPAIGN_TRACKING_STORE_PATH = (
    Path(__file__).resolve().parent.parent / ".web_state" / "campaign_work_items.json"
)
_REGISTRY_LOCK = threading.RLock()


CAMPAIGN_OBJECTIVES = {
    "AWARENESS_BASE": "OUTCOME_AWARENESS",
    "ENG_BASE": "OUTCOME_ENGAGEMENT",
    "TRAFFIC_BASE": "OUTCOME_TRAFFIC",
    "LEADS_BASE": "OUTCOME_LEADS",
    "SALES_BASE": "OUTCOME_SALES",
}


class CampaignTrackingValidationError(ValueError):
    pass


META_STATUS_LABELS = {
    "ACTIVE": "Đang chạy",
    "PAUSED": "Tạm dừng",
}

META_EFFECTIVE_STATUS_DETAILS = {
    "ACTIVE": "Đang phân phối",
    "PAUSED": "Đã tạm dừng",
    "WITH_ISSUES": "Có vấn đề trên Meta",
    "IN_PROCESS": "Meta đang xử lý",
    "PENDING_REVIEW": "Đang chờ Meta xét duyệt",
}

CAMPAIGN_PERFORMANCE_DATE_PRESETS = {
    "today",
    "yesterday",
    "last_7d",
    "last_14d",
    "last_30d",
    "this_month",
    "last_month",
    "maximum",
}

ACCOUNT_ANALYSIS_CAMPAIGN_STATUSES = {"ACTIVE", "ALL"}

PERFORMANCE_ACTION_LABELS = {
    "KEEP_RUNNING": "Tiếp tục theo dõi",
    "REVIEW_PAUSE": "Xem xét tạm dừng",
    "CHECK_DELIVERY": "Kiểm tra phân phối",
    "CHECK_REOPEN": "Xem xét mở lại",
    "REFRESH_CREATIVE": "Thử nội dung mới",
    "INSUFFICIENT_DATA": "Chưa đủ dữ liệu",
}

_RESULT_ACTION_PRIORITY = (
    "onsite_conversion.messaging_conversation_started_7d",
    "lead",
    "post_engagement",
    "link_click",
)

_LEAD_ACTION_PRIORITY = (
    "lead",
    "onsite_conversion.lead_grouped",
    "onsite_conversion.lead",
    "onsite_web_lead",
    "offsite_conversion.fb_pixel_lead",
    "onsite_conversion.messaging_user_depth_2_message_send",
)

_RESULT_ACTION_LABELS = {
    "onsite_conversion.messaging_conversation_started_7d": "Cuộc trò chuyện",
    "lead": "Khách hàng tiềm năng",
    "onsite_conversion.lead_grouped": "Khách hàng tiềm năng",
    "onsite_conversion.lead": "Khách hàng tiềm năng",
    "onsite_web_lead": "Khách hàng tiềm năng",
    "offsite_conversion.fb_pixel_lead": "Khách hàng tiềm năng",
    "onsite_conversion.messaging_user_depth_2_message_send": "Khách hàng tiềm năng qua tin nhắn",
    "post_engagement": "Lượt tương tác",
    "link_click": "Lượt nhấp link",
}

_INSIGHT_METRIC_FIELDS = (
    "spend,impressions,reach,frequency,clicks,inline_link_clicks,ctr,cpc,cpm,cpp,"
    "actions,cost_per_action_type"
)

WORK_STATUS_LABELS = {
    "NEW": "Có việc mới",
    "TRACKING": "Đang thực hiện",
    "DONE": "Đã xong",
}

NOTION_MACHINE_FIELDS = {
    "Campaign ID Meta": "id",
    "Mở phiếu": "tool_url",
}

LEGACY_NOTION_FIELDS = {
    "Mã công việc",
    "Flow",
    "Số nhóm quảng cáo",
    "Số quảng cáo",
    "Đặc điểm",
    "Tầng phễu",
    "Page",
    "Nguồn nội dung",
    "Campaign ID",
    "Trạng thái Meta",
    "Mục tiêu",
    "Tài khoản quảng cáo",
    "Phiếu liên quan",
    "Mở trong tool",
    "Mở Ads Manager",
    "Cập nhật Meta",
    "Đồng bộ lúc",
    "Chi tiêu",
    "Kết quả chính",
    "Lỗi Meta",
    "Trạng thái công việc",
    "Ghi chú",
}

CAMPAIGN_SUMMARY_HEADERS = (
    "Campaign",
    "Số quảng cáo",
    "Đặc điểm",
    "Page",
    "Trạng thái",
    "Mở kế hoạch",
)


def campaign_tracking_database_schema() -> dict[str, dict[str, Any]]:
    """Return the compact human dispatch schema; details stay inside the tool."""
    return {
        "Campaign": {"title": {}},
        "Ads thủ": {"people": {}},
        "Campaign ID Meta": {"rich_text": {}},
        "Mở phiếu": {"url": {}},
    }


def campaign_tracking_store_path() -> Path:
    configured = os.environ.get("CAMPAIGN_TRACKING_STORE", "").strip()
    return Path(configured).resolve() if configured else DEFAULT_CAMPAIGN_TRACKING_STORE_PATH


def _empty_registry() -> dict[str, Any]:
    return {"version": 1, "work_items": [], "outbox": [], "deleted_work_item_keys": []}


def _read_registry(path: Path) -> dict[str, Any]:
    if not path.exists():
        return _empty_registry()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CampaignTrackingValidationError("Không thể đọc sổ liên kết Campaign nội bộ.") from exc
    if data.get("version") != 1 or not isinstance(data.get("work_items"), list) or not isinstance(data.get("outbox"), list):
        raise CampaignTrackingValidationError("Sổ liên kết Campaign nội bộ không đúng định dạng.")
    return data


def _write_registry(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def _registry_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _funnel_stage_for_adset(adset_code: str) -> str:
    try:
        from .planner_service import public_catalog

        adset = next(
            (item for item in public_catalog().get("adsets", []) if item.get("code") == adset_code),
            None,
        )
        value = str((adset or {}).get("funnelStage") or "unknown")
        return value if value in {"cold", "warm", "hot"} else "unknown"
    except Exception:
        return "unknown"


def _stage_label(value: str) -> str:
    return {
        "cold": "Phễu lớn",
        "warm": "Phễu giữa",
        "hot": "Phễu cuối",
    }.get(value, "Chưa phân tầng")


def _page_label(pages: Iterable[dict[str, Any]]) -> str:
    labels: list[str] = []
    for page in pages:
        if not isinstance(page, dict):
            continue
        label = str(page.get("page_name") or page.get("page_id") or "").strip()
        if label and label not in labels:
            labels.append(label)
    return ", ".join(labels)


def _enqueue_work_item(store: dict[str, Any], key: str, now: str) -> None:
    existing = next(
        (item for item in store["outbox"] if item.get("work_item_key") == key and item.get("status") == "PENDING"),
        None,
    )
    if existing:
        existing["updated_at"] = now
        return
    store["outbox"].append(
        {
            "id": uuid.uuid4().hex,
            "work_item_key": key,
            "status": "PENDING",
            "attempts": 0,
            "last_error": "",
            "created_at": now,
            "updated_at": now,
        }
    )


def register_review_work_items(
    review: dict[str, Any],
    store_path: Path | None = None,
) -> dict[str, Any]:
    """Create one durable operational row per review flow without calling Meta or Notion."""
    review_id = str(review.get("id") or "").strip()
    if not review_id:
        raise CampaignTrackingValidationError("Phiếu bàn giao thiếu mã review.")
    path = Path(store_path or campaign_tracking_store_path())
    now = _registry_now()
    created = 0
    existing_count = 0
    dismissed_count = 0
    with _REGISTRY_LOCK:
        store = _read_registry(path)
        existing_by_key = {str(item.get("key") or ""): item for item in store["work_items"]}
        deleted_keys = {
            str(key or "").strip()
            for key in (store.get("deleted_work_item_keys") or [])
            if str(key or "").strip()
        }
        for campaign in review.get("tree") or []:
            if not isinstance(campaign, dict):
                continue
            for adset in campaign.get("adsets") or []:
                if not isinstance(adset, dict):
                    continue
                position = int(adset.get("position") or 0)
                if position <= 0:
                    continue
                key = f"{review_id}:{position}"
                if key in deleted_keys:
                    dismissed_count += 1
                    continue
                if key in existing_by_key:
                    existing_count += 1
                    continue
                pages = [deepcopy(page) for page in (adset.get("pages") or []) if isinstance(page, dict)]
                source_urls: list[str] = []
                source_types: list[str] = []
                for ad in adset.get("ads") or []:
                    if not isinstance(ad, dict):
                        continue
                    url = str(ad.get("link") or "").strip()
                    source_type = str(ad.get("source_type") or "").strip()
                    if url and url not in source_urls:
                        source_urls.append(url)
                    if source_type and source_type not in source_types:
                        source_types.append(source_type)
                stage = _funnel_stage_for_adset(str(adset.get("code") or ""))
                item = {
                    "key": key,
                    "review_id": review_id,
                    "flow_position": position,
                    "flow_label": f"Flow {position}",
                    "campaign_code": str(campaign.get("code") or ""),
                    "campaign_brief_name": str(campaign.get("name") or ""),
                    "adset_code": str(adset.get("code") or ""),
                    "adset_name": str(adset.get("name") or ""),
                    "conversion_location": str(adset.get("conversion_location") or ""),
                    "performance_goal": str(adset.get("performance_goal") or ""),
                    "ads_count": len([ad for ad in (adset.get("ads") or []) if isinstance(ad, dict)]),
                    "funnel_stage": stage,
                    "funnel_stage_label": _stage_label(stage),
                    "pages": pages,
                    "page_label": _page_label(pages),
                    "source_types": source_types,
                    "source_urls": source_urls,
                    "source_url": source_urls[0] if source_urls else "",
                    "work_status": "NEW",
                    "meta_campaign_id": "",
                    "meta_campaign_name": "",
                    "meta_status": "UNLINKED",
                    "meta_status_label": "Chưa gắn Campaign",
                    "effective_status": "",
                    "objective": "",
                    "account_id": "",
                    "ads_manager_url": "",
                    "meta_page_ids": [],
                    "warnings": [],
                    "spend": None,
                    "result_summary": "",
                    "meta_error": "",
                    "notion_page_id": "",
                    "notion_url": "",
                    "notion_sync_status": "PENDING",
                    "notion_sync_error": "",
                    "notion_assignee_id": "",
                    "notion_assignee_name": "",
                    "notion_notified_assignee_id": "",
                    "created_at": str(review.get("submitted_at") or now),
                    "updated_at": now,
                    "last_meta_sync_at": "",
                }
                store["work_items"].append(item)
                existing_by_key[key] = item
                _enqueue_work_item(store, key, now)
                created += 1
        _write_registry(path, store)
        rows = [deepcopy(item) for item in store["work_items"] if item.get("review_id") == review_id]
        outbox_pending = sum(1 for item in store["outbox"] if item.get("status") == "PENDING")
    return {
        "created": created,
        "existing": existing_count,
        "dismissed": dismissed_count,
        "work_items": rows,
        "outbox_pending": outbox_pending,
    }


def list_campaign_work_items(
    store_path: Path | None = None,
    *,
    review_id: str = "",
) -> dict[str, Any]:
    path = Path(store_path or campaign_tracking_store_path())
    with _REGISTRY_LOCK:
        store = _read_registry(path)
        rows = [deepcopy(item) for item in store["work_items"]]
        pending = {
            str(item.get("work_item_key") or "")
            for item in store["outbox"]
            if item.get("status") == "PENDING"
        }
    clean_review_id = str(review_id or "").strip()
    if clean_review_id:
        rows = [item for item in rows if item.get("review_id") == clean_review_id]
    rows.sort(
        key=lambda item: (str(item.get("created_at") or ""), int(item.get("flow_position") or 0)),
        reverse=True,
    )
    return {
        "summary": {
            "total": len(rows),
            "awaiting_campaign": sum(1 for item in rows if not item.get("meta_campaign_id")),
            "linked": sum(1 for item in rows if item.get("meta_campaign_id")),
            "running": sum(1 for item in rows if item.get("meta_status") == "ACTIVE"),
            "completed": sum(1 for item in rows if item.get("work_status") == "DONE"),
            "with_warnings": sum(1 for item in rows if item.get("warnings") or item.get("meta_error")),
            "notion_pending": sum(1 for item in rows if item.get("key") in pending),
        },
        "work_items": rows,
    }


def delete_campaign_work_item(
    work_item_key: str,
    store_path: Path | None = None,
) -> dict[str, Any]:
    """Delete one local, unlinked work item without touching Meta or its review snapshot."""
    key = str(work_item_key or "").strip()
    if not key:
        raise CampaignTrackingValidationError("Thiếu mã phiếu nháp cần xóa.")
    path = Path(store_path or campaign_tracking_store_path())
    with _REGISTRY_LOCK:
        store = _read_registry(path)
        item = next((row for row in store["work_items"] if row.get("key") == key), None)
        if item is None:
            raise CampaignTrackingValidationError("Không tìm thấy phiếu nháp cần xóa.")
        if str(item.get("meta_campaign_id") or "").strip():
            raise CampaignTrackingValidationError(
                "Phiếu đã gắn Campaign Meta nên không thể xóa khỏi sổ theo dõi."
            )
        store["work_items"].remove(item)
        store["outbox"] = [
            row for row in store["outbox"] if row.get("work_item_key") != key
        ]
        deleted_keys = [
            str(value or "").strip()
            for value in (store.get("deleted_work_item_keys") or [])
            if str(value or "").strip()
        ]
        if key not in deleted_keys:
            deleted_keys.append(key)
        store["deleted_work_item_keys"] = deleted_keys
        _write_registry(path, store)
    return {"work_item": deepcopy(item)}


def queue_work_item_notion_sync(
    work_item_key: str,
    store_path: Path | None = None,
    *,
    notion_user_id: str = "",
    request_func: NotionRequest = notion_request,
) -> dict[str, Any]:
    """Queue one visible work item for an explicit Notion send or resend."""
    key = str(work_item_key or "").strip()
    if not key:
        raise CampaignTrackingValidationError("Thiếu mã flow cần gửi qua Notion.")
    assignee_id = str(notion_user_id or "").strip()
    assignee = None
    if assignee_id:
        assignee = next(
            (member for member in list_notion_members(request_func=request_func) if member["id"] == assignee_id),
            None,
        )
        if assignee is None:
            raise CampaignTrackingValidationError(
                "Ads thủ đã chọn không còn trong workspace Notion hoặc integration không nhìn thấy người này."
            )
    path = Path(store_path or campaign_tracking_store_path())
    now = _registry_now()
    with _REGISTRY_LOCK:
        store = _read_registry(path)
        item = next((row for row in store["work_items"] if row.get("key") == key), None)
        if item is None:
            raise CampaignTrackingValidationError("Không tìm thấy flow cần gửi qua Notion.")
        group_key = _notion_group_key(item)
        group_rows = [row for row in store["work_items"] if _notion_group_key(row) == group_key]
        for row in group_rows:
            if assignee:
                row["notion_assignee_id"] = assignee["id"]
                row["notion_assignee_name"] = assignee["name"]
            row["notion_sync_status"] = "PENDING"
            row["notion_sync_error"] = ""
            row["updated_at"] = now
            _enqueue_work_item(store, str(row.get("key") or key), now)
        _write_registry(path, store)
        result = deepcopy(item)
    return {"work_item": result}


def queue_all_work_items_notion_sync(
    store_path: Path | None = None,
) -> dict[str, int]:
    """Requeue every work item after moving campaign tracking to a new Notion source."""
    path = Path(store_path or campaign_tracking_store_path())
    now = _registry_now()
    with _REGISTRY_LOCK:
        store = _read_registry(path)
        queued = 0
        for item in store["work_items"]:
            key = str(item.get("key") or "").strip()
            if not key:
                continue
            item["notion_sync_status"] = "PENDING"
            item["notion_sync_error"] = ""
            item["updated_at"] = now
            _enqueue_work_item(store, key, now)
            queued += 1
        _write_registry(path, store)
    return {"queued": queued}


def update_work_item_status(
    work_item_key: str,
    status: str,
    store_path: Path | None = None,
) -> dict[str, Any]:
    """Update the human workflow state and queue the matching Notion Campaign row."""
    key = str(work_item_key or "").strip()
    clean_status = str(status or "").strip().upper()
    if clean_status not in WORK_STATUS_LABELS:
        raise CampaignTrackingValidationError("Trạng thái công việc không hợp lệ.")
    path = Path(store_path or campaign_tracking_store_path())
    now = _registry_now()
    with _REGISTRY_LOCK:
        store = _read_registry(path)
        item = next((row for row in store["work_items"] if row.get("key") == key), None)
        if item is None:
            raise CampaignTrackingValidationError("Không tìm thấy flow cần cập nhật trạng thái.")
        if clean_status == "DONE" and not item.get("meta_campaign_id"):
            raise CampaignTrackingValidationError(
                "Hãy gắn Campaign Meta trước khi đánh dấu đã thực hiện xong."
            )
        item["work_status"] = clean_status
        item["notion_sync_status"] = "PENDING"
        item["notion_sync_error"] = ""
        item["updated_at"] = now
        _enqueue_work_item(store, key, now)
        _write_registry(path, store)
        result = deepcopy(item)
    return {"work_item": result}


def _campaign_page_ids(payload: dict[str, Any]) -> list[str]:
    result: list[str] = []
    for ad in payload.get("data") or []:
        if not isinstance(ad, dict):
            continue
        creative = ad.get("creative") or {}
        actor_id = str(creative.get("actor_id") or "").strip()
        story_id = str(creative.get("object_story_id") or "").strip()
        page_id = actor_id or (story_id.split("_", 1)[0] if "_" in story_id else "")
        if page_id and page_id not in result:
            result.append(page_id)
    return result


def _insight_summary(campaign: dict[str, Any]) -> tuple[float | None, str]:
    insights = campaign.get("insights") or {}
    rows = insights.get("data") or [] if isinstance(insights, dict) else []
    row = rows[0] if rows and isinstance(rows[0], dict) else {}
    spend_value = row.get("spend")
    try:
        spend = float(spend_value) if spend_value not in (None, "") else None
    except (TypeError, ValueError):
        spend = None
    actions = {
        str(item.get("action_type") or ""): item.get("value")
        for item in (row.get("actions") or [])
        if isinstance(item, dict)
    }
    preferred = [
        ("onsite_conversion.messaging_conversation_started_7d", "Cuộc trò chuyện"),
        ("lead", "Khách hàng tiềm năng"),
        ("post_engagement", "Lượt tương tác"),
        ("link_click", "Lượt nhấp link"),
    ]
    for key, label in preferred:
        if key in actions:
            return spend, f"{label}: {actions[key]}"
    if row.get("clicks") not in (None, ""):
        return spend, f"Lượt nhấp: {row['clicks']}"
    if row.get("reach") not in (None, ""):
        return spend, f"Tiếp cận: {row['reach']}"
    return spend, ""


def inspect_meta_campaign(
    config: MetaConfig,
    campaign_id: str,
    *,
    client: MetaClient | None = None,
) -> dict[str, Any]:
    """Inspect one Campaign and its Page binding using GET requests only."""
    clean_id = str(campaign_id or "").strip()
    if not clean_id.isdigit():
        raise CampaignTrackingValidationError("Campaign ID phải chỉ gồm chữ số.")
    config.validate()
    api = client or MetaClient(config)
    campaign = api.get(
        clean_id,
        fields=(
            "id,name,account_id,status,effective_status,objective,buying_type,updated_time,"
            "insights.date_preset(maximum){spend,impressions,reach,clicks,actions}"
        ),
    )
    ads = api.get(
        f"{clean_id}/ads",
        fields="id,name,creative{id,actor_id,object_story_id}",
        limit=100,
    )
    spend, result_summary = _insight_summary(campaign)
    account_id = str(campaign.get("account_id") or "").strip()
    return {
        "id": str(campaign.get("id") or clean_id),
        "name": str(campaign.get("name") or "").strip(),
        "account_id": f"act_{account_id.removeprefix('act_')}" if account_id else "",
        "status": str(campaign.get("status") or "").upper(),
        "effective_status": str(campaign.get("effective_status") or campaign.get("status") or "").upper(),
        "objective": str(campaign.get("objective") or "").upper(),
        "buying_type": str(campaign.get("buying_type") or ""),
        "updated_time": str(campaign.get("updated_time") or ""),
        "page_ids": _campaign_page_ids(ads),
        "spend": spend,
        "result_summary": result_summary,
    }


def _attachment_warnings(
    item: dict[str, Any],
    campaign: dict[str, Any],
    config: MetaConfig,
) -> list[dict[str, str]]:
    warnings: list[dict[str, str]] = []
    expected_account = str(config.ad_account_id or "").removeprefix("act_")
    actual_account = str(campaign.get("account_id") or "").removeprefix("act_")
    if expected_account and actual_account and expected_account != actual_account:
        warnings.append({
            "code": "META_ACCOUNT_MISMATCH",
            "severity": "high",
            "message": f"Campaign thuộc tài khoản {actual_account}, khác tài khoản Planner {expected_account}.",
        })
    expected_objective = CAMPAIGN_OBJECTIVES.get(str(item.get("campaign_code") or ""), "")
    actual_objective = str(campaign.get("objective") or "")
    if expected_objective and actual_objective and expected_objective != actual_objective:
        warnings.append({
            "code": "META_OBJECTIVE_MISMATCH",
            "severity": "medium",
            "message": f"Mục tiêu Meta là {actual_objective}, brief dự kiến {expected_objective}.",
        })
    expected_pages = {
        str(page.get("page_id") or "").strip()
        for page in item.get("pages") or []
        if isinstance(page, dict) and page.get("page_id")
    }
    actual_pages = set(campaign.get("page_ids") or [])
    if expected_pages and actual_pages and not expected_pages.intersection(actual_pages):
        warnings.append({
            "code": "META_PAGE_MISMATCH",
            "severity": "high",
            "message": (
                f"Campaign đang dùng Page {', '.join(sorted(actual_pages))}, "
                f"khác Page trên phiếu {', '.join(sorted(expected_pages))}."
            ),
        })
    elif expected_pages and not actual_pages:
        warnings.append({
            "code": "META_PAGE_NOT_VERIFIABLE",
            "severity": "low",
            "message": "Campaign chưa có Ads hoặc Meta chưa trả Page; Ads thủ cần đối chiếu Page khi hoàn thiện Ads.",
        })
    return warnings


def attach_meta_campaign(
    work_item_key: str,
    campaign_id: str,
    config: MetaConfig,
    *,
    store_path: Path | None = None,
    client: MetaClient | None = None,
) -> dict[str, Any]:
    """Attach a human-created Meta Campaign after GET-only account/Page/objective checks."""
    path = Path(store_path or campaign_tracking_store_path())
    inspected = inspect_meta_campaign(config, campaign_id, client=client)
    now = _registry_now()
    with _REGISTRY_LOCK:
        store = _read_registry(path)
        item = next((row for row in store["work_items"] if row.get("key") == work_item_key), None)
        if item is None:
            raise CampaignTrackingValidationError("Không tìm thấy flow cần gắn Campaign.")
        warnings = _attachment_warnings(item, inspected, config)
        status = str(inspected.get("status") or inspected.get("effective_status") or "UNKNOWN")
        item.update(
            {
                "meta_campaign_id": inspected["id"],
                "meta_campaign_name": inspected["name"],
                "meta_status": status,
                "meta_status_label": META_STATUS_LABELS.get(status, inspected.get("effective_status") or status),
                "effective_status": inspected.get("effective_status") or "",
                "objective": inspected.get("objective") or "",
                "account_id": inspected.get("account_id") or "",
                "ads_manager_url": _ads_manager_url(inspected.get("account_id") or config.ad_account_id, inspected["id"]),
                "meta_page_ids": inspected.get("page_ids") or [],
                "warnings": warnings,
                "spend": inspected.get("spend"),
                "result_summary": inspected.get("result_summary") or "",
                "meta_error": "",
                "work_status": "TRACKING",
                "notion_sync_status": "PENDING",
                "notion_sync_error": "",
                "last_meta_sync_at": now,
                "updated_at": now,
            }
        )
        _enqueue_work_item(store, work_item_key, now)
        _write_registry(path, store)
        result = deepcopy(item)
    return {"work_item": result, "warnings": deepcopy(result.get("warnings") or [])}


def resolve_notion_parent_page_id(
    candidate_id: str,
    *,
    request_func: NotionRequest = notion_request,
) -> str:
    """Accept a page ID, or resolve the parent page of an existing database ID."""
    source_id = str(candidate_id or "").strip()
    if not source_id:
        raise CampaignTrackingValidationError(
            "Thiếu PARENT_PAGE_ID để tạo database Quản lý Campaign."
        )
    try:
        page = request_func(
            "GET", f"/pages/{source_id}", notion_version=NOTION_VERSION
        )
        if str(page.get("object") or "page") == "page":
            return source_id
    except RuntimeError:
        pass
    try:
        database = request_func(
            "GET", f"/databases/{source_id}", notion_version=NOTION_VERSION
        )
    except RuntimeError as exc:
        raise CampaignTrackingValidationError(
            "PARENT_PAGE_ID không phải Page/Database Notion mà integration được quyền đọc."
        ) from exc
    parent = database.get("parent") or {}
    parent_page_id = str(parent.get("page_id") or "").strip()
    if parent.get("type") != "page_id" or not parent_page_id:
        raise CampaignTrackingValidationError(
            "Database Notion hiện tại không nằm trong một Page; hãy cung cấp Page ID đã share cho integration."
        )
    return parent_page_id


def create_campaign_tracking_database(
    parent_page_id: str,
    *,
    request_func: NotionRequest = notion_request,
    inline: bool = False,
    title: str = "Quản lý Campaign",
) -> dict[str, str]:
    """Create the dedicated operational register under an approved Notion page."""
    parent_id = str(parent_page_id or "").strip()
    if not parent_id:
        raise CampaignTrackingValidationError(
            "Thiếu PARENT_PAGE_ID để tạo database Quản lý Campaign."
        )
    result = request_func(
        "POST",
        "/databases",
        {
            "parent": {"type": "page_id", "page_id": parent_id},
            "is_inline": bool(inline),
            "title": [
                {"type": "text", "text": {"content": str(title or "Quản lý Campaign")[:200]}}
            ],
            "properties": campaign_tracking_database_schema(),
        },
        notion_version=NOTION_VERSION,
    )
    database_id = str(result.get("id") or "").strip()
    data_sources = result.get("data_sources") or []
    data_source_id = next(
        (
            str(item.get("id") or "").strip()
            for item in data_sources
            if isinstance(item, dict) and item.get("id")
        ),
        "",
    )
    if not database_id:
        raise CampaignTrackingValidationError(
            "Notion đã nhận yêu cầu nhưng không trả Database ID."
        )
    return {
        "database_id": database_id,
        "data_source_id": data_source_id,
        "url": str(result.get("url") or "").strip(),
    }


def create_campaign_tracking_summary_page(
    parent_page_id: str,
    *,
    request_func: NotionRequest = notion_request,
) -> dict[str, str]:
    """Create the single human-facing Campaign summary page."""
    parent_id = str(parent_page_id or "").strip()
    if not parent_id:
        raise CampaignTrackingValidationError(
            "Thiếu PARENT_PAGE_ID để tạo trang Tổng hợp Campaign Ads."
        )
    result = request_func(
        "POST",
        "/pages",
        {
            "parent": {"type": "page_id", "page_id": parent_id},
            "properties": {
                "title": {
                    "type": "title",
                    "title": [{"type": "text", "text": {"content": "Tổng hợp Campaign Ads"}}],
                }
            },
            "children": [
                {
                    "object": "block",
                    "type": "paragraph",
                    "paragraph": {
                        "rich_text": [{
                            "type": "text",
                            "text": {
                                "content": "Bảng bên dưới được đồng bộ từ Khải Hoàn Ads. Mở phiếu trong tool để xem chi tiết và triển khai."
                            },
                        }]
                    },
                }
            ],
        },
        notion_version=NOTION_VERSION,
    )
    page_id = str(result.get("id") or "").strip()
    if not page_id:
        raise CampaignTrackingValidationError(
            "Notion đã nhận yêu cầu nhưng không trả Page ID của trang tổng hợp."
        )
    return {"page_id": page_id, "url": str(result.get("url") or "").strip()}


def campaign_notion_config() -> dict[str, Any]:
    """Return safe campaign-sync settings without exposing the Notion token."""
    summary_page_id = os.environ.get("NOTION_CAMPAIGN_SUMMARY_PAGE_ID", "").strip()
    data_source_id = os.environ.get("NOTION_CAMPAIGN_DATA_SOURCE_ID", "").strip()
    database_id = os.environ.get("NOTION_CAMPAIGN_DATABASE_ID", "").strip()
    source_id = data_source_id or database_id or summary_page_id
    return {
        "configured": bool(os.environ.get("NOTION_TOKEN", "").strip() and source_id),
        "source_id": source_id,
        "source_kind": (
            "data_source"
            if data_source_id
            else ("database" if database_id else "page")
        ),
        "tool_base_url": os.environ.get("PLANNER_PUBLIC_BASE_URL", "").strip().rstrip("/"),
        "summary_page_id": summary_page_id,
        "ads_operator_user_id": os.environ.get("NOTION_ADS_OPERATOR_USER_ID", "").strip(),
    }


def list_notion_members(
    *,
    request_func: NotionRequest = notion_request,
) -> list[dict[str, str]]:
    """List human workspace members visible to the configured Notion integration."""
    members: list[dict[str, str]] = []
    cursor = ""
    seen: set[str] = set()
    while True:
        query = {"page_size": 100}
        if cursor:
            query["start_cursor"] = cursor
        result = request_func(
            "GET",
            f"/users?{urlencode(query)}",
            notion_version=NOTION_VERSION,
        )
        for raw in result.get("results") or []:
            if not isinstance(raw, dict) or raw.get("type") != "person":
                continue
            member_id = str(raw.get("id") or "").strip()
            name = str(raw.get("name") or "").strip()
            if not member_id or not name or member_id in seen:
                continue
            seen.add(member_id)
            members.append(
                {
                    "id": member_id,
                    "name": name,
                    "avatar_url": str(raw.get("avatar_url") or "").strip(),
                }
            )
        cursor = str(result.get("next_cursor") or "").strip()
        if not result.get("has_more") or not cursor:
            break
    members.sort(key=lambda member: member["name"].casefold())
    return members


def _review_campaign_map(reviews: Iterable[dict[str, Any]]) -> dict[str, str]:
    result: dict[str, str] = {}
    for review in reviews:
        review_id = str(review.get("id") or "").strip()
        if not review_id:
            continue
        for flow in ((review.get("meta_result") or {}).get("objects") or {}).values():
            if not isinstance(flow, dict):
                continue
            campaign_id = str(flow.get("campaign_id") or "").strip()
            if campaign_id:
                result.setdefault(campaign_id, review_id)
        for flow in ((review.get("payload") or {}).get("flows") or []):
            if not isinstance(flow, dict):
                continue
            campaign_id = str(flow.get("meta_campaign_id") or "").strip()
            if campaign_id:
                result.setdefault(campaign_id, review_id)
    return result


def _tool_path(campaign_id: str, review_id: str) -> str:
    if review_id:
        return "/?" + urlencode({"view": "reviews", "review_id": review_id})
    return "/?" + urlencode({"view": "delivery", "campaign_id": campaign_id})


def _ads_manager_url(account_id: str, campaign_id: str) -> str:
    return "https://adsmanager.facebook.com/adsmanager/manage/campaigns?" + urlencode(
        {
            "act": account_id.removeprefix("act_"),
            "selected_campaign_ids": campaign_id,
        }
    )


def _get_trackable_campaigns(
    config: MetaConfig,
    client: MetaClient | None = None,
    *,
    max_campaigns: int = 1000,
) -> dict[str, Any]:
    """Read configured ACTIVE/PAUSED campaigns, including ACTIVE rows with issues."""
    config.validate()
    api = client or MetaClient(config)
    path = f"{config.ad_account_id}/campaigns"
    fields = "id,name,status,effective_status,objective,buying_type,updated_time"
    raw_campaigns: list[dict[str, Any]] = []
    after = ""
    seen_cursors: set[str] = set()
    has_next = False
    while len(raw_campaigns) < max_campaigns:
        params: dict[str, Any] = {
            "fields": fields,
            "limit": min(200, max_campaigns - len(raw_campaigns)),
        }
        if after:
            params["after"] = after
        page = api.get(path, **params)
        rows = page.get("data") or []
        if not isinstance(rows, list):
            raise MetaApiError("Meta trả về danh sách campaign không hợp lệ.")
        raw_campaigns.extend(item for item in rows if isinstance(item, dict))
        paging = page.get("paging") or {}
        cursor = str((paging.get("cursors") or {}).get("after") or "")
        has_next = bool(paging.get("next"))
        if not has_next or not cursor or cursor in seen_cursors:
            break
        seen_cursors.add(cursor)
        after = cursor
    return {
        "account_id": config.ad_account_id,
        "campaigns": raw_campaigns,
        "truncated": len(raw_campaigns) >= max_campaigns and has_next,
    }


def build_campaign_tracking_snapshot(
    config: MetaConfig,
    client: MetaClient | None = None,
    *,
    reviews: Iterable[dict[str, Any]] = (),
    tool_base_url: str = "",
) -> dict[str, Any]:
    """Read reusable Meta campaigns and project them into a human-readable register."""
    raw = _get_trackable_campaigns(config, client=client)
    account_id = str(raw.get("account_id") or config.ad_account_id)
    review_by_campaign = _review_campaign_map(reviews)
    base_url = str(tool_base_url or "").strip().rstrip("/")
    campaigns: list[dict[str, Any]] = []
    for item in raw.get("campaigns") or []:
        campaign_id = str(item.get("id") or "").strip()
        name = str(item.get("name") or "").strip()
        if not campaign_id or not name:
            continue
        configured_status = str(item.get("status") or "").upper()
        effective_status = str(item.get("effective_status") or configured_status).upper()
        if effective_status in {"ARCHIVED", "DELETED"}:
            continue
        is_running = configured_status == "ACTIVE" or (
            not configured_status and effective_status == "ACTIVE"
        )
        is_paused = configured_status == "PAUSED" or (
            not configured_status and effective_status == "PAUSED"
        )
        if not is_running and not is_paused:
            continue
        review_id = review_by_campaign.get(campaign_id, "")
        tool_path = _tool_path(campaign_id, review_id)
        campaigns.append(
            {
                "id": campaign_id,
                "name": name,
                "status": configured_status,
                "effective_status": effective_status,
                "meta_status_label": META_STATUS_LABELS["ACTIVE" if is_running else "PAUSED"],
                "status_detail": META_EFFECTIVE_STATUS_DETAILS.get(
                    effective_status, effective_status or "Không rõ trạng thái"
                ),
                "is_running": is_running,
                "objective": str(item.get("objective") or ""),
                "buying_type": str(item.get("buying_type") or ""),
                "updated_time": str(item.get("updated_time") or ""),
                "account_id": account_id,
                "review_id": review_id,
                "tool_path": tool_path,
                "tool_url": f"{base_url}{tool_path}" if base_url else "",
                "ads_manager_url": _ads_manager_url(account_id, campaign_id),
            }
        )
    campaigns.sort(key=lambda item: (not item["is_running"], item["name"].casefold()))
    running = sum(1 for item in campaigns if item["is_running"])
    observed_statuses: dict[str, int] = {}
    for item in raw.get("campaigns") or []:
        configured = str(item.get("status") or "UNKNOWN").upper()
        effective = str(item.get("effective_status") or configured).upper()
        key = f"{configured}/{effective}"
        observed_statuses[key] = observed_statuses.get(key, 0) + 1
    return {
        "account_id": account_id,
        "summary": {
            "total": len(campaigns),
            "running": running,
            "paused": len(campaigns) - running,
            "observed": len(raw.get("campaigns") or []),
            "ignored": max(0, len(raw.get("campaigns") or []) - len(campaigns)),
        },
        "campaigns": campaigns,
        "truncated": bool(raw.get("truncated")),
        "observed_statuses": observed_statuses,
    }


def get_campaign_tracking(
    config: MetaConfig,
    review_store_path: Path,
    *,
    client: MetaClient | None = None,
    review_lister: Callable[[Path], list[dict[str, Any]]] = list_reviews,
    review_reader: Callable[[str, Path], dict[str, Any]] = get_review,
    tool_base_url: str | None = None,
) -> dict[str, Any]:
    """Read Meta campaigns and attach any matching work-order deep links."""
    summaries = review_lister(review_store_path)
    reviews = [
        review_reader(str(item.get("id") or ""), review_store_path)
        for item in summaries
        if item.get("id")
    ]
    base_url = (
        campaign_notion_config()["tool_base_url"]
        if tool_base_url is None
        else str(tool_base_url).strip().rstrip("/")
    )
    return build_campaign_tracking_snapshot(
        config,
        client=client,
        reviews=reviews,
        tool_base_url=base_url,
    )


def _meta_edge_rows(
    api: MetaClient,
    path: str,
    *,
    max_rows: int = 5000,
    **params: Any,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    after = ""
    seen: set[str] = set()
    while len(rows) < max_rows:
        request_params = {**params, "limit": min(500, max_rows - len(rows))}
        if after:
            request_params["after"] = after
        page = api.get(path, **request_params)
        data = page.get("data") or []
        if not isinstance(data, list):
            raise MetaApiError("Meta trả về dữ liệu phân tích Campaign không hợp lệ.")
        rows.extend(item for item in data if isinstance(item, dict))
        paging = page.get("paging") or {}
        cursor = str((paging.get("cursors") or {}).get("after") or "")
        if not paging.get("next") or not cursor or cursor in seen:
            break
        seen.add(cursor)
        after = cursor
    return rows


def _metric_number(value: Any) -> int | float | None:
    if value in (None, ""):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return int(number) if number.is_integer() else number


def _action_map(values: Any) -> dict[str, int | float]:
    result: dict[str, int | float] = {}
    for item in values or []:
        if not isinstance(item, dict):
            continue
        key = str(item.get("action_type") or "").strip()
        value = _metric_number(item.get("value"))
        if key and value is not None:
            result[key] = value
    return result


def _performance_row(item: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    text_fields = (
        "campaign_id",
        "campaign_name",
        "adset_id",
        "adset_name",
        "ad_id",
        "ad_name",
        "date_start",
        "date_stop",
        "age",
        "gender",
        "country",
        "region",
        "publisher_platform",
        "platform_position",
        "impression_device",
    )
    number_fields = (
        "spend",
        "impressions",
        "reach",
        "frequency",
        "clicks",
        "inline_link_clicks",
        "ctr",
        "cpc",
        "cpm",
        "cpp",
    )
    for key in text_fields:
        if item.get(key) not in (None, ""):
            result[key] = str(item[key])
    for key in number_fields:
        value = _metric_number(item.get(key))
        if value is not None:
            result[key] = value
    result["actions"] = _action_map(item.get("actions"))
    result["cost_per_action"] = _action_map(item.get("cost_per_action_type"))
    return result


def _insight_rows(
    api: MetaClient,
    campaign_id: str,
    *,
    date_preset: str,
    level: str = "campaign",
    id_fields: str = "campaign_id,campaign_name",
    breakdowns: list[str] | None = None,
    time_increment: int | None = None,
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {
        "fields": f"{id_fields},{_INSIGHT_METRIC_FIELDS}",
        "date_preset": date_preset,
        "level": level,
    }
    if breakdowns:
        params["breakdowns"] = breakdowns
    if time_increment:
        params["time_increment"] = time_increment
    return [
        _performance_row(item)
        for item in _meta_edge_rows(api, f"{campaign_id}/insights", **params)
    ]


def _primary_result_type(
    summary: dict[str, Any],
    campaign: dict[str, Any],
    adsets: list[dict[str, Any]],
) -> str:
    actions = summary.get("actions") if isinstance(summary.get("actions"), dict) else {}
    lead_optimized = (
        str(campaign.get("objective") or "").upper() == "OUTCOME_LEADS"
        or any(
            str(adset.get("optimization_goal") or "").upper() == "LEAD_GENERATION"
            for adset in adsets
        )
    )
    if lead_optimized:
        for action_type in _LEAD_ACTION_PRIORITY:
            if action_type in actions:
                return action_type
    for action_type in _RESULT_ACTION_PRIORITY:
        if action_type in actions:
            return action_type
    return str(next(iter(actions), ""))


def _primary_result(row: dict[str, Any], action_type: str) -> dict[str, Any]:
    actions = row.get("actions") if isinstance(row.get("actions"), dict) else {}
    costs = row.get("cost_per_action") if isinstance(row.get("cost_per_action"), dict) else {}
    return {
        "type": action_type,
        "label": _RESULT_ACTION_LABELS.get(action_type, action_type or "Kết quả"),
        "value": actions.get(action_type, 0) if action_type else None,
        "cost": costs.get(action_type) if action_type else None,
    }


def _normalize_primary_results(rows: list[dict[str, Any]], action_type: str) -> None:
    for row in rows:
        row["primary_result"] = _primary_result(row, action_type)


def _supporting_results(summary: dict[str, Any], primary_type: str) -> list[dict[str, Any]]:
    conversation_type = "onsite_conversion.messaging_conversation_started_7d"
    if primary_type == conversation_type:
        return []
    actions = summary.get("actions") if isinstance(summary.get("actions"), dict) else {}
    if conversation_type not in actions:
        return []
    costs = summary.get("cost_per_action") if isinstance(summary.get("cost_per_action"), dict) else {}
    return [{
        "type": conversation_type,
        "label": "Cuộc trò chuyện bắt đầu",
        "value": actions[conversation_type],
        "cost": costs.get(conversation_type),
    }]


def get_campaign_performance(
    config: MetaConfig,
    campaign_id: str,
    *,
    date_preset: str = "last_30d",
    client: MetaClient | None = None,
) -> dict[str, Any]:
    """Read one Campaign tree and analysis breakdowns using GET requests only."""
    clean_id = str(campaign_id or "").strip()
    if not clean_id.isdigit():
        raise CampaignTrackingValidationError("Campaign ID phải chỉ gồm chữ số.")
    clean_preset = str(date_preset or "last_30d").strip()
    if clean_preset not in CAMPAIGN_PERFORMANCE_DATE_PRESETS:
        raise CampaignTrackingValidationError("Không hỗ trợ khoảng thời gian phân tích đã chọn.")
    config.validate()
    api = client or MetaClient(config)
    expected_account = str(config.ad_account_id or "").removeprefix("act_")
    account_warning = ""
    try:
        account = api.get(
            str(config.ad_account_id or "") if str(config.ad_account_id or "").startswith("act_") else f"act_{expected_account}",
            fields="currency,timezone_name",
        )
    except MetaApiError as exc:
        account = {}
        account_warning = f"Không đọc được tiền tệ/múi giờ tài khoản: {exc}"
    raw_campaign = api.get(
        clean_id,
        fields="id,name,account_id,status,effective_status,objective,buying_type,updated_time",
    )
    actual_account = str(raw_campaign.get("account_id") or "").removeprefix("act_")
    if actual_account and expected_account and actual_account != expected_account:
        raise CampaignTrackingValidationError("Campaign không thuộc tài khoản quảng cáo đang cấu hình.")

    adsets = _meta_edge_rows(
        api,
        f"{clean_id}/adsets",
        fields=(
            "id,name,status,effective_status,optimization_goal,billing_event,"
            "daily_budget,lifetime_budget,start_time,end_time"
        ),
    )
    ads = _meta_edge_rows(
        api,
        f"{clean_id}/ads",
        fields="id,name,status,effective_status,adset_id,creative{id,object_story_id,effective_object_story_id}",
    )
    campaign_rows = _insight_rows(api, clean_id, date_preset=clean_preset)
    adset_rows = _insight_rows(
        api,
        clean_id,
        date_preset=clean_preset,
        level="adset",
        id_fields="campaign_id,campaign_name,adset_id,adset_name",
    )
    ad_rows = _insight_rows(
        api,
        clean_id,
        date_preset=clean_preset,
        level="ad",
        id_fields="campaign_id,campaign_name,adset_id,adset_name,ad_id,ad_name",
    )
    breakdowns = {
        "daily": _insight_rows(api, clean_id, date_preset=clean_preset, time_increment=1),
        "age_gender": _insight_rows(
            api, clean_id, date_preset=clean_preset, breakdowns=["age", "gender"]
        ),
        "country": _insight_rows(
            api, clean_id, date_preset=clean_preset, breakdowns=["country"]
        ),
        "region": _insight_rows(
            api, clean_id, date_preset=clean_preset, breakdowns=["region"]
        ),
        "placement": _insight_rows(
            api,
            clean_id,
            date_preset=clean_preset,
            breakdowns=["publisher_platform", "platform_position"],
        ),
        "device": _insight_rows(
            api, clean_id, date_preset=clean_preset, breakdowns=["impression_device"]
        ),
    }
    has_summary = bool(campaign_rows)
    summary = campaign_rows[0] if campaign_rows else {}
    primary_type = _primary_result_type(summary, raw_campaign, adsets)
    summary["primary_result"] = _primary_result(summary, primary_type)
    _normalize_primary_results(adset_rows, primary_type)
    _normalize_primary_results(ad_rows, primary_type)
    for rows in breakdowns.values():
        _normalize_primary_results(rows, primary_type)

    quality_warnings = [account_warning] if account_warning else []
    primary_value = summary["primary_result"]["value"]
    if primary_value and summary.get("impressions") is None:
        quality_warnings.append("Meta có trả kết quả nhưng thiếu số lần hiển thị trong khoảng đã chọn.")
    elif not has_summary:
        quality_warnings.append("Meta chưa trả số liệu tổng quan trong khoảng đã chọn.")
    quality_status = "partial" if quality_warnings else "sufficient"
    return {
        "account_id": config.ad_account_id,
        "date_preset": clean_preset,
        "currency": str(account.get("currency") or ""),
        "timezone": str(account.get("timezone_name") or ""),
        "retrieved_at": _registry_now(),
        "primary_result": summary["primary_result"],
        "supporting_results": _supporting_results(summary, primary_type),
        "data_quality": {"status": quality_status, "warnings": quality_warnings},
        "campaign": {
            key: str(raw_campaign.get(key) or "")
            for key in (
                "id",
                "name",
                "status",
                "effective_status",
                "objective",
                "buying_type",
                "updated_time",
            )
        },
        "summary": summary,
        "adsets": [
            {
                key: str(item.get(key) or "")
                for key in (
                    "id",
                    "name",
                    "status",
                    "effective_status",
                    "optimization_goal",
                    "billing_event",
                    "daily_budget",
                    "lifetime_budget",
                    "start_time",
                    "end_time",
                )
            }
            for item in adsets
        ],
        "ads": [
            {
                "id": str(item.get("id") or ""),
                "name": str(item.get("name") or ""),
                "status": str(item.get("status") or ""),
                "effective_status": str(item.get("effective_status") or ""),
                "adset_id": str(item.get("adset_id") or ""),
                "creative_id": str((item.get("creative") or {}).get("id") or ""),
                "object_story_id": str(
                    (item.get("creative") or {}).get("effective_object_story_id")
                    or (item.get("creative") or {}).get("object_story_id")
                    or ""
                ),
            }
            for item in ads
        ],
        "adset_insights": adset_rows,
        "ad_insights": ad_rows,
        "breakdowns": breakdowns,
    }


def _result_signal(row: dict[str, Any]) -> tuple[str, float]:
    primary = row.get("primary_result") if isinstance(row.get("primary_result"), dict) else {}
    if primary.get("type"):
        return str(primary["type"]), float(primary.get("value") or 0)
    actions = row.get("actions") if isinstance(row.get("actions"), dict) else {}
    for action_type in _RESULT_ACTION_PRIORITY:
        if action_type in actions:
            return action_type, float(actions[action_type] or 0)
    if actions:
        action_type = next(iter(actions))
        return str(action_type), float(actions[action_type] or 0)
    return "", 0.0


def _recommendation(
    *,
    campaign: dict[str, Any],
    level: str,
    object_id: str,
    object_name: str,
    action: str,
    severity: str,
    message: str,
    evidence: list[str],
) -> dict[str, Any]:
    return {
        "campaign_id": str(campaign.get("id") or ""),
        "campaign_name": str(campaign.get("name") or ""),
        "level": level,
        "object_id": str(object_id or ""),
        "object_name": str(object_name or ""),
        "action": action,
        "action_label": PERFORMANCE_ACTION_LABELS[action],
        "severity": severity,
        "message": message,
        "evidence": evidence,
        "requires_human_confirmation": True,
    }


def build_performance_recommendations(performance: dict[str, Any]) -> list[dict[str, Any]]:
    """Build conservative, explainable hints without changing Meta assets."""
    campaign = performance.get("campaign") or {}
    summary = performance.get("summary") or {}
    campaign_id = str(campaign.get("id") or "")
    campaign_name = str(campaign.get("name") or campaign_id)
    status = str(campaign.get("status") or "").upper()
    effective_status = str(campaign.get("effective_status") or status).upper()
    impressions = float(summary.get("impressions") or 0)
    spend = float(summary.get("spend") or 0)
    result_type, results = _result_signal(summary)
    recommendations: list[dict[str, Any]] = []

    if status == "ACTIVE" and effective_status not in {"", "ACTIVE"}:
        recommendations.append(_recommendation(
            campaign=campaign,
            level="campaign",
            object_id=campaign_id,
            object_name=campaign_name,
            action="CHECK_DELIVERY",
            severity="high",
            message="Campaign đang bật nhưng trạng thái phân phối trên Meta cần kiểm tra.",
            evidence=[f"Trạng thái cấu hình: {status}", f"Trạng thái thực tế: {effective_status}"],
        ))
    elif status == "ACTIVE" and results > 0:
        recommendations.append(_recommendation(
            campaign=campaign,
            level="campaign",
            object_id=campaign_id,
            object_name=campaign_name,
            action="KEEP_RUNNING",
            severity="info",
            message="Campaign đang có kết quả được Meta ghi nhận; tiếp tục theo dõi và đối chiếu KPI kinh doanh.",
            evidence=[f"Kết quả ({result_type}): {results:g}", f"Hiển thị Meta trả về: {impressions:g}"],
        ))
    elif status == "ACTIVE" and impressions == 0:
        recommendations.append(_recommendation(
            campaign=campaign,
            level="campaign",
            object_id=campaign_id,
            object_name=campaign_name,
            action="CHECK_DELIVERY",
            severity="high",
            message="Campaign đang bật nhưng chưa có lượt hiển thị trong khoảng đã chọn.",
            evidence=["Hiển thị: 0", f"Chi tiêu: {spend:g}"],
        ))
    elif impressions == 0:
        recommendations.append(_recommendation(
            campaign=campaign,
            level="campaign",
            object_id=campaign_id,
            object_name=campaign_name,
            action="INSUFFICIENT_DATA",
            severity="info",
            message="Chưa có dữ liệu hiển thị; chưa nên kết luận bật, tắt hoặc đổi nội dung.",
            evidence=[f"Hiển thị: {impressions:g}", f"Chi tiêu: {spend:g}"],
        ))
    elif status == "PAUSED" and results > 0:
        recommendations.append(_recommendation(
            campaign=campaign,
            level="campaign",
            object_id=campaign_id,
            object_name=campaign_name,
            action="CHECK_REOPEN",
            severity="medium",
            message="Campaign đang tạm dừng nhưng có kết quả trong khoảng đã chọn; Ads thủ đối chiếu mục tiêu trước khi mở lại.",
            evidence=[f"Kết quả ({result_type}): {results:g}", f"Chi tiêu: {spend:g}"],
        ))
    elif status == "ACTIVE" and str(campaign.get("objective") or "") != "OUTCOME_AWARENESS" and spend > 0:
        recommendations.append(_recommendation(
            campaign=campaign,
            level="campaign",
            object_id=campaign_id,
            object_name=campaign_name,
            action="REVIEW_PAUSE",
            severity="medium",
            message="Campaign đã chi tiêu nhưng Meta chưa trả kết quả; Ads thủ đối chiếu KPI trước khi quyết định tạm dừng.",
            evidence=[f"Chi tiêu: {spend:g}", "Kết quả ghi nhận: 0"],
        ))
    else:
        recommendations.append(_recommendation(
            campaign=campaign,
            level="campaign",
            object_id=campaign_id,
            object_name=campaign_name,
            action="KEEP_RUNNING" if status == "ACTIVE" else "INSUFFICIENT_DATA",
            severity="info",
            message="Campaign có phân phối; cần đối chiếu KPI đã duyệt trước khi thay đổi trạng thái.",
            evidence=[f"Hiển thị: {impressions:g}", f"Tiếp cận: {float(summary.get('reach') or 0):g}"],
        ))

    ad_rows = {
        str(row.get("ad_id") or ""): row
        for row in performance.get("ad_insights") or []
        if row.get("ad_id")
    }
    ads_by_adset: dict[str, list[dict[str, Any]]] = {}
    for ad in performance.get("ads") or []:
        ads_by_adset.setdefault(str(ad.get("adset_id") or ""), []).append(ad)

    for siblings in ads_by_adset.values():
        eligible = [
            (ad, ad_rows.get(str(ad.get("id") or ""), {}))
            for ad in siblings
            if float(ad_rows.get(str(ad.get("id") or ""), {}).get("impressions") or 0) > 0
        ]
        if len(eligible) < 2:
            continue
        best_ctr = max(float(row.get("ctr") or 0) for _, row in eligible)
        best_results = max(_result_signal(row)[1] for _, row in eligible)
        for ad, row in eligible:
            ad_id = str(ad.get("id") or "")
            ad_name = str(ad.get("name") or ad_id)
            ad_results = _result_signal(row)[1]
            ad_spend = float(row.get("spend") or 0)
            ad_ctr = float(row.get("ctr") or 0)
            if best_results > 0 and ad_results == 0 and ad_spend > 0:
                recommendations.append(_recommendation(
                    campaign=campaign,
                    level="ad",
                    object_id=ad_id,
                    object_name=ad_name,
                    action="REVIEW_PAUSE",
                    severity="medium",
                    message="Quảng cáo chưa có kết quả trong khi quảng cáo cùng nhóm đã có; Ads thủ xem xét tạm dừng sau khi đối chiếu KPI.",
                    evidence=[f"Chi tiêu: {ad_spend:g}", f"Kết quả: 0; tốt nhất cùng nhóm: {best_results:g}"],
                ))
            elif best_ctr > 0 and ad_ctr < best_ctr:
                recommendations.append(_recommendation(
                    campaign=campaign,
                    level="ad",
                    object_id=ad_id,
                    object_name=ad_name,
                    action="REFRESH_CREATIVE",
                    severity="medium",
                    message="CTR thấp hơn rõ rệt so với quảng cáo cùng nhóm; nên thử một biến thể nội dung mới.",
                    evidence=[f"CTR: {ad_ctr:g}%", f"CTR tốt nhất cùng nhóm: {best_ctr:g}%"],
                ))
    return recommendations


def get_account_ads_analysis(
    config: MetaConfig,
    *,
    date_preset: str = "last_30d",
    campaign_status: str = "ACTIVE",
    client: MetaClient | None = None,
) -> dict[str, Any]:
    """Read all selected Meta campaigns and return full data plus human-gated hints."""
    clean_preset = str(date_preset or "last_30d").strip()
    if clean_preset not in CAMPAIGN_PERFORMANCE_DATE_PRESETS:
        raise CampaignTrackingValidationError("Không hỗ trợ khoảng thời gian phân tích đã chọn.")
    clean_status = str(campaign_status or "ACTIVE").strip().upper()
    if clean_status not in ACCOUNT_ANALYSIS_CAMPAIGN_STATUSES:
        raise CampaignTrackingValidationError("Trạng thái Campaign phân tích không hợp lệ.")
    config.validate()
    api = client or MetaClient(config)
    tracking = build_campaign_tracking_snapshot(config, client=api)
    selected = [
        campaign
        for campaign in tracking.get("campaigns") or []
        if clean_status == "ALL" or campaign.get("is_running")
    ]
    campaigns: list[dict[str, Any]] = []
    recommendations: list[dict[str, Any]] = []
    warnings: list[str] = []
    for campaign in selected:
        try:
            performance = get_campaign_performance(
                config,
                str(campaign.get("id") or ""),
                date_preset=clean_preset,
                client=api,
            )
            campaign_recommendations = build_performance_recommendations(performance)
            performance["recommendations"] = campaign_recommendations
            campaigns.append(performance)
            recommendations.extend(campaign_recommendations)
        except (MetaApiError, CampaignTrackingValidationError) as exc:
            message = f"Không đọc được Campaign {campaign.get('name') or campaign.get('id')}: {exc}"
            warnings.append(message)
            campaigns.append({"campaign": campaign, "error": str(exc), "recommendations": []})

    counts = {action: 0 for action in PERFORMANCE_ACTION_LABELS}
    for item in recommendations:
        counts[item["action"]] += 1
    return {
        "account_id": config.ad_account_id,
        "date_preset": clean_preset,
        "campaign_status": clean_status,
        "summary": {
            "campaigns_found": len(selected),
            "campaigns_analyzed": len(selected) - len(warnings),
            "campaigns_failed": len(warnings),
            "recommendation_counts": counts,
        },
        "campaigns": campaigns,
        "recommendations": recommendations,
        "warnings": warnings,
        "truncated": bool(tracking.get("truncated")),
        "analysis_basis": "So sánh tín hiệu phân phối và hiệu quả tương đối trong cùng tài khoản. Không dùng ngưỡng KPI tuyệt đối vì dự án chưa có KPI đã được chủ tài khoản duyệt.",
        "disclaimer": "Khuyến nghị hỗ trợ Ads thủ; tool không tự bật, tắt hoặc sửa tài sản Meta.",
    }


def _source_paths(source_id: str, source_kind: str) -> tuple[str, str, dict[str, str], str]:
    clean_id = str(source_id or "").strip()
    if not clean_id:
        raise CampaignTrackingValidationError(
            "Chưa cấu hình nguồn Quản lý Campaign trên Notion."
        )
    if source_kind == "data_source":
        return (
            f"/data_sources/{clean_id}",
            f"/data_sources/{clean_id}/query",
            {"type": "data_source_id", "data_source_id": clean_id},
            NOTION_DATA_SOURCE_VERSION,
        )
    if source_kind == "database":
        return (
            f"/databases/{clean_id}",
            f"/databases/{clean_id}/query",
            {"database_id": clean_id},
            NOTION_VERSION,
        )
    raise CampaignTrackingValidationError("Loại nguồn Notion không hợp lệ.")


def _query_existing_pages(
    query_path: str,
    version: str,
    request_func: NotionRequest,
) -> list[dict[str, Any]]:
    pages: list[dict[str, Any]] = []
    cursor = None
    seen: set[str] = set()
    while True:
        payload: dict[str, Any] = {"page_size": 100}
        if cursor:
            payload["start_cursor"] = cursor
        result = request_func("POST", query_path, payload, notion_version=version)
        rows = result.get("results") or []
        if not isinstance(rows, list):
            raise CampaignTrackingValidationError("Notion trả về danh sách campaign không hợp lệ.")
        pages.extend(item for item in rows if isinstance(item, dict))
        cursor = str(result.get("next_cursor") or "")
        if not result.get("has_more") or not cursor or cursor in seen:
            break
        seen.add(cursor)
    return pages


def _schema_title(properties: dict[str, Any]) -> str:
    return next(
        (name for name, prop in properties.items() if isinstance(prop, dict) and prop.get("type") == "title"),
        "",
    )


def _notion_properties(
    campaign: dict[str, Any],
    schema: dict[str, Any],
    title_name: str,
    synced_at: str,
) -> dict[str, Any]:
    values = {**campaign, "synced_at": synced_at}
    result: dict[str, Any] = {}
    title_payload = property_payload(schema[title_name], campaign["name"])
    if title_payload is not None:
        result[title_name] = title_payload
    for notion_name, source_name in NOTION_MACHINE_FIELDS.items():
        prop = schema.get(notion_name)
        value = values.get(source_name)
        if not isinstance(prop, dict) or value in (None, ""):
            continue
        payload = property_payload(prop, value)
        if payload is not None:
            result[notion_name] = payload
    return result


def _work_item_notion_properties(
    work_item: dict[str, Any],
    schema: dict[str, Any],
    title_name: str,
    synced_at: str,
) -> dict[str, Any]:
    values = {
        **work_item,
        "id": work_item.get("meta_campaign_id") or "",
        "name": work_item.get("notion_title")
        or work_item.get("meta_campaign_name")
        or f"{work_item.get('campaign_brief_name') or 'Campaign'} · {work_item.get('flow_label') or ''}",
        "updated_time": work_item.get("last_meta_sync_at") or "",
        "synced_at": synced_at,
    }
    result: dict[str, Any] = {}
    title_payload = property_payload(schema[title_name], values["name"])
    if title_payload is not None:
        result[title_name] = title_payload
    assignee_id = str(values.get("notion_assignee_id") or "").strip()
    if assignee_id and (schema.get("Ads thủ") or {}).get("type") == "people":
        result["Ads thủ"] = {"people": [{"object": "user", "id": assignee_id}]}
    for notion_name, source_name in NOTION_MACHINE_FIELDS.items():
        prop = schema.get(notion_name)
        value = values.get(source_name)
        if not isinstance(prop, dict) or value in (None, ""):
            continue
        payload = property_payload(prop, value)
        if payload is not None:
            result[notion_name] = payload
    return result


def _new_campaign_assignment_properties(schema: dict[str, Any]) -> dict[str, Any]:
    """Assign the configured Ads operator only when a row is first created."""
    user_id = os.environ.get("NOTION_ADS_OPERATOR_USER_ID", "").strip()
    if not user_id:
        return {}
    result: dict[str, Any] = {}
    if (schema.get("Ads thủ") or {}).get("type") == "people":
        result["Ads thủ"] = {"people": [{"object": "user", "id": user_id}]}
    return result


def _notion_group_key(work_item: dict[str, Any]) -> str:
    review_id = str(work_item.get("review_id") or "").strip()
    campaign_code = str(work_item.get("campaign_code") or "").strip()
    if review_id:
        return f"plan:{review_id}:campaign:{campaign_code or 'UNKNOWN'}"
    campaign_id = str(work_item.get("meta_campaign_id") or "").strip()
    return f"meta:{campaign_id}" if campaign_id else str(work_item.get("key") or "").strip()


def _first_value(rows: list[dict[str, Any]], field: str) -> Any:
    return next((row.get(field) for row in rows if row.get(field) not in (None, "", [])), "")


def _unique_values(rows: Iterable[dict[str, Any]], field: str) -> list[str]:
    values: list[str] = []
    for row in rows:
        value = str(row.get(field) or "").strip()
        if value and value not in values:
            values.append(value)
    return values


def _work_item_characteristic(work_item: dict[str, Any]) -> str:
    haystack = " ".join(
        str(work_item.get(field) or "").upper()
        for field in ("conversion_location", "performance_goal", "adset_code", "adset_name")
    )
    if any(value in haystack for value in ("MESSAGE", "MESSAGING", "MESSENGER", "WHATSAPP")):
        return "Tin nhắn"
    if "CALL" in haystack:
        return "Cuộc gọi"
    if "LEAD" in haystack:
        return "Khách hàng tiềm năng"
    if "VIDEO" in haystack or "THRUPLAY" in haystack:
        return "Video"
    if any(value in haystack for value in ("POST", "ENGAGEMENT", "REACTION", "RESPONSE")):
        return "Tương tác"
    if any(value in haystack for value in ("WEBSITE", "LANDING_PAGE", "LINK_CLICK")):
        return "Website"
    return "Theo brief Ads thủ"


def aggregate_work_items_for_notion(
    work_items: Iterable[dict[str, Any]],
    *,
    tool_base_url: str = "",
) -> list[dict[str, Any]]:
    """Project flow-level rows into one human-facing Notion row per review Campaign."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for raw in work_items:
        if not isinstance(raw, dict):
            continue
        key = _notion_group_key(raw)
        if key:
            grouped.setdefault(key, []).append(raw)

    base_url = str(tool_base_url or "").strip().rstrip("/")
    result: list[dict[str, Any]] = []
    for key, rows in grouped.items():
        rows.sort(key=lambda item: int(item.get("flow_position") or 0))
        review_id = str(_first_value(rows, "review_id") or "").strip()
        member_keys = _unique_values(rows, "key")
        stages = _unique_values(rows, "funnel_stage_label")
        pages: list[str] = []
        for row in rows:
            page_rows = row.get("pages") or []
            if page_rows:
                for page in page_rows:
                    if not isinstance(page, dict):
                        continue
                    label = str(page.get("page_name") or page.get("page_id") or "").strip()
                    if label and label not in pages:
                        pages.append(label)
            else:
                label = str(row.get("page_label") or "").strip()
                if label and label not in pages:
                    pages.append(label)
        source_urls: list[str] = []
        for row in rows:
            candidates = row.get("source_urls") or [row.get("source_url")]
            for value in candidates:
                url = str(value or "").strip()
                if url and url not in source_urls:
                    source_urls.append(url)
        ads_count = 0
        for row in rows:
            raw_count = row.get("ads_count")
            try:
                ads_count += max(0, int(raw_count))
            except (TypeError, ValueError):
                ads_count += len(row.get("source_urls") or ([row.get("source_url")] if row.get("source_url") else []))
        characteristics: list[str] = []
        for row in rows:
            label = _work_item_characteristic(row)
            if label not in characteristics:
                characteristics.append(label)
        campaign_name = str(
            _first_value(rows, "meta_campaign_name")
            or _first_value(rows, "campaign_brief_name")
            or "Campaign"
        )
        campaign_id = str(_first_value(rows, "meta_campaign_id") or "")
        work_statuses = {
            str(row.get("work_status") or "NEW").upper()
            for row in rows
        }
        if work_statuses == {"DONE"}:
            work_status = "DONE"
        elif "TRACKING" in work_statuses or "DONE" in work_statuses:
            work_status = "TRACKING"
        else:
            work_status = "NEW"
        tool_url = str(_first_value(rows, "tool_url") or "").strip()
        if not tool_url and base_url and (review_id or campaign_id):
            tool_url = f"{base_url}{_tool_path(campaign_id, review_id)}"
        result.append(
            {
                **deepcopy(rows[0]),
                "key": key,
                "member_keys": member_keys,
                "campaign_code": str(_first_value(rows, "campaign_code") or ""),
                "campaign_brief_name": campaign_name,
                "notion_title": campaign_name,
                "flow_label": f"{len(rows)} nhóm quảng cáo",
                "adsets_count": len(rows),
                "ads_count": ads_count,
                "characteristic": " · ".join(characteristics),
                "funnel_stage_label": stages[0] if len(stages) == 1 else "Nhiều tầng",
                "page_label": ", ".join(pages),
                "source_urls": source_urls,
                "source_url": source_urls[0] if source_urls else "",
                "tool_url": tool_url,
                "notion_page_id": str(_first_value(rows, "notion_page_id") or ""),
                "notion_url": str(_first_value(rows, "notion_url") or ""),
                "notion_assignee_id": str(_first_value(rows, "notion_assignee_id") or ""),
                "notion_assignee_name": str(_first_value(rows, "notion_assignee_name") or ""),
                "notion_notified_assignee_id": str(
                    _first_value(rows, "notion_notified_assignee_id") or ""
                ),
                "meta_campaign_id": campaign_id,
                "meta_campaign_name": str(_first_value(rows, "meta_campaign_name") or ""),
                "meta_status_label": str(_first_value(rows, "meta_status_label") or ""),
                "objective": str(_first_value(rows, "objective") or ""),
                "account_id": str(_first_value(rows, "account_id") or ""),
                "ads_manager_url": str(_first_value(rows, "ads_manager_url") or ""),
                "last_meta_sync_at": str(_first_value(rows, "last_meta_sync_at") or ""),
                "spend": _first_value(rows, "spend"),
                "result_summary": str(_first_value(rows, "result_summary") or ""),
                "meta_error": str(_first_value(rows, "meta_error") or ""),
                "work_status": work_status,
                "work_status_label": WORK_STATUS_LABELS[work_status],
            }
        )
    return result


def _summary_cell(value: Any, *, url: str = "") -> list[dict[str, Any]]:
    text = ("" if value is None else str(value)).strip()[:2000]
    text_value: dict[str, Any] = {"content": text}
    if url:
        text_value["link"] = {"url": str(url).strip()}
    return [{"type": "text", "text": text_value}] if text else []


def _summary_table_row(cells: Iterable[list[dict[str, Any]]]) -> dict[str, Any]:
    return {
        "object": "block",
        "type": "table_row",
        "table_row": {"cells": list(cells)},
    }


def _summary_table_block(campaigns: Iterable[dict[str, Any]]) -> dict[str, Any]:
    rows = [
        _summary_table_row(_summary_cell(header) for header in CAMPAIGN_SUMMARY_HEADERS)
    ]
    for campaign in campaigns:
        status = str(campaign.get("meta_status_label") or "Chờ Ads thủ triển khai")
        tool_url = str(campaign.get("tool_url") or "").strip()
        rows.append(
            _summary_table_row(
                (
                    _summary_cell(campaign.get("notion_title") or campaign.get("campaign_brief_name")),
                    _summary_cell(campaign.get("ads_count") or 0),
                    _summary_cell(campaign.get("characteristic") or "Theo brief Ads thủ"),
                    _summary_cell(campaign.get("page_label") or "Chưa xác định Page"),
                    _summary_cell(status),
                    _summary_cell("Mở phiếu", url=tool_url) if tool_url else _summary_cell("Chưa có link tool"),
                )
            )
        )
    return {
        "object": "block",
        "type": "table",
        "table": {
            "table_width": len(CAMPAIGN_SUMMARY_HEADERS),
            "has_column_header": True,
            "has_row_header": False,
            "children": rows,
        },
    }


def _list_notion_block_children(
    block_id: str,
    request_func: NotionRequest,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    cursor = ""
    seen: set[str] = set()
    while True:
        path = f"/blocks/{block_id}/children"
        if cursor:
            path += "?" + urlencode({"start_cursor": cursor, "page_size": 100})
        result = request_func("GET", path, notion_version=NOTION_VERSION)
        children = result.get("results") or []
        if not isinstance(children, list):
            raise CampaignTrackingValidationError("Notion trả về danh sách block không hợp lệ.")
        rows.extend(child for child in children if isinstance(child, dict))
        cursor = str(result.get("next_cursor") or "")
        if not result.get("has_more") or not cursor or cursor in seen:
            break
        seen.add(cursor)
    return rows


def _plain_rich_text(value: Any) -> str:
    if not isinstance(value, list):
        return ""
    return "".join(
        str(item.get("plain_text") or (item.get("text") or {}).get("content") or "")
        for item in value
        if isinstance(item, dict)
    )


def _find_campaign_summary_table(
    page_id: str,
    request_func: NotionRequest,
) -> str:
    for child in _list_notion_block_children(page_id, request_func):
        if child.get("type") != "table" or not child.get("id"):
            continue
        table_id = str(child["id"])
        table_rows = _list_notion_block_children(table_id, request_func)
        first_row = next((row for row in table_rows if row.get("type") == "table_row"), None)
        cells = ((first_row or {}).get("table_row") or {}).get("cells") or []
        headers = tuple(_plain_rich_text(cell) for cell in cells)
        if headers == CAMPAIGN_SUMMARY_HEADERS:
            return table_id
    return ""


def archive_campaign_summary_table(
    page_id: str,
    *,
    request_func: NotionRequest = notion_request,
) -> bool:
    """Archive only the machine-managed plain table after database migration."""
    table_id = _find_campaign_summary_table(str(page_id or "").strip(), request_func)
    if not table_id:
        return False
    request_func(
        "PATCH",
        f"/blocks/{table_id}",
        {"archived": True},
        notion_version=NOTION_VERSION,
    )
    return True


def _sync_work_items_to_notion_summary(
    work_items: Iterable[dict[str, Any]],
    *,
    page_id: str,
    request_func: NotionRequest,
    tool_base_url: str = "",
) -> dict[str, Any]:
    page = request_func("GET", f"/pages/{page_id}", notion_version=NOTION_VERSION)
    summary_page_id = str(page.get("id") or page_id).strip()
    summary_url = str(page.get("url") or "").strip()
    campaigns = aggregate_work_items_for_notion(work_items, tool_base_url=tool_base_url)
    old_table_id = _find_campaign_summary_table(summary_page_id, request_func)
    if old_table_id:
        request_func(
            "PATCH",
            f"/blocks/{old_table_id}",
            {"archived": True},
            notion_version=NOTION_VERSION,
        )
    table_block = _summary_table_block(campaigns)
    table_rows = table_block["table"]["children"]
    table_block["table"]["children"] = table_rows[:100]
    result = request_func(
        "PATCH",
        f"/blocks/{summary_page_id}/children",
        {"children": [table_block]},
        notion_version=NOTION_VERSION,
    )
    created_table = next(
        (child for child in (result.get("results") or []) if child.get("type") == "table"),
        {},
    )
    created_table_id = str(created_table.get("id") or "")
    if len(table_rows) > 100 and not created_table_id:
        raise CampaignTrackingValidationError(
            "Notion không trả Table ID nên chưa thể ghi tiếp các Campaign còn lại."
        )
    for offset in range(100, len(table_rows), 100):
        request_func(
            "PATCH",
            f"/blocks/{created_table_id}/children",
            {"children": table_rows[offset : offset + 100]},
            notion_version=NOTION_VERSION,
        )
    rows = [
        {
            "work_item_key": str(campaign.get("key") or ""),
            "work_item_keys": list(campaign.get("member_keys") or []),
            "notion_page_id": summary_page_id,
            "notion_url": summary_url,
        }
        for campaign in campaigns
    ]
    return {
        "created": 1 if not old_table_id else 0,
        "updated": 1 if old_table_id else 0,
        "campaigns": len(campaigns),
        "summary_page_id": summary_page_id,
        "summary_url": summary_url,
        "table_block_id": created_table_id,
        "rows": rows,
        "missing_optional_fields": [],
    }


def _sync_work_items_to_notion(
    work_items: Iterable[dict[str, Any]],
    *,
    source_id: str,
    source_kind: str,
    request_func: NotionRequest,
    synced_at: str,
    tool_base_url: str = "",
) -> dict[str, Any]:
    if source_kind == "page":
        return _sync_work_items_to_notion_summary(
            work_items,
            page_id=source_id,
            request_func=request_func,
            tool_base_url=tool_base_url,
        )
    schema_path, query_path, parent, version = _source_paths(source_id, source_kind)
    schema_result = request_func("GET", schema_path, notion_version=version)
    schema = schema_result.get("properties") or {}
    title_name = _schema_title(schema)
    if not title_name:
        raise CampaignTrackingValidationError("Database Notion phải có một cột tiêu đề.")
    existing_pages = _query_existing_pages(query_path, version, request_func)
    existing_by_page_id = {
        str(page.get("id") or ""): page
        for page in existing_pages
        if str(page.get("id") or "")
    }
    existing_by_legacy_key = {
        str(property_value((page.get("properties") or {}).get("Mã công việc"))): page
        for page in existing_pages
        if str(property_value((page.get("properties") or {}).get("Mã công việc")))
    }
    existing_by_campaign_id = {
        str(
            property_value((page.get("properties") or {}).get("Campaign ID Meta"))
            or property_value((page.get("properties") or {}).get("Campaign ID"))
        ): page
        for page in existing_pages
        if str(
            property_value((page.get("properties") or {}).get("Campaign ID Meta"))
            or property_value((page.get("properties") or {}).get("Campaign ID"))
        )
    }
    existing_by_title_and_tool_url = {
        (
            str(property_value((page.get("properties") or {}).get(title_name))),
            str(
                property_value((page.get("properties") or {}).get("Mở phiếu"))
                or property_value((page.get("properties") or {}).get("Mở trong tool"))
            ),
        ): page
        for page in existing_pages
    }
    compact_schema = campaign_tracking_database_schema()
    schema_patch = {
        name: definition
        for name, definition in compact_schema.items()
        if name not in schema and name != "Campaign"
    }
    schema_patch.update({name: None for name in LEGACY_NOTION_FIELDS if name in schema})
    if schema_patch:
        request_func(
            "PATCH",
            schema_path,
            {"properties": schema_patch},
            notion_version=version,
        )
        schema_result = request_func("GET", schema_path, notion_version=version)
        schema = schema_result.get("properties") or {}
    created = 0
    updated = 0
    rows: list[dict[str, str]] = []
    for work_item in aggregate_work_items_for_notion(work_items, tool_base_url=tool_base_url):
        key = str(work_item.get("key") or "").strip()
        if not key:
            continue
        properties = _work_item_notion_properties(work_item, schema, title_name, synced_at)
        existing = existing_by_page_id.get(str(work_item.get("notion_page_id") or ""))
        if not existing:
            existing = next(
                (
                    existing_by_legacy_key.get(member_key)
                    for member_key in [key, *(work_item.get("member_keys") or [])]
                    if existing_by_legacy_key.get(member_key)
                ),
                None,
            )
        campaign_id = str(work_item.get("meta_campaign_id") or "").strip()
        if not existing and campaign_id:
            existing = existing_by_campaign_id.get(campaign_id)
        if not existing:
            existing = existing_by_title_and_tool_url.get(
                (
                    str(work_item.get("notion_title") or work_item.get("campaign_brief_name") or "Campaign"),
                    str(work_item.get("tool_url") or ""),
                )
            )
        if existing:
            result = request_func(
                "PATCH",
                f"/pages/{existing.get('id')}",
                {"properties": properties},
                notion_version=version,
            )
            updated += 1
        else:
            properties.update(_new_campaign_assignment_properties(schema))
            result = request_func(
                "POST",
                "/pages",
                {"parent": parent, "properties": properties},
                notion_version=version,
            )
            created += 1
        rows.append(
            {
                "work_item_key": key,
                "work_item_keys": list(work_item.get("member_keys") or []),
                "notion_page_id": str(result.get("id") or (existing or {}).get("id") or ""),
                "notion_url": str(result.get("url") or (existing or {}).get("url") or ""),
            }
        )
    return {
        "created": created,
        "updated": updated,
        "rows": rows,
        "missing_optional_fields": [name for name in NOTION_MACHINE_FIELDS if name not in schema],
    }


def sync_pending_work_items_to_notion(
    store_path: Path | None = None,
    *,
    source_id: str | None = None,
    source_kind: str | None = None,
    request_func: NotionRequest = notion_request,
) -> dict[str, Any]:
    """Flush the durable Notion outbox; failures remain queued for an explicit retry."""
    path = Path(store_path or campaign_tracking_store_path())
    notion_config = campaign_notion_config()
    selected_source_id = str(source_id if source_id is not None else notion_config["source_id"]).strip()
    selected_source_kind = str(source_kind or notion_config["source_kind"])
    if not selected_source_id or (source_id is None and not notion_config["configured"]):
        return {
            "ok": True,
            "configured": False,
            "created": 0,
            "updated": 0,
            "pending": list_campaign_work_items(path)["summary"]["notion_pending"],
            "message": "Chưa cấu hình trang Tổng hợp Campaign Ads trên Notion; phiếu vẫn được giữ trong hàng đợi nội bộ.",
        }
    with _REGISTRY_LOCK:
        store = _read_registry(path)
        pending_events = [item for item in store["outbox"] if item.get("status") == "PENDING"]
        pending_keys = {str(item.get("work_item_key") or "") for item in pending_events}
        if not pending_keys:
            return {
                "ok": True,
                "configured": True,
                "created": 0,
                "updated": 0,
                "pending": 0,
                "rows": [],
            }
        pending_groups = {
            _notion_group_key(item)
            for item in store["work_items"]
            if item.get("key") in pending_keys
        }
        rows = [
            deepcopy(item)
            for item in store["work_items"]
            if selected_source_kind == "page" or _notion_group_key(item) in pending_groups
        ]
    if not rows:
        return {"ok": True, "configured": True, "created": 0, "updated": 0, "pending": 0, "rows": []}
    now = _registry_now()
    try:
        result = _sync_work_items_to_notion(
            rows,
            source_id=selected_source_id,
            source_kind=selected_source_kind,
            request_func=request_func,
            synced_at=now,
            tool_base_url=str(notion_config.get("tool_base_url") or ""),
        )
    except Exception as exc:
        error = str(exc)
        with _REGISTRY_LOCK:
            store = _read_registry(path)
            for event in store["outbox"]:
                if event.get("status") == "PENDING" and event.get("work_item_key") in pending_keys:
                    event["attempts"] = int(event.get("attempts") or 0) + 1
                    event["last_error"] = error
                    event["updated_at"] = now
            for item in store["work_items"]:
                if item.get("key") in pending_keys:
                    item["notion_sync_status"] = "ERROR"
                    item["notion_sync_error"] = error
                    item["updated_at"] = now
            _write_registry(path, store)
        return {
            "ok": False,
            "configured": True,
            "created": 0,
            "updated": 0,
            "pending": len(pending_keys),
            "error": error,
        }
    synced_by_key = {
        member_key: row
        for row in (result.get("rows") or [])
        for member_key in (row.get("work_item_keys") or [row.get("work_item_key")])
        if member_key
    }
    with _REGISTRY_LOCK:
        store = _read_registry(path)
        for event in store["outbox"]:
            if event.get("status") == "PENDING" and event.get("work_item_key") in synced_by_key:
                event["status"] = "DONE"
                event["attempts"] = int(event.get("attempts") or 0) + 1
                event["last_error"] = ""
                event["updated_at"] = now
        for item in store["work_items"]:
            synced = synced_by_key.get(str(item.get("key") or ""))
            if not synced:
                continue
            item["notion_page_id"] = synced.get("notion_page_id") or item.get("notion_page_id") or ""
            item["notion_url"] = synced.get("notion_url") or item.get("notion_url") or ""
            item["notion_sync_status"] = "SYNCED"
            item["notion_sync_error"] = ""
            item["updated_at"] = now
        _write_registry(path, store)
        remaining = sum(1 for event in store["outbox"] if event.get("status") == "PENDING")
    return {"ok": True, "configured": True, **result, "pending": remaining}


def sync_campaigns_to_notion(
    snapshot: dict[str, Any],
    *,
    source_id: str,
    source_kind: str = "data_source",
    request_func: NotionRequest = notion_request,
    synced_at: str | None = None,
) -> dict[str, Any]:
    """Upsert running campaigns and refresh known paused rows without touching human fields."""
    schema_path, query_path, parent, version = _source_paths(source_id, source_kind)
    schema_result = request_func("GET", schema_path, notion_version=version)
    schema = schema_result.get("properties") or {}
    title_name = _schema_title(schema)
    if not title_name:
        raise CampaignTrackingValidationError("Database Notion phải có một cột tiêu đề.")
    campaign_id_name = "Campaign ID Meta" if "Campaign ID Meta" in schema else "Campaign ID"
    campaign_id_prop = schema.get(campaign_id_name) or {}
    if campaign_id_prop.get("type") not in {"rich_text", "title"}:
        raise CampaignTrackingValidationError(
            'Database Notion thiếu cột "Campaign ID Meta" dạng văn bản.'
        )
    existing_pages = _query_existing_pages(query_path, version, request_func)
    existing_by_id = {
        str(property_value((page.get("properties") or {}).get(campaign_id_name))): page
        for page in existing_pages
        if str(property_value((page.get("properties") or {}).get(campaign_id_name)))
    }
    now = synced_at or datetime.now(timezone.utc).isoformat()
    created = 0
    updated = 0
    skipped_paused = 0
    rows: list[dict[str, Any]] = []
    for campaign in snapshot.get("campaigns") or []:
        if not isinstance(campaign, dict):
            continue
        campaign_id = str(campaign.get("id") or "").strip()
        if not campaign_id:
            continue
        existing = existing_by_id.get(campaign_id)
        if not campaign.get("is_running") and not existing:
            skipped_paused += 1
            continue
        properties = _notion_properties(campaign, schema, title_name, now)
        if existing:
            result = request_func(
                "PATCH",
                f"/pages/{existing.get('id')}",
                {"properties": properties},
                notion_version=version,
            )
            updated += 1
        else:
            result = request_func(
                "POST",
                "/pages",
                {"parent": parent, "properties": properties},
                notion_version=version,
            )
            created += 1
        page_id = str(result.get("id") or (existing or {}).get("id") or "")
        page_url = str(result.get("url") or (existing or {}).get("url") or "")
        rows.append(
            {
                "campaign_id": campaign_id,
                "notion_page_id": page_id,
                "notion_url": page_url,
            }
        )
    optional_missing = [name for name in NOTION_MACHINE_FIELDS if name not in schema]
    return {
        "configured": True,
        "created": created,
        "updated": updated,
        "skipped_paused": skipped_paused,
        "synced_at": now,
        "missing_optional_fields": optional_missing,
        "rows": rows,
    }


def refresh_campaign_work_items(
    config: MetaConfig,
    store_path: Path | None = None,
    *,
    client: MetaClient | None = None,
) -> dict[str, Any]:
    """Refresh every attached Campaign with GET-only Meta reads."""
    path = Path(store_path or campaign_tracking_store_path())
    with _REGISTRY_LOCK:
        store = _read_registry(path)
        targets = [
            (str(item.get("key") or ""), str(item.get("meta_campaign_id") or ""))
            for item in store["work_items"]
            if item.get("meta_campaign_id")
        ]
    refreshed = 0
    failed = 0
    api = client or MetaClient(config)
    for key, campaign_id in targets:
        now = _registry_now()
        try:
            inspected = inspect_meta_campaign(config, campaign_id, client=api)
            with _REGISTRY_LOCK:
                store = _read_registry(path)
                item = next((row for row in store["work_items"] if row.get("key") == key), None)
                if item is None:
                    continue
                status = str(inspected.get("status") or inspected.get("effective_status") or "UNKNOWN")
                item.update(
                    {
                        "meta_campaign_name": inspected.get("name") or item.get("meta_campaign_name") or "",
                        "meta_status": status,
                        "meta_status_label": META_STATUS_LABELS.get(status, inspected.get("effective_status") or status),
                        "effective_status": inspected.get("effective_status") or "",
                        "objective": inspected.get("objective") or "",
                        "account_id": inspected.get("account_id") or "",
                        "ads_manager_url": _ads_manager_url(inspected.get("account_id") or config.ad_account_id, campaign_id),
                        "meta_page_ids": inspected.get("page_ids") or [],
                        "warnings": _attachment_warnings(item, inspected, config),
                        "spend": inspected.get("spend"),
                        "result_summary": inspected.get("result_summary") or "",
                        "meta_error": "",
                        "last_meta_sync_at": now,
                        "notion_sync_status": "PENDING",
                        "updated_at": now,
                    }
                )
                _enqueue_work_item(store, key, now)
                _write_registry(path, store)
            refreshed += 1
        except Exception as exc:
            with _REGISTRY_LOCK:
                store = _read_registry(path)
                item = next((row for row in store["work_items"] if row.get("key") == key), None)
                if item is not None:
                    item["meta_status"] = "NOT_FOUND"
                    item["meta_status_label"] = "Không đọc được trên Meta"
                    item["meta_error"] = str(exc)
                    item["last_meta_sync_at"] = now
                    item["notion_sync_status"] = "PENDING"
                    item["updated_at"] = now
                    _enqueue_work_item(store, key, now)
                    _write_registry(path, store)
            failed += 1
    return {"refreshed": refreshed, "failed": failed, **list_campaign_work_items(path)}


def register_meta_campaigns_without_review(
    snapshot: dict[str, Any],
    store_path: Path | None = None,
) -> dict[str, int]:
    """Keep ACTIVE Meta Campaigns visible even when no Planner review was linked."""
    path = Path(store_path or campaign_tracking_store_path())
    now = _registry_now()
    created = 0
    updated = 0
    with _REGISTRY_LOCK:
        store = _read_registry(path)
        by_campaign = {
            str(item.get("meta_campaign_id") or ""): item
            for item in store["work_items"]
            if item.get("meta_campaign_id")
        }
        for campaign in snapshot.get("campaigns") or []:
            if not isinstance(campaign, dict):
                continue
            campaign_id = str(campaign.get("id") or "").strip()
            if not campaign_id:
                continue
            item = by_campaign.get(campaign_id)
            if item is None and not campaign.get("is_running"):
                continue
            if item is None:
                key = f"meta:{campaign_id}"
                item = {
                    "key": key,
                    "review_id": "",
                    "flow_position": 0,
                    "flow_label": "Ngoài Planner",
                    "campaign_code": "",
                    "campaign_brief_name": str(campaign.get("name") or ""),
                    "adset_code": "",
                    "adset_name": "",
                    "funnel_stage": "unknown",
                    "funnel_stage_label": "Chưa phân tầng",
                    "pages": [],
                    "page_label": "",
                    "source_types": [],
                    "source_urls": [],
                    "source_url": "",
                    "work_status": "TRACKING",
                    "meta_page_ids": [],
                    "warnings": [],
                    "spend": None,
                    "result_summary": "",
                    "meta_error": "",
                    "notion_page_id": "",
                    "notion_url": "",
                    "notion_sync_error": "",
                    "created_at": now,
                    "last_meta_sync_at": now,
                }
                store["work_items"].append(item)
                by_campaign[campaign_id] = item
                created += 1
            else:
                updated += 1
            item.update(
                {
                    "meta_campaign_id": campaign_id,
                    "meta_campaign_name": str(campaign.get("name") or ""),
                    "meta_status": str(campaign.get("status") or campaign.get("effective_status") or "UNKNOWN"),
                    "meta_status_label": str(campaign.get("meta_status_label") or ""),
                    "effective_status": str(campaign.get("effective_status") or ""),
                    "objective": str(campaign.get("objective") or ""),
                    "account_id": str(campaign.get("account_id") or snapshot.get("account_id") or ""),
                    "ads_manager_url": str(campaign.get("ads_manager_url") or ""),
                    "notion_sync_status": "PENDING",
                    "updated_at": now,
                }
            )
            _enqueue_work_item(store, str(item["key"]), now)
        _write_registry(path, store)
    return {"created": created, "updated": updated}


def record_review_handoff(
    review: dict[str, Any],
    *,
    store_path: Path | None = None,
    request_func: NotionRequest = notion_request,
) -> dict[str, Any]:
    """Persist the work order first, then best-effort notify Notion without losing the review."""
    path = Path(store_path or campaign_tracking_store_path())
    registered = register_review_work_items(review, path)
    notion = sync_pending_work_items_to_notion(path, request_func=request_func)
    return {"registered": registered, "notion": notion}


def sync_campaign_tracking_to_notion(
    config: MetaConfig,
    review_store_path: Path,
    *,
    client: MetaClient | None = None,
    request_func: NotionRequest = notion_request,
    tracking_store_path: Path | None = None,
) -> dict[str, Any]:
    """Refresh Meta, reconcile work items, then flush the durable Notion outbox."""
    notion_config = campaign_notion_config()
    if not notion_config["configured"]:
        return {
            "configured": False,
            "created": 0,
            "updated": 0,
            "skipped_paused": 0,
            "message": (
                "Chưa cấu hình trang Tổng hợp Campaign Ads. "
                "Điền NOTION_CAMPAIGN_SUMMARY_PAGE_ID và NOTION_TOKEN để bật đồng bộ."
            ),
        }
    snapshot = get_campaign_tracking(
        config,
        review_store_path,
        client=client,
        tool_base_url=notion_config["tool_base_url"],
    )
    registry_path = Path(tracking_store_path or campaign_tracking_store_path())
    register_meta_campaigns_without_review(snapshot, registry_path)
    refreshed = refresh_campaign_work_items(config, registry_path, client=client)
    result = sync_pending_work_items_to_notion(
        registry_path,
        source_id=notion_config["source_id"],
        source_kind=notion_config["source_kind"],
        request_func=request_func,
    )
    result["summary"] = snapshot["summary"]
    result["work_items_summary"] = refreshed["summary"]
    if not notion_config["tool_base_url"]:
        result["warning"] = (
            "Đã đồng bộ campaign nhưng chưa có link mở tool. "
            "Điền PLANNER_PUBLIC_BASE_URL bằng địa chỉ HTTPS ổn định của tool."
        )
    return result
