from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ads_core.funnel_service import OBJECTIVE_STAGE
from ads_core.planner_catalog import PLANNER_BUNDLES_PATH, load_planner_bundles


class PlannerValidationError(ValueError):
    pass


PLANNER_TIMEZONE = timezone(timedelta(hours=7))
PLAN_NOTE_MAX_LENGTH = 4000
FLOW_NOTE_MAX_LENGTH = 2000
HANDOFF_STATUSES = {
    "DRAFT",
    "READY_FOR_REVIEW",
    "NEEDS_CHANGES",
    "CONFIRMED",
}
CONTENT_REF_TYPES = {"notion_view", "notion_page"}
FUNNEL_STAGES = {"cold", "warm", "hot", "unknown"}


@dataclass(frozen=True)
class CatalogIndex:
    campaigns: dict[str, dict[str, Any]]
    adsets: dict[str, dict[str, Any]]
    audiences: dict[str, dict[str, Any]]
    datasets: dict[str, dict[str, Any]]
    budgets: dict[str, dict[str, Any]]
    placements: dict[str, dict[str, Any]]


def _index(catalog: dict[str, Any]) -> CatalogIndex:
    def keyed(name: str) -> dict[str, dict[str, Any]]:
        return {item["code"]: item for item in catalog.get(name, []) if item.get("code")}

    return CatalogIndex(
        campaigns=keyed("campaignBundles"),
        adsets=keyed("adSetBundles"),
        audiences=keyed("audiencePresets"),
        datasets=keyed("datasetPresets"),
        budgets=keyed("budgetPresets"),
        placements=keyed("placementPresets"),
    )


def _required(index: dict[str, dict[str, Any]], code: str | None, label: str) -> dict[str, Any]:
    item = index.get(str(code or ""))
    if not item:
        raise PlannerValidationError(f"Không tìm thấy {label}: {code or 'chưa chọn'}")
    return item


def _optional(index: dict[str, dict[str, Any]], code: str | None, label: str) -> dict[str, Any] | None:
    if not code:
        return None
    return _required(index, code, label)


def _clean_links(raw_links: Any) -> list[str]:
    if isinstance(raw_links, str):
        candidates = raw_links.splitlines()
    elif isinstance(raw_links, list):
        candidates = raw_links
    else:
        candidates = []
    links: list[str] = []
    for raw in candidates:
        link = str(raw or "").strip()
        if not link:
            continue
        parsed = urlparse(link)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise PlannerValidationError(f"Đường dẫn không hợp lệ: {link}")
        hostname = (parsed.hostname or "").lower()
        if not (
            hostname == "facebook.com"
            or hostname.endswith(".facebook.com")
            or hostname == "fb.watch"
            or hostname.endswith(".fb.watch")
        ):
            raise PlannerValidationError(f"Không phải đường dẫn Facebook: {link}")
        if link not in links:
            links.append(link)
    return links


