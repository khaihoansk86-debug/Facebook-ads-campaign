from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlencode

from .meta_service import MetaApiError, MetaClient, MetaConfig, MetaValidationError


AD_DELIVERY_ERROR_STATUSES = {
    "ACCOUNT_DISABLED",
    "ADSET_DISABLED",
    "CAMPAIGN_DISABLED",
    "DISAPPROVED",
    "ERROR",
    "PENDING_BILLING_INFO",
    "PENDING_SETTLEMENT",
    "WITH_ISSUES",
}
AD_DELIVERY_REVIEW_STATUSES = {
    "IN_PROCESS",
    "PENDING_REVIEW",
    "PENDING_RISK_REVIEW",
    "PREAPPROVED",
}
AD_DELIVERY_REASON_LABELS = {
    "ACCOUNT_DISABLED": "Tài khoản quảng cáo đang bị vô hiệu hóa.",
    "ADSET_DISABLED": "Nhóm quảng cáo đang bị vô hiệu hóa.",
    "ADSET_PAUSED": "Nhóm quảng cáo đang tạm dừng.",
    "ARCHIVED": "Quảng cáo đã được lưu trữ.",
    "CAMPAIGN_DISABLED": "Chiến dịch đang bị vô hiệu hóa.",
    "CAMPAIGN_PAUSED": "Chiến dịch đang tạm dừng.",
    "DELETED": "Quảng cáo đã bị xóa.",
    "DISAPPROVED": "Quảng cáo không được Meta phê duyệt.",
    "ERROR": "Meta báo lỗi khi xử lý quảng cáo.",
    "IN_PROCESS": "Meta đang xử lý quảng cáo.",
    "PAUSED": "Quảng cáo đang tạm dừng.",
    "PENDING_BILLING_INFO": "Tài khoản đang thiếu thông tin thanh toán.",
    "PENDING_REVIEW": "Quảng cáo đang chờ Meta xét duyệt.",
    "PENDING_RISK_REVIEW": "Quảng cáo đang chờ kiểm tra rủi ro.",
    "PENDING_SETTLEMENT": "Tài khoản đang chờ xử lý thanh toán.",
    "PREAPPROVED": "Quảng cáo đã được duyệt sơ bộ và chưa phân phối.",
    "WITH_ISSUES": "Quảng cáo có vấn đề cần xử lý trên Meta.",
}


def _delivery_texts(value: Any) -> list[str]:
    """Flatten Meta's changing issue/review structures into safe readable text."""
    if value in (None, "", [], {}):
        return []
    if isinstance(value, str):
        clean = value.strip()
        return [clean] if clean else []
    if isinstance(value, (int, float, bool)):
        return []
    if isinstance(value, list):
        texts: list[str] = []
        for item in value:
            texts.extend(_delivery_texts(item))
        return texts
    if isinstance(value, dict):
        preferred = (
            "error_summary",
            "error_message",
            "message",
            "title",
            "reason",
            "feedback",
        )
        texts = []
        for key in preferred:
            texts.extend(_delivery_texts(value.get(key)))
        if texts:
            return texts
        for item in value.values():
            texts.extend(_delivery_texts(item))
        return texts
    return []


def _unique_delivery_texts(*values: Any) -> list[str]:
    seen: set[str] = set()
    result = []
    for value in values:
        for text in _delivery_texts(value):
            clean = " ".join(text.split())[:1000]
            marker = clean.casefold()
            if clean and marker not in seen:
                seen.add(marker)
                result.append(clean)
    return result


def _ads_manager_url(account_id: str, ad: dict[str, Any]) -> str:
    numeric_account = account_id.removeprefix("act_")
    params = {"act": numeric_account, "selected_ad_ids": str(ad.get("id") or "")}
    campaign_id = str((ad.get("campaign") or {}).get("id") or "")
    adset_id = str((ad.get("adset") or {}).get("id") or "")
    if campaign_id.isdigit():
        params["selected_campaign_ids"] = campaign_id
    if adset_id.isdigit():
        params["selected_adset_ids"] = adset_id
    return f"https://adsmanager.facebook.com/adsmanager/manage/ads?{urlencode(params)}"


