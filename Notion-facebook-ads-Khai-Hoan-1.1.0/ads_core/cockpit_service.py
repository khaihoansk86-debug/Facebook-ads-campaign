"""Backend data & live control helpers for the AI-First Meta Ads Cockpit."""

from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ads_core.ai_activity_service import DEFAULT_AI_ACTIVITY_PATH, list_ai_activities, record_ai_activity
from ads_core.meta_runtime_credential_service import list_runtime_meta_profiles
from ads_core.meta_service import (
    DEFAULT_META_LEDGER_PATH,
    MetaApiError,
    MetaClient,
    MetaConfig,
    MetaValidationError,
    get_meta_audiences,
    get_meta_connection_assets,
)

DEFAULT_ENV_PATH = Path(__file__).resolve().parent.parent / ".env"
DEFAULT_WATCHDOG_PATH = Path(__file__).resolve().parent.parent / ".web_state" / "camp_watchdog.json"
DEFAULT_WATCHDOG_POLICY_PATH = Path(__file__).resolve().parent.parent / ".web_state" / "watchdog_policy.json"
DEFAULT_DAILY_BRIEF_DIR = Path(__file__).resolve().parent.parent / ".web_state" / "daily_briefs"
DEFAULT_PROJECTS_PATH = Path(__file__).resolve().parent.parent / ".web_state" / "meta_projects.json"
_WATCHDOG_LOCK = threading.RLock()
_PROJECTS_LOCK = threading.RLock()
_DEFAULT_VND_PER_USD = 25400
_PROJECT_MODELS = {"SPA_MESSAGING", "PIXEL_ECOM", "HYBRID"}

_ACCOUNT_STATUS_LABELS = {
    1: "Đang hoạt động",
    2: "Bị vô hiệu hóa",
    3: "Chưa thanh toán / Đã bỏ",
    7: "Chờ duyệt thanh toán",
    9: "Đang ân hạn",
    100: "Đang đóng",
    101: "Đã đóng",
}

_REQUIRED_PERMISSIONS = (
    "ads_management",
    "ads_read",
    "business_management",
    "pages_manage_ads",
    "pages_read_engagement",
    "pages_show_list",
)


def _normalize_id_list(raw: Any) -> list[str]:
    if isinstance(raw, str):
        items = re.split(r"[\s,;]+", raw.strip())
    elif isinstance(raw, list):
        items = [str(x).strip() for x in raw]
    else:
        items = []
    seen: set[str] = set()
    out: list[str] = []
    for it in items:
        s = str(it or "").strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def _seed_default_projects() -> list[dict[str, Any]]:
    return [
        {
            "project_id": "khai-hoan-skincare",
            "name": "Khải Hoàn Skincare (Spa)",
            "model": "SPA_MESSAGING",
            "monthly_budget_vnd": 7000000,
            "page_ids": ["492651163923601", "520285991160651"],
            "pixel_ids": [],
            "keywords": ["skincare", "khsk", "peel", "meso", "mụn ẩn", "triệt lông", "phan thiết"],
        },
        {
            "project_id": "khai-hoan-derma",
            "name": "Nhà thuốc / Khải Hoàn Derma",
            "model": "HYBRID",
            "monthly_budget_vnd": 0,
            "page_ids": ["448549695017690", "111522715314869"],
            "pixel_ids": [],
            "keywords": ["derma", "nhà thuốc"],
        },
        {
            "project_id": "lyia-house",
            "name": "LYIA House (Thời trang)",
            "model": "PIXEL_ECOM",
            "monthly_budget_vnd": 0,
            "page_ids": ["645713185287997", "645782475285178"],
            "pixel_ids": [],
            "keywords": ["lyia"],
        },
    ]


def _normalize_project_entry(raw: dict[str, Any]) -> dict[str, Any]:
    name = str(raw.get("name") or raw.get("project_id") or "Dự án mới").strip()
    pid = str(raw.get("project_id") or "").strip().lower()
    if not pid:
        pid = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or f"proj-{int(datetime.now(timezone.utc).timestamp())}"
    model = str(raw.get("model") or "HYBRID").strip().upper()
    if model not in _PROJECT_MODELS:
        model = "HYBRID"
    try:
        budget = max(0, int(round(float(raw.get("monthly_budget_vnd") or 0))))
    except (TypeError, ValueError):
        budget = 0
    kws = [k.lower() for k in _normalize_id_list(raw.get("keywords"))]
    out: dict[str, Any] = {
        "project_id": pid,
        "name": name,
        "model": model,
        "monthly_budget_vnd": budget,
        "page_ids": _normalize_id_list(raw.get("page_ids")),
        "pixel_ids": _normalize_id_list(raw.get("pixel_ids")),
        "ad_account_ids": _normalize_id_list(raw.get("ad_account_ids")),
        "dataset_id": str(raw.get("dataset_id") or "").strip(),
        "geo_mode": str(raw.get("geo_mode") or "").strip().lower() if str(raw.get("geo_mode") or "").strip().lower() in {"locked_radius", "nationwide"} else "",
        "auto_reply_enabled": bool(raw.get("auto_reply_enabled", True)),
        "auto_capi_enabled": bool(raw.get("auto_capi_enabled", False)),
        "keywords": kws,
    }
    if isinstance(raw.get("sales_profile"), dict):
        sp = raw["sales_profile"]
        out["sales_profile"] = {
            k: v
            for k, v in {
                "address": str(sp.get("address") or "").strip(),
                "closing_cta": str(sp.get("closing_cta") or "").strip(),
                "trust_anchor": str(sp.get("trust_anchor") or "").strip(),
                "booking_noun": str(sp.get("booking_noun") or "").strip(),
                "discovery_focus": str(sp.get("discovery_focus") or "").strip(),
            }.items()
            if v
        }
    if isinstance(raw.get("page_overrides"), dict):
        po_clean: dict[str, dict[str, Any]] = {}
        for pg_key, ov in raw["page_overrides"].items():
            pg_id = str(pg_key).strip()
            if not pg_id or not isinstance(ov, dict):
                continue
            entry_ov: dict[str, Any] = {}
            for sk in ("branch_name", "address", "hotline", "dataset_id", "closing_cta", "booking_noun", "trust_anchor"):
                val = str(ov.get(sk) or "").strip()
                if val:
                    entry_ov[sk] = val
            for bk in ("auto_reply_enabled", "silent_followup_enabled"):
                if bk in ov:
                    entry_ov[bk] = bool(ov[bk])
            if entry_ov:
                po_clean[pg_id] = entry_ov
        if po_clean:
            out["page_overrides"] = po_clean
    return out