def _clean_content_refs(raw_refs: Any) -> list[dict[str, str]]:
    if raw_refs in (None, ""):
        return []
    if not isinstance(raw_refs, list):
        raise PlannerValidationError("Danh sách nguồn nội dung Notion không hợp lệ.")
    refs: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    for position, raw in enumerate(raw_refs, start=1):
        if not isinstance(raw, dict):
            raise PlannerValidationError(f"Nguồn Notion {position} không hợp lệ.")
        ref_type = str(raw.get("type") or "").strip().lower()
        if ref_type not in CONTENT_REF_TYPES:
            raise PlannerValidationError(f"Nguồn nội dung {position} phải là link view hoặc bài Notion.")
        ref_id = str(raw.get("id") or "").strip()[:80]
        if not ref_id:
            raise PlannerValidationError(f"Nguồn Notion {position} thiếu mã tham chiếu.")
        if ref_id in seen_ids:
            raise PlannerValidationError(f"Mã nguồn Notion bị trùng: {ref_id}")
        url = str(raw.get("url") or "").strip()
        parsed = urlparse(url)
        hostname = (parsed.hostname or "").lower()
        if (
            len(url) > 2048
            or parsed.scheme != "https"
            or not (
                hostname == "notion.so"
                or hostname.endswith(".notion.so")
                or hostname == "notion.site"
                or hostname.endswith(".notion.site")
                or hostname == "app.notion.com"
            )
        ):
            raise PlannerValidationError(f"Link nguồn Notion không hợp lệ: {url or 'chưa nhập'}")
        funnel_stage = str(raw.get("funnel_stage") or "unknown").strip().lower()
        if funnel_stage not in FUNNEL_STAGES:
            raise PlannerValidationError(f"Tầng phễu của nguồn Notion {ref_id} không hợp lệ.")
        source_url = str(raw.get("source_url") or "").strip()
        if source_url:
            source_parsed = urlparse(source_url)
            source_hostname = (source_parsed.hostname or "").lower()
            if (
                len(source_url) > 2048
                or source_parsed.scheme != "https"
                or not (
                    source_hostname == "notion.so"
                    or source_hostname.endswith(".notion.so")
                    or source_hostname == "notion.site"
                    or source_hostname.endswith(".notion.site")
                    or source_hostname == "app.notion.com"
                )
            ):
                raise PlannerValidationError(f"Link nguồn cha Notion không hợp lệ: {source_url}")
        seen_ids.add(ref_id)
        refs.append(
            {
                "type": ref_type,
                "id": ref_id,
                "url": url,
                "name": str(raw.get("name") or "Nguồn nội dung Notion").strip()[:200]
                or "Nguồn nội dung Notion",
                "page_id": str(raw.get("page_id") or "").strip()[:80],
                "page_name": str(raw.get("page_name") or "").strip()[:160],
                "funnel_stage": funnel_stage,
                "scope_note": str(raw.get("scope_note") or "").strip()[:1000],
                "source_url": source_url,
                "source_name": str(raw.get("source_name") or "").strip()[:200],
                "summary": str(raw.get("summary") or "").strip()[:1000],
            }
        )
    if len(refs) > 100:
        raise PlannerValidationError("Mỗi kế hoạch chỉ được có tối đa 100 nguồn Notion.")
    return refs


def _clean_note(raw_value: Any, label: str, max_length: int) -> str:
    value = str(raw_value or "").strip()
    if len(value) > max_length:
        raise PlannerValidationError(f"{label} không được vượt quá {max_length} ký tự.")
    return value


def _flow_handoff(flow: dict[str, Any]) -> dict[str, str]:
    status = str(flow.get("handoff_status") or "DRAFT").strip().upper()
    if status not in HANDOFF_STATUSES:
        raise PlannerValidationError("Trạng thái bàn giao của flow không hợp lệ.")
    return {
        "content_note": _clean_note(flow.get("content_note"), "Ghi chú Content", FLOW_NOTE_MAX_LENGTH),
        "ai_note": _clean_note(flow.get("ai_note"), "Ghi chú AI", FLOW_NOTE_MAX_LENGTH),
        "operator_note": _clean_note(
            flow.get("operator_note"), "Ghi chú Ads thủ", FLOW_NOTE_MAX_LENGTH
        ),
        "handoff_status": status,
    }


def _normalize_schedule(flow: dict[str, Any]) -> dict[str, str]:
    def parse(raw_value: Any, label: str) -> datetime | None:
        value = str(raw_value or "").strip()
        if not value:
            return None
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise PlannerValidationError(f"{label} không hợp lệ.") from exc
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=PLANNER_TIMEZONE)
        return parsed.astimezone(PLANNER_TIMEZONE)

    start = parse(flow.get("start_time"), "Thời gian bắt đầu")
    end = parse(flow.get("end_time"), "Thời gian kết thúc")
    if end and not start:
        raise PlannerValidationError("Cần chọn thời gian bắt đầu trước thời gian kết thúc.")
    if start and end and end <= start:
        raise PlannerValidationError("Thời gian kết thúc phải sau thời gian bắt đầu.")
    schedule: dict[str, str] = {}
    if start:
        schedule["Start Time"] = start.isoformat(timespec="minutes")
    if end:
        schedule["Stop Time"] = end.isoformat(timespec="minutes")
    return schedule


