from __future__ import annotations

import re
from typing import Any


FUNNEL_STAGES = ("cold", "warm", "hot", "unknown")
OBJECTIVE_STAGE = {
    "AWARENESS": "cold",
    "TRAFFIC": "cold",
    "ENGAGEMENT": "cold",
    "LEADS": "hot",
    "SALES": "hot",
}


def _stage(value: Any) -> str:
    normalized = str(value or "").strip().lower()
    return normalized if normalized in FUNNEL_STAGES else "unknown"


def _index(items: list[dict] | None) -> dict[str, dict]:
    return {
        str(item.get("code")): item
        for item in (items or [])
        if isinstance(item, dict) and item.get("code")
    }


def _ids(value: Any) -> list[str]:
    result: list[str] = []
    for part in re.split(r"[,;\n]+", str(value or "")):
        match = re.search(r"\b(\d{10,20})\b", part)
        if match and match.group(1) not in result:
            result.append(match.group(1))
    return result


def _preset_audience_ids(preset: dict) -> list[str]:
    values = preset.get("notionValues") or {}
    result: list[str] = []
    for key in ("Đối tượng tuỳ chỉnh", "Đối tượng tương tự"):
        for audience_id in _ids(values.get(key)):
            if audience_id not in result:
                result.append(audience_id)
    return result


def _custom_audience_missing_meta_id(preset: dict) -> bool:
    values = preset.get("notionValues") or {}
    return (
        str(values.get("Loại tệp đối tượng") or "").strip() == "Đối tượng tùy chỉnh"
        and not _ids(values.get("Đối tượng tuỳ chỉnh"))
    )