def _delivery_item(ad: dict[str, Any], account_id: str) -> dict[str, Any] | None:
    ad_id = str(ad.get("id") or "").strip()
    if not ad_id.isdigit():
        return None
    status = str(ad.get("status") or "").upper()
    configured_status = str(ad.get("configured_status") or status).upper()
    effective_status = str(ad.get("effective_status") or status).upper()
    campaign = ad.get("campaign") if isinstance(ad.get("campaign"), dict) else {}
    adset = ad.get("adset") if isinstance(ad.get("adset"), dict) else {}
    creative = ad.get("creative") if isinstance(ad.get("creative"), dict) else {}
    object_story_id = str(
        creative.get("effective_object_story_id")
        or creative.get("object_story_id")
        or ""
    )
    page_id = object_story_id.split("_", 1)[0] if "_" in object_story_id else ""
    ad_name = str(ad.get("name") or f"Ad {ad_id}")
    page_match = re.match(r"^\[([^\]]+)\]\s*", ad_name)
    page_name = str(page_match.group(1) if page_match else "").strip()
    issue_messages = _unique_delivery_texts(ad.get("issues_info"), ad.get("ad_review_feedback"))

    if issue_messages or effective_status in AD_DELIVERY_ERROR_STATUSES:
        category = "error"
        action_required = True
    elif effective_status in AD_DELIVERY_REVIEW_STATUSES:
        category = "review"
        action_required = False
    elif effective_status == "ACTIVE":
        category = "delivering"
        action_required = False
    else:
        category = "paused"
        action_required = False

    if category == "delivering":
        return None
    if not issue_messages:
        issue_messages = [
            AD_DELIVERY_REASON_LABELS.get(
                effective_status,
                f"Quảng cáo chưa phân phối (trạng thái Meta: {effective_status or 'không xác định'}).",
            )
        ]
    return {
        "id": ad_id,
        "name": ad_name,
        "page_id": page_id,
        "page_name": page_name,
        "status": status,
        "configured_status": configured_status,
        "effective_status": effective_status,
        "category": category,
        "action_required": action_required,
        "issues": issue_messages,
        "campaign": {
            "id": str(campaign.get("id") or ""),
            "name": str(campaign.get("name") or "Không rõ chiến dịch"),
            "effective_status": str(campaign.get("effective_status") or campaign.get("status") or ""),
        },
        "adset": {
            "id": str(adset.get("id") or ""),
            "name": str(adset.get("name") or "Không rõ nhóm quảng cáo"),
            "effective_status": str(adset.get("effective_status") or adset.get("status") or ""),
        },
        "creative": {
            "id": str(creative.get("id") or ""),
            "object_story_id": object_story_id,
        },
        "updated_time": ad.get("updated_time"),
        "ads_manager_url": _ads_manager_url(account_id, ad),
    }


def get_meta_delivery_issues(
    config: MetaConfig,
    client: MetaClient | None = None,
    *,
    max_ads: int = 1000,
) -> dict[str, Any]:
    """Return a safe, sorted report containing only ads that are not delivering."""
    config.validate()
    if max_ads < 1 or max_ads > 5000:
        raise MetaValidationError("Giới hạn quét quảng cáo phải từ 1 đến 5000.")
    api = client or MetaClient(config)
    path = f"{config.ad_account_id}/ads"
    fields = (
        "id,name,status,configured_status,effective_status,updated_time,issues_info,ad_review_feedback,"
        "campaign{id,name,status,effective_status},adset{id,name,status,effective_status},"
        "creative{id,object_story_id,effective_object_story_id}"
    )
    raw_ads: list[dict[str, Any]] = []
    after = None
    seen_cursors: set[str] = set()
    truncated = False
    has_next = False
    while len(raw_ads) < max_ads:
        params: dict[str, Any] = {"fields": fields, "limit": min(200, max_ads - len(raw_ads))}
        if after:
            params["after"] = after
        page = api.get(path, **params)
        data = page.get("data") or []
        if not isinstance(data, list):
            raise MetaApiError("Meta trả về danh sách quảng cáo không hợp lệ.")
        raw_ads.extend(item for item in data if isinstance(item, dict))
        cursor = str(((page.get("paging") or {}).get("cursors") or {}).get("after") or "")
        has_next = bool((page.get("paging") or {}).get("next"))
        if not has_next or not cursor or cursor in seen_cursors:
            break
        seen_cursors.add(cursor)
        after = cursor
    if len(raw_ads) >= max_ads and has_next:
        truncated = True
    items = [item for ad in raw_ads if (item := _delivery_item(ad, config.ad_account_id))]
    rank = {"error": 0, "review": 1, "paused": 2}
    items.sort(
        key=lambda item: (
            rank.get(item["category"], 9),
            item["campaign"]["name"].casefold(),
            item["adset"]["name"].casefold(),
            item["name"].casefold(),
        )
    )
    counts = {
        category: sum(1 for item in items if item["category"] == category)
        for category in ("error", "review", "paused")
    }
    return {
        "account_id": config.ad_account_id,
        "summary": {
            "scanned": len(raw_ads),
            "delivering": len(raw_ads) - len(items),
            "not_delivering": len(items),
            **counts,
            "action_required": sum(1 for item in items if item["action_required"]),
            "truncated": truncated,
        },
        "items": items,
    }