def _flow_details(flow: dict[str, Any], catalog_index: CatalogIndex) -> dict[str, Any]:
    campaign = _required(catalog_index.campaigns, flow.get("campaign_code"), "chiến dịch")
    adset = _required(catalog_index.adsets, flow.get("adset_code"), "nhóm quảng cáo")
    if adset.get("campaignBundleCode") != campaign.get("code"):
        raise PlannerValidationError("Nhóm quảng cáo không thuộc chiến dịch đã chọn.")

    allowed_adsets = set(campaign.get("allowedAdSetBundleCodes", []))
    if allowed_adsets and adset.get("code") not in allowed_adsets:
        raise PlannerValidationError("Nhóm quảng cáo không được phép dùng với chiến dịch này.")

    audience_codes = [str(code) for code in flow.get("audience_codes", []) if code]
    if len(audience_codes) != 1:
        raise PlannerValidationError("Mỗi cách chạy phải chọn đúng một nhóm người xem.")
    audiences = [_required(catalog_index.audiences, code, "nhóm người xem") for code in audience_codes]
    # Audience presets are independent ad-set handoff configurations. The
    # legacy campaign whitelist only contains the three starter presets and
    # cannot represent presets created later in the runtime library. Presence
    # in the validated catalog is therefore the authoritative requirement.

    dataset = _optional(catalog_index.datasets, flow.get("dataset_code"), "nguồn dữ liệu")
    budget = _optional(catalog_index.budgets, flow.get("budget_code"), "ngân sách")
    placement = _optional(catalog_index.placements, flow.get("placement_code"), "vị trí hiển thị")
    campaign_mode = str(flow.get("campaign_mode") or "new").strip().lower()
    if campaign_mode not in {"new", "existing"}:
        raise PlannerValidationError("Cách dùng chiến dịch phải là tạo mới hoặc dùng chiến dịch có sẵn.")
    meta_campaign_id = str(flow.get("meta_campaign_id") or "").strip()
    if campaign_mode == "existing":
        if not re.fullmatch(r"\d+", meta_campaign_id):
            raise PlannerValidationError("Hãy chọn một chiến dịch Meta có sẵn hợp lệ.")
    else:
        meta_campaign_id = ""
    if adset.get("requiresDataset") and (not dataset or dataset.get("code") == "DATASET_NONE"):
        raise PlannerValidationError("Nhóm quảng cáo này yêu cầu chọn nguồn dữ liệu.")

    allowed_budget_keys = {"Ngân sách/ngày", "Ngân sách trọn đời"}
    custom_budget: dict[str, Any] = {}
    for key, value in (flow.get("custom_budget_values") or {}).items():
        if value in (None, ""):
            continue
        key = str(key)
        if key not in allowed_budget_keys:
            raise PlannerValidationError(f"Loại ngân sách tùy chỉnh không hợp lệ: {key}")
        normalized = str(value).strip().replace(",", ".")
        try:
            amount = Decimal(normalized)
        except InvalidOperation as exc:
            raise PlannerValidationError("Số tiền tùy chỉnh phải là một số lớn hơn 0.") from exc
        if not amount.is_finite() or amount <= 0:
            raise PlannerValidationError("Số tiền tùy chỉnh phải là một số lớn hơn 0.")
        custom_budget[key] = value if isinstance(value, (int, float)) and not isinstance(value, bool) else normalized
    schedule_values = _normalize_schedule(flow)
    values: dict[str, Any] = {}
    for item in (campaign, adset, audiences[0] if audiences else None, dataset, budget):
        if item:
            values.update(item.get("notionValues", {}))
    values.update(custom_budget)
    if custom_budget:
        budget_key = next(iter(custom_budget))
        if budget_key == "Ngân sách/ngày":
            values["Loại ngân sách"] = "Daily"
            values["Ngân sách trọn đời"] = 0
        else:
            values["Loại ngân sách"] = "Lifetime"
            values["Ngân sách/ngày"] = 0
    effective_budget_type = values.get("Loại ngân sách")
    effective_budget: dict[str, Any] = dict(custom_budget)
    if not effective_budget:
        if effective_budget_type == "Lifetime":
            amount = values.get("Ngân sách trọn đời")
            budget_key = "Ngân sách trọn đời"
        else:
            amount = values.get("Ngân sách/ngày")
            budget_key = "Ngân sách/ngày"
        if amount not in (None, "", 0, "0"):
            normalized_amount = str(amount).strip().replace(",", ".")
            try:
                parsed_amount = Decimal(normalized_amount)
            except InvalidOperation as exc:
                raise PlannerValidationError("Số tiền trong preset ngân sách phải là một số lớn hơn 0.") from exc
            if not parsed_amount.is_finite() or parsed_amount <= 0:
                raise PlannerValidationError("Số tiền trong preset ngân sách phải là một số lớn hơn 0.")
            effective_budget[budget_key] = (
                amount if isinstance(amount, (int, float)) and not isinstance(amount, bool) else normalized_amount
            )
    budget_level = str(flow.get("budget_level") or "Ad set").strip()
    if budget_level not in {"Campaign", "Ad set"}:
        raise PlannerValidationError("Cấp ngân sách phải là Campaign hoặc Ad set.")
    bid_strategy = str(flow.get("bid_strategy") or values.get("Chiến lược giá thầu") or "Mức cao nhất (Highest volume)").strip()
    bid_strategy = {
        "Highest volume": "Mức cao nhất (Highest volume)",
        "Cost per result goal": "Mục tiêu chi phí trên mỗi kết quả",
        "Bid cap": "Giới hạn giá thầu",
    }.get(bid_strategy, bid_strategy)
    if bid_strategy not in {"Mức cao nhất (Highest volume)", "Mục tiêu chi phí trên mỗi kết quả", "Giới hạn giá thầu"}:
        raise PlannerValidationError("Chiến lược giá thầu không hợp lệ.")
    bid_value = flow.get("bid_value")
    if bid_strategy != "Mức cao nhất (Highest volume)" and bid_value not in (None, ""):
        try:
            if Decimal(str(bid_value).replace(",", ".")) <= 0:
                raise ValueError
        except (InvalidOperation, ValueError) as exc:
            raise PlannerValidationError("Giá trị mục tiêu/giới hạn giá thầu phải lớn hơn 0.") from exc
    frequency_mode = str(flow.get("frequency_mode") or "Target").strip()
    frequency_count = flow.get("frequency_count")
    frequency_window_days = flow.get("frequency_window_days")
    duration_days = flow.get("duration_days")
    if duration_days not in (None, ""):
        try:
            if int(duration_days) < 1:
                raise ValueError
        except (TypeError, ValueError) as exc:
            raise PlannerValidationError("Số ngày chạy phải là số nguyên lớn hơn 0.") from exc
        # Keep the API payload and the Planner UI equivalent: when a caller
        # supplies a duration instead of an explicit end time, derive the stop
        # time from the normalized start time.  This is especially important
        # for lifetime budgets, which must always have a stop time.
        if schedule_values.get("Start Time") and not schedule_values.get("Stop Time"):
            start_dt = datetime.fromisoformat(schedule_values["Start Time"])
            stop_dt = start_dt + timedelta(days=int(duration_days))
            schedule_values["Stop Time"] = stop_dt.isoformat(timespec="minutes")
    if effective_budget_type == "Lifetime" and not schedule_values.get("Stop Time"):
        raise PlannerValidationError("Ngân sách trọn đời bắt buộc phải có thời gian kết thúc.")
    if frequency_mode not in {"Target", "Cap"}:
        raise PlannerValidationError("Cách kiểm soát tần suất không hợp lệ.")
    if any(value not in (None, "") for value in (frequency_count, frequency_window_days)):
        if budget_level != "Campaign" or flow.get("campaign_code") not in {"ENG_BASE", "AWARENESS_BASE"}:
            raise PlannerValidationError("Kiểm soát tần suất chỉ áp dụng cho ngân sách Campaign của Engagement/Awareness.")
        try:
            if int(frequency_count) < 1 or int(frequency_window_days) < 1:
                raise ValueError
        except (TypeError, ValueError) as exc:
            raise PlannerValidationError("Tần suất phải có số lượt và số ngày lớn hơn 0.") from exc
    values.update(schedule_values)
    if placement:
        values.update(placement.get("notionValues", {}))

    audience_note = _clean_note(
        values.get("Ghi chú đối tượng"), "Ghi chú đối tượng", FLOW_NOTE_MAX_LENGTH
    )
    audience_source = _clean_note(
        values.get("Nguồn đối tượng"), "Nguồn đối tượng", 200
    )
    placement_note = _clean_note(
        values.get("Ghi chú thiết bị"), "Ghi chú thiết bị", 1000
    )

    return {
        "campaign": campaign,
        "adset": adset,
        "audiences": audiences,
        "dataset": dataset,
        "budget": budget,
        "placement": placement,
        "custom_budget_values": effective_budget,
        "schedule_values": schedule_values,
        "budget_type": effective_budget_type,
        "budget_level": budget_level,
        "bid_strategy": bid_strategy,
        "bid_value": bid_value,
        "duration_days": duration_days,
        "frequency_mode": frequency_mode,
        "frequency_count": frequency_count,
        "frequency_window_days": frequency_window_days,
        "creative_mode": flow.get("creative_mode") or "existing_post",
        "campaign_mode": campaign_mode,
        "meta_campaign_id": meta_campaign_id or None,
        "audience_source": audience_source,
        "audience_note": audience_note,
        "placement_note": placement_note,
        "notion_values": values,
    }