def list_meta_projects(*, projects_path: Path = DEFAULT_PROJECTS_PATH) -> list[dict[str, Any]]:
    with _PROJECTS_LOCK:
        p = Path(projects_path)
        if not p.is_file():
            seeded = _seed_default_projects()
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps({"projects": seeded}, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(p)
            return seeded
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
            items = doc.get("projects") if isinstance(doc, dict) else (doc if isinstance(doc, list) else [])
            if isinstance(items, list):
                return [_normalize_project_entry(x) for x in items if isinstance(x, dict)]
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            pass
        return _seed_default_projects()


def save_meta_project(
    payload: dict[str, Any],
    *,
    projects_path: Path = DEFAULT_PROJECTS_PATH,
    activity_store: Path = DEFAULT_AI_ACTIVITY_PATH,
) -> dict[str, Any]:
    if not isinstance(payload, dict) or not str(payload.get("name") or "").strip():
        raise MetaValidationError("Cần nhập Tên dự án.")
    entry = _normalize_project_entry(payload)
    if entry["project_id"] in {"all", "unassigned"}:
        raise MetaValidationError("Mã dự án không hợp lệ.")
    with _PROJECTS_LOCK:
        items = list_meta_projects(projects_path=projects_path)
        replaced = False
        for idx, cur in enumerate(items):
            if cur["project_id"] == entry["project_id"]:
                items[idx] = entry
                replaced = True
                break
        if not replaced:
            items.append(entry)
        p = Path(projects_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps({"projects": items}, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(p)
    record_ai_activity(
        "cockpit_project_save",
        actor="Operator UI",
        access="write",
        status="OK",
        summary=f"Lưu cấu hình dự án '{entry['name']}' ({entry['model']}, {len(entry['page_ids'])} Page, {len(entry['pixel_ids'])} Pixel).",
        metadata=entry,
        store_path=activity_store,
    )
    return {"project": entry, "projects": items}


def delete_meta_project(
    project_id: str,
    *,
    projects_path: Path = DEFAULT_PROJECTS_PATH,
    activity_store: Path = DEFAULT_AI_ACTIVITY_PATH,
) -> dict[str, Any]:
    pid = str(project_id or "").strip().lower()
    if not pid:
        raise MetaValidationError("Thiếu project_id cần xóa.")
    with _PROJECTS_LOCK:
        items = list_meta_projects(projects_path=projects_path)
        new_items = [x for x in items if x["project_id"] != pid]
        if len(new_items) == len(items):
            raise MetaValidationError("Không tìm thấy dự án cần xóa.")
        p = Path(projects_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps({"projects": new_items}, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(p)
    record_ai_activity(
        "cockpit_project_delete",
        actor="Operator UI",
        access="write",
        status="OK",
        summary=f"Xóa dự án '{pid}' khỏi cấu hình thống kê.",
        metadata={"project_id": pid},
        store_path=activity_store,
    )
    return {"deleted": True, "project_id": pid, "projects": new_items}


def _resolve_ad_project(
    page_id: str,
    pixel_id: str,
    campaign_name: str,
    adset_name: str,
    projects: list[dict[str, Any]],
) -> tuple[str, str, str]:
    pg = str(page_id or "").strip()
    px = str(pixel_id or "").strip()
    if pg:
        for pr in projects:
            if pg in (pr.get("page_ids") or []):
                return pr["project_id"], pr["name"], pr["model"]
    if px:
        for pr in projects:
            if px in (pr.get("pixel_ids") or []):
                return pr["project_id"], pr["name"], pr["model"]
    hay = f"{campaign_name} {adset_name}".lower()
    for pr in projects:
        if any(kw and kw in hay for kw in (pr.get("keywords") or [])):
            return pr["project_id"], pr["name"], pr["model"]
    return "UNASSIGNED", "Chưa gán Dự án", "HYBRID"


def _to_vnd_approx(amount: float, currency: str, vnd_per_usd: int = _DEFAULT_VND_PER_USD) -> int:
    c = str(currency or "USD").upper()
    if c == "VND":
        return int(round(float(amount or 0)))
    return int(round(float(amount or 0) * vnd_per_usd))


def _preset_estimated_days(preset: str, observed_days: int) -> int:
    if observed_days > 0:
        return observed_days
    return {
        "today": 1,
        "yesterday": 1,
        "last_3d": 3,
        "last_7d": 7,
        "last_14d": 14,
        "last_30d": 30,
        "this_month": max(1, datetime.now(timezone(timedelta(hours=7))).day),
        "last_month": 30,
    }.get(preset, 7)


def _format_money(minor_value: Any, currency: str) -> str:
    try:
        amount = float(minor_value or 0)
    except (TypeError, ValueError):
        return "-"
    cur = str(currency or "").upper()
    if cur == "VND":
        return f"{int(round(amount)):,}đ"
    if cur == "USD":
        return f"${amount / 100.0:,.2f}"
    return f"{amount:,.0f} {cur}".strip()


def _parse_minor_budget(major_amount: Any, currency: str) -> int:
    try:
        value = float(major_amount)
    except (TypeError, ValueError) as exc:
        raise MetaValidationError("Ngân sách nhập vào không hợp lệ.") from exc
    if value <= 0:
        raise MetaValidationError("Ngân sách phải lớn hơn 0.")
    cur = str(currency or "").upper()
    if cur == "VND":
        return int(round(value))
    return int(round(value * 100))


def _extract_flex_terms(spec: Any, bucket: dict[str, list[str]]) -> None:
    if not isinstance(spec, dict):
        return
    mapping = {
        "interests": "Sở thích",
        "behaviors": "Hành vi",
        "life_events": "Sự kiện đời sống",
        "work_positions": "Chức danh",
        "work_employers": "Nơi làm việc",
        "industries": "Ngành nghề",
        "family_statuses": "Gia đình",
        "education_statuses": "Học vấn",
    }
    for key, label in mapping.items():
        vals = spec.get(key)
        if not isinstance(vals, list):
            continue
        target_list = bucket.setdefault(label, [])
        for item in vals:
            name = str(item.get("name") or item.get("id") or "").strip() if isinstance(item, dict) else str(item or "").strip()
            if name and name not in target_list:
                target_list.append(name)


def _summarize_targeting(targeting: Any) -> dict[str, Any]:
    t = targeting if isinstance(targeting, dict) else {}
    geo = t.get("geo_locations") if isinstance(t.get("geo_locations"), dict) else {}
    cities = geo.get("cities") or []
    regions = geo.get("regions") or []
    countries = geo.get("countries") or []
    loc_types = [str(x).lower() for x in (geo.get("location_types") or []) if x]
    loc_set = set(loc_types)
    if loc_set == {"home"}:
        loc_type_label = "Chỉ người đang sống tại vị trí (home)"
    elif loc_set == {"frequently_in", "home"}:
        loc_type_label = "Sống tại & thường xuyên ở vị trí (bỏ khách vãng lai)"
    elif loc_set == {"recent"}:
        loc_type_label = "Người gần đây ở vị trí"
    elif "home" in loc_set and "recent" in loc_set:
        loc_type_label = "Sống tại hoặc mới ghé gần đây (gồm vãng lai)"
    elif loc_types:
        loc_type_label = ", ".join(loc_types)
    else:
        loc_type_label = "Mặc định Meta"

    geo_parts = []
    for city in cities[:4]:
        if isinstance(city, dict):
            name = str(city.get("name") or city.get("key") or "").strip()
            rad = city.get("radius")
            geo_parts.append(f"{name} +{rad}km" if rad else name)
    for reg in regions[:4]:
        if isinstance(reg, dict):
            name = str(reg.get("name") or reg.get("key") or "").strip()
            if name and name not in geo_parts:
                geo_parts.append(name)
    if not geo_parts and countries:
        geo_parts = [str(c) for c in countries[:3]]

    genders = t.get("genders") or []
    gender_label = "Nữ" if genders == [2] else ("Nam" if genders == [1] else "Tất cả")
    inc = [
        {"id": str(x.get("id") or ""), "name": str(x.get("name") or x.get("id") or "")}
        for x in (t.get("custom_audiences") or [])
        if isinstance(x, dict)
    ]
    exc = [
        {"id": str(x.get("id") or ""), "name": str(x.get("name") or x.get("id") or "")}
        for x in (t.get("excluded_custom_audiences") or [])
        if isinstance(x, dict)
    ]

    flex_bucket: dict[str, list[str]] = {}
    _extract_flex_terms(t, flex_bucket)
    for block in (t.get("flexible_spec") or []):
        _extract_flex_terms(block, flex_bucket)
    interest_list = flex_bucket.get("Sở thích", [])
    behavior_list = flex_bucket.get("Hành vi", [])
    other_traits: list[str] = []
    for k, vals in flex_bucket.items():
        if k not in {"Sở thích", "Hành vi"} and vals:
            other_traits.append(f"{k}: {', '.join(vals[:4])}")
    detailed_parts = []
    if interest_list:
        detailed_parts.append("Sở thích: " + ", ".join(interest_list[:6]) + (f" (+{len(interest_list) - 6})" if len(interest_list) > 6 else ""))
    if behavior_list:
        detailed_parts.append("Hành vi: " + ", ".join(behavior_list[:6]) + (f" (+{len(behavior_list) - 6})" if len(behavior_list) > 6 else ""))
    detailed_parts.extend(other_traits[:3])

    auto = t.get("targeting_automation") if isinstance(t.get("targeting_automation"), dict) else {}
    adv_flag = auto.get("advantage_audience")
    if adv_flag == 0 or str(adv_flag) == "0":
        adv_mode = "locked"
        adv_label = "Khóa cứng ban đầu"
    elif adv_flag is not None:
        adv_mode = "advantage_plus"
        adv_label = "Advantage+ (có thể mở rộng)"
    else:
        adv_mode = "default"
        adv_label = "Mặc định / Ban đầu"

    indiv = auto.get("individual_setting") if isinstance(auto.get("individual_setting"), dict) else {}
    geo_opt = indiv.get("geo")
    geo_locked = geo_opt == 0 or str(geo_opt) == "0"
    geo_lock_label = "Khóa cứng Vùng (geo=0)" if geo_locked else "Chưa tắt mở rộng vùng (thiếu geo=0)"

    return {
        "age_min": t.get("age_min") or 18,
        "age_max": t.get("age_max") or 65,
        "gender_label": gender_label,
        "geo_summary": ", ".join(p for p in geo_parts if p) or "Chưa đặt khu vực",
        "location_types": loc_types,
        "location_type_label": loc_type_label,
        "geo_locked": geo_locked,
        "geo_lock_label": geo_lock_label,
        "interests": interest_list,
        "behaviors": behavior_list,
        "detailed_targeting_summary": " · ".join(detailed_parts) if detailed_parts else "Target rộng (không gắn sở thích/hành vi)",
        "advantage_audience": adv_flag,
        "advantage_mode": adv_mode,
        "advantage_label": adv_label,
        "positions": [str(p) for p in (t.get("facebook_positions") or [])],
        "included_audiences": inc,
        "excluded_audiences": exc,
    }


def _ads_manager_url(ad_account_id: str, path: str = "campaigns") -> str:
    digits = str(ad_account_id or "").removeprefix("act_").strip()
    return f"https://adsmanager.facebook.com/adsmanager/manage/{path}?act={digits}"


def _build_handoff_items(
    *,
    token_info: dict[str, Any],
    active_page: dict[str, Any] | None,
    active_account: dict[str, Any] | None,
    audiences: list[dict[str, Any]],
    campaigns: list[dict[str, Any]],
    ad_account_id: str,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    digits = str(ad_account_id or "").removeprefix("act_").strip()
    audiences_link = f"https://adsmanager.facebook.com/adsmanager/audiences?act={digits}"

    if not token_info.get("has_business_management"):
        items.append({
            "severity": "warn",
            "title": "Token chưa có quyền business_management",
            "detail": "Tích thêm business_management khi tạo mã System User ở BM Chính để đọc đủ tài sản liên BM.",
            "url": "https://business.facebook.com/settings/system-users",
            "action_label": "Mở System Users",
        })

    if active_page and not active_page.get("has_manage_task"):
        items.append({
            "severity": "warn",
            "title": f"Page '{active_page.get('name')}' mới có quyền một phần",
            "detail": "Nâng quyền System User lên Toàn quyền (MANAGE) trong BM Chính để tránh thiếu quyền sửa/tạo tài sản.",
            "url": "https://business.facebook.com/settings/system-users",
            "action_label": "Mở quyền Page",
        })

    if active_account and active_account.get("account_status") not in (None, 1):
        items.append({
            "severity": "danger",
            "title": f"TKQC đang ở trạng thái: {active_account.get('status_label')}",
            "detail": "Cần chuyển sang TKQC đang hoạt động hoặc kiểm tra thanh toán trên Meta.",
            "url": _ads_manager_url(ad_account_id),
            "action_label": "Mở Ads Manager",
        })

    aud_names = " ".join(str(a.get("name") or "").casefold() for a in audiences)
    if not audiences:
        items.append({
            "severity": "warn",
            "title": "TKQC chưa có Custom Audience nào",
            "detail": "API không tự tạo được tệp ENGAGEMENT ở App Dev (#2654). Bấm tạo tay 1 lần ở trang Đối tượng.",
            "url": audiences_link,
            "action_label": "Mở Đối tượng Meta",
        })
    elif "tuong tac" not in aud_names and "engaged" not in aud_names:
        items.append({
            "severity": "warn",
            "title": "Thiếu tệp Tương tác Page 365d cho T3",
            "detail": "Tạo thêm 1 tệp Tương tác Page trên Ads Manager UI rồi AI gắn vào T3.",
            "url": audiences_link,
            "action_label": "Tạo tệp ấm",
        })

    for camp in campaigns:
        camp_pid = str(camp.get("project_id") or "")
        camp_pname = str(camp.get("project_name") or "")
        camp_acc_id = str(camp.get("account_id") or ad_account_id)
        for adset in camp.get("adsets") or []:
            tgt = adset.get("targeting") or {}
            if adset.get("effective_status") == "ACTIVE" and not tgt.get("excluded_audiences"):
                items.append({
                    "severity": "info",
                    "project_id": camp_pid,
                    "project_name": camp_pname,
                    "account_id": camp_acc_id,
                    "title": f"Nhóm đang chạy '{adset.get('name')}' chưa loại trừ tệp Đã nhắn tin",
                    "detail": "Nếu muốn tránh lặp người vừa inbox, có thể gắn loại trừ tệp Đã nhắn tin 365d.",
                    "url": _ads_manager_url(camp_acc_id),
                    "action_label": "Xem nhóm",
                })
            for ad in adset.get("ads") or []:
                eff = str(ad.get("effective_status") or "").upper()
                if eff in {"DISAPPROVED", "WITH_ISSUES"}:
                    items.append({
                        "severity": "danger",
                        "project_id": camp_pid,
                        "project_name": camp_pname,
                        "account_id": camp_acc_id,
                        "title": f"Quảng cáo bị lỗi/từ chối: {ad.get('name')}",
                        "detail": f"Trạng thái hiện tại: {eff}. Kiểm tra lý do vi phạm chính sách trong Ads Manager.",
                        "url": _ads_manager_url(camp_acc_id, "ads"),
                        "action_label": "Kiểm tra Ad",
                    })
    return items


def _group_pages_by_bm(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[str, dict[str, Any]] = {}
    for p in pages:
        bid = str(p.get("business_id") or "")
        bname = str(p.get("business_name") or "").strip() or "Chưa gắn BM / Cá nhân"
        key = bid or bname
        if key not in groups:
            groups[key] = {
                "business_id": bid,
                "business_name": bname,
                "pages": [],
            }
        groups[key]["pages"].append(p)
    result = list(groups.values())
    result.sort(key=lambda g: (not any(p.get("is_default") for p in g["pages"]), -len(g["pages"]), g["business_name"].casefold()))
    return result


def get_cockpit_snapshot(
    config: MetaConfig,
    *,
    client: MetaClient | None = None,
    projects_path: Path = DEFAULT_PROJECTS_PATH,
) -> dict[str, Any]:
    """Return unified Project-First Cockpit state: projects, token, pages, ad accounts, audiences, and multi-TKQC live campaigns."""
    config.validate()
    api = client or MetaClient(config)
    warnings: list[str] = []

    me_user: dict[str, Any] = {}
    granted_perms: list[str] = []
    try:
        me_user = api.get("me", fields="id,name")
        perm_rows = api.get("me/permissions").get("data", [])
        granted_perms = sorted(
            str(p.get("permission") or "")
            for p in perm_rows
            if isinstance(p, dict) and p.get("status") == "granted"
        )
    except MetaApiError as exc:
        warnings.append(f"Không kiểm tra được chi tiết token: {exc}")

    assets = get_meta_connection_assets(config, api)
    warnings.extend(assets.get("warnings") or [])

    raw_accounts = list(assets.get("accounts") or [])
    active_account: dict[str, Any] = {
        "id": config.ad_account_id,
        "name": config.ad_account_id,
        "account_status": None,
        "status_label": "Không xác định",
        "currency": "",
        "timezone_name": "",
        "amount_spent_display": "-",
        "business_id": "",
        "business_name": "",
        "funding_source": "",
    }
    try:
        acc = api.get(
            config.ad_account_id,
            fields="id,name,account_status,currency,timezone_name,amount_spent,business{id,name},funding_source_details{display_string}",
        )
        cur = str(acc.get("currency") or "")
        status_code = acc.get("account_status")
        funding = (acc.get("funding_source_details") or {}).get("display_string") or ""
        biz = acc.get("business") if isinstance(acc.get("business"), dict) else {}
        active_account = {
            "id": str(acc.get("id") or config.ad_account_id),
            "name": str(acc.get("name") or config.ad_account_id),
            "account_status": status_code,
            "status_label": _ACCOUNT_STATUS_LABELS.get(status_code, f"Trạng thái {status_code}"),
            "currency": cur,
            "timezone_name": str(acc.get("timezone_name") or ""),
            "amount_spent_display": _format_money(acc.get("amount_spent"), cur),
            "business_id": str(biz.get("id") or ""),
            "business_name": str(biz.get("name") or ""),
            "funding_source": str(funding),
        }
    except MetaApiError as exc:
        warnings.append(f"Không đọc được chi tiết TKQC {config.ad_account_id}: {exc}")

    pages = []
    active_page = None
    for p in assets.get("pages") or []:
        tasks = list(p.get("tasks") or [])
        item = {
            **p,
            "has_manage_task": "MANAGE" in tasks,
            "is_default": str(p.get("id") or "") == config.page_id,
        }
        pages.append(item)
        if item["is_default"]:
            active_page = item

    audiences: list[dict[str, Any]] = []
    try:
        audiences = get_meta_audiences(config, api).get("audiences") or []
    except MetaApiError as exc:
        warnings.append(f"Không đọc được Custom Audiences: {exc}")

    projects = list_meta_projects(projects_path=projects_path)
    cur = active_account.get("currency") or "USD"
    campaigns: list[dict[str, Any]] = []
    seen_acc_ids: set[str] = set()
    scan_accounts: list[dict[str, Any]] = [{
        "id": config.ad_account_id,
        "name": active_account.get("name") or config.ad_account_id,
        "currency": cur,
        "account_status": active_account.get("account_status"),
    }]
    seen_acc_ids.add(config.ad_account_id)
    raw_by_id = {str(a.get("id") or ""): a for a in raw_accounts if isinstance(a, dict) and a.get("id")}
    for p in projects:
        if not isinstance(p, dict):
            continue
        for aid in (p.get("ad_account_ids") or []):
            aid_s = str(aid or "").strip()
            if not aid_s or aid_s in seen_acc_ids:
                continue
            acc_item = raw_by_id.get(aid_s) or {"id": aid_s, "name": aid_s, "currency": cur, "account_status": 1}
            if acc_item.get("account_status") == 1:
                seen_acc_ids.add(aid_s)
                scan_accounts.append(acc_item)
    for acc_item in raw_accounts:
        aid = str(acc_item.get("id") or "")
        if not aid or aid in seen_acc_ids:
            continue
        if acc_item.get("account_status") == 1:
            seen_acc_ids.add(aid)
            scan_accounts.append(acc_item)
        if len(scan_accounts) >= 8:
            break

    for acc_item in scan_accounts:
        scan_acc_id = str(acc_item.get("id") or config.ad_account_id)
        scan_acc_name = str(acc_item.get("name") or scan_acc_id)
        scan_cur = str(acc_item.get("currency") or cur or "USD").upper()
        try:
            raw_camps = api.get(
                f"{scan_acc_id}/campaigns",
                fields=(
                    "id,name,objective,status,effective_status,daily_budget,lifetime_budget,created_time,"
                    "adsets.limit(30){id,name,status,effective_status,daily_budget,lifetime_budget,"
                    "budget_remaining,optimization_goal,destination_type,promoted_object{page_id,pixel_id},targeting,"
                    "ads.limit(30){id,name,status,effective_status,creative{effective_object_story_id,object_story_spec{page_id}}}}"
                ),
                limit=25,
            ).get("data", [])
            for c in raw_camps:
                adsets = []
                camp_page_id = ""
                camp_pixel_id = ""
                first_adset_name = ""
                for s in ((c.get("adsets") or {}).get("data") or []):
                    if not first_adset_name:
                        first_adset_name = str(s.get("name") or "")
                    promo = s.get("promoted_object") if isinstance(s.get("promoted_object"), dict) else {}
                    set_page_id = str(promo.get("page_id") or "").strip()
                    set_pixel_id = str(promo.get("pixel_id") or "").strip()
                    ads = []
                    for ad in ((s.get("ads") or {}).get("data") or []):
                        cre = ad.get("creative") if isinstance(ad.get("creative"), dict) else {}
                        story_id = str(cre.get("effective_object_story_id") or "")
                        oss = cre.get("object_story_spec") if isinstance(cre.get("object_story_spec"), dict) else {}
                        ad_page_id = str(oss.get("page_id") or "").strip()
                        if not ad_page_id and "_" in story_id:
                            ad_page_id = story_id.split("_", 1)[0].strip()
                        if ad_page_id and not set_page_id:
                            set_page_id = ad_page_id
                        ads.append({
                            "id": str(ad.get("id") or ""),
                            "name": str(ad.get("name") or ""),
                            "status": str(ad.get("status") or ""),
                            "effective_status": str(ad.get("effective_status") or ""),
                            "object_story_id": story_id,
                            "page_id": ad_page_id,
                        })
                    if set_page_id and not camp_page_id:
                        camp_page_id = set_page_id
                    if set_pixel_id and not camp_pixel_id:
                        camp_pixel_id = set_pixel_id
                    daily = s.get("daily_budget")
                    life = s.get("lifetime_budget")
                    budget_mode = "Trọn đời" if int(life or 0) > 0 else "Hàng ngày"
                    budget_minor = life if int(life or 0) > 0 else daily
                    adsets.append({
                        "id": str(s.get("id") or ""),
                        "name": str(s.get("name") or ""),
                        "funnel_tag": _detect_funnel_tag(str(c.get("name") or ""), str(s.get("name") or ""), ""),
                        "status": str(s.get("status") or ""),
                        "effective_status": str(s.get("effective_status") or ""),
                        "optimization_goal": str(s.get("optimization_goal") or ""),
                        "destination_type": str(s.get("destination_type") or ""),
                        "page_id": set_page_id,
                        "pixel_id": set_pixel_id,
                        "budget_mode": budget_mode,
                        "budget_minor": str(budget_minor or "0"),
                        "budget_display": _format_money(budget_minor, scan_cur),
                        "budget_remaining_display": _format_money(s.get("budget_remaining"), scan_cur),
                        "targeting": _summarize_targeting(s.get("targeting")),
                        "ads": ads,
                    })
                adsets.sort(key=lambda item: (item["effective_status"] != "ACTIVE", item["name"].casefold()))
                cname = str(c.get("name") or "")
                proj_id, proj_name, proj_model = _resolve_ad_project(
                    camp_page_id,
                    camp_pixel_id,
                    cname,
                    first_adset_name,
                    projects,
                )
                campaigns.append({
                    "id": str(c.get("id") or ""),
                    "name": cname,
                    "objective": str(c.get("objective") or ""),
                    "status": str(c.get("status") or ""),
                    "effective_status": str(c.get("effective_status") or ""),
                    "created_time": str(c.get("created_time") or ""),
                    "account_id": scan_acc_id,
                    "account_name": scan_acc_name,
                    "currency": scan_cur,
                    "page_id": camp_page_id,
                    "pixel_id": camp_pixel_id,
                    "project_id": proj_id,
                    "project_name": proj_name,
                    "project_model": proj_model,
                    "adsets": adsets,
                })
        except MetaApiError as exc:
            warnings.append(f"Không đọc được chiến dịch trên TKQC {scan_acc_id}: {exc}")
    campaigns.sort(key=lambda item: (item["effective_status"] != "ACTIVE", item["created_time"] or ""), reverse=False)
    campaigns.sort(key=lambda item: (item["effective_status"] != "ACTIVE", item.get("account_id") != config.ad_account_id))

    token_info = {
        "system_user_id": str(me_user.get("id") or ""),
        "system_user_name": str(me_user.get("name") or "Đã cấu hình"),
        "api_version": config.api_version,
        "granted_permissions": granted_perms,
        "missing_permissions": [p for p in _REQUIRED_PERMISSIONS if p not in granted_perms],
        "has_business_management": "business_management" in granted_perms,
        "has_ads_management": "ads_management" in granted_perms,
    }

    handoff_items = _build_handoff_items(
        token_info=token_info,
        active_page=active_page,
        active_account=active_account,
        audiences=audiences,
        campaigns=campaigns,
        ad_account_id=config.ad_account_id,
    )

    pages_by_bm = _group_pages_by_bm(pages)
    bm_profiles = list_runtime_meta_profiles()
    campaign_history = get_cockpit_campaign_history(active_account_id=config.ad_account_id)

    available_pixels: list[dict[str, Any]] = []
    seen_px: set[str] = set()
    for acc_item in raw_accounts:
        for px in acc_item.get("pixels") or []:
            px_id = str(px.get("id") or "").strip()
            if px_id and px_id not in seen_px:
                seen_px.add(px_id)
                available_pixels.append(px)
    if not available_pixels and config.ad_account_id:
        try:
            for px in api.get(f"{config.ad_account_id}/adspixels", fields="id,name", limit=30).get("data", []):
                px_id = str(px.get("id") or "").strip()
                if px_id and px_id not in seen_px:
                    seen_px.add(px_id)
                    available_pixels.append({
                        "id": px_id,
                        "name": str(px.get("name") or px_id),
                        "account_id": config.ad_account_id,
                        "account_name": active_account.get("name") or config.ad_account_id,
                    })
        except MetaApiError:
            pass

    return {
        "token": token_info,
        "bm_profiles": bm_profiles,
        "projects": projects,
        "active_page": active_page or {"id": config.page_id, "name": config.page_id, "has_manage_task": False},
        "active_account": active_account,
        "accounts": raw_accounts,
        "available_pixels": available_pixels,
        "pages": pages,
        "pages_by_bm": pages_by_bm,
        "audiences": audiences,
        "campaigns": campaigns,
        "campaign_history": campaign_history,
        "handoff_items": handoff_items,
        "ads_manager_url": _ads_manager_url(config.ad_account_id),
        "audiences_manager_url": f"https://adsmanager.facebook.com/adsmanager/audiences?act={str(config.ad_account_id).removeprefix('act_')}",
        "warnings": warnings,
    }


_VALID_ANALYTICS_PRESETS = {
    "today",
    "yesterday",
    "last_7d",
    "last_14d",
    "last_30d",
    "this_month",
    "last_month",
    "maximum",
}


def _extract_action_count(actions: Any, *action_types: str) -> int:
    mapping: dict[str, float] = {}
    if isinstance(actions, list):
        for item in actions:
            if isinstance(item, dict) and item.get("action_type"):
                try:
                    mapping[str(item["action_type"])] = float(item.get("value") or 0)
                except (TypeError, ValueError):
                    pass
    elif isinstance(actions, dict):
        for k, v in actions.items():
            try:
                mapping[str(k)] = float(v or 0)
            except (TypeError, ValueError):
                pass
    for key in action_types:
        if key in mapping and mapping[key] > 0:
            return int(round(mapping[key]))
    return 0


def _detect_funnel_tag(campaign_name: str, adset_name: str, ad_name: str) -> str:
    # Check adset/ad names first so multi-stage campaigns ("T2 và T3") don't misclassify T2 adsets as T3.
    for text in (f"{adset_name} {ad_name}".upper(), str(campaign_name or "").upper()):
        if re.search(r"T1\s*\+\s*T2", text):
            return "T1+T2"
        if re.search(r"\[?\bT1\b\]?|THRUPLAY|NUÔI TỆP|NUOI TEP", text):
            return "T1"
        if re.search(r"\[?\bT2[A-Z]?\b\]?|THU HÚT TIN NHẮN|TIN NHAN", text):
            return "T2"
        if re.search(r"\[?\bT3\b\]?|CHỐT ẤM|CHOT AM", text):
            return "T3"
    return "Khác"


def _classify_purpose_tag(
    *,
    funnel_tag: str,
    campaign_objective: str,
    optimization_goal: str,
    destination_type: str,
    leads: int,
    purchases: int,
) -> str:
    obj = str(campaign_objective or "").upper()
    opt = str(optimization_goal or "").upper()
    dest = str(destination_type or "").upper()
    if opt in {"THRUPLAY", "TWO_SECOND_CONTINUOUS_VIDEO_VIEWS"} or obj == "OUTCOME_AWARENESS":
        return "T1_VIDEO"
    if funnel_tag == "T1" and opt != "CONVERSATIONS" and "MESSAGING" not in dest:
        return "T1_VIDEO"
    if funnel_tag == "T3":
        return "T3_RETARGET"
    if funnel_tag == "T2" or opt == "CONVERSATIONS" or "MESSAGING" in dest:
        return "T2_MESSAGES"
    if obj in {"OUTCOME_LEADS", "OUTCOME_SALES", "LEAD_GENERATION", "CONVERSIONS"} or leads > 0 or purchases > 0:
        return "LEAD_SALES"
    return "OTHER"


def _diagnose_analytics_ad(
    *,
    spend: float,
    impressions: int,
    frequency: float,
    cpm: float,
    ctr: float,
    messages: int,
    thruplay: int,
    video_p75: int,
    funnel_tag: str,
    status: str,
    currency: str,
    purpose_tag: str = "",
    has_exclusion: bool | None = None,
    leads: int = 0,
    purchases: int = 0,
    add_to_cart: int = 0,
    view_content: int = 0,
    pixel_id: str = "",
    optimization_goal: str = "",
    campaign_objective: str = "",
) -> tuple[str, str, str]:
    cur = str(currency or "USD").upper()
    no_msg_threshold = 60000.0 if cur == "VND" else 2.5
    obj_u = str(campaign_objective or "").upper()
    opt_u = str(optimization_goal or "").upper()
    is_pixel_or_sales = (
        purpose_tag == "LEAD_SALES"
        or bool(pixel_id)
        or obj_u in {"OUTCOME_SALES", "CONVERSIONS", "OUTCOME_LEADS", "LEAD_GENERATION"}
        or "OFFSITE_CONVERSIONS" in opt_u
        or purchases > 0
        or add_to_cart > 0
    )
    is_awareness_only = (
        purpose_tag == "T1_VIDEO"
        or funnel_tag == "T1"
        or obj_u in {"OUTCOME_AWARENESS", "BRAND_AWARENESS", "REACH", "VIDEO_VIEWS"}
        or opt_u in {"THRUPLAY", "TWO_SECOND_CONTINUOUS_VIDEO_VIEWS", "REACH", "IMPRESSIONS", "AD_RECALL_LIFT"}
    )
    if status != "ACTIVE" and spend == 0:
        return "PAUSED", "Đang tắt", "Không phát sinh chi tiêu trong kỳ."
    if purpose_tag == "T3_RETARGET" and has_exclusion is False and status == "ACTIVE":
        return (
            "NO_EXCLUSION",
            "Thiếu loại trừ",
            "Nhóm chốt ấm T3 chưa loại trừ tệp Đã nhắn tin 365d; dễ trùng khách.",
        )
    freq_limit = 3.5 if purpose_tag == "T3_RETARGET" else (2.8 if is_awareness_only else 2.5)
    if frequency >= freq_limit:
        return (
            "FATIGUE_FREQ",
            "Mỏi tần suất",
            f"Frequency {frequency:.2f} >= {freq_limit:.1f}; kiểm tra loại trừ hoặc thay creative mới.",
        )
    if is_awareness_only and funnel_tag not in {"T2", "T3"} and "CONVERSATIONS" not in opt_u:
        if spend >= no_msg_threshold and thruplay == 0 and "THRUPLAY" in opt_u:
            spent_txt = f"{int(round(spend)):,}đ" if cur == "VND" else f"${spend:.2f}"
            return (
                "PAUSE_CANDIDATE",
                "Yếu ThruPlay",
                f"Đã chi {spent_txt} nhưng 0 ThruPlay; cần kiểm tra hook 3 giây đầu.",
            )
        if thruplay > 0 or impressions > 0:
            return (
                "KEEP_T1",
                "Phủ / Kéo tệp Video" if funnel_tag != "T1" else "Kéo tệp T1",
                f"CPM {'{:,.0f}đ'.format(cpm) if cur == 'VND' else f'${cpm:.2f}'} · {thruplay} ThruPlay · {video_p75} xem >75%.",
            )
    if is_pixel_or_sales:
        conv = leads + purchases
        if conv > 0:
            cpa = spend / conv
            cpa_txt = f"{int(round(cpa)):,}đ" if cur == "VND" else f"${cpa:.2f}"
            return "KEEP_WIN", "Ra chuyển đổi", f"{conv} Lead/Đơn ({cpa_txt}/KQ) · CTR {ctr:.2f}%."
        if add_to_cart > 0:
            return "MONITOR", "Có Giỏ hàng (ATC)", f"{add_to_cart} ATC · {view_content} Xem SP; chờ chốt đơn Pixel."
        if conv == 0 and spend >= no_msg_threshold * 1.5:
            spent_txt = f"{int(round(spend)):,}đ" if cur == "VND" else f"${spend:.2f}"
            return (
                "PAUSE_CANDIDATE",
                "Chưa ra Lead/Đơn",
                f"Đã chi {spent_txt} nhưng 0 Lead/Đơn; kiểm tra lại Form, Pixel hoặc trang đích.",
            )
        if spend > 0:
            return "MONITOR", "Đang học Pixel", f"{view_content} Xem SP · CTR {ctr:.2f}% — theo dõi đủ 48–72h."
    if messages == 0 and spend >= no_msg_threshold:
        spent_txt = f"{int(round(spend)):,}đ" if cur == "VND" else f"${spend:.2f}"
        return (
            "PAUSE_CANDIDATE",
            "Cân nhắc tắt",
            f"Đã chi {spent_txt} nhưng 0 tin nhắn; kiểm tra lại hook/CTA.",
        )
    if messages > 0 and ctr >= 1.5:
        cpr = spend / messages
        cpr_txt = f"{int(round(cpr)):,}đ" if cur == "VND" else f"${cpr:.2f}"
        return "KEEP_WIN", "Hiệu quả tốt", f"{messages} tin nhắn ({cpr_txt}/tin) · CTR {ctr:.2f}%."
    if spend > 0:
        return "MONITOR", "Đang theo dõi", "Giữ ổn định đủ 48–72h trước khi lọc cắt."
    return "NO_DELIVERY", "Chưa cắn tiền", "Kiểm tra trạng thái nhóm/bài quảng cáo."


def _sum_action_values(action_values: Any, *action_types: str) -> float:
    if not isinstance(action_values, list):
        return 0.0
    total = 0.0
    keys = set(action_types)
    for item in action_values:
        if isinstance(item, dict) and str(item.get("action_type") or "") in keys:
            try:
                total += float(item.get("value") or 0)
            except (TypeError, ValueError):
                pass
    return round(total, 2)


def _infer_placement_label(platform: Any, position: Any) -> str:
    p = str(platform or "").strip().lower()
    pos = str(position or "").strip().lower()
    mapping = {
        ("facebook", "feed"): "Facebook Feed",
        ("facebook", "facebook_reels"): "Facebook Reels",
        ("facebook", "facebook_reels_overlay"): "Facebook Reels Overlay",
        ("facebook", "story"): "Facebook Stories",
        ("facebook", "facebook_stories"): "Facebook Stories",
        ("facebook", "video_feeds"): "Facebook Video Feeds",
        ("facebook", "marketplace"): "Facebook Marketplace",
        ("facebook", "search"): "Facebook Search",
        ("facebook", "right_hand_column"): "FB Cột phải",
        ("instagram", "stream"): "Instagram Feed",
        ("instagram", "reels"): "Instagram Reels",
        ("instagram", "story"): "Instagram Stories",
        ("instagram", "explore"): "Instagram Explore",
        ("messenger", "messenger_home"): "Messenger Hộp thư",
        ("messenger", "story"): "Messenger Stories",
        ("audience_network", "classic"): "Audience Network",
        ("audience_network", "rewarded_video"): "Audience Network Video",
    }
    if (p, pos) in mapping:
        return mapping[(p, pos)]
    if p and pos:
        return f"{p.title()} · {pos.replace('_', ' ')}"
    return p.title() or pos or "Không rõ vị trí"


def _aggregate_breakdown_buckets(
    rows: list[dict[str, Any]],
    key_fn: Any,
    init_fn: Any,
    sort_key: Any,
    fallback_spend: float = 0.0,
) -> list[dict[str, Any]]:
    acc: dict[str, dict[str, Any]] = {}
    for row in rows:
        k = key_fn(row)
        slot = acc.get(k)
        if slot is None:
            slot = init_fn(row)
            acc[k] = slot
        slot["spend"] += float(row.get("spend") or 0)
        slot["impressions"] += int(row.get("impressions") or 0)
        slot["reach"] += int(row.get("reach") or 0)
        slot["messages"] += int(row.get("messages") or 0)
        slot["thruplay"] += int(row.get("thruplay") or 0)
        slot["video_p75"] += int(row.get("video_p75") or 0)
    tot_spend = sum(v["spend"] for v in acc.values()) or fallback_spend
    out: list[dict[str, Any]] = []
    for v in acc.values():
        sp = round(v["spend"], 2)
        ms = int(v["messages"])
        th = int(v["thruplay"])
        v["spend"] = sp
        v["spend_share_pct"] = round((sp / tot_spend * 100), 1) if tot_spend > 0 else 0.0
        v["cost_per_message"] = round(sp / ms, 2) if ms > 0 else None
        v["cost_per_thruplay"] = round(sp / th, 4) if th > 0 else None
        out.append(v)
    out.sort(key=sort_key)
    return out


def _fetch_single_account_analytics(
    api: MetaClient,
    acc_id: str,
    *,
    preset: str,
    camp_filter: str,
    meta_hint: dict[str, Any] | None = None,
) -> dict[str, Any]:
    hint = meta_hint or {}
    acc_name = str(hint.get("name") or acc_id)
    biz_id = str(hint.get("business_id") or "")
    biz_name = str(hint.get("business_name") or "")
    cur = str(hint.get("currency") or "USD").upper()
    tz_name = str(hint.get("timezone_name") or "UTC")
    try:
        acc_info = api.get(acc_id, fields="id,name,currency,timezone_name,business{id,name}")
        acc_name = str(acc_info.get("name") or acc_name)
        cur = str(acc_info.get("currency") or cur or "USD").upper()
        tz_name = str(acc_info.get("timezone_name") or tz_name or "UTC")
        biz = acc_info.get("business") if isinstance(acc_info.get("business"), dict) else {}
        if biz:
            biz_id = str(biz.get("id") or biz_id)
            biz_name = str(biz.get("name") or biz_name)
    except MetaApiError:
        pass

    elapsed_frac, _ = _elapsed_account_day_fraction(tz_name, datetime.now(timezone.utc))
    elapsed_day_pct = round(elapsed_frac * 100, 1)

    ad_status_map: dict[str, str] = {}
    camp_meta_map: dict[str, dict[str, str]] = {}
    adset_meta_map: dict[str, dict[str, Any]] = {}
    all_ads_meta: list[dict[str, Any]] = []
    ad_post_url_map: dict[str, str] = {}
    ad_page_id_map: dict[str, str] = {}
    account_pixels: list[dict[str, Any]] = []
    try:
        raw_px = api.get(f"{acc_id}/adspixels", fields="id,name", limit=30).get("data", [])
        for px in raw_px:
            if isinstance(px, dict) and px.get("id"):
                account_pixels.append({"id": str(px["id"]), "name": str(px.get("name") or px["id"]), "account_id": acc_id, "account_name": acc_name})
    except MetaApiError:
        pass
    try:
        raw_camps = api.get(
            f"{acc_id}/campaigns",
            fields=(
                "id,name,objective,effective_status,"
                "adsets.limit(30){id,name,optimization_goal,destination_type,effective_status,"
                "daily_budget,lifetime_budget,budget_remaining,promoted_object,targeting,"
                "ads.limit(30){id,name,effective_status,creative{effective_object_story_id}}}"
            ),
            limit=50,
        ).get("data", [])
        for c in raw_camps:
            cid = str(c.get("id") or "")
            c_status = str(c.get("effective_status") or "")
            c_obj = str(c.get("objective") or "")
            cname = str(c.get("name") or "")
            camp_meta_map[cid] = {
                "status": c_status,
                "objective": c_obj,
                "name": cname,
            }
            for s in ((c.get("adsets") or {}).get("data") or []):
                sid = str(s.get("id") or "")
                sname = str(s.get("name") or sid)
                opt_goal = str(s.get("optimization_goal") or "")
                dest_type = str(s.get("destination_type") or "")
                s_status = str(s.get("effective_status") or "")
                promo = s.get("promoted_object") if isinstance(s.get("promoted_object"), dict) else {}
                s_page_id = str(promo.get("page_id") or "").strip()
                s_pixel_id = str(promo.get("pixel_id") or "").strip()
                s_event_type = str(promo.get("custom_event_type") or "").strip()
                targeting = s.get("targeting") if isinstance(s.get("targeting"), dict) else {}
                t_summary = _summarize_targeting(targeting)
                s_tag = _detect_funnel_tag(cname, sname, "")
                s_purpose = _classify_purpose_tag(
                    funnel_tag=s_tag,
                    campaign_objective=c_obj,
                    optimization_goal=opt_goal,
                    destination_type=dest_type,
                    leads=0,
                    purchases=0,
                )
                d_minor = s.get("daily_budget")
                l_minor = s.get("lifetime_budget")
                r_minor = s.get("budget_remaining")
                div = 1.0 if cur == "VND" else 100.0
                daily_major = round(float(d_minor) / div, 2) if d_minor is not None and str(d_minor).strip() != "" else None
                life_major = round(float(l_minor) / div, 2) if l_minor is not None and str(l_minor).strip() != "" else None
                rem_major = round(float(r_minor) / div, 2) if r_minor is not None and str(r_minor).strip() != "" else None
                if daily_major:
                    budget_mode = "Hàng ngày"
                    budget_display = _format_money(d_minor, cur)
                elif life_major:
                    budget_mode = "Trọn đời"
                    budget_display = _format_money(l_minor, cur)
                else:
                    budget_mode = "CBO"
                    budget_display = "—"
                rem_display = _format_money(r_minor, cur) if r_minor is not None and str(r_minor).strip() != "" else "—"

                adset_meta_map[sid] = {
                    "adset_name": sname,
                    "campaign_id": cid,
                    "campaign_name": cname,
                    "campaign_status": c_status,
                    "campaign_objective": c_obj,
                    "effective_status": s_status,
                    "optimization_goal": opt_goal,
                    "destination_type": dest_type,
                    "page_id": s_page_id,
                    "pixel_id": s_pixel_id,
                    "custom_event_type": s_event_type,
                    "funnel_tag": s_tag,
                    "purpose_tag": s_purpose,
                    "budget_mode": budget_mode,
                    "daily_budget": daily_major,
                    "lifetime_budget": life_major,
                    "budget_remaining": rem_major,
                    "budget_display": budget_display,
                    "budget_remaining_display": rem_display,
                    "has_exclusion": bool(t_summary.get("excluded_audiences")),
                    "targeting": t_summary,
                }
                for a in ((s.get("ads") or {}).get("data") or []):
                    aid = str(a.get("id") or "")
                    a_status = str(a.get("effective_status") or "")
                    ad_status_map[aid] = a_status
                    story_id = str(((a.get("creative") or {}).get("effective_object_story_id") or "")).strip()
                    post_url = f"https://www.facebook.com/{story_id}" if "_" in story_id else ""
                    ad_pg = story_id.split("_", 1)[0] if "_" in story_id else s_page_id
                    if aid and post_url:
                        ad_post_url_map[aid] = post_url
                    if aid and ad_pg:
                        ad_page_id_map[aid] = ad_pg
                        if not adset_meta_map[sid].get("page_id"):
                            adset_meta_map[sid]["page_id"] = ad_pg
                    if aid:
                        all_ads_meta.append({
                            "ad_id": aid,
                            "ad_name": str(a.get("name") or aid),
                            "status": a_status,
                            "adset_id": sid,
                            "adset_name": sname,
                            "campaign_id": cid,
                            "campaign_name": cname,
                            "campaign_objective": c_obj,
                            "campaign_status": c_status,
                            "optimization_goal": opt_goal,
                            "destination_type": dest_type,
                            "page_id": ad_pg,
                            "pixel_id": s_pixel_id,
                            "custom_event_type": s_event_type,
                            "has_exclusion": bool(t_summary.get("excluded_audiences")),
                            "post_url": post_url,
                        })
    except MetaApiError:
        pass

    insight_fields = (
        "date_start,date_stop,campaign_id,campaign_name,adset_id,adset_name,ad_id,ad_name,"
        "spend,impressions,reach,frequency,cpm,cpc,ctr,clicks,inline_link_clicks,"
        "actions,action_values,video_thruplay_watched_actions,video_p75_watched_actions"
    )
    daily_fields = (
        "date_start,date_stop,spend,impressions,reach,frequency,cpm,ctr,inline_link_clicks,"
        "actions,video_thruplay_watched_actions,video_p75_watched_actions"
    )

    daily_raw = api.get(
        f"{acc_id}/insights",
        level="account",
        date_preset=preset,
        time_increment=1,
        fields=daily_fields,
        limit=60,
    ).get("data", [])

    daily_adset_raw: list[dict[str, Any]] = []
    try:
        daily_adset_raw = api.get(
            f"{acc_id}/insights",
            level="adset",
            date_preset=preset,
            time_increment=1,
            fields="date_start,campaign_id,adset_id,spend,impressions,reach,actions,video_thruplay_watched_actions,video_p75_watched_actions",
            limit=400,
        ).get("data", [])
    except MetaApiError:
        daily_adset_raw = []

    ad_raw = api.get(
        f"{acc_id}/insights",
        level="ad",
        date_preset=preset,
        fields=insight_fields,
        limit=100,
    ).get("data", [])

    today_by_ad: dict[str, dict[str, Any]] = {}
    if preset == "today":
        today_ad_raw = ad_raw
    else:
        try:
            today_ad_raw = api.get(
                f"{acc_id}/insights",
                level="ad",
                date_preset="today",
                fields="ad_id,adset_id,spend,impressions,actions,video_thruplay_watched_actions,video_p75_watched_actions",
                limit=150,
            ).get("data", [])
        except MetaApiError:
            today_ad_raw = []
    for trow in today_ad_raw:
        aid = str(trow.get("ad_id") or "")
        if not aid:
            continue
        tacts = trow.get("actions")
        today_by_ad[aid] = {
            "adset_id": str(trow.get("adset_id") or ""),
            "spend": round(float(trow.get("spend") or 0), 2),
            "impressions": int(float(trow.get("impressions") or 0)),
            "messages": _extract_action_count(tacts, "onsite_conversion.messaging_conversation_started_7d"),
            "leads": _extract_action_count(tacts, "lead", "onsite_conversion.lead", "onsite_web_lead", "offsite_conversion.fb_pixel_lead"),
            "add_to_cart": _extract_action_count(tacts, "add_to_cart", "offsite_conversion.fb_pixel_add_to_cart"),
            "purchases": _extract_action_count(tacts, "purchase", "omni_purchase", "offsite_conversion.fb_pixel_purchase", "onsite_conversion.purchase"),
            "thruplay": _extract_action_count(trow.get("video_thruplay_watched_actions"), "video_view"),
            "video_p75": _extract_action_count(trow.get("video_p75_watched_actions"), "video_view"),
        }

    ad_recent_days: dict[str, dict[str, dict[str, Any]]] = {}
    try:
        recent_raw = api.get(
            f"{acc_id}/insights",
            level="ad",
            date_preset="last_3d",
            time_increment=1,
            fields="date_start,ad_id,spend,actions,video_thruplay_watched_actions,video_p75_watched_actions",
            limit=300,
        ).get("data", [])
        for rday in recent_raw:
            aid = str(rday.get("ad_id") or "")
            dt = str(rday.get("date_start") or "")
            if not aid or not dt:
                continue
            racts = rday.get("actions")
            ad_recent_days.setdefault(aid, {})[dt] = {
                "date": dt,
                "spend": round(float(rday.get("spend") or 0), 2),
                "messages": _extract_action_count(racts, "onsite_conversion.messaging_conversation_started_7d"),
                "thruplay": _extract_action_count(rday.get("video_thruplay_watched_actions"), "video_view"),
                "video_p75": _extract_action_count(rday.get("video_p75_watched_actions"), "video_view"),
                "is_today": False,
            }
    except MetaApiError:
        pass

    region_rows: list[dict[str, Any]] = []
    demo_rows: list[dict[str, Any]] = []
    placement_rows: list[dict[str, Any]] = []
    bd_fields = "campaign_id,adset_id,spend,impressions,reach,actions,video_thruplay_watched_actions,video_p75_watched_actions"
    try:
        for row in api.get(
            f"{acc_id}/insights",
            level="adset",
            date_preset=preset,
            breakdowns="region",
            fields=bd_fields,
            limit=200,
        ).get("data", []):
            cid = str(row.get("campaign_id") or "")
            sid = str(row.get("adset_id") or "")
            c_status = (camp_meta_map.get(cid) or {}).get("status", "")
            if camp_filter == "ACTIVE" and c_status and c_status != "ACTIVE":
                continue
            p_tag = (adset_meta_map.get(sid) or {}).get("purpose_tag") or "OTHER"
            region_rows.append({
                "adset_id": sid,
                "purpose_tag": p_tag,
                "region": str(row.get("region") or "Không rõ"),
                "spend": round(float(row.get("spend") or 0), 2),
                "impressions": int(float(row.get("impressions") or 0)),
                "reach": int(float(row.get("reach") or 0)),
                "messages": _extract_action_count(row.get("actions"), "onsite_conversion.messaging_conversation_started_7d"),
            })
    except MetaApiError:
        pass

    try:
        for row in api.get(
            f"{acc_id}/insights",
            level="adset",
            date_preset=preset,
            breakdowns="age,gender",
            fields=bd_fields,
            limit=250,
        ).get("data", []):
            cid = str(row.get("campaign_id") or "")
            sid = str(row.get("adset_id") or "")
            c_status = (camp_meta_map.get(cid) or {}).get("status", "")
            if camp_filter == "ACTIVE" and c_status and c_status != "ACTIVE":
                continue
            g_raw = str(row.get("gender") or "unknown").lower()
            g_vi = "Nữ" if g_raw == "female" else ("Nam" if g_raw == "male" else "Khác")
            p_tag = (adset_meta_map.get(sid) or {}).get("purpose_tag") or "OTHER"
            demo_rows.append({
                "adset_id": sid,
                "purpose_tag": p_tag,
                "age": str(row.get("age") or "Khác"),
                "gender": g_vi,
                "label": f"{g_vi} {row.get('age') or ''}".strip(),
                "spend": round(float(row.get("spend") or 0), 2),
                "impressions": int(float(row.get("impressions") or 0)),
                "reach": int(float(row.get("reach") or 0)),
                "messages": _extract_action_count(row.get("actions"), "onsite_conversion.messaging_conversation_started_7d"),
                "thruplay": _extract_action_count(row.get("video_thruplay_watched_actions"), "video_view"),
                "video_p75": _extract_action_count(row.get("video_p75_watched_actions"), "video_view"),
            })
    except MetaApiError:
        pass

    try:
        for row in api.get(
            f"{acc_id}/insights",
            level="adset",
            date_preset=preset,
            breakdowns="publisher_platform,platform_position",
            fields=bd_fields,
            limit=250,
        ).get("data", []):
            cid = str(row.get("campaign_id") or "")
            sid = str(row.get("adset_id") or "")
            c_status = (camp_meta_map.get(cid) or {}).get("status", "")
            if camp_filter == "ACTIVE" and c_status and c_status != "ACTIVE":
                continue
            p_tag = (adset_meta_map.get(sid) or {}).get("purpose_tag") or "OTHER"
            lbl = _infer_placement_label(row.get("publisher_platform"), row.get("platform_position"))
            placement_rows.append({
                "adset_id": sid,
                "purpose_tag": p_tag,
                "placement": lbl,
                "spend": round(float(row.get("spend") or 0), 2),
                "impressions": int(float(row.get("impressions") or 0)),
                "reach": int(float(row.get("reach") or 0)),
                "messages": _extract_action_count(row.get("actions"), "onsite_conversion.messaging_conversation_started_7d"),
                "thruplay": _extract_action_count(row.get("video_thruplay_watched_actions"), "video_view"),
                "video_p75": _extract_action_count(row.get("video_p75_watched_actions"), "video_view"),
            })
    except MetaApiError:
        pass

    daily_adset_entries: list[dict[str, Any]] = []
    daily_rows_by_purpose: dict[str, dict[str, dict[str, Any]]] = {}
    for srow in daily_adset_raw:
        cid = str(srow.get("campaign_id") or "")
        sid = str(srow.get("adset_id") or "")
        c_status = (camp_meta_map.get(cid) or {}).get("status", "")
        if camp_filter == "ACTIVE" and c_status and c_status != "ACTIVE":
            continue
        dt = str(srow.get("date_start") or "")
        if not dt:
            continue
        p_tag = (adset_meta_map.get(sid) or {}).get("purpose_tag") or "OTHER"
        acts = srow.get("actions")
        d_item = {
            "date": dt,
            "adset_id": sid,
            "purpose_tag": p_tag,
            "spend": round(float(srow.get("spend") or 0), 2),
            "spend_vnd": _to_vnd_approx(float(srow.get("spend") or 0), cur),
            "impressions": int(float(srow.get("impressions") or 0)),
            "reach": int(float(srow.get("reach") or 0)),
            "messages": _extract_action_count(acts, "onsite_conversion.messaging_conversation_started_7d"),
            "leads": _extract_action_count(acts, "lead", "onsite_conversion.lead", "onsite_web_lead", "offsite_conversion.fb_pixel_lead"),
            "purchases": _extract_action_count(acts, "purchase", "omni_purchase", "offsite_conversion.fb_pixel_purchase", "onsite_conversion.purchase"),
            "thruplay": _extract_action_count(srow.get("video_thruplay_watched_actions"), "video_view"),
            "video_p75": _extract_action_count(srow.get("video_p75_watched_actions"), "video_view"),
        }
        daily_adset_entries.append(d_item)
        slot = daily_rows_by_purpose.setdefault(p_tag, {}).setdefault(
            dt,
            {"date": dt, "spend": 0.0, "impressions": 0, "reach": 0, "messages": 0, "leads": 0, "purchases": 0, "thruplay": 0, "video_p75": 0},
        )
        slot["spend"] = round(slot["spend"] + d_item["spend"], 2)
        slot["impressions"] += d_item["impressions"]
        slot["reach"] += d_item["reach"]
        slot["messages"] += d_item["messages"]
        slot["leads"] += d_item["leads"]
        slot["purchases"] += d_item["purchases"]
        slot["thruplay"] += d_item["thruplay"]
        slot["video_p75"] += d_item["video_p75"]

    daily_rows: list[dict[str, Any]] = []
    for row in daily_raw:
        spend = round(float(row.get("spend") or 0), 2)
        imp = int(float(row.get("impressions") or 0))
        reach = int(float(row.get("reach") or 0))
        freq = round(float(row.get("frequency") or 0), 2)
        cpm = round(float(row.get("cpm") or 0), 2)
        ctr = round(float(row.get("ctr") or 0), 2)
        acts = row.get("actions")
        msgs = _extract_action_count(acts, "onsite_conversion.messaging_conversation_started_7d")
        leads = _extract_action_count(acts, "lead", "onsite_conversion.lead", "onsite_web_lead", "offsite_conversion.fb_pixel_lead")
        purchases = _extract_action_count(acts, "purchase", "omni_purchase", "offsite_conversion.fb_pixel_purchase", "onsite_conversion.purchase")
        thru = _extract_action_count(row.get("video_thruplay_watched_actions"), "video_view")
        p75 = _extract_action_count(row.get("video_p75_watched_actions"), "video_view")
        daily_rows.append({
            "date": str(row.get("date_start") or ""),
            "spend": spend,
            "impressions": imp,
            "reach": reach,
            "frequency": freq,
            "cpm": cpm,
            "ctr": ctr,
            "messages": msgs,
            "leads": leads,
            "purchases": purchases,
            "cost_per_message": round(spend / msgs, 2) if msgs > 0 else None,
            "thruplay": thru,
            "video_p75": p75,
        })

    ads: list[dict[str, Any]] = []
    acc_spend = 0.0
    acc_imp = 0
    acc_reach = 0
    acc_msgs = 0
    acc_leads = 0
    acc_purchases = 0
    acc_thru = 0
    acc_p75 = 0
    acc_clicks = 0
    acc_all_clicks = 0
    acc_max_freq = 0.0
    acc_alerts = 0
    seen_ad_ids: set[str] = set()

    def _build_ad_recent_strip(aid: str, td: dict[str, Any]) -> list[dict[str, Any]]:
        hist = sorted((ad_recent_days.get(aid) or {}).values(), key=lambda x: x["date"])[-2:]
        out = [
            {
                "date": h["date"],
                "label": h["date"][5:],
                "spend": h["spend"],
                "messages": h["messages"],
                "thruplay": h["thruplay"],
                "video_p75": h["video_p75"],
                "is_today": False,
            }
            for h in hist
        ]
        if td:
            out.append({
                "date": "today",
                "label": "H.nay",
                "spend": td.get("spend", 0.0),
                "messages": td.get("messages", 0),
                "thruplay": td.get("thruplay", 0),
                "video_p75": td.get("video_p75", 0),
                "is_today": True,
            })
        return out[-3:]

    for row in ad_raw:
        cid = str(row.get("campaign_id") or "")
        sid = str(row.get("adset_id") or "")
        aid = str(row.get("ad_id") or "")
        if aid:
            seen_ad_ids.add(aid)
        c_meta = camp_meta_map.get(cid) or {}
        c_status = c_meta.get("status", "")
        if camp_filter == "ACTIVE" and c_status and c_status != "ACTIVE":
            continue
        ad_status = ad_status_map.get(aid, c_status or "UNKNOWN")
        cname = str(row.get("campaign_name") or "")
        sname = str(row.get("adset_name") or "")
        aname = str(row.get("ad_name") or aid or "Quảng cáo")
        s_meta = adset_meta_map.get(sid) or {}
        c_obj = c_meta.get("objective", "")
        opt_goal = str(s_meta.get("optimization_goal") or "")
        dest_type = str(s_meta.get("destination_type") or "")
        has_excl = s_meta.get("has_exclusion") if sid in adset_meta_map else None

        tag = _detect_funnel_tag(cname, sname, aname)
        spend = round(float(row.get("spend") or 0), 2)
        imp = int(float(row.get("impressions") or 0))
        reach = int(float(row.get("reach") or 0))
        freq = round(float(row.get("frequency") or 0), 2)
        cpm = round(float(row.get("cpm") or 0), 2)
        cpc = round(float(row.get("cpc") or 0), 2)
        ctr = round(float(row.get("ctr") or 0), 2)
        clicks = int(float(row.get("inline_link_clicks") or 0))
        all_clicks = int(float(row.get("clicks") or round((ctr / 100.0) * imp)))
        acts = row.get("actions")
        msgs = _extract_action_count(acts, "onsite_conversion.messaging_conversation_started_7d")
        msg_welcome_views = _extract_action_count(acts, "onsite_conversion.messaging_welcome_message_view")
        msg_connections = _extract_action_count(acts, "onsite_conversion.total_messaging_connection", "total_messaging_connection")
        msg_first_replies = _extract_action_count(acts, "onsite_conversion.messaging_first_reply", "messaging_first_reply")
        msg_replied_7d = _extract_action_count(acts, "onsite_conversion.messaging_conversation_replied_7d", "messaging_conversation_replied_7d")
        msg_depth_2 = _extract_action_count(acts, "onsite_conversion.messaging_user_depth_2_message_send", "messaging_user_depth_2_message_send")
        msg_depth_3 = _extract_action_count(acts, "onsite_conversion.messaging_user_depth_3_message_send", "messaging_user_depth_3_message_send")
        msg_blocks = _extract_action_count(acts, "onsite_conversion.messaging_block", "messaging_block")
        leads = _extract_action_count(acts, "lead", "onsite_conversion.lead", "onsite_web_lead", "offsite_conversion.fb_pixel_lead")
        view_content = _extract_action_count(acts, "view_content", "offsite_conversion.fb_pixel_view_content")
        add_to_cart = _extract_action_count(acts, "add_to_cart", "offsite_conversion.fb_pixel_add_to_cart")
        initiate_checkout = _extract_action_count(acts, "initiate_checkout", "offsite_conversion.fb_pixel_initiate_checkout")
        purchases = _extract_action_count(acts, "purchase", "omni_purchase", "offsite_conversion.fb_pixel_purchase", "onsite_conversion.purchase")
        revenue = _sum_action_values(row.get("action_values"), "purchase", "omni_purchase", "offsite_conversion.fb_pixel_purchase", "onsite_conversion.purchase")
        video_3s = _extract_action_count(acts, "video_view")
        thru = _extract_action_count(row.get("video_thruplay_watched_actions"), "video_view")
        p75 = _extract_action_count(row.get("video_p75_watched_actions"), "video_view")

        purpose_tag = _classify_purpose_tag(
            funnel_tag=tag,
            campaign_objective=c_obj,
            optimization_goal=opt_goal,
            destination_type=dest_type,
            leads=leads,
            purchases=purchases,
        )

        ad_pg = ad_page_id_map.get(aid) or str(s_meta.get("page_id") or "")
        ad_px = str(s_meta.get("pixel_id") or "")
        signal, signal_label, advice = _diagnose_analytics_ad(
            spend=spend,
            impressions=imp,
            frequency=freq,
            cpm=cpm,
            ctr=ctr,
            messages=msgs,
            thruplay=thru,
            video_p75=p75,
            funnel_tag=tag,
            status=ad_status,
            currency=cur,
            purpose_tag=purpose_tag,
            has_exclusion=has_excl,
            leads=leads,
            purchases=purchases,
            add_to_cart=add_to_cart,
            view_content=view_content,
            pixel_id=ad_px,
            optimization_goal=opt_goal,
            campaign_objective=c_obj,
        )
        if signal in {"FATIGUE_FREQ", "PAUSE_CANDIDATE", "NO_EXCLUSION"}:
            acc_alerts += 1

        td = today_by_ad.get(aid) or {}
        ads.append({
            "account_id": acc_id,
            "account_name": acc_name,
            "business_id": biz_id,
            "business_name": biz_name,
            "currency": cur,
            "campaign_id": cid,
            "campaign_name": cname,
            "campaign_objective": c_obj,
            "adset_id": sid,
            "adset_name": sname,
            "optimization_goal": opt_goal,
            "has_exclusion": has_excl,
            "page_id": ad_pg,
            "pixel_id": ad_px,
            "custom_event_type": str(s_meta.get("custom_event_type") or ""),
            "ad_id": aid,
            "ad_name": aname,
            "post_url": ad_post_url_map.get(aid, ""),
            "status": ad_status,
            "funnel_tag": tag,
            "purpose_tag": purpose_tag,
            "spend": spend,
            "spend_vnd": _to_vnd_approx(spend, cur),
            "impressions": imp,
            "reach": reach,
            "frequency": freq,
            "cpm": cpm,
            "cpc": cpc,
            "ctr": ctr,
            "link_clicks": clicks,
            "all_clicks": all_clicks,
            "messages": msgs,
            "cost_per_message": round(spend / msgs, 2) if msgs > 0 else None,
            "msg_welcome_views": msg_welcome_views,
            "msg_connections": msg_connections,
            "msg_first_replies": msg_first_replies,
            "msg_replied_7d": msg_replied_7d,
            "msg_depth_2": msg_depth_2,
            "msg_depth_3": msg_depth_3,
            "msg_blocks": msg_blocks,
            "cost_per_replied_msg": round(spend / msg_replied_7d, 2) if msg_replied_7d > 0 else None,
            "leads": leads,
            "view_content": view_content,
            "add_to_cart": add_to_cart,
            "initiate_checkout": initiate_checkout,
            "purchases": purchases,
            "revenue": revenue,
            "roas": round(revenue / spend, 2) if spend > 0 and revenue > 0 else 0.0,
            "video_3s": video_3s,
            "hook_rate_pct": round((video_3s / imp * 100), 2) if imp > 0 else 0.0,
            "thruplay": thru,
            "video_p75": p75,
            "p75_rate_pct": round((p75 / imp * 100), 2) if imp > 0 else 0.0,
            "cost_per_thruplay": round(spend / thru, 4) if thru > 0 else None,
            "cost_per_p75": round(spend / p75, 4) if p75 > 0 else None,
            "today_spend": td.get("spend", 0.0),
            "today_spend_vnd": _to_vnd_approx(td.get("spend", 0.0), cur),
            "today_messages": td.get("messages", 0),
            "today_thruplay": td.get("thruplay", 0),
            "recent_daily": _build_ad_recent_strip(aid, td),
            "signal": signal,
            "signal_label": signal_label,
            "advice": advice,
        })

        acc_spend += spend
        acc_imp += imp
        acc_reach += reach
        acc_msgs += msgs
        acc_leads += leads
        acc_purchases += purchases
        acc_thru += thru
        acc_p75 += p75
        acc_clicks += clicks
        acc_all_clicks += all_clicks
        if freq > acc_max_freq:
            acc_max_freq = freq

    # Include zero-spend ads only for ACTIVE campaigns (or today spend > 0) so dead paused-campaign ads don't clutter reports
    for meta_ad in all_ads_meta:
        aid = meta_ad["ad_id"]
        if aid in seen_ad_ids:
            continue
        if camp_filter == "ACTIVE" and meta_ad.get("campaign_status") != "ACTIVE":
            continue
        td = today_by_ad.get(aid) or {}
        if meta_ad.get("campaign_status") != "ACTIVE" and float(td.get("spend") or 0) <= 0:
            continue
        tag = _detect_funnel_tag(meta_ad["campaign_name"], meta_ad["adset_name"], meta_ad["ad_name"])
        p_tag = _classify_purpose_tag(
            funnel_tag=tag,
            campaign_objective=meta_ad["campaign_objective"],
            optimization_goal=meta_ad["optimization_goal"],
            destination_type=meta_ad["destination_type"],
            leads=0,
            purchases=0,
        )
        sig, sig_lbl, adv = _diagnose_analytics_ad(
            spend=0.0,
            impressions=0,
            frequency=0.0,
            cpm=0.0,
            ctr=0.0,
            messages=0,
            thruplay=0,
            video_p75=0,
            funnel_tag=tag,
            status=meta_ad["status"],
            currency=cur,
            purpose_tag=p_tag,
            has_exclusion=meta_ad["has_exclusion"],
        )
        ads.append({
            "account_id": acc_id,
            "account_name": acc_name,
            "business_id": biz_id,
            "business_name": biz_name,
            "currency": cur,
            "campaign_id": meta_ad["campaign_id"],
            "campaign_name": meta_ad["campaign_name"],
            "campaign_objective": meta_ad["campaign_objective"],
            "adset_id": meta_ad["adset_id"],
            "adset_name": meta_ad["adset_name"],
            "optimization_goal": meta_ad["optimization_goal"],
            "has_exclusion": meta_ad["has_exclusion"],
            "page_id": meta_ad.get("page_id", ""),
            "pixel_id": meta_ad.get("pixel_id", ""),
            "custom_event_type": meta_ad.get("custom_event_type", ""),
            "ad_id": aid,
            "ad_name": meta_ad["ad_name"],
            "post_url": meta_ad.get("post_url", ""),
            "status": meta_ad["status"],
            "funnel_tag": tag,
            "purpose_tag": p_tag,
            "spend": 0.0,
            "spend_vnd": 0,
            "impressions": 0,
            "reach": 0,
            "frequency": 0.0,
            "cpm": 0.0,
            "cpc": 0.0,
            "ctr": 0.0,
            "link_clicks": 0,
            "all_clicks": 0,
            "messages": 0,
            "cost_per_message": None,
            "msg_welcome_views": 0,
            "msg_connections": 0,
            "msg_first_replies": 0,
            "msg_replied_7d": 0,
            "msg_depth_2": 0,
            "msg_depth_3": 0,
            "msg_blocks": 0,
            "cost_per_replied_msg": None,
            "leads": 0,
            "view_content": 0,
            "add_to_cart": 0,
            "initiate_checkout": 0,
            "purchases": 0,
            "revenue": 0.0,
            "roas": 0.0,
            "video_3s": 0,
            "hook_rate_pct": 0.0,
            "thruplay": 0,
            "video_p75": 0,
            "p75_rate_pct": 0.0,
            "cost_per_thruplay": None,
            "cost_per_p75": None,
            "today_spend": td.get("spend", 0.0),
            "today_spend_vnd": _to_vnd_approx(td.get("spend", 0.0), cur),
            "today_messages": td.get("messages", 0),
            "today_thruplay": td.get("thruplay", 0),
            "recent_daily": _build_ad_recent_strip(aid, td),
            "signal": sig,
            "signal_label": sig_lbl,
            "advice": adv,
        })

    # Roll up Today spend / results & Pacing onto adset_meta_map
    adset_today_totals: dict[str, dict[str, Any]] = {}
    for td in today_by_ad.values():
        sid = td.get("adset_id") or ""
        if not sid:
            continue
        slot = adset_today_totals.setdefault(sid, {"spend": 0.0, "messages": 0, "thruplay": 0})
        slot["spend"] = round(slot["spend"] + float(td.get("spend") or 0), 2)
        slot["messages"] += int(td.get("messages") or 0)
        slot["thruplay"] += int(td.get("thruplay") or 0)

    for sid, s_meta in adset_meta_map.items():
        t_tot = adset_today_totals.get(sid) or {"spend": 0.0, "messages": 0, "thruplay": 0}
        t_sp = float(t_tot["spend"])
        t_ms = int(t_tot["messages"])
        s_meta["today_spend"] = round(t_sp, 2)
        s_meta["today_messages"] = t_ms
        s_meta["today_thruplay"] = int(t_tot["thruplay"])
        d_bud = s_meta.get("daily_budget")
        pacing_ratio = 0.0
        pacing_flag = "OK"
        if d_bud and d_bud > 0 and s_meta.get("effective_status") == "ACTIVE" and t_sp > 0:
            expected = d_bud * max(elapsed_frac, 0.08)
            pacing_ratio = round(t_sp / expected, 2)
            min_burn = 15000.0 if cur == "VND" else 0.5
            zero_burn = 100000.0 if cur == "VND" else 4.0
            if s_meta.get("optimization_goal") == "CONVERSATIONS" and t_ms == 0 and (
                (pacing_ratio >= 2.0 and t_sp >= min_burn) or t_sp >= zero_burn
            ):
                pacing_flag = "SPIKE"
        s_meta["pacing_ratio"] = pacing_ratio
        s_meta["pacing_flag"] = pacing_flag
        s_meta["timezone_name"] = tz_name
        s_meta["elapsed_day_pct"] = elapsed_day_pct

    today_sum_spend = round(sum(float(v.get("spend") or 0) for v in today_by_ad.values()), 2)
    today_sum_msgs = sum(int(v.get("messages") or 0) for v in today_by_ad.values())
    today_sum_thru = sum(int(v.get("thruplay") or 0) for v in today_by_ad.values())

    return {
        "account_id": acc_id,
        "account_name": acc_name,
        "business_id": biz_id,
        "business_name": biz_name,
        "currency": cur,
        "timezone_name": tz_name,
        "elapsed_day_pct": elapsed_day_pct,
        "daily_rows": daily_rows,
        "daily_adset_entries": daily_adset_entries,
        "daily_rows_by_purpose": {
            ptag: sorted(dmap.values(), key=lambda x: x["date"])
            for ptag, dmap in daily_rows_by_purpose.items()
        },
        "region_rows": region_rows,
        "demo_rows": demo_rows,
        "placement_rows": placement_rows,
        "adset_meta_map": adset_meta_map,
        "pixels": account_pixels,
        "ads": ads,
        "totals": {
            "spend": round(acc_spend, 2),
            "impressions": acc_imp,
            "reach": acc_reach,
            "messages": acc_msgs,
            "leads": acc_leads,
            "purchases": acc_purchases,
            "thruplay": acc_thru,
            "video_p75": acc_p75,
            "link_clicks": acc_clicks,
            "all_clicks": acc_all_clicks,
            "max_frequency": round(acc_max_freq, 2),
            "ads_count": len(ads),
            "alert_count": acc_alerts,
            "today_spend": today_sum_spend,
            "today_messages": today_sum_msgs,
            "today_thruplay": today_sum_thru,
        },
    }


def _compute_half_period_delta(daily_series: list[dict[str, Any]]) -> dict[str, Any]:
    if len(daily_series) < 4:
        return {"available": False, "days": len(daily_series)}
    mid = len(daily_series) // 2
    prior = daily_series[:mid]
    recent = daily_series[mid:]
    if not prior or not recent:
        return {"available": False, "days": len(daily_series)}

    def _pct(new_v: float, old_v: float) -> float | None:
        if old_v <= 0:
            return None
        return round(((new_v - old_v) / old_v) * 100, 1)

    p_spend = sum(float(d.get("spend") or 0) for d in prior) / len(prior)
    r_spend = sum(float(d.get("spend") or 0) for d in recent) / len(recent)
    p_msgs = sum(int(d.get("messages") or 0) for d in prior) / len(prior)
    r_msgs = sum(int(d.get("messages") or 0) for d in recent) / len(recent)
    p_thru = sum(int(d.get("thruplay") or 0) for d in prior) / len(prior)
    r_thru = sum(int(d.get("thruplay") or 0) for d in recent) / len(recent)
    return {
        "available": True,
        "recent_days": len(recent),
        "prior_days": len(prior),
        "spend_daily_pct": _pct(r_spend, p_spend),
        "messages_daily_pct": _pct(r_msgs, p_msgs),
        "thruplay_daily_pct": _pct(r_thru, p_thru),
    }


def get_cockpit_analytics(
    config: MetaConfig,
    *,
    date_preset: str = "last_14d",
    campaign_status: str = "ALL",
    ad_account_id: str = "",
    project_id: str = "",
    projects_path: Path = DEFAULT_PROJECTS_PATH,
    client: MetaClient | None = None,
) -> dict[str, Any]:
    """Return structured Insights (multi-TKQC, project-aware, Pixel funnel, daily series & AI brief)."""
    config.validate()
    preset = str(date_preset or "last_14d").strip().lower()
    if preset not in _VALID_ANALYTICS_PRESETS:
        raise MetaValidationError(f"Khoảng ngày thống kê không hợp lệ: {date_preset}")
    camp_filter = str(campaign_status or "ALL").strip().upper()
    if camp_filter not in {"ACTIVE", "ALL"}:
        camp_filter = "ALL"

    api = client or MetaClient(config)
    req_acc = str(ad_account_id or "").strip()
    req_proj = str(project_id or "").strip()
    if req_proj and req_proj.upper() != "ALL" and not req_acc:
        scope_mode = "ALL"
    else:
        scope_mode = "ALL" if req_acc.upper() == "ALL" else "SINGLE"

    projects = list_meta_projects(projects_path=projects_path)
    proj_map = {p["project_id"]: p for p in projects}
    active_proj = req_proj if req_proj and req_proj.upper() != "ALL" else "ALL"

    available_accounts: list[dict[str, Any]] = []
    try:
        raw_accs = api.get(
            "me/adaccounts",
            fields="id,name,account_status,currency,business{id,name},adspixels{id,name}",
            limit=30,
        ).get("data", [])
        for a in raw_accs:
            if not isinstance(a, dict) or not a.get("id"):
                continue
            biz = a.get("business") if isinstance(a.get("business"), dict) else {}
            acc_pixels = []
            for px in ((a.get("adspixels") or {}).get("data") or []):
                if isinstance(px, dict) and px.get("id"):
                    acc_pixels.append({
                        "id": str(px["id"]),
                        "name": str(px.get("name") or px["id"]),
                        "account_id": str(a.get("id")),
                        "account_name": str(a.get("name") or a.get("id")),
                    })
            available_accounts.append({
                "id": str(a.get("id")),
                "name": str(a.get("name") or a.get("id")),
                "account_status": a.get("account_status"),
                "currency": str(a.get("currency") or "USD").upper(),
                "business_id": str(biz.get("id") or ""),
                "business_name": str(biz.get("name") or ""),
                "pixels": acc_pixels,
            })
    except MetaApiError:
        pass

    account_hints = {a["id"]: a for a in available_accounts}
    if scope_mode == "ALL":
        active_accs = [a["id"] for a in available_accounts if a.get("account_status") == 1]
        target_ids = active_accs or [a["id"] for a in available_accounts] or [config.ad_account_id]
        target_ids = target_ids[:8]
    else:
        target_acc = req_acc or config.ad_account_id
        if not target_acc.startswith("act_"):
            target_acc = f"act_{target_acc}"
        target_ids = [target_acc]

    daily_by_date_fallback: dict[str, dict[str, Any]] = {}
    all_daily_adset_entries: list[dict[str, Any]] = []
    all_ads: list[dict[str, Any]] = []
    account_meta_map: dict[str, dict[str, Any]] = {}
    raw_region_rows_all: list[dict[str, Any]] = []
    raw_demo_rows_all: list[dict[str, Any]] = []
    raw_placement_rows_all: list[dict[str, Any]] = []
    adset_regions_acc: dict[str, list[dict[str, Any]]] = {}
    adset_demo_acc: dict[str, list[dict[str, Any]]] = {}
    adset_placement_acc: dict[str, list[dict[str, Any]]] = {}
    all_adset_targets: dict[str, dict[str, Any]] = {}
    available_pixels: list[dict[str, Any]] = []
    seen_pixel_ids: set[str] = set()
    for a in available_accounts:
        for px in a.get("pixels") or []:
            if px["id"] not in seen_pixel_ids:
                seen_pixel_ids.add(px["id"])
                available_pixels.append(px)
    warnings_fetch: list[str] = []
    currencies: list[str] = []
    primary_tz = "UTC"
    primary_elapsed_pct = 0.0

    for acc_id in target_ids:
        try:
            acc_res = _fetch_single_account_analytics(
                api,
                acc_id,
                preset=preset,
                camp_filter=camp_filter,
                meta_hint=account_hints.get(acc_id),
            )
        except MetaApiError as exc:
            if scope_mode == "SINGLE" and len(target_ids) == 1:
                raise
            warnings_fetch.append(f"Bỏ qua TKQC {acc_id}: {exc}")
            continue

        cur_a = acc_res["currency"]
        if cur_a not in currencies:
            currencies.append(cur_a)
        if acc_res.get("timezone_name"):
            primary_tz = acc_res["timezone_name"]
            primary_elapsed_pct = float(acc_res.get("elapsed_day_pct") or 0.0)

        account_meta_map[acc_res["account_id"]] = {
            "account_id": acc_res["account_id"],
            "account_name": acc_res["account_name"],
            "business_name": acc_res["business_name"],
            "currency": cur_a,
        }
        for px in acc_res.get("pixels") or []:
            if px["id"] not in seen_pixel_ids:
                seen_pixel_ids.add(px["id"])
                available_pixels.append(px)

        for d in acc_res["daily_rows"]:
            dt = d["date"]
            slot = daily_by_date_fallback.setdefault(
                dt,
                {"date": dt, "spend": 0.0, "spend_vnd": 0, "impressions": 0, "reach": 0, "messages": 0, "leads": 0, "purchases": 0, "thruplay": 0, "video_p75": 0},
            )
            slot["spend"] = round(slot["spend"] + d["spend"], 2)
            slot["spend_vnd"] += _to_vnd_approx(d["spend"], cur_a)
            slot["impressions"] += d["impressions"]
            slot["reach"] += d["reach"]
            slot["messages"] += d["messages"]
            slot["leads"] += d["leads"]
            slot["purchases"] += d["purchases"]
            slot["thruplay"] += d["thruplay"]
            slot["video_p75"] += d["video_p75"]

        for d_adset in acc_res.get("daily_adset_entries") or []:
            all_daily_adset_entries.append(d_adset)

        for sid, s_meta in (acc_res.get("adset_meta_map") or {}).items():
            t_info = s_meta.get("targeting") if isinstance(s_meta.get("targeting"), dict) else {}
            pr_id, pr_name, pr_model = _resolve_ad_project(
                s_meta.get("page_id", ""),
                s_meta.get("pixel_id", ""),
                s_meta.get("campaign_name", ""),
                s_meta.get("adset_name", ""),
                projects,
            )
            all_adset_targets[sid] = {
                "adset_id": sid,
                "adset_name": s_meta.get("adset_name") or sid,
                "campaign_id": s_meta.get("campaign_id") or "",
                "campaign_name": s_meta.get("campaign_name") or "",
                "account_id": acc_res["account_id"],
                "account_name": acc_res["account_name"],
                "currency": cur_a,
                "effective_status": s_meta.get("effective_status") or "",
                "optimization_goal": s_meta.get("optimization_goal") or "",
                "page_id": s_meta.get("page_id") or "",
                "pixel_id": s_meta.get("pixel_id") or "",
                "custom_event_type": s_meta.get("custom_event_type") or "",
                "project_id": pr_id,
                "project_name": pr_name,
                "project_model": pr_model,
                "budget_mode": s_meta.get("budget_mode") or "",
                "daily_budget": s_meta.get("daily_budget"),
                "lifetime_budget": s_meta.get("lifetime_budget"),
                "budget_remaining": s_meta.get("budget_remaining"),
                "budget_display": s_meta.get("budget_display") or "—",
                "budget_remaining_display": s_meta.get("budget_remaining_display") or "—",
                "today_spend": s_meta.get("today_spend", 0.0),
                "today_spend_vnd": _to_vnd_approx(s_meta.get("today_spend", 0.0), cur_a),
                "today_messages": s_meta.get("today_messages", 0),
                "today_thruplay": s_meta.get("today_thruplay", 0),
                "pacing_ratio": s_meta.get("pacing_ratio", 0.0),
                "pacing_flag": s_meta.get("pacing_flag", "OK"),
                "timezone_name": s_meta.get("timezone_name", "UTC"),
                "elapsed_day_pct": s_meta.get("elapsed_day_pct", 0.0),
                "targeting": t_info,
                "delivery_regions": [],
                "delivery_demographics": [],
                "delivery_placements": [],
            }

        for ad in acc_res["ads"]:
            pr_id, pr_name, pr_model = _resolve_ad_project(
                ad.get("page_id", ""),
                ad.get("pixel_id", ""),
                ad.get("campaign_name", ""),
                ad.get("adset_name", ""),
                projects,
            )
            ad["project_id"] = pr_id
            ad["project_name"] = pr_name
            ad["project_model"] = pr_model
            all_ads.append(ad)

        for rrow in acc_res.get("region_rows") or []:
            raw_region_rows_all.append(rrow)
            if rrow.get("adset_id"):
                adset_regions_acc.setdefault(rrow["adset_id"], []).append(rrow)

        for drow in acc_res.get("demo_rows") or []:
            raw_demo_rows_all.append(drow)
            if drow.get("adset_id"):
                adset_demo_acc.setdefault(drow["adset_id"], []).append(drow)

        for prow in acc_res.get("placement_rows") or []:
            raw_placement_rows_all.append(prow)
            if prow.get("adset_id"):
                adset_placement_acc.setdefault(prow["adset_id"], []).append(prow)

    # Project breakdown across all fetched accounts (always visible in Project switcher & chart)
    observed_days_all = len({d["date"] for d in all_daily_adset_entries} or set(daily_by_date_fallback.keys()))
    est_days = _preset_estimated_days(preset, observed_days_all)
    proj_acc: dict[str, dict[str, Any]] = {}
    for pr in projects:
        proj_acc[pr["project_id"]] = {
            "project_id": pr["project_id"],
            "name": pr["name"],
            "model": pr["model"],
            "monthly_budget_vnd": pr["monthly_budget_vnd"],
            "page_ids": pr["page_ids"],
            "pixel_ids": pr["pixel_ids"],
            "spend_vnd": 0,
            "today_spend_vnd": 0,
            "impressions": 0,
            "reach": 0,
            "messages": 0,
            "leads": 0,
            "view_content": 0,
            "add_to_cart": 0,
            "initiate_checkout": 0,
            "purchases": 0,
            "revenue_vnd": 0,
            "thruplay": 0,
            "video_p75": 0,
            "ads_count": 0,
            "alert_count": 0,
            "accounts_used": set(),
        }
    for ad in all_ads:
        pid = ad["project_id"]
        slot = proj_acc.setdefault(pid, {
            "project_id": pid,
            "name": ad["project_name"],
            "model": ad["project_model"],
            "monthly_budget_vnd": (proj_map.get(pid) or {}).get("monthly_budget_vnd", 0),
            "page_ids": (proj_map.get(pid) or {}).get("page_ids", []),
            "pixel_ids": (proj_map.get(pid) or {}).get("pixel_ids", []),
            "spend_vnd": 0,
            "today_spend_vnd": 0,
            "impressions": 0,
            "reach": 0,
            "messages": 0,
            "leads": 0,
            "view_content": 0,
            "add_to_cart": 0,
            "initiate_checkout": 0,
            "purchases": 0,
            "revenue_vnd": 0,
            "thruplay": 0,
            "video_p75": 0,
            "ads_count": 0,
            "alert_count": 0,
            "accounts_used": set(),
        })
        slot["spend_vnd"] += int(ad.get("spend_vnd") or _to_vnd_approx(ad["spend"], ad["currency"]))
        slot["today_spend_vnd"] += int(ad.get("today_spend_vnd") or _to_vnd_approx(ad.get("today_spend", 0), ad["currency"]))
        slot["impressions"] += ad["impressions"]
        slot["reach"] += ad["reach"]
        slot["messages"] += ad["messages"]
        slot["leads"] += ad["leads"]
        slot["view_content"] += ad.get("view_content", 0)
        slot["add_to_cart"] += ad.get("add_to_cart", 0)
        slot["initiate_checkout"] += ad.get("initiate_checkout", 0)
        slot["purchases"] += ad["purchases"]
        slot["revenue_vnd"] += _to_vnd_approx(ad.get("revenue", 0), ad["currency"])
        slot["thruplay"] += ad["thruplay"]
        slot["video_p75"] += ad["video_p75"]
        slot["ads_count"] += 1
        if ad["signal"] in {"FATIGUE_FREQ", "PAUSE_CANDIDATE", "NO_EXCLUSION"}:
            slot["alert_count"] += 1
        if ad.get("account_name"):
            slot["accounts_used"].add(ad["account_name"])

    total_proj_spend_vnd = sum(x["spend_vnd"] for x in proj_acc.values())
    project_breakdown: list[dict[str, Any]] = []
    for slot in proj_acc.values():
        sp_vnd = slot["spend_vnd"]
        mbud = int(slot.get("monthly_budget_vnd") or 0)
        proj_month = int(round((sp_vnd / est_days) * 30)) if est_days > 0 and sp_vnd > 0 else 0
        spent_pct = round((sp_vnd / mbud) * 100, 1) if mbud > 0 else None
        pacing_pct = round((proj_month / mbud) * 100, 1) if mbud > 0 and proj_month > 0 else None
        ms = slot["messages"]
        project_breakdown.append({
            "project_id": slot["project_id"],
            "name": slot["name"],
            "model": slot["model"],
            "monthly_budget_vnd": mbud,
            "spend_vnd": sp_vnd,
            "spend_share_pct": round((sp_vnd / total_proj_spend_vnd) * 100, 1) if total_proj_spend_vnd > 0 else 0.0,
            "today_spend_vnd": slot["today_spend_vnd"],
            "projected_month_vnd": proj_month,
            "budget_spent_pct": spent_pct,
            "budget_pacing_pct": pacing_pct,
            "impressions": slot["impressions"],
            "reach": slot["reach"],
            "messages": ms,
            "cost_per_message_vnd": int(round(sp_vnd / ms)) if ms > 0 else None,
            "leads": slot["leads"],
            "view_content": slot["view_content"],
            "add_to_cart": slot["add_to_cart"],
            "initiate_checkout": slot["initiate_checkout"],
            "purchases": slot["purchases"],
            "revenue_vnd": slot["revenue_vnd"],
            "roas": round(slot["revenue_vnd"] / sp_vnd, 2) if sp_vnd > 0 and slot["revenue_vnd"] > 0 else 0.0,
            "thruplay": slot["thruplay"],
            "video_p75": slot["video_p75"],
            "ads_count": slot["ads_count"],
            "alert_count": slot["alert_count"],
            "account_names": sorted(slot["accounts_used"]),
        })
    project_breakdown.sort(key=lambda x: (-x["spend_vnd"], -x["ads_count"], x["name"]))

    # Scope filtering when a specific Project is active
    if active_proj != "ALL":
        ads = [a for a in all_ads if a["project_id"] == active_proj]
        allowed_sids = {a["adset_id"] for a in ads if a.get("adset_id")} | {
            sid for sid, t in all_adset_targets.items() if t["project_id"] == active_proj
        }
        adset_targets = {sid: t for sid, t in all_adset_targets.items() if sid in allowed_sids}
        raw_region_rows_all = [r for r in raw_region_rows_all if r.get("adset_id") in allowed_sids]
        raw_demo_rows_all = [r for r in raw_demo_rows_all if r.get("adset_id") in allowed_sids]
        raw_placement_rows_all = [r for r in raw_placement_rows_all if r.get("adset_id") in allowed_sids]
        scoped_daily_entries = [d for d in all_daily_adset_entries if d.get("adset_id") in allowed_sids]
    else:
        ads = list(all_ads)
        adset_targets = dict(all_adset_targets)
        scoped_daily_entries = list(all_daily_adset_entries)

    # Aggregate daily_series & daily_series_by_purpose for the active scope
    daily_by_date: dict[str, dict[str, Any]] = {}
    daily_by_purpose_date: dict[str, dict[str, dict[str, Any]]] = {}
    if scoped_daily_entries:
        for d in scoped_daily_entries:
            dt = d["date"]
            for target_map in (daily_by_date, daily_by_purpose_date.setdefault(d["purpose_tag"], {})):
                slot = target_map.setdefault(
                    dt,
                    {"date": dt, "spend": 0.0, "spend_vnd": 0, "impressions": 0, "reach": 0, "messages": 0, "leads": 0, "purchases": 0, "thruplay": 0, "video_p75": 0},
                )
                slot["spend"] = round(slot["spend"] + d["spend"], 2)
                slot["spend_vnd"] += d["spend_vnd"]
                slot["impressions"] += d["impressions"]
                slot["reach"] += d["reach"]
                slot["messages"] += d["messages"]
                slot["leads"] += d["leads"]
                slot["purchases"] += d["purchases"]
                slot["thruplay"] += d["thruplay"]
                slot["video_p75"] += d["video_p75"]
    elif active_proj == "ALL":
        daily_by_date = daily_by_date_fallback

    daily_series = sorted(daily_by_date.values(), key=lambda d: d["date"])
    for d in daily_series:
        imp = d["impressions"]
        d["cpm"] = round((d["spend"] / imp * 1000), 2) if imp > 0 else 0.0
        d["cost_per_message"] = round(d["spend"] / d["messages"], 2) if d["messages"] > 0 else None

    daily_series_by_purpose: dict[str, list[dict[str, Any]]] = {}
    for ptag, dmap in daily_by_purpose_date.items():
        p_ser = sorted(dmap.values(), key=lambda x: x["date"])
        for d in p_ser:
            imp = d["impressions"]
            d["cpm"] = round((d["spend"] / imp * 1000), 2) if imp > 0 else 0.0
            d["cost_per_message"] = round(d["spend"] / d["messages"], 2) if d["messages"] > 0 else None
        daily_series_by_purpose[ptag] = p_ser

    # Aggregate summary, funnel_breakdown, purpose_breakdown & account_breakdown from filtered ads
    funnel_acc: dict[str, dict[str, Any]] = {
        tag: {"funnel_tag": tag, "spend": 0.0, "impressions": 0, "reach": 0, "messages": 0, "leads": 0, "purchases": 0, "thruplay": 0, "video_p75": 0, "video_3s": 0, "all_clicks": 0, "ad_count": 0}
        for tag in ("T1", "T1+T2", "T2", "T3", "Khác")
    }
    purpose_acc: dict[str, dict[str, Any]] = {
        tag: {"purpose_tag": tag, "spend": 0.0, "impressions": 0, "reach": 0, "messages": 0, "leads": 0, "view_content": 0, "add_to_cart": 0, "initiate_checkout": 0, "purchases": 0, "revenue": 0.0, "thruplay": 0, "video_p75": 0, "video_3s": 0, "all_clicks": 0, "ad_count": 0, "alert_count": 0}
        for tag in ("T1_VIDEO", "T2_MESSAGES", "T3_RETARGET", "LEAD_SALES", "OTHER")
    }
    acc_roll: dict[str, dict[str, Any]] = {}
    scoped_currencies: list[str] = []
    total_spend = 0.0
    total_spend_vnd = 0
    total_imp = 0
    total_reach = 0
    total_msgs = 0
    total_msg_welcome = 0
    total_msg_connections = 0
    total_msg_first_replies = 0
    total_msg_replied_7d = 0
    total_msg_depth_2 = 0
    total_msg_depth_3 = 0
    total_msg_blocks = 0
    total_leads = 0
    total_vc = 0
    total_atc = 0
    total_ic = 0
    total_purchases = 0
    total_revenue = 0.0
    total_revenue_vnd = 0
    total_thru = 0
    total_p75 = 0
    total_video_3s = 0
    total_clicks = 0
    total_all_clicks = 0
    max_freq = 0.0
    today_sum_spend = 0.0
    today_sum_spend_vnd = 0
    today_sum_msgs = 0
    today_sum_thru = 0

    for ad in ads:
        cur_a = ad["currency"]
        if cur_a not in scoped_currencies:
            scoped_currencies.append(cur_a)
        sp_vnd = int(ad.get("spend_vnd") or _to_vnd_approx(ad["spend"], cur_a))
        td_sp = float(ad.get("today_spend") or 0)
        td_vnd = int(ad.get("today_spend_vnd") or _to_vnd_approx(td_sp, cur_a))
        rev = float(ad.get("revenue") or 0)
        rev_vnd = _to_vnd_approx(rev, cur_a)

        total_spend += ad["spend"]
        total_spend_vnd += sp_vnd
        total_imp += ad["impressions"]
        total_reach += ad["reach"]
        total_msgs += ad["messages"]
        total_msg_welcome += ad.get("msg_welcome_views", 0)
        total_msg_connections += ad.get("msg_connections", 0)
        total_msg_first_replies += ad.get("msg_first_replies", 0)
        total_msg_replied_7d += ad.get("msg_replied_7d", 0)
        total_msg_depth_2 += ad.get("msg_depth_2", 0)
        total_msg_depth_3 += ad.get("msg_depth_3", 0)
        total_msg_blocks += ad.get("msg_blocks", 0)
        total_leads += ad["leads"]
        total_vc += ad.get("view_content", 0)
        total_atc += ad.get("add_to_cart", 0)
        total_ic += ad.get("initiate_checkout", 0)
        total_purchases += ad["purchases"]
        total_revenue += rev
        total_revenue_vnd += rev_vnd
        total_thru += ad["thruplay"]
        total_p75 += ad["video_p75"]
        total_video_3s += ad["video_3s"]
        total_clicks += ad["link_clicks"]
        total_all_clicks += ad["all_clicks"]
        today_sum_spend += td_sp
        today_sum_spend_vnd += td_vnd
        today_sum_msgs += int(ad.get("today_messages") or 0)
        today_sum_thru += int(ad.get("today_thruplay") or 0)
        if ad["frequency"] > max_freq:
            max_freq = ad["frequency"]

        fb = funnel_acc.setdefault(
            ad["funnel_tag"],
            {"funnel_tag": ad["funnel_tag"], "spend": 0.0, "impressions": 0, "reach": 0, "messages": 0, "leads": 0, "purchases": 0, "thruplay": 0, "video_p75": 0, "video_3s": 0, "all_clicks": 0, "ad_count": 0},
        )
        fb["spend"] += ad["spend"]
        fb["impressions"] += ad["impressions"]
        fb["reach"] += ad["reach"]
        fb["messages"] += ad["messages"]
        fb["leads"] += ad["leads"]
        fb["purchases"] += ad["purchases"]
        fb["thruplay"] += ad["thruplay"]
        fb["video_p75"] += ad["video_p75"]
        fb["video_3s"] += ad["video_3s"]
        fb["all_clicks"] += ad["all_clicks"]
        fb["ad_count"] += 1

        pb = purpose_acc[ad["purpose_tag"]]
        pb["spend"] += ad["spend"]
        pb["impressions"] += ad["impressions"]
        pb["reach"] += ad["reach"]
        pb["messages"] += ad["messages"]
        pb["leads"] += ad["leads"]
        pb["view_content"] += ad.get("view_content", 0)
        pb["add_to_cart"] += ad.get("add_to_cart", 0)
        pb["initiate_checkout"] += ad.get("initiate_checkout", 0)
        pb["purchases"] += ad["purchases"]
        pb["revenue"] += rev
        pb["thruplay"] += ad["thruplay"]
        pb["video_p75"] += ad["video_p75"]
        pb["video_3s"] += ad["video_3s"]
        pb["all_clicks"] += ad["all_clicks"]
        pb["ad_count"] += 1
        if ad["signal"] in {"FATIGUE_FREQ", "PAUSE_CANDIDATE", "NO_EXCLUSION"}:
            pb["alert_count"] += 1

        aid_acc = ad["account_id"]
        ameta = account_meta_map.get(aid_acc) or {}
        aslot = acc_roll.setdefault(aid_acc, {
            "account_id": aid_acc,
            "account_name": ameta.get("account_name") or ad["account_name"],
            "business_name": ameta.get("business_name") or ad["business_name"],
            "currency": cur_a,
            "spend": 0.0,
            "spend_vnd": 0,
            "impressions": 0,
            "reach": 0,
            "all_clicks": 0,
            "messages": 0,
            "leads": 0,
            "purchases": 0,
            "thruplay": 0,
            "video_p75": 0,
            "ads_count": 0,
            "alert_count": 0,
        })
        aslot["spend"] += ad["spend"]
        aslot["spend_vnd"] += sp_vnd
        aslot["impressions"] += ad["impressions"]
        aslot["reach"] += ad["reach"]
        aslot["all_clicks"] += ad["all_clicks"]
        aslot["messages"] += ad["messages"]
        aslot["leads"] += ad["leads"]
        aslot["purchases"] += ad["purchases"]
        aslot["thruplay"] += ad["thruplay"]
        aslot["video_p75"] += ad["video_p75"]
        aslot["ads_count"] += 1
        if ad["signal"] in {"FATIGUE_FREQ", "PAUSE_CANDIDATE", "NO_EXCLUSION"}:
            aslot["alert_count"] += 1

    account_breakdown: list[dict[str, Any]] = []
    for ab in acc_roll.values():
        sp_a = round(ab["spend"], 2)
        imp_a = ab["impressions"]
        ms_a = ab["messages"]
        account_breakdown.append({
            "account_id": ab["account_id"],
            "account_name": ab["account_name"],
            "business_name": ab["business_name"],
            "currency": ab["currency"],
            "spend": sp_a,
            "spend_vnd": ab["spend_vnd"],
            "spend_share_pct": round((ab["spend_vnd"] / total_spend_vnd * 100), 1) if total_spend_vnd > 0 else 0.0,
            "impressions": imp_a,
            "reach": ab["reach"],
            "cpm": round((sp_a / imp_a * 1000), 2) if imp_a > 0 else 0.0,
            "ctr": round((ab["all_clicks"] / imp_a * 100), 2) if imp_a > 0 else 0.0,
            "messages": ms_a,
            "cost_per_message": round(sp_a / ms_a, 2) if ms_a > 0 else None,
            "leads": ab["leads"],
            "purchases": ab["purchases"],
            "thruplay": ab["thruplay"],
            "video_p75": ab["video_p75"],
            "ads_count": ab["ads_count"],
            "alert_count": ab["alert_count"],
        })
    account_breakdown.sort(key=lambda x: (-x["spend_vnd"], -x["ads_count"]))

    ads.sort(key=lambda x: (-x.get("spend_vnd", 0), -x["spend"], -x["messages"], -x["thruplay"]))

    funnel_breakdown: list[dict[str, Any]] = []
    for tag in ("T1", "T1+T2", "T2", "T3", "Khác"):
        fb = funnel_acc[tag]
        if fb["ad_count"] == 0 and fb["spend"] == 0:
            continue
        sp = round(fb["spend"], 2)
        imp = fb["impressions"]
        ms = fb["messages"]
        funnel_breakdown.append({
            "funnel_tag": tag,
            "ad_count": fb["ad_count"],
            "spend": sp,
            "spend_share_pct": round((sp / total_spend * 100), 1) if total_spend > 0 else 0.0,
            "impressions": imp,
            "reach": fb["reach"],
            "cpm": round((sp / imp * 1000), 2) if imp > 0 else 0.0,
            "ctr": round((fb["all_clicks"] / imp * 100), 2) if imp > 0 else 0.0,
            "messages": ms,
            "cost_per_message": round(sp / ms, 2) if ms > 0 else None,
            "leads": fb["leads"],
            "purchases": fb["purchases"],
            "thruplay": fb["thruplay"],
            "video_p75": fb["video_p75"],
            "video_3s": fb["video_3s"],
        })

    purpose_breakdown: list[dict[str, Any]] = []
    for tag in ("T1_VIDEO", "T2_MESSAGES", "T3_RETARGET", "LEAD_SALES", "OTHER"):
        pb = purpose_acc[tag]
        if pb["ad_count"] == 0 and pb["spend"] == 0:
            continue
        sp = round(pb["spend"], 2)
        imp = pb["impressions"]
        ms = pb["messages"]
        conv = pb["leads"] + pb["purchases"]
        purpose_breakdown.append({
            "purpose_tag": tag,
            "ad_count": pb["ad_count"],
            "alert_count": pb["alert_count"],
            "spend": sp,
            "spend_share_pct": round((sp / total_spend * 100), 1) if total_spend > 0 else 0.0,
            "impressions": imp,
            "reach": pb["reach"],
            "cpm": round((sp / imp * 1000), 2) if imp > 0 else 0.0,
            "ctr": round((pb["all_clicks"] / imp * 100), 2) if imp > 0 else 0.0,
            "messages": ms,
            "cost_per_message": round(sp / ms, 2) if ms > 0 else None,
            "leads": pb["leads"],
            "view_content": pb["view_content"],
            "add_to_cart": pb["add_to_cart"],
            "initiate_checkout": pb["initiate_checkout"],
            "purchases": pb["purchases"],
            "revenue": round(pb["revenue"], 2),
            "cost_per_conv": round(sp / conv, 2) if conv > 0 else None,
            "thruplay": pb["thruplay"],
            "video_p75": pb["video_p75"],
            "video_3s": pb["video_3s"],
            "hook_rate_pct": round((pb["video_3s"] / imp * 100), 2) if imp > 0 else 0.0,
        })

    use_cur_list = scoped_currencies if scoped_currencies else currencies
    mixed_currency = len(use_cur_list) > 1
    primary_cur = "MIXED" if mixed_currency else (use_cur_list[0] if use_cur_list else "USD")
    avg_cpm = round((total_spend / total_imp * 1000), 2) if total_imp > 0 else 0.0
    avg_ctr = round((total_all_clicks / total_imp * 100), 2) if total_imp > 0 else 0.0
    avg_freq = round((total_imp / total_reach), 2) if total_reach > 0 else 0.0

    alerts: list[dict[str, Any]] = []
    warnings_ai: list[str] = []
    for ad in ads:
        if ad["signal"] in {"FATIGUE_FREQ", "PAUSE_CANDIDATE", "NO_EXCLUSION"}:
            warnings_ai.append(f"[{ad['funnel_tag']}] {ad['ad_name']}: {ad['advice']}")
            alerts.append({
                "account_id": ad["account_id"],
                "account_name": ad["account_name"],
                "project_id": ad["project_id"],
                "project_name": ad["project_name"],
                "campaign_id": ad["campaign_id"],
                "campaign_name": ad["campaign_name"],
                "adset_id": ad["adset_id"],
                "adset_name": ad["adset_name"],
                "ad_id": ad["ad_id"],
                "ad_name": ad["ad_name"],
                "funnel_tag": ad["funnel_tag"],
                "purpose_tag": ad["purpose_tag"],
                "signal": ad["signal"],
                "signal_label": ad["signal_label"],
                "advice": ad["advice"],
            })

    best_msg_ad = min((a for a in ads if a["messages"] > 0), key=lambda a: a["cost_per_message"] or 9e9, default=None)
    best_t1_ad = min((a for a in ads if a["funnel_tag"] == "T1" and a["thruplay"] > 0), key=lambda a: a["cost_per_thruplay"] or 9e9, default=None)
    half_delta = _compute_half_period_delta(daily_series)

    def _agg_reg(rlist: list[dict[str, Any]], fb_sp: float = 0.0) -> list[dict[str, Any]]:
        return _aggregate_breakdown_buckets(
            rlist,
            lambda x: str(x["region"]),
            lambda x: {"region": str(x["region"]), "spend": 0.0, "impressions": 0, "reach": 0, "messages": 0, "thruplay": 0, "video_p75": 0},
            lambda x: (-x["spend"], -x["impressions"]),
            fallback_spend=fb_sp,
        )

    def _agg_demo(dlist: list[dict[str, Any]], fb_sp: float = 0.0) -> list[dict[str, Any]]:
        return _aggregate_breakdown_buckets(
            dlist,
            lambda x: str(x["label"]),
            lambda x: {"label": str(x["label"]), "age": x.get("age", ""), "gender": x.get("gender", ""), "spend": 0.0, "impressions": 0, "reach": 0, "messages": 0, "thruplay": 0, "video_p75": 0},
            lambda x: (-x["spend"], -x["impressions"]),
            fallback_spend=fb_sp,
        )

    def _agg_place(plist: list[dict[str, Any]], fb_sp: float = 0.0) -> list[dict[str, Any]]:
        return _aggregate_breakdown_buckets(
            plist,
            lambda x: str(x["placement"]),
            lambda x: {"placement": str(x["placement"]), "spend": 0.0, "impressions": 0, "reach": 0, "messages": 0, "thruplay": 0, "video_p75": 0},
            lambda x: (-x["spend"], -x["impressions"]),
            fallback_spend=fb_sp,
        )

    region_breakdown = _agg_reg(raw_region_rows_all, total_spend)
    age_gender_breakdown = _agg_demo(raw_demo_rows_all, total_spend)
    placement_breakdown = _agg_place(raw_placement_rows_all, total_spend)

    purpose_keys = ("T1_VIDEO", "T2_MESSAGES", "T3_RETARGET", "LEAD_SALES", "OTHER")
    region_by_purpose = {
        pt: _agg_reg([r for r in raw_region_rows_all if r.get("purpose_tag") == pt])
        for pt in purpose_keys
    }
    age_gender_by_purpose = {
        pt: _agg_demo([r for r in raw_demo_rows_all if r.get("purpose_tag") == pt])
        for pt in purpose_keys
    }
    placement_by_purpose = {
        pt: _agg_place([r for r in raw_placement_rows_all if r.get("purpose_tag") == pt])
        for pt in purpose_keys
    }

    for sid, target_entry in adset_targets.items():
        target_entry["delivery_regions"] = _agg_reg(adset_regions_acc.get(sid) or [])[:8]
        target_entry["delivery_demographics"] = _agg_demo(adset_demo_acc.get(sid) or [])[:8]
        target_entry["delivery_placements"] = _agg_place(adset_placement_acc.get(sid) or [])[:8]

    spiking_adsets = [
        {"adset_id": sid, "adset_name": t["adset_name"], "today_spend": t["today_spend"], "daily_budget": t["daily_budget"], "pacing_ratio": t["pacing_ratio"], "project_name": t.get("project_name", "")}
        for sid, t in adset_targets.items()
        if t.get("pacing_flag") == "SPIKE"
    ]
    active_proj_obj = next((p for p in project_breakdown if p["project_id"] == active_proj), None) if active_proj != "ALL" else None

    return {
        "account_id": "ALL" if scope_mode == "ALL" else target_ids[0],
        "scope_mode": scope_mode,
        "project_id": active_proj,
        "projects": projects,
        "available_pixels": available_pixels,
        "project_breakdown": project_breakdown,
        "active_project": active_proj_obj,
        "currency": primary_cur,
        "mixed_currency": mixed_currency,
        "date_preset": preset,
        "campaign_status": camp_filter,
        "accounts": available_accounts,
        "account_breakdown": account_breakdown,
        "warnings": warnings_fetch,
        "clock_pacing": {
            "timezone_name": primary_tz,
            "elapsed_day_pct": primary_elapsed_pct,
            "vnd_per_usd": _DEFAULT_VND_PER_USD,
            "today_spend": round(today_sum_spend, 2),
            "today_spend_vnd": today_sum_spend_vnd,
            "today_messages": today_sum_msgs,
            "today_thruplay": today_sum_thru,
            "spiking_adsets": spiking_adsets,
        },
        "summary": {
            "spend": round(total_spend, 2),
            "spend_vnd": total_spend_vnd,
            "impressions": total_imp,
            "reach": total_reach,
            "avg_frequency": avg_freq,
            "max_frequency": round(max_freq, 2),
            "cpm": avg_cpm,
            "ctr": avg_ctr,
            "link_clicks": total_clicks,
            "messages": total_msgs,
            "cost_per_message": round(total_spend / total_msgs, 2) if total_msgs > 0 else None,
            "cost_per_message_vnd": int(round(total_spend_vnd / total_msgs)) if total_msgs > 0 else None,
            "msg_welcome_views": total_msg_welcome,
            "msg_connections": total_msg_connections,
            "msg_first_replies": total_msg_first_replies,
            "msg_replied_7d": total_msg_replied_7d,
            "msg_depth_2": total_msg_depth_2,
            "msg_depth_3": total_msg_depth_3,
            "msg_blocks": total_msg_blocks,
            "cost_per_replied_msg": round(total_spend / total_msg_replied_7d, 2) if total_msg_replied_7d > 0 else None,
            "cost_per_replied_msg_vnd": int(round(total_spend_vnd / total_msg_replied_7d)) if total_msg_replied_7d > 0 else None,
            "leads": total_leads,
            "view_content": total_vc,
            "add_to_cart": total_atc,
            "initiate_checkout": total_ic,
            "purchases": total_purchases,
            "revenue": round(total_revenue, 2),
            "revenue_vnd": total_revenue_vnd,
            "roas": round(total_revenue_vnd / total_spend_vnd, 2) if total_spend_vnd > 0 and total_revenue_vnd > 0 else 0.0,
            "video_3s": total_video_3s,
            "hook_rate_pct": round((total_video_3s / total_imp * 100), 2) if total_imp > 0 else 0.0,
            "thruplay": total_thru,
            "video_p75": total_p75,
            "cost_per_thruplay": round(total_spend / total_thru, 4) if total_thru > 0 else None,
            "cost_per_p75": round(total_spend / total_p75, 4) if total_p75 > 0 else None,
            "ads_count": len(ads),
            "fatigue_ads_count": sum(1 for a in ads if a["frequency"] >= 2.5),
            "alert_count": len(alerts),
        },
        "half_period_delta": half_delta,
        "daily_series": daily_series,
        "daily_series_by_purpose": daily_series_by_purpose,
        "funnel_breakdown": funnel_breakdown,
        "purpose_breakdown": purpose_breakdown,
        "region_breakdown": region_breakdown,
        "region_by_purpose": region_by_purpose,
        "age_gender_breakdown": age_gender_breakdown,
        "age_gender_by_purpose": age_gender_by_purpose,
        "placement_breakdown": placement_breakdown,
        "placement_by_purpose": placement_by_purpose,
        "adset_targets": adset_targets,
        "ads": ads,
        "alerts": alerts,
        "ai_brief": {
            "best_message_ad": best_msg_ad["ad_name"] if best_msg_ad else None,
            "best_message_cost": best_msg_ad["cost_per_message"] if best_msg_ad else None,
            "best_t1_video_ad": best_t1_ad["ad_name"] if best_t1_ad else None,
            "best_t1_thruplay_cost": best_t1_ad["cost_per_thruplay"] if best_t1_ad else None,
            "warnings": warnings_ai[:6],
        },
    }


def build_ai_connect_markdown(
    analytics: dict[str, Any],
    *,
    snapshot: dict[str, Any] | None = None,
    base_url: str = "http://127.0.0.1:8897",
    lan_url: str = "",
    operator_key: str = "",
    pack_tier: str = "admin",
    playbook_items: list[dict[str, Any]] | None = None,
    recent_activities: list[dict[str, Any]] | None = None,
    creative_notes: dict[str, str] | None = None,
    learning_digest: dict[str, Any] | None = None,
    watchdog_doc: dict[str, Any] | None = None,
    routing_overview: dict[str, Any] | None = None,
    inbox_manifest: dict[str, Any] | None = None,
) -> str:
    """Build a portable Connect AI (.md) pack scoped by tier ('admin' full Dev vs 'staff' operations-only)."""
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    cur = str(analytics.get("currency") or "USD")
    s = analytics.get("summary") or {}
    acc_id = analytics.get("account_id") or "N/A"
    preset = analytics.get("date_preset") or "last_7d"
    is_staff_pack = str(pack_tier or "admin").strip().lower() == "staff"
    key_header_name = "X-Staff-Key" if is_staff_pack else "X-Operator-Key"

    def _fm(val: Any, row_cur: str = cur) -> str:
        if val is None:
            return "—"
        try:
            num = float(val)
        except (TypeError, ValueError):
            return "—"
        rc = str(row_cur or cur).upper()
        if rc == "VND":
            return f"{int(round(num)):,}đ"
        if rc == "MIXED":
            return f"{num:,.2f} (đa tệ)"
        return f"${num:,.2f}"

    proj_id_sel = analytics.get("project_id") or "ALL"
    proj_obj = analytics.get("active_project")
    proj_label = proj_obj.get("name") if isinstance(proj_obj, dict) else "Tất cả Dự án"
    lines = [
        "# KHAI HOAN ADS — STAFF TOOL CONNECT PACK (NHÂN VIÊN VẬN HÀNH)" if is_staff_pack else "# KHAI HOAN ADS — UNIVERSAL AI CONNECT PACK (ADMIN / DEV)",
        f"- **Thời điểm xuất:** {now_iso} · **Phân quyền Key:** `{'STAFF_OPERATIONS_ONLY' if is_staff_pack else 'ADMIN_DEV_FULL'}`",
        f"- **Dự án:** {proj_label} (`{proj_id_sel}`) · **Phạm vi TKQC:** `{acc_id}` (`{analytics.get('scope_mode', 'SINGLE')}`) · **Kỳ:** `{preset}` · **Tiền tệ:** `{cur}`",
    ]
    if snapshot:
        tok = snapshot.get("token") or {}
        page = snapshot.get("active_page") or {}
        aa = snapshot.get("active_account") or {}
        if is_staff_pack:
            lines.append(
                f"- **Page chính:** {page.get('name', '—')} (`{page.get('id', '—')}`) · "
                f"**TKQC mặc định:** {aa.get('name', '—')} (`{aa.get('id', '—')}`)"
            )
        else:
            lines.append(
                f"- **System User:** {tok.get('system_user_name', '—')} (`{tok.get('system_user_id', '—')}`) · "
                f"**Page chính:** {page.get('name', '—')} (`{page.get('id', '—')}`) · "
                f"**TKQC mặc định:** {aa.get('name', '—')} (`{aa.get('id', '—')}`)"
            )

    lines.extend([
        "",
        "---",
        "## 0. CHÌA KHÓA KẾT NỐI NHANH (NÉM FILE NÀY VÀO ANTIGRAVITY)",
        f"- **Server API chính:** `{base_url}`" + (f" · **IP LAN dự phòng (khi chạy server `--host 0.0.0.0`):** `{lan_url}`" if lan_url and lan_url not in base_url else ""),
        (
            f"- **Header xác thực (`{key_header_name}`):** `{operator_key}` "
            + (
                "*(CHỈ mở các thao tác Tool cho Nhân viên: thêm/sửa Dự án, gắn Page, sửa Kiến thức & Giọng văn Q&A, dữ liệu Ads, test AI, trả lời Inbox, đẩy CAPI; KHÓA CỨNG Token, Database, DOM, Xóa dự án & Bật/Tắt/Ngân sách Camp)*"
                if is_staff_pack
                else "*(mở khóa mọi API vận hành & Dev qua LAN/Server; riêng API đọc/đổi Token Meta vẫn khóa cứng localhost để an toàn)*"
            )
        )
        if operator_key
        else "- **Xác thực:** Chạy trên `127.0.0.1` với `GET /api/auth/me` lấy `csrf_token` + Cookie.",
    ])
    if not is_staff_pack:
        lines.append("- **MCP Endpoint (Admin/Dev):** `POST " + base_url + "/mcp` · **Skill repo:** `skills/khai-hoan-meta-ads-ops/SKILL.md`")

    lines.extend([
        "- **Lệnh kiểm tra & nối việc ngay (<5 giây, Python):**",
        "```python",
        "import json, urllib.request",
        f"BASE, KEY = {json.dumps(base_url)}, {json.dumps(operator_key)}",
        f"HDR = {{'Content-Type': 'application/json', **({{{json.dumps(key_header_name)}: KEY}} if KEY else {{}})}}",
        "def call(p, body=None):",
        "    req = urllib.request.Request(BASE + p, data=(json.dumps(body).encode() if body is not None else None), headers=HDR, method=('POST' if body is not None else 'GET'))",
        "    return json.loads(urllib.request.urlopen(req, timeout=20).read().decode())",
        "print('HEALTH:', call('/api/health'), 'TIER:', call('/api/system/architecture').get('access_tier'), 'ROUTES:', call('/api/meta/routing-overview').get('project_count'))",
        "```",
    ])
    if is_staff_pack:
        lines.extend([
            "- **Ranh giới Code vs Dữ liệu (BẮT BUỘC TUÂN THỦ):**",
            "  1. **KHÔNG ĐƯỢC sửa sườn code backend/frontend (`ads_core/*`, `web_app.py`, `web_ui/*`, `scripts/*`).** Khi cần fix bug hoặc thêm tính năng mới -> báo Admin/Dev sửa trên **source GitHub chuẩn** rồi deploy về Server.",
            "  2. **Chỉ thao tác Dữ liệu & Công cụ được mở qua HTTP API (`X-Staff-Key`):** tạo/cập nhật Dự án (`POST /api/meta/projects/module`), khôi phục nhầm (`POST /api/meta/projects/rollback`), test AI (`POST /api/meta/messenger-test-reply`), cập nhật Q&A (`POST /api/meta/project-reply-knowledge/build`), xử lý Inbox/CAPI/Playbook.",
            "  3. Nếu thao tác đụng vùng khóa (`403` như Đổi Token, Bật/Tắt/Đổi ngân sách Camp, Xóa dự án, Database, DOM Login) -> dừng ngay và báo Admin/Dev duyệt.",
            "  4. Cô lập tuyệt đối giọng văn & bảng giá theo từng `project_id` (`projects/<project_id>/`), không trộn dữ liệu giữa các dự án.",
            "",
            "---",
            "## 1. BẢN ĐỒ API ĐƯỢC PHÉP CHO ANTIGRAVITY NHÂN VIÊN",
            "### Tự nhận diện môi trường chạy của bạn:",
            "- **Nếu bạn là AI Web:** Toàn bộ số liệu live đã có ngay trong file này -> phân tích và soạn bảng giá/nội dung trả lời luôn.",
            "- **Nếu bạn là Antigravity Nhân viên có tool mạng:** Dùng `BASE` + `X-Staff-Key` ở Mục 0 để chạy đúng các API mở cho Nhân viên:",
            f"  - Đọc Health, Kiến trúc, Tài sản & Báo cáo: `GET {base_url}/api/health` · `GET {base_url}/api/system/architecture` · `GET {base_url}/api/meta/cockpit` · `GET {base_url}/api/meta/cockpit-analytics?date_preset={preset}&ad_account_id={acc_id}&project_id={proj_id_sel}`",
            f"  - Thêm Dự án / Gắn Page / Sửa Kiến thức Q&A, Giọng văn & Dữ liệu Ads: `GET {base_url}/api/meta/projects/modules` · `POST {base_url}/api/meta/projects/module` · `POST {base_url}/api/meta/projects/rollback`",
            f"  - Thử AI trả lời & Build Q&A (không gửi ra Facebook): `POST {base_url}/api/meta/messenger-test-reply` · `POST {base_url}/api/meta/project-reply-knowledge/build`",
            f"  - Vận hành Inbox, Kịch bản, CAPI & Học Skill: `GET {base_url}/api/meta/messenger-report?project_id={proj_id_sel}` · `POST {base_url}/api/meta/messenger-sync` · `POST {base_url}/api/meta/messenger-reply` · `POST {base_url}/api/meta/messenger-scripts` · `POST {base_url}/api/meta/messenger-capi` · `POST {base_url}/api/meta/ads-skill-knowledge/learn` · `GET/POST {base_url}/api/ai/playbook`",
            "",
            "### Nhiệm vụ chuẩn của AI Nhân viên:",
            "1. **Cập nhật Dự án / Kiến thức / Giọng văn / Dữ liệu Ads** đúng `project_id` qua `POST /api/meta/projects/module` (tự sao lưu `.history/` trước khi lưu).",
            "2. **Test chéo ngay bằng `POST /api/meta/messenger-test-reply`** sau khi sửa bảng giá/câu mẫu để bảo đảm AI trả lời đúng ý.",
            "3. **Nếu cần fix code lõi hoặc bật/tắt/tăng giảm ngân sách trên Meta:** ghi đề xuất rõ số liệu + tạo `CHECKPOINT` qua `POST /api/ai/playbook` để Admin/Dev xử lý.",
            "",
        ])
    else:
        lines.extend([
            "- **Quy tắc vận hành Khải Hoàn (Admin/Dev):**",
            "  1. Sườn code (`ads_core/*`, `web_app.py`, `web_ui/*`, `scripts/*`) chỉnh từ **source GitHub chuẩn** rồi deploy về Xeon; dữ liệu nhân viên trong `projects/` & `.web_state/` tách rời không xung đột khi `git pull`.",
            "  2. Khóa vùng cứng luôn gửi đủ `advantage_audience: 0` + `individual_setting: {geo: 0}` + `location_types: ['home']` (Engagement giữ `['frequently_in','home']`).",
            "  3. Vùng nhỏ `<200k` (Phan Thiết ~162k–190k Nữ 18–45): **Gộp T1+T2** Video trong `OUTCOME_ENGAGEMENT -> CONVERSATIONS` (`feed + story + facebook_reels`).",
            "  4. Tầng `T3` Chốt ấm (`<10k`): ngân sách `$1.00–$1.20/ngày`, bắt buộc loại trừ `Đã nhắn tin 365d`, dùng bài có ưu đãi/lý do nhắn tin rõ.",
            "  5. Tuyệt đối cô lập giọng văn (`projects/<project_id>/voice_learned.md`) & kiến thức cứng (`projects/<project_id>/knowledge_manual.md`) theo từng Dự án.",
            "",
            "---",
            "## 1. HƯỚNG DẪN & BẢN ĐỒ API ĐẦY ĐỦ CHO AI AGENT (ADMIN / DEV)",
            "### Tự nhận diện môi trường chạy của bạn:",
            "- **Nếu bạn là AI Web (Gemini Web / ChatGPT Web / Claude Web — KHÔNG nối được mạng tới Server):**",
            "  Toàn bộ dữ liệu thật (`T1/T2/T3`, Target cấu hình vs Phân phối thực tế, Watchdog, Inbox Đa luồng, Playbook & Skill) **đã nằm đủ ngay trong file này**. Phân tích trực tiếp ngay, KHÔNG đòi người dùng copy thêm.",
            "- **Nếu bạn là Antigravity / Agent có tool mạng & code:**",
            f"  Dùng ngay `BASE = {base_url}` + header `X-Operator-Key` ở Mục 0 để thao tác live:",
            f"  - Health & Tài sản & Đa dự án: `GET {base_url}/api/health` · `GET {base_url}/api/meta/cockpit` · `GET {base_url}/api/meta/routing-overview`",
            f"  - Báo cáo Camp & Target live: `GET {base_url}/api/meta/cockpit-analytics?date_preset={preset}&ad_account_id={acc_id}&project_id={proj_id_sel}`",
            f"  - Watchdog SLA & Bật/Tắt/Sửa ngân sách: `GET {base_url}/api/meta/watchdog` · `POST {base_url}/api/meta/watchdog/run` · `POST {base_url}/api/meta/object-control`",
            f"  - Quản trị Module Dự án & Rollback: `GET {base_url}/api/meta/projects/modules` · `POST {base_url}/api/meta/projects/module` · `POST {base_url}/api/meta/projects/rollback` · `POST {base_url}/api/meta/messenger-test-reply`",
            f"  - Tin nhắn Đa luồng, Sync & CAPI: `GET {base_url}/api/meta/messenger-report?project_id={proj_id_sel}` · `POST {base_url}/api/meta/messenger-sync` · `POST {base_url}/api/meta/messenger-capi-batch`",
            f"  - Kho bài Page & Playbook Bàn giao ca: `GET {base_url}/api/meta/page-posts?since=YYYY-MM-DD&until=YYYY-MM-DD` · `GET/POST {base_url}/api/ai/playbook`",
            "  *(Nếu nối trực tiếp từ localhost không dùng `X-Operator-Key`, lấy Cookie+CSRF qua `GET /api/auth/me`.)*",
            "",
            "### Nhiệm vụ phân tích của bạn (làm đủ 4 bước):",
            "1. **Đánh giá đúng Nghiệp vụ:**",
            "   - `T1_VIDEO` (Nuôi tệp): Chấm bằng `CPM`, `Hook Rate 3s`, `ThruPlay`, `Xem >75%` — KHÔNG đánh giá sai vì 0 tin nhắn.",
            "   - `T2_MESSAGES` (Thu hút tin nhắn mới): Chấm bằng `Giá/tin nhắn`, `CTR`, `Tần suất` (ngưỡng mỏi `>= 2.5`).",
            "   - `T3_RETARGET` (Chốt ấm): Chấm bằng `Giá/tin nhắn ấm`, `Tần suất` (ngưỡng `3.5`), và **bắt buộc có Loại trừ `Đã nhắn tin 365d`**.",
            "   - `LEAD_SALES`: Chấm bằng `Lead/Đơn`, `CPA`, `CTR`.",
            "2. **Soi chéo Target Cấu hình vs Phân phối Thực tế:**",
            "   - Kiểm tra từng Nhóm xem **Vị trí thực tế (`region_breakdown`)** có bị tràn ra ngoài vùng mục tiêu (vd chạy Phan Thiết nhưng chi tiền sang tỉnh khác) hay không.",
            "   - Kiểm tra **Advantage+ Audience**: đang khóa cứng (`locked`) hay bật mở rộng (`advantage_plus`) làm loãng tuổi/giới/sở thích.",
            "   - Kiểm tra **Tuổi × Giới tính thực tế (`age_gender_breakdown`)** xem nhóm tuổi/giới tính nào đang ăn tiền nhiều nhất vs ra tin nhắn rẻ nhất.",
            "3. **Đưa ra Bảng Quyết Định cụ thể:** Giữ / Tăng ngân sách / Tạm dừng / Sửa Target nhóm nào, kèm lý do số liệu.",
            '4. **Xuất sẵn block JSON hành động + Cập nhật Playbook:** nếu cần sửa camp xuất `{"object_id": "...", "object_type": "adset|ad|campaign", "status": "PAUSED|ACTIVE", "daily_budget_major": ...}`; nếu rút ra bài học mới hoặc cần hẹn check 48h tiếp theo, xuất thêm JSON `{"kind": "RULE|CHECKPOINT", "title": "...", "content": "..."}` để gửi `POST /api/ai/playbook`.',
            "",
        ])

    pb_list = [it for it in (playbook_items or []) if isinstance(it, dict)]
    act_list = [it for it in (recent_activities or []) if isinstance(it, dict)]
    if pb_list or act_list:
        lines.extend([
            "---",
            "## 1B. PLAYBOOK TEAM, BÀI HỌC RÚT RA & BÀN GIAO CA (ĐỌC TRƯỚC KHI ĐỀ XUẤT)",
        ])
        open_cps = [
            it for it in pb_list
            if str(it.get("kind") or "").upper() in {"CHECKPOINT", "HANDOFF"}
            and str(it.get("status") or "").upper() == "OPEN"
        ]
        active_rules = [
            it for it in pb_list
            if str(it.get("kind") or "").upper() == "RULE"
            and str(it.get("status") or "").upper() == "ACTIVE"
        ]
        if open_cps:
            lines.append("### Việc đang hẹn kiểm tra / Bàn giao ca (CHƯA ĐÓNG):")
            for cp in open_cps[:10]:
                due = f" · Hẹn: `{cp['due_at']}`" if cp.get("due_at") else ""
                lines.append(f"- **[{cp.get('kind')}] {cp.get('title')}**{due} *(bởi {cp.get('actor', 'Team')})*: {cp.get('content')}")
        if active_rules:
            lines.append("### Bài học & Rule rút ra theo Dự án (BẮT BUỘC TUÂN THỦ):")
            for rl in active_rules[:12]:
                lines.append(f"- **{rl.get('title')}** *(bởi {rl.get('actor', 'Team')})*: {rl.get('content')}")
        if act_list:
            lines.append("### Nhật ký thao tác gần nhất trên TKQC (tránh làm trùng / bật nhầm bài vừa tắt):")
            for act in act_list[:12]:
                ts = str(act.get("timestamp") or "").replace("T", " ")[:16]
                lines.append(f"- `{ts}` · **{act.get('actor', 'AI')}** · `{act.get('tool_name', '')}`: {act.get('summary', '')}")
        lines.append("")

    latest_dig = (learning_digest or {}).get("latest_digest") if isinstance(learning_digest, dict) else None
    if isinstance(latest_dig, dict) and latest_dig.get("generated_at"):
        brief = latest_dig.get("content_creative_brief") or {}
        lines.extend([
            "---",
            f"## 1C. ĐÚC KẾT TÍN NHẮN 2 LẦN/NGÀY & CHỈ ĐẠO CONTENT (`{latest_dig.get('generated_at')}` · {latest_dig.get('slot_label', '')})",
        ])
        for cmp_txt in latest_dig.get("comparisons") or []:
            lines.append(f"- {cmp_txt}")
        for w in (brief.get("winning_directives") or [])[:3]:
            lines.append(f"- **THẮNG · {w.get('ad_name')}** ({w.get('replied_7d', 0)}/{w.get('started', 0)} rep `{w.get('reply_rate_pct', 0)}%`, `{w.get('cost_per_replied', '—')}/rep`): {w.get('directive')}")
        for av in (brief.get("avoid_directives") or [])[:3]:
            lines.append(f"- **CẦN SỬA/NÉ · {av.get('ad_name')}**: {av.get('reason')}")
        lines.append("")

    try:
        from ads_core.learning_loop_service import get_ads_skill_overview
        from ads_core.messenger_knowledge_service import get_project_knowledge_overview

        ads_skills = (latest_dig.get("learned_ads_skills") if isinstance(latest_dig, dict) else None) or (
            get_ads_skill_overview(project_id=proj_id_sel).get("items") or []
        )
        proj_voices = (latest_dig.get("learned_project_voices") if isinstance(latest_dig, dict) else None) or (
            get_project_knowledge_overview(project_id=proj_id_sel).get("items") or []
        )
        matched_skills = [
            s for s in ads_skills
            if proj_id_sel == "ALL" or str(s.get("project_id") or "") == str(proj_id_sel)
        ]
        matched_voices = [
            v for v in proj_voices
            if proj_id_sel == "ALL" or str(v.get("project_id") or "") == str(proj_id_sel)
        ]
        if matched_skills or matched_voices:
            lines.extend([
                "---",
                "## 1D. SKILL TỰ HỌC PHÂN TÍCH · CHỈNH CAMP & GIỌNG VĂN DỰ ÁN",
            ])
            for sk in matched_skills[:4]:
                lines.append(f"### Skill Chỉnh Camp — {sk.get('project_name') or sk.get('project_id')} (`{sk.get('filename', '')}`)")
                if sk.get("headline_summary"):
                    lines.append(f"- **Tóm tắt tự học:** {sk['headline_summary']}")
                for r in (sk.get("rules") or [])[:5]:
                    lines.append(f"  - **[{r.get('code', 'RULE')}] {r.get('title')}:** {r.get('detail')}")
            for vc in matched_voices[:4]:
                tp = vc.get("tone_profile") or {}
                lines.append(
                    f"- **Giọng văn · {vc.get('project_name') or vc.get('project_id')}** (`{vc.get('filename', '')}`): "
                    f"Tự xưng `{tp.get('brand_self_ref', 'bên mình')}` · gọi `{tp.get('customer_address', 'bạn')}` · "
                    f"mốc giá `{', '.join(tp.get('top_price_anchors') or ['—'])}` "
                    f"(học {vc.get('learned_conversations_count', 0)} hội thoại)"
                )
            lines.append("")
    except Exception:
        pass

    if isinstance(watchdog_doc, dict) or isinstance(routing_overview, dict) or isinstance(inbox_manifest, dict):
        lines.extend(["---", "## 1E. TRẠNG THÁI LIVE: WATCHDOG SLA · ĐA DỰ ÁN · INBOX SHARDS"])
        if isinstance(watchdog_doc, dict) and watchdog_doc.get("last_checked_at"):
            ws = watchdog_doc.get("summary") or {}
            lines.append(
                f"- **Watchdog (`{watchdog_doc.get('last_checked_at')}` · `{watchdog_doc.get('status', 'OK')}`):** "
                f"Hôm nay tiêu `{ws.get('spend_today', 0)}` · `{ws.get('messages_today', 0)}` tin · "
                f"**SLA >10p chờ rep: `{ws.get('inbox_sla_10m', 0)}` khách** · Đỏ `{ws.get('high_alerts', 0)}` / Lưu ý `{ws.get('medium_alerts', 0)}`"
            )
            for al in (watchdog_doc.get("alerts") or [])[:4]:
                lines.append(f"  - **[{al.get('severity')}] {al.get('title')}:** {al.get('detail')}")
        if isinstance(routing_overview, dict) and routing_overview.get("projects"):
            lines.append(
                f"- **Đa Dự án × Đa Fanpage:** `{routing_overview.get('project_count', 0)}` dự án · "
                f"`{routing_overview.get('routed_pages_count', 0)}` Fanpage · Batch sync `{routing_overview.get('sync_batch_size', 15)}` page/vòng"
            )
            for pr in routing_overview.get("projects") or []:
                lines.append(
                    f"  - `{pr.get('project_id')}` ({pr.get('model')}): {pr.get('page_count', 0)} Page {pr.get('page_ids') or []} · Pixel {pr.get('pixel_ids') or []}"
                )
        if isinstance(inbox_manifest, dict) and inbox_manifest.get("conv_index"):
            pstats = inbox_manifest.get("page_stats") or {}
            lines.append(
                f"- **Inbox Shards (`{inbox_manifest.get('last_synced_at') or '—'}`):** "
                f"`{len(inbox_manifest.get('conv_index') or {})}` hội thoại trên `{len(pstats)}` Page shards."
            )
        lines.append("")

    lines.extend([
        "---",
        "## 2. TỔNG QUAN & PHÂN BỔ THEO NGHIỆP VỤ",
        f"- **Tổng chi tiêu:** {_fm(s.get('spend'))} · **Tin nhắn:** {s.get('messages', 0)} ({_fm(s.get('cost_per_message'))}/tin) · **Lead/Đơn:** {int(s.get('leads', 0)) + int(s.get('purchases', 0))}",
        f"- **CPM TB:** {_fm(s.get('cpm'))} · **CTR TB:** {s.get('ctr', 0)}% · **Hook Rate 3s:** {s.get('hook_rate_pct', 0)}% · **ThruPlay / >75%:** {s.get('thruplay', 0)} / {s.get('video_p75', 0)} · **Cảnh báo:** {s.get('alert_count', 0)}",
        "",
        "| Nghiệp vụ | Chi tiêu | % Tiền | Tin nhắn | Giá/Tin | ThruPlay (>75%) | Hook 3s | CPM | CTR | Cảnh báo |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])

    for p in analytics.get("purpose_breakdown") or []:
        lines.append(
            f"| {p['purpose_tag']} | {_fm(p['spend'])} | {p['spend_share_pct']}% | {p['messages']} | "
            f"{_fm(p.get('cost_per_message'))} | {p['thruplay']} ({p['video_p75']}) | {p.get('hook_rate_pct', 0)}% | "
            f"{_fm(p['cpm'])} | {p['ctr']}% | {p.get('alert_count', 0)} |"
        )

    lines.extend([
        "",
        "## 3. PHÂN PHỐI THỰC TẾ THEO VÙNG & TUỔI · GIỚI TÍNH",
        "### Vùng / Tỉnh thực tế Meta phân phối:",
        "| Tỉnh / Vùng | Chi tiêu | % Tiền | Hiển thị | Tiếp cận | Tin nhắn | Giá/Tin |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for rg in (analytics.get("region_breakdown") or [])[:15]:
        lines.append(
            f"| {rg['region']} | {_fm(rg['spend'])} | {rg['spend_share_pct']}% | {rg['impressions']} | {rg['reach']} | {rg['messages']} | {_fm(rg.get('cost_per_message'))} |"
        )
    if not (analytics.get("region_breakdown") or []):
        lines.append("| *(Chưa có dữ liệu breakdown theo vùng)* | — | — | — | — | — | — |")

    lines.extend([
        "",
        "### Tuổi × Giới tính thực tế:",
        "| Nhóm (Giới · Tuổi) | Chi tiêu | % Tiền | Hiển thị | Tiếp cận | Tin nhắn | Giá/Tin |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for dm in (analytics.get("age_gender_breakdown") or [])[:15]:
        lines.append(
            f"| {dm['label']} | {_fm(dm['spend'])} | {dm['spend_share_pct']}% | {dm['impressions']} | {dm['reach']} | {dm['messages']} | {_fm(dm.get('cost_per_message'))} |"
        )
    if not (analytics.get("age_gender_breakdown") or []):
        lines.append("| *(Chưa có dữ liệu breakdown Tuổi × Giới tính)* | — | — | — | — | — | — |")

    lines.extend([
        "",
        "## 4. TARGET CẤU HÌNH VS THỰC TẾ (NHÓM ĐANG CHẠY HOẶC CÓ CHI TIÊU TRONG KỲ)",
    ])
    adset_targets = analytics.get("adset_targets") or {}
    active_targets = {
        sid: info
        for sid, info in adset_targets.items()
        if (
            len(adset_targets) <= 5
            or str(info.get("status") or "").upper() == "ACTIVE"
            or bool(info.get("delivery_regions"))
            or bool(info.get("delivery_demographics"))
        )
    }
    skipped_legacy = max(0, len(adset_targets) - len(active_targets))
    if skipped_legacy:
        lines.append(f"*(Đã ẩn `{skipped_legacy}` nhóm cũ đã tắt / `$0` trong kỳ để file gọn nhẹ; xem full qua `GET /api/meta/cockpit-analytics`.)*")
    for sid, info in active_targets.items():
        tg = info.get("targeting") or {}
        top_regs = ", ".join(f"{r['region']} ({r['spend_share_pct']}%)" for r in (info.get("delivery_regions") or [])[:4]) or "Chưa có số liệu vùng"
        top_demos = ", ".join(f"{d['label']} ({d['spend_share_pct']}%)" for d in (info.get("delivery_demographics") or [])[:4]) or "Chưa có số liệu tuổi/giới"
        exc_names = ", ".join(e.get("name") or e.get("id") for e in (tg.get("excluded_audiences") or [])) or "KHÔNG CÓ"
        inc_names = ", ".join(i.get("name") or i.get("id") for i in (tg.get("included_audiences") or [])) or "Không"
        lines.extend([
            f"- **[{info.get('campaign_name', '')}] → {info.get('adset_name', sid)} (`{sid}`)** · Mục tiêu: `{info.get('optimization_goal', '')}`",
            f"  - Cấu hình Vùng: `{tg.get('geo_summary', '—')}` ({tg.get('location_type_label', '')} · `{tg.get('geo_lock_label', '')}`) | Tuổi/Giới: `{tg.get('gender_label', '—')} {tg.get('age_min', 18)}–{tg.get('age_max', 65)}` | Advantage+: `{tg.get('advantage_label', '—')}`",
            f"  - Sở thích/Hành vi: `{tg.get('detailed_targeting_summary', '—')}`",
            f"  - Tệp gồm: `{inc_names}` | **Loại trừ:** `{exc_names}`",
            f"  - Thực tế Vùng: `{top_regs}` | Thực tế Tuổi/Giới: `{top_demos}`",
        ])

    lines.extend([
        "",
        "## 5. CHI TIẾT QUẢNG CÁO & CẢNH BÁO HIỆN TẠI",
        "| Tầng | Nghiệp vụ | Chiến dịch / Nhóm / Bài | Chi tiêu | Freq | CPM | CTR | Hook 3s | ThruPlay (>75%) | Tin nhắn | Giá/Tin | Tín hiệu AI |",
        "| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |",
    ])
    for ad in analytics.get("ads") or []:
        rc = ad.get("currency") or cur
        lines.append(
            f"| {ad['funnel_tag']} | {ad['purpose_tag']} | {ad['campaign_name']} / {ad['adset_name']} / **{ad['ad_name']}** (`{ad['ad_id']}`) | "
            f"{_fm(ad['spend'], rc)} | {ad['frequency']} | {_fm(ad['cpm'], rc)} | {ad['ctr']}% | {ad.get('hook_rate_pct', 0)}% | "
            f"{ad['thruplay']} ({ad['video_p75']}) | {ad['messages']} | {_fm(ad.get('cost_per_message'), rc)} | "
            f"**{ad['signal_label']}**: {ad['advice']} |"
        )

    notes_map = creative_notes if isinstance(creative_notes, dict) else {}
    ad_notes_lines = []
    for ad in (analytics.get("ads") or []):
        sid_key = str(ad.get("object_story_id") or "").strip()
        if not sid_key:
            pu = str(ad.get("post_url") or "")
            if "facebook.com/" in pu:
                sid_key = pu.split("facebook.com/", 1)[1].strip("/")
        note_txt = notes_map.get(str(ad.get("ad_id") or "")) or notes_map.get(sid_key)
        if note_txt:
            ad_notes_lines.append(f"- **{ad.get('ad_name')}** (`{ad.get('ad_id')}`): {note_txt}")
    if ad_notes_lines:
        lines.extend(["", "### Ghi chú Creative & OCR / Nội dung đang chạy:"])
        lines.extend(ad_notes_lines[:15])

    compact_targets = {
        sid: {
            "adset_name": info.get("adset_name"),
            "optimization_goal": info.get("optimization_goal"),
            "geo": (info.get("targeting") or {}).get("geo_summary"),
            "geo_lock": (info.get("targeting") or {}).get("geo_lock_label"),
            "advantage": (info.get("targeting") or {}).get("advantage_label"),
            "interests": (info.get("targeting") or {}).get("interests") or [],
            "excluded": [e.get("name") or e.get("id") for e in ((info.get("targeting") or {}).get("excluded_audiences") or [])],
            "top_regions": [f"{r['region']}({r['spend_share_pct']}%)" for r in (info.get("delivery_regions") or [])[:3]],
        }
        for sid, info in active_targets.items()
        if str(info.get("status") or "ACTIVE").upper() == "ACTIVE" or (info.get("delivery_regions") or [])
    }
    compact_ads = [
        {
            "ad_id": ad.get("ad_id"),
            "ad_name": ad.get("ad_name"),
            "adset_id": ad.get("adset_id"),
            "status": ad.get("status"),
            "funnel": ad.get("funnel_tag"),
            "spend": ad.get("spend"),
            "freq": ad.get("frequency"),
            "cpm": ad.get("cpm"),
            "ctr": ad.get("ctr"),
            "hook_3s": ad.get("hook_rate_pct"),
            "thru": ad.get("thruplay"),
            "p75": ad.get("video_p75"),
            "msgs": ad.get("messages"),
            "cpr": ad.get("cost_per_message"),
            "rep_7d": ad.get("msg_replied_7d"),
            "d2": ad.get("msg_depth_2"),
            "leads": ad.get("leads"),
            "purchases": ad.get("purchases"),
            "signal": ad.get("signal"),
        }
        for ad in (analytics.get("ads") or [])
        if str(ad.get("status") or "").upper() == "ACTIVE" or float(ad.get("spend") or 0) > 0
    ]
    compact_json = json.dumps(
        {
            "account_id": acc_id,
            "scope_mode": analytics.get("scope_mode"),
            "currency": cur,
            "date_preset": preset,
            "summary": s,
            "purpose_breakdown": analytics.get("purpose_breakdown") or [],
            "region_breakdown": (analytics.get("region_breakdown") or [])[:10],
            "age_gender_breakdown": (analytics.get("age_gender_breakdown") or [])[:10],
            "adset_targets": compact_targets,
            "ads": compact_ads,
            "alerts": analytics.get("alerts") or [],
            "playbook_open": [
                {"id": it.get("id"), "kind": it.get("kind"), "status": it.get("status"), "title": it.get("title"), "due_at": it.get("due_at")}
                for it in pb_list[:15]
            ],
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    lines.extend([
        "",
        "---",
        "## 6. DỮ LIỆU JSON CHUẨN ĐỂ AGENT PARSE",
        "```json",
        compact_json,
        "```",
        "",
    ])
    return "\n".join(lines)


def get_cockpit_campaign_history(
    *,
    ledger_path: Path = DEFAULT_META_LEDGER_PATH,
    active_account_id: str = "",
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Summarize published/partial campaigns recorded in meta_publish_ledger.json."""
    if not Path(ledger_path).is_file():
        return []
    try:
        doc = json.loads(Path(ledger_path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return []
    ops = doc.get("operations") if isinstance(doc, dict) else {}
    if not isinstance(ops, dict):
        return []

    rows: list[dict[str, Any]] = []
    for op_key, op in ops.items():
        if not isinstance(op, dict):
            continue
        acc_id = str(op.get("account_id") or "")
        flows = op.get("flows") if isinstance(op.get("flows"), dict) else {}
        camps = op.get("campaigns") if isinstance(op.get("campaigns"), dict) else {}
        camp_ids = [
            str(c.get("campaign_id") or "")
            for c in camps.values()
            if isinstance(c, dict) and c.get("campaign_id")
        ]
        flow_names = [
            str(f.get("campaign_name") or f.get("adset_name") or "").strip()
            for f in flows.values()
            if isinstance(f, dict)
        ]
        ad_count = sum(
            len((f.get("ads") or {}))
            for f in flows.values()
            if isinstance(f, dict) and isinstance(f.get("ads"), dict)
        )
        rows.append({
            "operation_key": str(op_key)[:12],
            "created_at": str(op.get("created_at") or ""),
            "account_id": acc_id,
            "matches_active_account": bool(active_account_id and acc_id == active_account_id),
            "status": str(op.get("status") or ""),
            "campaign_ids": camp_ids,
            "title": next((n for n in flow_names if n), camp_ids[0] if camp_ids else "Đợt lên camp"),
            "adset_count": len(flows),
            "ad_count": ad_count,
            "ads_manager_url": _ads_manager_url(acc_id) if acc_id else "",
        })
    rows.sort(key=lambda r: (not r["matches_active_account"], r["created_at"]), reverse=False)
    rows.sort(key=lambda r: r["created_at"], reverse=True)
    return rows[: max(1, int(limit))]


def _upsert_env_values(env_path: Path, updates: dict[str, str]) -> None:
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.is_file() else []
    remaining = dict(updates)
    new_lines: list[str] = []
    for line in lines:
        matched_key = None
        for key in list(remaining):
            if line.startswith(f"{key}="):
                matched_key = key
                break
        if matched_key is not None:
            new_lines.append(f"{matched_key}={remaining.pop(matched_key)}")
        else:
            new_lines.append(line)
    for key, val in remaining.items():
        new_lines.append(f"{key}={val}")
    tmp = env_path.with_suffix(".env.tmp")
    tmp.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    tmp.replace(env_path)


def select_cockpit_assets(
    payload: dict[str, Any],
    *,
    env_path: Path = DEFAULT_ENV_PATH,
    activity_store: Path = DEFAULT_AI_ACTIVITY_PATH,
) -> dict[str, Any]:
    """Persist selected active Ad Account ID and/or Page ID into .env and process env."""
    if not isinstance(payload, dict):
        raise MetaValidationError("Dữ liệu chọn tài sản không hợp lệ.")
    updates: dict[str, str] = {}
    raw_acc = str(payload.get("ad_account_id") or "").strip()
    raw_page = str(payload.get("page_id") or "").strip()
    if raw_acc:
        clean_acc = raw_acc if raw_acc.startswith("act_") else f"act_{raw_acc}"
        if not re.fullmatch(r"act_\d+", clean_acc):
            raise MetaValidationError("Ad Account ID không hợp lệ.")
        updates["META_AD_ACCOUNT_ID"] = clean_acc
    if raw_page:
        if not raw_page.isdigit():
            raise MetaValidationError("Page ID không hợp lệ.")
        updates["META_PAGE_ID"] = raw_page
    if not updates:
        raise MetaValidationError("Hãy chọn ít nhất một Page hoặc TKQC để chuyển.")

    _upsert_env_values(env_path, updates)
    for key, val in updates.items():
        os.environ[key] = val

    record_ai_activity(
        "cockpit_select_assets",
        actor="Operator UI",
        access="write",
        status="OK",
        page_id=updates.get("META_PAGE_ID", ""),
        summary=f"Chuyển tài sản mặc định: {', '.join(f'{k}={v}' for k, v in updates.items())}",
        metadata=updates,
        store_path=activity_store,
    )
    return updates


def update_meta_object_control(
    payload: dict[str, Any],
    config: MetaConfig,
    *,
    client: MetaClient | None = None,
    activity_store: Path = DEFAULT_AI_ACTIVITY_PATH,
) -> dict[str, Any]:
    """Toggle ACTIVE/PAUSED status or update budget on a Meta Campaign, Ad Set, or Ad."""
    config.validate()
    if not isinstance(payload, dict):
        raise MetaValidationError("Dữ liệu điều khiển Meta không hợp lệ.")
    object_id = str(payload.get("object_id") or "").strip()
    object_type = str(payload.get("object_type") or "adset").strip().lower()
    object_name = str(payload.get("object_name") or object_id).strip()
    if not object_id.isdigit():
        raise MetaValidationError("ID đối tượng Meta không hợp lệ.")
    if object_type not in {"campaign", "adset", "ad"}:
        raise MetaValidationError("Loại đối tượng Meta không hợp lệ.")

    params: dict[str, Any] = {}
    new_status = str(payload.get("status") or "").strip().upper()
    if new_status:
        if new_status not in {"ACTIVE", "PAUSED"}:
            raise MetaValidationError("Trạng thái chỉ nhận ACTIVE hoặc PAUSED.")
        params["status"] = new_status

    api = client or MetaClient(config)
    currency = str(payload.get("currency") or "").strip().upper()
    if payload.get("daily_budget_major") not in (None, "") or payload.get("lifetime_budget_major") not in (None, ""):
        if object_type == "ad":
            raise MetaValidationError("Không đặt ngân sách trực tiếp trên từng Quảng cáo (Ad).")
        if not currency:
            acc = api.get(config.ad_account_id, fields="id,currency")
            currency = str(acc.get("currency") or "USD")
        if payload.get("daily_budget_major") not in (None, ""):
            params["daily_budget"] = _parse_minor_budget(payload["daily_budget_major"], currency)
        if payload.get("lifetime_budget_major") not in (None, ""):
            params["lifetime_budget"] = _parse_minor_budget(payload["lifetime_budget_major"], currency)

    if not params:
        raise MetaValidationError("Chưa có thay đổi trạng thái hay ngân sách nào.")

    api_res = api.post(object_id, **params)
    updated = api.get(object_id, fields="id,name,status,effective_status")
    record_ai_activity(
        "cockpit_object_control",
        actor="Operator UI",
        access="write",
        status="OK",
        page_id=config.page_id,
        summary=f"Cập nhật {object_type} '{object_name}' ({object_id}): {params}",
        metadata={"object_id": object_id, "object_type": object_type, **params},
        store_path=activity_store,
    )
    return {"updated": updated, "api_response": api_res}


def _read_watchdog_doc(path: Path) -> dict[str, Any]:
    if not Path(path).is_file():
        return {"last_checked_at": "", "status": "IDLE", "summary": {}, "alerts": [], "events": [], "cooldown_queue": []}
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(doc, dict):
            doc.setdefault("cooldown_queue", [])
            return doc
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        pass
    return {"last_checked_at": "", "status": "IDLE", "summary": {}, "alerts": [], "events": [], "cooldown_queue": []}


def _default_watchdog_policy() -> dict[str, Any]:
    return {
        "auto_pause_on_spike": False,
        "auto_resume_on_cooldown": True,
        "spike_ratio": 2.0,
        "burn_no_result_usd": 4.0,
        "cooldown_hours": 6,
        "auto_silent_followup": True,
        "silent_min_hours": 2.0,
        "warm_close_minutes": 10.0,
    }


def get_watchdog_policy(*, policy_path: Path = DEFAULT_WATCHDOG_POLICY_PATH) -> dict[str, Any]:
    """Return 24/24 Watchdog Auto-Guard & Pacing threshold settings."""
    with _WATCHDOG_LOCK:
        base = _default_watchdog_policy()
        if Path(policy_path).is_file():
            try:
                raw = json.loads(Path(policy_path).read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    base.update({k: raw[k] for k in base if k in raw})
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                pass
        return base


def update_watchdog_policy(
    payload: dict[str, Any],
    *,
    policy_path: Path = DEFAULT_WATCHDOG_POLICY_PATH,
    activity_store: Path = DEFAULT_AI_ACTIVITY_PATH,
) -> dict[str, Any]:
    """Persist 24/24 Watchdog Auto-Guard settings safely."""
    if not isinstance(payload, dict):
        raise MetaValidationError("Cấu hình Watchdog không hợp lệ.")
    with _WATCHDOG_LOCK:
        pol = get_watchdog_policy(policy_path=policy_path)
        if "auto_pause_on_spike" in payload:
            pol["auto_pause_on_spike"] = bool(payload["auto_pause_on_spike"])
        if "auto_resume_on_cooldown" in payload:
            pol["auto_resume_on_cooldown"] = bool(payload["auto_resume_on_cooldown"])
        if payload.get("spike_ratio") is not None:
            pol["spike_ratio"] = max(1.3, min(5.0, float(payload["spike_ratio"])))
        if payload.get("burn_no_result_usd") is not None:
            pol["burn_no_result_usd"] = max(1.0, min(100.0, float(payload["burn_no_result_usd"])))
        if payload.get("cooldown_hours") is not None:
            pol["cooldown_hours"] = max(1, min(24, int(payload["cooldown_hours"])))
        if "auto_silent_followup" in payload:
            pol["auto_silent_followup"] = bool(payload["auto_silent_followup"])
        if payload.get("silent_min_hours") is not None:
            pol["silent_min_hours"] = round(max(0.5, min(12.0, float(payload["silent_min_hours"]))), 1)
        if payload.get("warm_close_minutes") is not None:
            pol["warm_close_minutes"] = round(max(5.0, min(120.0, float(payload["warm_close_minutes"]))), 1)
        Path(policy_path).parent.mkdir(parents=True, exist_ok=True)
        tmp = Path(policy_path).with_suffix(".tmp")
        tmp.write_text(json.dumps(pol, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(Path(policy_path))
    record_ai_activity(
        "camp_watchdog_policy",
        actor="Operator UI",
        access="write",
        status="OK",
        summary=f"Cập nhật Watchdog 24/24: auto_pause={pol['auto_pause_on_spike']}, spike={pol['spike_ratio']}x, burn_0res=${pol['burn_no_result_usd']}",
        metadata=pol,
        store_path=activity_store,
    )
    return pol


def _elapsed_account_day_fraction(tz_name: str, now_utc: datetime) -> tuple[float, datetime]:
    try:
        tz = ZoneInfo(str(tz_name or "UTC"))
    except (ZoneInfoNotFoundError, ValueError):
        tz = timezone.utc
    local_now = now_utc.astimezone(tz)
    seconds_since_midnight = local_now.hour * 3600 + local_now.minute * 60 + local_now.second
    frac = max(0.08, min(1.0, seconds_since_midnight / 86400.0))
    return frac, local_now


def resume_watchdog_cooldown_item(
    config: MetaConfig,
    object_id: str,
    *,
    client: MetaClient | None = None,
    watchdog_path: Path = DEFAULT_WATCHDOG_PATH,
    activity_store: Path = DEFAULT_AI_ACTIVITY_PATH,
) -> dict[str, Any]:
    """Manually or automatically resume a Watchdog-paused object back to ACTIVE ('Hồi nhịp')."""
    oid = str(object_id or "").strip()
    if not oid.isdigit():
        raise MetaValidationError("Object ID hồi nhịp không hợp lệ.")
    api = client or MetaClient(config)
    with _WATCHDOG_LOCK:
        doc = _read_watchdog_doc(watchdog_path)
        queue = list(doc.get("cooldown_queue") or [])
        target_item = next((q for q in queue if str(q.get("object_id")) == oid), None)
        if not target_item:
            raise MetaValidationError("Không tìm thấy mục đang chờ hồi nhịp trong Watchdog.")
        obj_name = str(target_item.get("object_name") or oid)
        obj_type = str(target_item.get("object_type") or "adset")

    res = update_meta_object_control(
        {"object_id": oid, "object_type": obj_type, "object_name": obj_name, "status": "ACTIVE"},
        config,
        client=api,
        activity_store=activity_store,
    )
    with _WATCHDOG_LOCK:
        doc = _read_watchdog_doc(watchdog_path)
        for q in doc.get("cooldown_queue") or []:
            if str(q.get("object_id")) == oid and q.get("status") == "COOLING":
                q["status"] = "RESUMED"
                q["resumed_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        Path(watchdog_path).parent.mkdir(parents=True, exist_ok=True)
        tmp = Path(watchdog_path).with_suffix(".tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(Path(watchdog_path))
    return {"resumed": True, "object_id": oid, **res}


def get_camp_watchdog_status(
    *,
    watchdog_path: Path = DEFAULT_WATCHDOG_PATH,
    policy_path: Path = DEFAULT_WATCHDOG_POLICY_PATH,
) -> dict[str, Any]:
    """Return latest saved 24/24 camp watchdog state & policy without hitting Meta."""
    with _WATCHDOG_LOCK:
        doc = _read_watchdog_doc(watchdog_path)
        doc["policy"] = get_watchdog_policy(policy_path=policy_path)
        return doc


def run_camp_watchdog_check(
    config: MetaConfig,
    *,
    client: MetaClient | None = None,
    watchdog_path: Path = DEFAULT_WATCHDOG_PATH,
    policy_path: Path = DEFAULT_WATCHDOG_POLICY_PATH,
    activity_store: Path = DEFAULT_AI_ACTIVITY_PATH,
    projects_path: Path = DEFAULT_PROJECTS_PATH,
    inbox_store: Path | None = None,
) -> dict[str, Any]:
    """Scan live Meta campaigns, targeting locks, pacing spikes ('cắn thốc'), auto-pause/cooldown & 7d health."""
    config.validate()
    api = client or MetaClient(config)
    now_utc = datetime.now(timezone.utc)
    now_iso = now_utc.isoformat(timespec="seconds")
    policy = get_watchdog_policy(policy_path=policy_path)

    from ads_core.project_module_service import resolve_project_geo_mode
    snap = get_cockpit_snapshot(config, client=api, projects_path=projects_path)
    proj_by_id = {str(p.get("project_id") or ""): p for p in (snap.get("projects") or []) if isinstance(p, dict)}
    analytics = get_cockpit_analytics(
        config,
        date_preset="last_7d",
        campaign_status="ACTIVE",
        ad_account_id="ALL",
        client=api,
    )
    try:
        analytics_today = get_cockpit_analytics(
            config,
            date_preset="today",
            campaign_status="ACTIVE",
            ad_account_id="ALL",
            client=api,
        )
    except MetaApiError:
        analytics_today = {"ads": [], "summary": {}}

    acc = snap.get("active_account") or {}
    acc_name = str(acc.get("name") or config.ad_account_id)
    cur = str(acc.get("currency") or analytics.get("currency") or "USD").upper()
    tz_name = str(acc.get("timezone_name") or "UTC")
    elapsed_frac, local_now = _elapsed_account_day_fraction(tz_name, now_utc)
    spike_ratio = float(policy["spike_ratio"])
    projects = snap.get("projects") or list_meta_projects()
    alerts: list[dict[str, Any]] = []

    def _add_alert(
        severity: str,
        code: str,
        title: str,
        detail: str,
        *,
        camp: str = "",
        adset: str = "",
        ad: str = "",
        obj_id: str = "",
        obj_type: str = "",
        account_id: str = "",
        account_name: str = "",
        project_id: str = "",
        project_name: str = "",
        auto_pause_eligible: bool = False,
    ) -> None:
        if not project_id and (camp or adset or ad):
            pid, pname, _ = _resolve_ad_project("", "", camp or ad, adset, projects)
        else:
            pid = project_id
            pname = project_name
        alerts.append({
            "severity": severity,
            "code": code,
            "title": title,
            "detail": detail,
            "account_id": account_id or config.ad_account_id,
            "account_name": account_name or acc_name,
            "project_id": pid,
            "project_name": pname,
            "campaign_name": camp,
            "adset_name": adset,
            "ad_name": ad,
            "object_id": obj_id,
            "object_type": obj_type,
            "auto_pause_eligible": auto_pause_eligible,
        })

    accounts_to_check: list[dict[str, Any]] = [acc] if acc else []
    seen_wd_acc = {str(acc.get("id") or config.ad_account_id)}
    for extra_a in (snap.get("ad_accounts") or []):
        if not isinstance(extra_a, dict):
            continue
        eaid = str(extra_a.get("id") or "")
        if eaid and eaid not in seen_wd_acc:
            seen_wd_acc.add(eaid)
            accounts_to_check.append(extra_a)
    tz_by_acc: dict[str, str] = {}
    for chk_acc in accounts_to_check:
        caid = str(chk_acc.get("id") or config.ad_account_id)
        caname = str(chk_acc.get("name") or caid)
        tz_by_acc[caid] = str(chk_acc.get("timezone_name") or tz_name or "UTC")
        if chk_acc.get("account_status") not in (None, 1):
            _add_alert(
                "HIGH",
                "ACCOUNT_ISSUE",
                f"TKQC gặp vấn đề trạng thái: {chk_acc.get('status_label', chk_acc.get('account_status'))}",
                f"Kiểm tra thanh toán / thẻ ({chk_acc.get('funding_source') or '—'}) trên {caname}.",
                obj_id=caid,
                obj_type="account",
                account_id=caid,
                account_name=caname,
            )

    today_ads = analytics_today.get("ads") or []
    today_spend_by_adset: dict[str, dict[str, Any]] = {}
    for row in today_ads:
        sid = str(row.get("adset_id") or "")
        slot = today_spend_by_adset.setdefault(sid, {"spend": 0.0, "messages": 0, "thruplay": 0, "purchases": 0, "leads": 0, "add_to_cart": 0, "impressions": 0})
        slot["spend"] += float(row.get("spend") or 0)
        slot["messages"] += int(row.get("messages") or 0)
        slot["thruplay"] += int(row.get("thruplay") or 0)
        slot["purchases"] += int(row.get("purchases") or 0)
        slot["leads"] += int(row.get("leads") or 0)
        slot["add_to_cart"] += int(row.get("add_to_cart") or 0)
        slot["impressions"] += int(row.get("impressions") or 0)

    active_camps = [c for c in (snap.get("campaigns") or []) if c.get("effective_status") == "ACTIVE"]
    for camp in active_camps:
        cname = str(camp.get("name") or "")
        c_acc_id = str(camp.get("account_id") or config.ad_account_id)
        c_acc_name = str(camp.get("account_name") or acc_name)
        c_cur = str(camp.get("currency") or cur or "USD").upper()
        c_proj_id = str(camp.get("project_id") or "")
        c_proj_name = str(camp.get("project_name") or "")
        for s in camp.get("adsets") or []:
            if s.get("effective_status") != "ACTIVE":
                continue
            sid = str(s.get("id") or "")
            sname = str(s.get("name") or "")
            tg = s.get("targeting") or {}
            tag = str(s.get("funnel_tag") or "")
            ads_list = s.get("ads") or []
            active_ads = [a for a in ads_list if a.get("effective_status") == "ACTIVE"]

            if not active_ads:
                _add_alert(
                    "MEDIUM",
                    "NO_ACTIVE_ADS",
                    f"Nhóm đang bật nhưng 0 bài chạy: {sname}",
                    "Nhóm quảng cáo đang ACTIVE nhưng không có bài ACTIVE bên trong.",
                    camp=cname,
                    adset=sname,
                    obj_id=sid,
                    obj_type="adset",
                    account_id=c_acc_id,
                    account_name=c_acc_name,
                    project_id=c_proj_id,
                    project_name=c_proj_name,
                )
            for a in ads_list:
                if str(a.get("status") or "").upper() == "PAUSED":
                    continue
                if a.get("effective_status") in {"DISAPPROVED", "WITH_ISSUES"}:
                    _add_alert(
                        "HIGH",
                        "AD_DISAPPROVED",
                        f"Bài bị từ chối / lỗi: {a.get('name')}",
                        f"Trạng thái Meta: {a.get('effective_status')}. Cần kiểm tra hoặc thay bài.",
                        camp=cname,
                        adset=sname,
                        ad=str(a.get("name") or ""),
                        obj_id=str(a.get("id") or ""),
                        obj_type="ad",
                        account_id=c_acc_id,
                        account_name=c_acc_name,
                        project_id=c_proj_id,
                        project_name=c_proj_name,
                    )

            proj_geo_mode = resolve_project_geo_mode(proj_by_id.get(c_proj_id)) if c_proj_id else "locked_radius"
            if proj_geo_mode == "locked_radius" and not tg.get("geo_locked"):
                _add_alert(
                    "HIGH",
                    "GEO_EXPANSION_ON",
                    f"Chưa tắt mở rộng vùng (thiếu geo=0): {sname}",
                    f"Nhóm thuộc Dự án khóa vùng ({c_proj_name or 'địa phương'}) nhưng chưa tắt advantage_audience / geo expansion.",
                    camp=cname,
                    adset=sname,
                    obj_id=sid,
                    obj_type="adset",
                    account_id=c_acc_id,
                    account_name=c_acc_name,
                    project_id=c_proj_id,
                    project_name=c_proj_name,
                )
            if proj_geo_mode == "locked_radius" and "recent" in (tg.get("location_types") or []):
                _add_alert(
                    "MEDIUM",
                    "GEO_RECENT_INCLUDED",
                    f"Vẫn gồm khách vãng lai (recent): {sname}",
                    "Cân nhắc gỡ 'recent' nếu Dự án chỉ chạy người đang sống tại địa phương.",
                    camp=cname,
                    adset=sname,
                    obj_id=sid,
                    obj_type="adset",
                    account_id=c_acc_id,
                    account_name=c_acc_name,
                    project_id=c_proj_id,
                    project_name=c_proj_name,
                )
            if tag == "T3" and not (tg.get("excluded_audiences") or []):
                _add_alert(
                    "HIGH",
                    "T3_NO_EXCLUSION",
                    f"T3 Chốt ấm thiếu loại trừ Đã nhắn tin: {sname}",
                    "Gắn ngay Custom Audience Đã nhắn tin 365d vào phần loại trừ để tránh trùng khách.",
                    camp=cname,
                    adset=sname,
                    obj_id=sid,
                    obj_type="adset",
                    account_id=c_acc_id,
                    account_name=c_acc_name,
                    project_id=c_proj_id,
                    project_name=c_proj_name,
                )

            # Pacing spike detection ('cắn thốc' check vs daily budget & elapsed time, respecting Pixel vs Messaging project model)
            st_today = today_spend_by_adset.get(sid) or {}
            today_sp = float(st_today.get("spend") or 0)
            opt_g = str(s.get("optimization_goal") or "").upper()
            is_pixel_goal = opt_g in {"OFFSITE_CONVERSIONS", "VALUE", "LANDING_PAGE_VIEWS"} or tag == "LEAD_SALES"
            if tag == "T1":
                today_res = int(st_today.get("thruplay") or 0)
                res_lbl = "ThruPlay"
            elif is_pixel_goal:
                today_res = int(st_today.get("purchases") or 0) + int(st_today.get("leads") or 0) + int(st_today.get("add_to_cart") or 0)
                res_lbl = "Purchase/ATC/Lead"
            else:
                today_res = int(st_today.get("messages") or 0)
                res_lbl = "kết quả"
            if s.get("budget_mode") == "Hàng ngày" and today_sp > 0:
                minor_val = float(s.get("budget_minor") or 0)
                daily_major = minor_val if c_cur == "VND" else minor_val / 100.0
                if daily_major > 0:
                    c_tz = tz_by_acc.get(c_acc_id) or tz_name
                    c_elapsed, _ = _elapsed_account_day_fraction(c_tz, now_utc)
                    expected_so_far = daily_major * c_elapsed
                    pace = today_sp / expected_so_far if expected_so_far > 0 else 0.0
                    min_abs = 35000.0 if c_cur == "VND" else 1.4
                    if c_elapsed < 0.72 and pace >= spike_ratio and today_sp >= min_abs and today_res == 0:
                        sp_txt = f"{int(round(today_sp)):,}đ" if c_cur == "VND" else f"${today_sp:.2f}"
                        cap_txt = f"{int(round(daily_major)):,}đ" if c_cur == "VND" else f"${daily_major:.2f}"
                        _add_alert(
                            "HIGH",
                            "PACING_SPIKE",
                            f"Cắn thốc ngân sách ({pace:.1f}x): {sname}",
                            f"Mới qua {int(round(c_elapsed * 100))}% ngày TKQC nhưng đã tiêu {sp_txt}/{cap_txt} và 0 {res_lbl}; nên Pause hạ nhịp.",
                            camp=cname,
                            adset=sname,
                            obj_id=sid,
                            obj_type="adset",
                            account_id=c_acc_id,
                            account_name=c_acc_name,
                            project_id=c_proj_id,
                            project_name=c_proj_name,
                            auto_pause_eligible=True,
                        )

    # Zero-result rapid burn check on today's active ads (Pixel-aware & multi-currency)
    for tad in today_ads:
        if tad.get("status") != "ACTIVE":
            continue
        t_sp = float(tad.get("spend") or 0)
        t_cur = str(tad.get("currency") or cur or "USD").upper()
        t_burn_thr = float(policy["burn_no_result_usd"]) * (25000.0 if t_cur == "VND" else 1.0)
        t_tag = str(tad.get("funnel_tag") or "")
        t_ptag = str(tad.get("purpose_tag") or "")
        t_model = str(tad.get("project_model") or "")
        is_px_ad = t_ptag == "LEAD_SALES" or (t_model == "PIXEL_ECOM" and t_tag != "T1")
        if t_tag == "T1":
            t_res = int(tad.get("thruplay") or 0)
            res_unit = "ThruPlay"
        elif is_px_ad:
            t_res = int(tad.get("purchases") or 0) + int(tad.get("leads") or 0) + int(tad.get("add_to_cart") or 0)
            res_unit = "Purchase/ATC/Lead"
        else:
            t_res = int(tad.get("messages") or 0)
            res_unit = "tin nhắn"
        if t_sp >= t_burn_thr and t_res == 0:
            sp_txt = f"{int(round(t_sp)):,}đ" if t_cur == "VND" else f"${t_sp:.2f}"
            _add_alert(
                "HIGH",
                "BURN_ZERO_RESULT",
                f"Bài cắn thốc 0 KQ hôm nay: {tad.get('ad_name')}",
                f"Đã đốt {sp_txt} trong hôm nay ({local_now.strftime('%d/%m')} giờ TKQC) nhưng 0 {res_unit}.",
                camp=str(tad.get("campaign_name") or ""),
                adset=str(tad.get("adset_name") or ""),
                ad=str(tad.get("ad_name") or ""),
                obj_id=str(tad.get("ad_id") or ""),
                obj_type="ad",
                account_id=str(tad.get("account_id") or config.ad_account_id),
                account_name=str(tad.get("account_name") or acc_name),
                project_id=str(tad.get("project_id") or ""),
                project_name=str(tad.get("project_name") or ""),
                auto_pause_eligible=True,
            )

    for ad in analytics.get("ads") or []:
        if str(ad.get("status") or "").upper() != "ACTIVE":
            continue
        if ad.get("signal") in {"FATIGUE_FREQ", "PAUSE_CANDIDATE", "NO_EXCLUSION"}:
            if ad.get("signal") == "NO_EXCLUSION":
                continue
            sev = "HIGH" if ad.get("signal") == "PAUSE_CANDIDATE" else "MEDIUM"
            _add_alert(
                sev,
                str(ad.get("signal") or "PERF_WARN"),
                f"[{ad.get('funnel_tag')}] {ad.get('signal_label')}: {ad.get('ad_name')}",
                str(ad.get("advice") or ""),
                camp=str(ad.get("campaign_name") or ""),
                adset=str(ad.get("adset_name") or ""),
                ad=str(ad.get("ad_name") or ""),
                obj_id=str(ad.get("ad_id") or ""),
                obj_type="ad",
                account_id=str(ad.get("account_id") or config.ad_account_id),
                account_name=str(ad.get("account_name") or acc_name),
                project_id=str(ad.get("project_id") or ""),
                project_name=str(ad.get("project_name") or ""),
            )

    inbox_sla_count = 0
    if inbox_store:
        try:
            from ads_core.inbox_shard_store import is_sharded_store, read_inbox_view
            from ads_core.messenger_attribution_service import (
                _classify_conversation_quality,
                _is_closing_ack_message,
                build_routing_table,
            )

            ib_path = Path(inbox_store)
            if is_sharded_store(ib_path) or ib_path.is_file():
                ib_doc = read_inbox_view(ib_path)
                convs = (ib_doc.get("conversations") or {}).values() if isinstance(ib_doc, dict) else []
                rt = build_routing_table()
                page_to_proj = rt.get("by_page") or {}
                sla_by_proj: dict[str, dict[str, Any]] = {}
                for conv in convs:
                    if not isinstance(conv, dict) or not conv.get("needs_reply"):
                        continue
                    qual = _classify_conversation_quality(
                        conv.get("messages") or [],
                        page_id=str(conv.get("page_id") or ""),
                        manual_outcome=str(conv.get("manual_outcome") or ""),
                    )
                    st_q = str(conv.get("quality_stage") or qual.get("quality_stage") or "").upper()
                    mo_q = str(conv.get("manual_outcome") or "").upper()
                    if st_q == "JUNK" or mo_q in {"JUNK", "BOOKED_OR_PHONE"}:
                        continue
                    msgs = conv.get("messages") or []
                    last_txt = str((msgs[-1] if msgs else {}).get("text") or "").strip()
                    if last_txt and _is_closing_ack_message(last_txt):
                        continue
                    uts = str(conv.get("updated_time") or "")
                    if not uts:
                        continue
                    try:
                        udt = datetime.fromisoformat(uts.replace("Z", "+00:00"))
                        if udt.tzinfo is None:
                            udt = udt.replace(tzinfo=timezone.utc)
                        elapsed_s = (now_utc - udt).total_seconds()
                        # Only raise live SLA overdue within Meta's 24h messaging window (10m .. 24h)
                        if 600 <= elapsed_s <= 86400:
                            inbox_sla_count += 1
                            pg_id = str(conv.get("page_id") or "")
                            pg_info = page_to_proj.get(pg_id) or {}
                            p_key = str(conv.get("project_id") or pg_info.get("project_id") or "unassigned")
                            p_name = str(conv.get("project_name") or pg_info.get("project_name") or "Chưa gắn Dự án")
                            pg_name = str(conv.get("page_name") or "Fanpage")
                            slot = sla_by_proj.setdefault(p_key, {
                                "project_id": "" if p_key == "unassigned" else p_key,
                                "project_name": p_name,
                                "pages": set(),
                                "names": [],
                                "count": 0,
                            })
                            slot["count"] += 1
                            slot["pages"].add(pg_name)
                            if len(slot["names"]) < 3:
                                slot["names"].append(str(conv.get("customer_name") or conv.get("sender_name") or "Khách"))
                    except ValueError:
                        pass
                for slot in sla_by_proj.values():
                    pg_label = ", ".join(sorted(slot["pages"]))
                    _add_alert(
                        "HIGH",
                        "INBOX_SLA_OVERDUE",
                        f"Có {slot['count']} khách chờ rep >10 phút ({slot['project_name']})",
                        f"Khách đang đợi trên {pg_label}: {', '.join(slot['names'])}… Cần CSKH phản hồi ngay kẻo nguội khách.",
                        obj_id=f"inbox_sla_{slot['project_id'] or 'all'}",
                        obj_type="inbox",
                        account_id="",
                        account_name=pg_label,
                        project_id=slot["project_id"],
                        project_name=slot["project_name"],
                    )
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            pass

    # Auto-Resume cooldown items & Auto-Pause pacing spikes if enabled in policy
    auto_actions: list[str] = []
    with _WATCHDOG_LOCK:
        prev = _read_watchdog_doc(watchdog_path)
        queue = list(prev.get("cooldown_queue") or [])
        if policy.get("auto_resume_on_cooldown"):
            for q in queue:
                if q.get("status") != "COOLING":
                    continue
                cu = str(q.get("cooldown_until") or "")
                try:
                    cu_dt = datetime.fromisoformat(cu.replace("Z", "+00:00"))
                    if cu_dt.tzinfo is None:
                        cu_dt = cu_dt.replace(tzinfo=timezone.utc)
                except ValueError:
                    continue
                if now_utc >= cu_dt:
                    try:
                        api.post(str(q["object_id"]), status="ACTIVE")
                        q["status"] = "RESUMED"
                        q["resumed_at"] = now_iso
                        auto_actions.append(f"Hồi nhịp ACTIVE: {q.get('object_name')}")
                        record_ai_activity(
                            "camp_watchdog_resume",
                            actor="Watchdog 24/24",
                            access="write",
                            status="OK",
                            page_id=config.page_id,
                            summary=f"Auto-Hồi nhịp bật lại {q.get('object_type')} '{q.get('object_name')}' sau hạ nhiệt.",
                            metadata={"account_id": config.ad_account_id, "object_id": q.get("object_id")},
                            store_path=activity_store,
                        )
                    except MetaApiError:
                        pass

        if policy.get("auto_pause_on_spike"):
            cooling_ids = {str(q.get("object_id")) for q in queue if q.get("status") == "COOLING"}
            cool_hrs = int(policy.get("cooldown_hours") or 6)
            cool_until = (now_utc + timedelta(hours=cool_hrs)).isoformat(timespec="seconds")
            for al in alerts:
                if not al.get("auto_pause_eligible") or not al.get("object_id"):
                    continue
                oid = str(al["object_id"])
                if oid in cooling_ids:
                    continue
                try:
                    api.post(oid, status="PAUSED")
                    cooling_ids.add(oid)
                    obj_name = al.get("ad_name") or al.get("adset_name") or oid
                    queue.insert(0, {
                        "object_id": oid,
                        "object_type": al.get("object_type") or "adset",
                        "object_name": obj_name,
                        "reason": al.get("title") or "Cắn thốc",
                        "account_id": al.get("account_id") or config.ad_account_id,
                        "project_id": al.get("project_id") or "",
                        "project_name": al.get("project_name") or "",
                        "paused_at": now_iso,
                        "cooldown_until": cool_until,
                        "status": "COOLING",
                    })
                    auto_actions.append(f"Auto-Pause hạ nhiệt: {obj_name}")
                    record_ai_activity(
                        "camp_watchdog_autopause",
                        actor="Watchdog 24/24",
                        access="write",
                        status="OK",
                        page_id=config.page_id,
                        summary=f"Auto-Pause '{obj_name}' ({al.get('code')}): {al.get('detail')}",
                        metadata={"account_id": config.ad_account_id, "object_id": oid},
                        store_path=activity_store,
                    )
                except MetaApiError:
                    pass
        queue = queue[:30]

        high_cnt = sum(1 for a in alerts if a["severity"] == "HIGH")
        med_cnt = sum(1 for a in alerts if a["severity"] == "MEDIUM")
        status = "ALERT" if high_cnt > 0 else ("WARN" if med_cnt > 0 else "OK")
        s_sum = analytics.get("summary") or {}
        t_sum = analytics_today.get("summary") or {}
        prev_events = list(prev.get("events") or [])
        auto_txt = f" · Auto: {', '.join(auto_actions)}" if auto_actions else ""
        event_summary = (
            f"Quét {acc_name} (qua {int(round(elapsed_frac * 100))}% ngày): hôm nay tiêu {t_sum.get('spend', 0)} · {high_cnt} đỏ · {med_cnt} lưu ý{auto_txt}"
        )
        new_event = {
            "checked_at": now_iso,
            "account_id": config.ad_account_id,
            "account_name": acc_name,
            "status": status,
            "high_count": high_cnt,
            "medium_count": med_cnt,
            "summary": event_summary,
        }
        events = [new_event] + prev_events[:39]
        doc = {
            "last_checked_at": now_iso,
            "status": status,
            "account_id": config.ad_account_id,
            "account_name": acc_name,
            "timezone_name": tz_name,
            "elapsed_day_pct": round(elapsed_frac * 100, 1),
            "policy": policy,
            "summary": {
                "active_campaigns": len(active_camps),
                "high_alerts": high_cnt,
                "medium_alerts": med_cnt,
                "total_alerts": len(alerts),
                "cooling_count": sum(1 for q in queue if q.get("status") == "COOLING"),
                "spend_today": t_sum.get("spend", 0),
                "messages_today": t_sum.get("messages", 0),
                "spend_7d": s_sum.get("spend", 0),
                "messages_7d": s_sum.get("messages", 0),
                "inbox_sla_10m": inbox_sla_count,
                "currency": cur,
            },
            "alerts": alerts,
            "cooldown_queue": queue,
            "events": events,
        }
        Path(watchdog_path).parent.mkdir(parents=True, exist_ok=True)
        tmp = Path(watchdog_path).with_suffix(".tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(Path(watchdog_path))

    prev_top = prev_events[0] if prev_events else {}
    state_changed = (
        prev_top.get("high_count") != high_cnt
        or prev_top.get("medium_count") != med_cnt
        or bool(auto_actions)
    )
    if high_cnt > 0 and state_changed:
        try:
            record_ai_activity(
                "camp_watchdog_24x7",
                actor="Watchdog 24/24",
                access="read",
                status="OK",
                page_id=config.page_id,
                summary=f"[{acc_name}] Phát hiện {high_cnt} cảnh báo đỏ, {med_cnt} lưu ý: {alerts[0]['title']}",
                metadata={"account_id": config.ad_account_id, "high": high_cnt, "medium": med_cnt},
                store_path=activity_store,
            )
        except Exception:
            pass

    return doc


def generate_daily_deep_brief(
    config: MetaConfig,
    *,
    client: MetaClient | None = None,
    brief_dir: Path = DEFAULT_DAILY_BRIEF_DIR,
) -> dict[str, Any]:
    """Generate and persist today's full Campaign -> Adset -> Ad deep audit & action recommendations."""
    config.validate()
    api = client or MetaClient(config)
    now_vn = datetime.now(timezone(timedelta(hours=7)))
    date_key = now_vn.strftime("%Y-%m-%d")

    snap = get_cockpit_snapshot(config, client=api)
    an_7d = get_cockpit_analytics(config, date_preset="last_7d", campaign_status="ALL", client=api)
    try:
        an_today = get_cockpit_analytics(config, date_preset="today", campaign_status="ALL", client=api)
    except MetaApiError:
        an_today = {"ads": [], "summary": {}}
    try:
        an_max = get_cockpit_analytics(config, date_preset="maximum", campaign_status="ALL", client=api)
    except MetaApiError:
        an_max = {"ads": [], "summary": {}}

    acc = snap.get("active_account") or {}
    cur = str(acc.get("currency") or an_7d.get("currency") or "USD").upper()
    today_by_ad = {str(a.get("ad_id") or ""): a for a in (an_today.get("ads") or [])}
    max_by_ad = {str(a.get("ad_id") or ""): a for a in (an_max.get("ads") or [])}
    seven_by_ad = {str(a.get("ad_id") or ""): a for a in (an_7d.get("ads") or [])}

    def _fm(v: Any) -> str:
        if v is None:
            return "—"
        return f"{int(round(float(v))):,}đ" if cur == "VND" else f"${float(v):.2f}"

    lines = [
        f"# BÁO CÁO PHÂN TÍCH SÂU HẰNG NGÀY — {date_key}",
        f"- **TKQC:** {acc.get('name', config.ad_account_id)} (`{config.ad_account_id}`) · **Múi giờ:** `{acc.get('timezone_name', 'UTC')}` · **Đã chi tổng TKQC:** {acc.get('amount_spent_display', '—')}",
        f"- **Hôm nay (giờ TKQC):** Chi {_fm((an_today.get('summary') or {}).get('spend', 0))} · {(an_today.get('summary') or {}).get('messages', 0)} tin · {(an_today.get('summary') or {}).get('thruplay', 0)} ThruPlay",
        f"- **7 ngày qua:** Chi {_fm((an_7d.get('summary') or {}).get('spend', 0))} · {(an_7d.get('summary') or {}).get('messages', 0)} tin ({_fm((an_7d.get('summary') or {}).get('cost_per_message'))}/tin) · {(an_7d.get('summary') or {}).get('thruplay', 0)} ThruPlay",
        "",
        "## Chi tiết từng Chiến dịch ▸ Nhóm ▸ Bài quảng cáo",
    ]
    proposals: list[str] = []

    for c in snap.get("campaigns") or []:
        lines.append(f"### Camp: {c['name']} [`{c['effective_status']}` · {c['objective']}]")
        for s in c.get("adsets") or []:
            tg = s.get("targeting") or {}
            st_meta = (an_7d.get("adset_targets") or {}).get(str(s.get("id") or "")) or {}
            pr_lbl = st_meta.get("project_name") or ""
            pr_tag = f" · Dự án: {pr_lbl}" if pr_lbl else ""
            lines.append(
                f"- **Nhóm:** {s['name']} [`{s['effective_status']}` · {s['funnel_tag']}{pr_tag} · {s['budget_mode']} {s['budget_display']} (còn {s['budget_remaining_display']})] | "
                f"Vùng: `{tg.get('geo_summary', '—')}` ({tg.get('geo_lock_label', '')})"
            )
            for ad in s.get("ads") or []:
                aid = str(ad.get("id") or "")
                a_t = today_by_ad.get(aid) or {}
                a_7 = seven_by_ad.get(aid) or {}
                a_m = max_by_ad.get(aid) or {}
                sig = a_7.get("signal_label") or ("Đang tắt" if ad.get("effective_status") != "ACTIVE" else "Theo dõi")
                px_note = ""
                if a_7.get("purchases") or a_7.get("add_to_cart"):
                    px_note = f", ATC {a_7.get('add_to_cart', 0)}, Đơn {a_7.get('purchases', 0)}"
                lines.append(
                    f"  - `{ad.get('effective_status')}` **{ad.get('name')}**: "
                    f"Hôm nay {_fm(a_t.get('spend', 0))} ({a_t.get('messages', 0)} tin, {a_t.get('thruplay', 0)} Thru) | "
                    f"7d {_fm(a_7.get('spend', 0))} ({a_7.get('messages', 0)} tin, Freq {a_7.get('frequency', 0)}{px_note}) | "
                    f"Tổng {_fm(a_m.get('spend', 0))} ({a_m.get('messages', 0)} tin) → **{sig}**"
                )
                if ad.get("effective_status") == "ACTIVE" and a_7.get("signal") in {"FATIGUE_FREQ", "PAUSE_CANDIDATE"}:
                    proposals.append(f"[{s['funnel_tag']}] {ad.get('name')}: {a_7.get('advice')}")

    lines.extend(["", "## Đề xuất tổng thể hôm nay"])
    if proposals:
        lines.extend(f"- {p}" for p in proposals)
    else:
        lines.append("- Các nhóm đang bật giữ nhịp ổn định; tiếp tục theo dõi qua Watchdog 24/24.")

    md = "\n".join(lines) + "\n"
    Path(brief_dir).mkdir(parents=True, exist_ok=True)
    md_path = Path(brief_dir) / f"{date_key}.md"
    md_path.write_text(md, encoding="utf-8")
    payload = {
        "date": date_key,
        "generated_at": now_vn.isoformat(timespec="seconds"),
        "account_id": config.ad_account_id,
        "account_name": acc.get("name") or config.ad_account_id,
        "proposals_count": len(proposals),
        "proposals": proposals,
        "markdown": md,
        "file_path": str(md_path),
    }
    latest_path = Path(brief_dir) / "latest.json"
    tmp = latest_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(latest_path)
    return payload


def get_latest_daily_deep_brief(*, brief_dir: Path = DEFAULT_DAILY_BRIEF_DIR) -> dict[str, Any] | None:
    latest_path = Path(brief_dir) / "latest.json"
    if not latest_path.is_file():
        return None
    try:
        doc = json.loads(latest_path.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None


def get_daily_ops_journal(
    config: MetaConfig,
    *,
    date_filter: str = "7d",
    client: MetaClient | None = None,
    ledger_path: Path = DEFAULT_META_LEDGER_PATH,
    activity_store: Path = DEFAULT_AI_ACTIVITY_PATH,
) -> dict[str, Any]:
    """Return structured daily log of launched ads/campaigns & edits grouped with TKQC and Page names."""
    config.validate()
    api = client or MetaClient(config)

    page_map: dict[str, str] = {}
    acc_map: dict[str, str] = {}
    try:
        assets = get_meta_connection_assets(config, api)
        for p in assets.get("pages") or []:
            page_map[str(p.get("id") or "")] = str(p.get("name") or p.get("id") or "")
        for a in assets.get("accounts") or []:
            acc_map[str(a.get("id") or "")] = str(a.get("name") or a.get("id") or "")
    except MetaApiError:
        pass

    default_acc_name = acc_map.get(config.ad_account_id, config.ad_account_id)
    default_page_name = page_map.get(config.page_id, config.page_id)

    now_utc = datetime.now(timezone.utc)
    if date_filter == "today":
        cutoff = now_utc - timedelta(hours=36)
    elif date_filter == "30d":
        cutoff = now_utc - timedelta(days=30)
    elif date_filter == "all":
        cutoff = datetime(2020, 1, 1, tzinfo=timezone.utc)
    else:
        cutoff = now_utc - timedelta(days=7)

    projects = list_meta_projects()
    entries: list[dict[str, Any]] = []

    def _in_range(ts: str) -> bool:
        if not ts:
            return date_filter == "all"
        try:
            dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt >= cutoff
        except ValueError:
            return date_filter == "all"

    # 1. Live newly created / active ads on current TKQC (catches direct Ads Manager + API launches)
    try:
        raw_ads = api.get(
            f"{config.ad_account_id}/ads",
            fields="id,name,created_time,effective_status,campaign{id,name},adset{id,name},creative{effective_object_story_id}",
            limit=50,
        ).get("data", [])
        for ad in raw_ads:
            cts = str(ad.get("created_time") or "")
            if not _in_range(cts):
                continue
            story_id = str((ad.get("creative") or {}).get("effective_object_story_id") or "")
            pg_id = story_id.split("_", 1)[0] if "_" in story_id else config.page_id
            pg_name = page_map.get(pg_id, default_page_name if pg_id == config.page_id else pg_id)
            camp_name = str((ad.get("campaign") or {}).get("name") or "")
            adset_name = str((ad.get("adset") or {}).get("name") or "")
            entries.append({
                "timestamp": cts,
                "date_day": cts[:10],
                "kind": "DEPLOY_AD",
                "kind_label": "Lên bài quảng cáo",
                "account_id": config.ad_account_id,
                "account_name": default_acc_name,
                "page_id": pg_id,
                "page_name": pg_name,
                "title": str(ad.get("name") or ad.get("id") or ""),
                "context": f"{camp_name} › {adset_name}".strip(" ›"),
                "status": str(ad.get("effective_status") or ""),
                "actor": "Meta Live",
            })
    except MetaApiError:
        pass

    # 2. Local publish ledger history
    for h in get_cockpit_campaign_history(ledger_path=ledger_path, active_account_id=config.ad_account_id, limit=30):
        ts = str(h.get("created_at") or "")
        if not _in_range(ts):
            continue
        aid = str(h.get("account_id") or config.ad_account_id)
        entries.append({
            "timestamp": ts,
            "date_day": ts[:10],
            "kind": "TOOL_PUBLISH",
            "kind_label": "Tool lên đợt camp",
            "account_id": aid,
            "account_name": acc_map.get(aid, aid),
            "page_id": config.page_id,
            "page_name": default_page_name,
            "title": str(h.get("title") or "Đợt lên camp"),
            "context": f"{h.get('adset_count', 0)} nhóm · {h.get('ad_count', 0)} bài",
            "status": str(h.get("status") or "").upper(),
            "actor": "Tool Ledger",
        })

    # 3. Real Meta Ads write actions & watchdog events from AI activity log (exclude test/planner noise)
    _ops_tools = {
        "cockpit_object_control",
        "cockpit_select_assets",
        "camp_watchdog_24x7",
        "publish_meta_campaign",
        "meta_create_audience",
        "create_meta_audience",
        "update_meta_campaign",
        "save_runtime_meta_profile",
    }
    write_acts = list_ai_activities(limit=80, store_path=activity_store).get("activities") or []
    seen_watchdog_sigs: set[str] = set()
    for act in write_acts:
        if str(act.get("access") or "").lower() != "write" and act.get("tool_name") not in _ops_tools:
            continue
        ts = str(act.get("timestamp") or "")
        if not _in_range(ts):
            continue
        if act.get("tool_name") == "camp_watchdog_24x7":
            sig = re.sub(r"\d+", "#", str(act.get("summary") or ""))
            if sig in seen_watchdog_sigs:
                continue
            seen_watchdog_sigs.add(sig)
        meta = act.get("metadata") if isinstance(act.get("metadata"), dict) else {}
        aid = str(meta.get("account_id") or meta.get("META_AD_ACCOUNT_ID") or config.ad_account_id)
        pg_id = str(act.get("page_id") or config.page_id)
        entries.append({
            "timestamp": ts,
            "date_day": ts[:10],
            "kind": "WATCHDOG" if act.get("tool_name") == "camp_watchdog_24x7" else "OP_EDIT",
            "kind_label": "Watchdog 24/24" if act.get("tool_name") == "camp_watchdog_24x7" else "Chỉnh sửa vận hành",
            "account_id": aid,
            "account_name": acc_map.get(aid, aid),
            "page_id": pg_id,
            "page_name": page_map.get(pg_id, default_page_name if pg_id == config.page_id else pg_id),
            "title": str(act.get("summary") or act.get("tool_name") or ""),
            "context": str(act.get("tool_name") or ""),
            "status": str(act.get("status") or "OK"),
            "actor": str(act.get("actor") or "AI"),
        })

    for entry in entries:
        if not entry.get("project_id"):
            pid, pname, _ = _resolve_ad_project(
                str(entry.get("page_id") or ""),
                "",
                str(entry.get("title") or ""),
                str(entry.get("context") or ""),
                projects,
            )
            entry["project_id"] = pid
            entry["project_name"] = pname

    entries.sort(key=lambda e: e.get("timestamp") or "", reverse=True)
    return {
        "date_filter": date_filter,
        "account_id": config.ad_account_id,
        "account_name": default_acc_name,
        "entries": entries[:120],
    }