def flow_page_gaps(
    flows: list[dict] | None,
    link_metadata: dict[str, dict[str, Any]] | None,
    all_links: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Return review-gate issues for flows that mix posts from several Pages."""
    metadata = link_metadata if isinstance(link_metadata, dict) else {}
    default_links = all_links if isinstance(all_links, list) else []
    gaps: list[dict[str, Any]] = []
    for position, flow in enumerate(flows or [], start=1):
        if not isinstance(flow, dict):
            continue
        flow_links = flow.get("link_urls")
        if not isinstance(flow_links, list):
            flow_links = default_links
        page_ids = {
            str((metadata.get(link) or {}).get("page_id") or "").strip()
            for link in flow_links
            if isinstance(metadata.get(link), dict)
            and str((metadata.get(link) or {}).get("page_id") or "").strip()
        }
        if len(page_ids) > 1:
            gaps.append(
                {
                    "code": "FLOW_MIXED_PAGES",
                    "severity": "high",
                    "stage": "planner",
                    "flow_position": position,
                    "message": (
                        f"Nhóm quảng cáo này trộn bài của {len(page_ids)} Page khác nhau — "
                        "hãy tách ra hoặc xác nhận."
                    ),
                }
            )
    return gaps


def _flow_stage(flow: dict, campaigns: dict, adsets: dict, audiences: dict) -> tuple[str, str]:
    audience_codes = flow.get("audience_codes") or []
    audience = audiences.get(str(audience_codes[0])) if audience_codes else None
    audience_stage = _stage((audience or {}).get("funnelStage"))
    if audience_stage != "unknown":
        return audience_stage, "audience"
    adset = adsets.get(str(flow.get("adset_code")))
    adset_stage = _stage((adset or {}).get("funnelStage"))
    if adset_stage != "unknown":
        return adset_stage, "adset"
    campaign = campaigns.get(str(flow.get("campaign_code")))
    fallback = OBJECTIVE_STAGE.get(str((campaign or {}).get("objectiveCode") or "").upper())
    return (fallback, "objective_inferred") if fallback else ("unknown", "unknown")


def build_funnel_map(
    flows: list[dict],
    catalog: dict,
    *,
    live_campaigns: list[dict] | None = None,
    audience_assets: list[dict] | None = None,
) -> dict:
    """Build a human-facing funnel map without reading files or calling Meta."""
    if not isinstance(flows, list) or not isinstance(catalog, dict):
        raise ValueError("Dữ liệu phễu không hợp lệ.")
    campaigns = _index(catalog.get("campaigns") or catalog.get("campaignBundles"))
    adsets = _index(catalog.get("adsets") or catalog.get("adSetBundles"))
    audiences = _index(catalog.get("audiences") or catalog.get("audiencePresets"))
    stages = {stage: [] for stage in FUNNEL_STAGES}

    for position, flow in enumerate(flows, start=1):
        if not isinstance(flow, dict):
            continue
        stage, basis = _flow_stage(flow, campaigns, adsets, audiences)
        item = {
            "kind": "draft_flow",
            "position": position,
            "flow_id": str(flow.get("id") or flow.get("client_id") or ""),
            "campaign_code": str(flow.get("campaign_code") or ""),
            "adset_code": str(flow.get("adset_code") or ""),
            "audience_codes": [str(code) for code in flow.get("audience_codes") or [] if code],
            "stage": stage,
            "stage_basis": basis,
            "inferred": basis == "objective_inferred",
        }
        stages[stage].append(item)

    for campaign in live_campaigns or []:
        if not isinstance(campaign, dict):
            continue
        stage = OBJECTIVE_STAGE.get(str(campaign.get("objective") or "").removeprefix("OUTCOME_").upper(), "unknown")
        stages[stage].append({
            "kind": "meta_campaign",
            "id": str(campaign.get("id") or ""),
            "name": str(campaign.get("name") or ""),
            "status": str(campaign.get("effective_status") or campaign.get("status") or ""),
            "stage": stage,
            "stage_basis": "objective_inferred" if stage != "unknown" else "unknown",
            "inferred": stage != "unknown",
        })

    draft_counts = {
        stage: sum(1 for item in items if item["kind"] == "draft_flow")
        for stage, items in stages.items()
    }
    gaps: list[dict] = []
    if draft_counts["cold"] and not draft_counts["warm"] and not draft_counts["hot"]:
        gaps.append({"code": "NO_HOT", "severity": "high", "message": "Đang đổ ngân sách vào khách lạnh mà không có bước hứng lại."})
    elif draft_counts["cold"] and draft_counts["hot"] and not draft_counts["warm"]:
        gaps.append({"code": "NO_WARM", "severity": "medium", "message": "Khách lạnh đang nhảy thẳng sang chốt đơn; cần kiểm tra tầng giữa."})
    if draft_counts["unknown"]:
        codes = sorted({item["adset_code"] for item in stages["unknown"] if item.get("adset_code")})
        gaps.append({"code": "UNSTAGED", "severity": "low", "message": "Các bundle chưa được gán tầng: " + ", ".join(codes)})

    assets = {str(item.get("id")): item for item in audience_assets or [] if isinstance(item, dict) and item.get("id")}
    used_audience_codes = {code for stage in stages.values() for item in stage if item["kind"] == "draft_flow" for code in item["audience_codes"]}
    for code in sorted(used_audience_codes):
        preset = audiences.get(code) or {}
        if _custom_audience_missing_meta_id(preset):
            gaps.append({
                "code": "AUDIENCE_NO_META_ID",
                "severity": "high",
                "message": f"Tệp {preset.get('name') or code}: Chưa gắn tệp Meta — ad set sẽ chạy tệp rộng.",
            })
        included = _preset_audience_ids(preset)
        for audience_id in included:
            asset = assets.get(audience_id)
            if not asset:
                continue
            upper = asset.get("approximate_count_upper_bound")
            if isinstance(upper, (int, float)) and upper < 1000:
                gaps.append({"code": "AUDIENCE_TOO_SMALL", "severity": "medium", "message": f"Tệp {asset.get('name') or audience_id} có quy mô dưới 1.000 người."})
            delivery = asset.get("delivery_status")
            delivery_code = str(delivery.get("code") if isinstance(delivery, dict) else delivery or "").upper()
            if delivery_code and delivery_code not in {"READY", "200"}:
                gaps.append({"code": "AUDIENCE_NOT_READY", "severity": "high", "message": f"Tệp {asset.get('name') or audience_id} chưa sẵn sàng trên Meta."})

    overlaps: list[dict] = []
    rank = {"cold": 0, "warm": 1, "hot": 2}
    stage_audiences = {stage: {code for item in stages[stage] if item["kind"] == "draft_flow" for code in item["audience_codes"]} for stage in rank}
    for upper, upper_rank in rank.items():
        for lower, lower_rank in rank.items():
            if upper_rank >= lower_rank or not stage_audiences[upper] or not stage_audiences[lower]:
                continue
            lower_ids = {audience_id for code in stage_audiences[lower] for audience_id in _preset_audience_ids(audiences.get(code) or {})}
            if not lower_ids:
                continue
            excluded_ids = {audience_id for code in stage_audiences[upper] for audience_id in _ids((audiences.get(code) or {}).get("notionValues", {}).get("Loại trừ đối tượng"))}
            if not lower_ids.issubset(excluded_ids):
                overlaps.append({"stage_a": upper, "stage_b": lower, "message": f"{upper} chưa loại trừ đầy đủ tệp của {lower}; Ads thủ cần xác nhận trước khi chạy."})

    return {"stages": stages, "counts": {stage: len(items) for stage, items in stages.items()}, "gaps": gaps, "overlaps": overlaps}


def _human_meta_error(exc: Exception) -> str:
    """Bỏ tiền tố mã kỹ thuật [META_...] khỏi câu hiện cho người dùng.

    Mã vẫn nằm nguyên trong log và trong MetaApiError.category; ở đây chỉ lo
    câu chữ mà nhân viên Ads đọc — họ không cần và không hiểu mã đó.
    """
    text = str(exc).strip()
    match = re.match(r"^\[(META_[A-Z0-9_]+)\]\s*", text)
    return text[match.end():].strip() or text if match else text


def build_funnel_snapshot(flows, catalog, config, *, campaign_reader, audience_reader) -> dict:
    """Orchestrate injected readers; a Meta failure must not hide local flows."""
    warnings: list[str] = []
    try:
        live_campaigns = campaign_reader(config).get("campaigns") or []
    except Exception as exc:
        live_campaigns = []
        warnings.append(f"Chưa đọc được chiến dịch Meta: {_human_meta_error(exc)}")
    try:
        audience_assets = audience_reader(config).get("audiences") or []
    except Exception as exc:
        audience_assets = []
        warnings.append(f"Chưa đọc được tệp Meta: {_human_meta_error(exc)}")
    return {
        **build_funnel_map(flows, catalog, live_campaigns=live_campaigns, audience_assets=audience_assets),
        "warnings": warnings,
    }