def _audience_meta_asset_metadata(entry: dict[str, Any], *, synced_from_meta: bool = False) -> dict[str, str]:
    values = entry.get("notionValues") if isinstance(entry.get("notionValues"), dict) else {}
    reference_fields = (
        (("Đối tượng tuỳ chỉnh", "Đối tượng tùy chỉnh"), "Đối tượng tùy chỉnh"),
        (("Đối tượng tương tự",), "Đối tượng tương tự"),
        (("Pixel/Dataset Meta",), "Pixel/Dataset"),
        (("Loại trừ đối tượng",), "Tệp loại trừ"),
    )
    linked_types: list[str] = []
    for keys, label in reference_fields:
        if any(re.match(r"^\d{5,20}:", str(values.get(key) or "").strip()) for key in keys):
            linked_types.append(label)
    if synced_from_meta and not linked_types:
        linked_types.append("Đồng bộ từ Meta")
    if linked_types:
        return {
            "metaAssetState": "linked",
            "metaAssetLabel": "Có tài sản Meta",
            "metaAssetDetails": " · ".join(dict.fromkeys(linked_types)),
        }
    audience_type = str(values.get("Loại tệp đối tượng") or "").strip()
    source = str(values.get("Nguồn đối tượng") or "").strip()
    needs_meta_asset = audience_type in {"Đối tượng tùy chỉnh", "Đối tượng tương tự"} or bool(source)
    if needs_meta_asset:
        detail = f"Nguồn {source} chưa có ID tài sản" if source else "Chưa có ID tài sản trong thiết lập"
        return {
            "metaAssetState": "pending",
            "metaAssetLabel": "Chưa gắn tài sản Meta",
            "metaAssetDetails": detail,
        }
    return {
        "metaAssetState": "none",
        "metaAssetLabel": "Không dùng tài sản Meta",
        "metaAssetDetails": "",
    }


def public_catalog(catalog: dict[str, Any] | None = None) -> dict[str, Any]:
    source = catalog or load_planner_bundles()
    static = load_planner_bundles(PLANNER_BUNDLES_PATH, runtime_path=Path("__missing_runtime_overlay__"))
    static_codes = {
        key: {str(item.get("code")) for item in static.get(key, []) if isinstance(item, dict)}
        for key in ("audiencePresets", "budgetPresets", "placementPresets")
    }
    # Only Meta-sourced audience references are system-locked. Budget and
    # placement rows shipped with the tool are editable starter templates.
    meta_audience_codes = static_codes["audiencePresets"]
    def decorate(key: str) -> list[dict[str, Any]]:
        result = []
        for item in source.get(key, []) or []:
            if not isinstance(item, dict):
                continue
            entry = dict(item)
            if key == "audiencePresets":
                entry.setdefault("funnelStage", "unknown")
            code = str(item.get("code"))
            if key == "audiencePresets" and code in meta_audience_codes:
                entry["origin"] = "system"
            elif key in {"budgetPresets", "placementPresets"} and code in static_codes.get(key, set()):
                entry["origin"] = "tool"
            else:
                entry["origin"] = "user"
            if key == "audiencePresets" and entry["origin"] == "system":
                entry["originLabel"] = (
                    "Đồng bộ từ Meta"
                    if code in {"AUD_ENGAGED_PAGE_365D", "AUD_MESSAGE_365D"}
                    else "Mẫu chuẩn của tool"
                )
            elif entry["origin"] == "tool":
                entry["originLabel"] = "Mẫu chuẩn của tool"
            else:
                entry["originLabel"] = "Người dùng tạo"
            if key == "audiencePresets" and str(item.get("code")) in {"AUD_ENGAGED_PAGE_365D", "AUD_MESSAGE_365D"}:
                entry["metaTranslation"] = (
                    "Dịch từ Meta: Custom Audience nguồn Trang Facebook · giữ lại người đã tương tác trong 365 ngày. "
                    "Ads thủ cần đối chiếu đúng sự kiện và thời gian lưu trên Meta trước khi chạy."
                    if str(item.get("code")) == "AUD_ENGAGED_PAGE_365D" else
                    "Dịch từ Meta: Custom Audience nguồn người đã nhắn tin cho Trang · giữ lại trong 365 ngày. "
                    "Ads thủ cần đối chiếu đúng sự kiện và thời gian lưu trên Meta trước khi chạy."
                )
            if key == "audiencePresets":
                entry.update(
                    _audience_meta_asset_metadata(
                        entry,
                        synced_from_meta=bool(entry.get("metaTranslation")),
                    )
                )
            result.append(entry)
        return result
    audience_codes = [
        str(item.get("code"))
        for item in source.get("audiencePresets", []) or []
        if isinstance(item, dict) and item.get("code")
    ]
    campaigns = []
    for item in source.get("campaignBundles", []) or []:
        if not isinstance(item, dict):
            continue
        entry = dict(item)
        entry["allowedAudiencePresetCodes"] = list(audience_codes)
        # Tầng phễu suy ra từ mục tiêu, dùng chung một nguồn sự thật với
        # funnel_service.OBJECTIVE_STAGE — không nhân bản luật này ở frontend.
        entry["funnelStage"] = OBJECTIVE_STAGE.get(
            str(item.get("objectiveCode") or "").upper(), "unknown"
        )
        campaigns.append(entry)
    return {
        "campaigns": campaigns,
        "adsets": [
            {**item, "funnelStage": item.get("funnelStage", "unknown")}
            for item in source.get("adSetBundles", []) or []
        ],
        "audiences": decorate("audiencePresets"),
        "datasets": source.get("datasetPresets", []),
        "budgets": decorate("budgetPresets"),
        "placements": decorate("placementPresets"),
        "funnelBlueprints": source.get("funnelBlueprints", []),
    }


def clean_plan_destination(value: Any) -> dict[str, str]:
    """Brief metadata only; never switches shared Meta configuration."""
    if value is None or value == {}:
        return {}
    if not isinstance(value, dict):
        raise PlannerValidationError("Nơi triển khai phải là một đối tượng TKQC/Page.")
    result = {}
    for key in ("account_id", "page_id"):
        raw = str(value.get(key) or "").strip()
        digits = raw.removeprefix("act_") if key == "account_id" else raw
        if raw and (not digits.isascii() or not digits.isdigit() or len(digits) > 32):
            raise PlannerValidationError(f"{key} phải là ID Meta dạng số.")
        result[key] = f"act_{digits}" if raw and key == "account_id" else raw
    for key in ("account_name", "page_name"):
        result[key] = _clean_note(value.get(key), key, 200)
    return result if result["account_id"] or result["page_id"] else {}


def preview_plan(payload: dict[str, Any], catalog: dict[str, Any] | None = None) -> dict[str, Any]:
    source = catalog or load_planner_bundles()
    catalog_index = _index(source)
    links = _clean_links(payload.get("links", []))
    content_refs = _clean_content_refs(payload.get("content_refs", []))
    content_refs_by_id = {item["id"]: item for item in content_refs}
    plan_note = _clean_note(payload.get("plan_note"), "Ghi chú chung", PLAN_NOTE_MAX_LENGTH)
    plan_name = _clean_note(payload.get("plan_name"), "Tên kế hoạch", 200)
    flows = payload.get("flows") or []
    if not links and not content_refs:
        raise PlannerValidationError("Cần ít nhất một bài Facebook hoặc một nguồn nội dung Notion.")
    if not isinstance(flows, list) or not flows:
        raise PlannerValidationError("Cần thêm ít nhất một cách chạy.")

    expanded_flows: list[dict[str, Any]] = []
    for position, flow in enumerate(flows, start=1):
        if not isinstance(flow, dict):
            raise PlannerValidationError(f"Cách chạy {position} không hợp lệ.")
        requested_links = flow.get("link_urls")
        if requested_links is None:
            flow_links = list(links)
        else:
            selected = _clean_links(requested_links)
            unknown = [link for link in selected if link not in links]
            if unknown:
                raise PlannerValidationError(
                    f"Cách chạy {position} tham chiếu bài viết không có trong danh sách."
                )
            flow_links = [link for link in links if link in selected]
        requested_ref_ids = flow.get("content_ref_ids")
        if requested_ref_ids is None:
            flow_ref_ids = [item["id"] for item in content_refs]
        elif not isinstance(requested_ref_ids, list):
            raise PlannerValidationError(f"Danh sách nguồn Notion của cách chạy {position} không hợp lệ.")
        else:
            flow_ref_ids = []
            for raw_ref_id in requested_ref_ids:
                ref_id = str(raw_ref_id or "").strip()
                if ref_id and ref_id not in flow_ref_ids:
                    flow_ref_ids.append(ref_id)
            unknown_refs = [ref_id for ref_id in flow_ref_ids if ref_id not in content_refs_by_id]
            if unknown_refs:
                raise PlannerValidationError(
                    f"Cách chạy {position} tham chiếu nguồn Notion không có trong danh sách: {unknown_refs[0]}"
                )
        flow_content_refs = [content_refs_by_id[ref_id] for ref_id in flow_ref_ids]
        if not flow_links and not flow_content_refs:
            label = "nội dung" if content_refs else "bài viết"
            raise PlannerValidationError(f"Cách chạy {position} chưa được gán {label}.")
        details = _flow_details(flow, catalog_index)
        handoff = _flow_handoff(flow)
        units = details["audiences"] or [None]
        expanded_flows.append(
            {
                "position": position,
                "campaign_code": details["campaign"]["code"],
                "campaign_name": details["campaign"].get("objectiveName") or details["campaign"].get("name"),
                "campaign_mode": details["campaign_mode"],
                "meta_campaign_id": details["meta_campaign_id"],
                "adset_code": details["adset"]["code"],
                "adset_name": details["adset"].get("name"),
                "conversion_location": details["adset"].get("conversionLocation"),
                "performance_goal": details["adset"].get("performanceGoal"),
                "audiences": [item.get("name") for item in details["audiences"]],
                "audience_source": details["audience_source"],
                "audience_note": details["audience_note"],
                "placement_note": details["placement_note"],
                "dataset": details["dataset"].get("name") if details["dataset"] else "Không chọn",
                "budget": details["budget"].get("name") if details["budget"] else "Chưa chọn",
                "budget_type": details["budget_type"],
                "budget_level": details["budget_level"],
                "bid_strategy": details["bid_strategy"],
                "bid_value": details["bid_value"],
                "duration_days": details["duration_days"],
                "frequency_mode": details["frequency_mode"],
                "frequency_count": details["frequency_count"],
                "frequency_window_days": details["frequency_window_days"],
                "custom_budget_values": details["custom_budget_values"],
                "schedule_values": details["schedule_values"],
                "start_time": details["schedule_values"].get("Start Time"),
                "end_time": details["schedule_values"].get("Stop Time"),
                "placement": details["placement"].get("name") if details["placement"] else "Chưa chọn",
                "creative_mode": details["creative_mode"],
                "units": len(units),
                "links": flow_links,
                "content_refs": flow_content_refs,
                "notion_values": details["notion_values"],
                **handoff,
            }
        )

    facebook_items = [
        {"source_type": "facebook_post", "link": link, "flow": flow}
        for flow in expanded_flows
        for link in flow["links"]
        for _ in range(flow["units"])
    ]
    notion_items = [
        {"source_type": ref["type"], "content_ref": ref, "link": ref["url"], "flow": flow}
        for flow in expanded_flows
        for ref in flow["content_refs"]
        for _ in range(flow["units"])
    ]
    items = [*facebook_items, *notion_items]
    return {
        "valid": True,
        "links": links,
        "content_refs": content_refs,
        "plan_note": plan_note,
        "plan_name": plan_name,
        **({"plan_destination": clean_plan_destination(payload.get("plan_destination"))} if payload.get("plan_destination") else {}),
        "flows": expanded_flows,
        "items": items,
        "summary": {
            "links_count": len(links),
            "content_refs_count": len(content_refs),
            "flows_count": len(expanded_flows),
            "items_count": len(items),
        },
    }
