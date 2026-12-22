from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any

from ads_core.planner_service import public_catalog, clean_plan_destination


APP_DIR = Path(__file__).resolve().parent.parent
DEFAULT_BUSINESS_RULES_PATH = APP_DIR / "config" / "meta_ads_business_rules.json"
DEFAULT_LIVE_CONTEXT_PATH = APP_DIR / ".web_state" / "planner_live_context.json"
LIVE_CONTEXT_ENV = "PLANNER_LIVE_CONTEXT_STORE"
MAX_LIVE_SESSIONS = 12
MAX_LIVE_LINKS = 100
MAX_LIVE_FLOWS = 60
LIVE_CONTEXT_STALE_SECONDS = 6 * 60 * 60
_LIVE_CONTEXT_LOCK = threading.RLock()

FOCUS_AREAS = {"audience", "funnel", "planner", "budget", "placement", "creative", "publish"}
PLANNER_MODES = {"free", "funnel", "source"}

FOCUS_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("audience", ("tệp", "tep", "đối tượng", "doi tuong", "custom audience", "lookalike", "tương tự", "tuong tu")),
    ("funnel", ("phễu", "pheu", "lạnh", "lanh", "ấm", "am", "nóng", "nong", "remarketing", "khách cũ", "khach cu")),
    ("planner", ("planner", "flow", "kế hoạch", "ke hoach", "gom nhóm", "gom nhom", "campaign", "ad set")),
    ("budget", ("ngân sách", "ngan sach", "budget", "giá thầu", "gia thau", "bid", "tần suất", "tan suat")),
    ("placement", ("vị trí", "vi tri", "placement", "feed", "reels", "search", "di động", "di dong", "ios", "android")),
    ("creative", ("creative", "bài viết", "bai viet", "media", "video", "hình", "hinh", "ảnh", "anh")),
    ("publish", ("publish", "đưa lên meta", "dua len meta", "chạy", "chay", "paus", "duyệt", "duyet")),
)


class PlanningContextError(ValueError):
    pass


class LivePlannerContextError(ValueError):
    pass


def _clean_text(value: Any, limit: int = 500) -> str:
    return str(value or "").strip()[:limit]


def _clean_link(value: Any) -> str:
    return _clean_text(value, 2000)


def _clean_link_list(value: Any, limit: int = MAX_LIVE_LINKS) -> list[str]:
    if not isinstance(value, list):
        return []
    result: list[str] = []
    seen: set[str] = set()
    for item in value:
        link = _clean_link(item)
        if link and link not in seen:
            seen.add(link)
            result.append(link)
        if len(result) >= limit:
            break
    return result


def _clean_link_metadata(raw_metadata: Any, allowed_links: list[str]) -> dict[str, dict[str, str]]:
    if not isinstance(raw_metadata, dict):
        return {}
    allowed = set(allowed_links)
    result: dict[str, dict[str, str]] = {}
    for link in allowed_links:
        raw_entry = raw_metadata.get(link)
        if not isinstance(raw_entry, dict) or link not in allowed:
            continue
        page_id = _clean_text(raw_entry.get("page_id"), 80)
        page_name = _clean_text(raw_entry.get("page_name"), 160)
        if page_id or page_name:
            result[link] = {"page_id": page_id, "page_name": page_name}
    return result


def _clean_creative_previews(raw_previews: Any, allowed_links: list[str]) -> dict[str, dict[str, str]]:
    if not isinstance(raw_previews, dict):
        return {}
    result: dict[str, dict[str, str]] = {}
    for link in allowed_links:
        preview = raw_previews.get(link)
        if not isinstance(preview, dict):
            continue
        result[link] = {
            "status": _clean_text(preview.get("status"), 40),
            "message": _clean_text(preview.get("message"), 1200),
            "media_type": _clean_text(preview.get("media_type"), 80),
            "page_id": _clean_text(preview.get("page_id"), 80),
            "page_name": _clean_text(preview.get("page_name"), 160),
        }
    return result


def _clean_content_refs(raw_refs: Any) -> list[dict[str, str]]:
    if not isinstance(raw_refs, list):
        return []
    result: list[dict[str, str]] = []
    seen: set[str] = set()
    for raw in raw_refs[:MAX_LIVE_LINKS]:
        if not isinstance(raw, dict):
            continue
        ref_id = _clean_text(raw.get("id"), 80)
        url = _clean_link(raw.get("url"))
        if not ref_id or not url or ref_id in seen:
            continue
        seen.add(ref_id)
        result.append(
            {
                "type": (
                    _clean_text(raw.get("type") or "notion_view", 20)
                    if _clean_text(raw.get("type") or "notion_view", 20) in {"notion_view", "notion_page"}
                    else "notion_view"
                ),
                "id": ref_id,
                "url": url,
                "name": _clean_text(raw.get("name") or "Nguồn nội dung Notion", 200),
                "page_id": _clean_text(raw.get("page_id"), 80),
                "page_name": _clean_text(raw.get("page_name"), 160),
                "funnel_stage": _clean_text(raw.get("funnel_stage") or "unknown", 20),
                "scope_note": _clean_text(raw.get("scope_note"), 1000),
                "source_url": _clean_link(raw.get("source_url")),
                "source_name": _clean_text(raw.get("source_name"), 200),
                "summary": _clean_text(raw.get("summary"), 1000),
            }
        )
    return result


def _clean_flow(
    raw_flow: Any,
    allowed_links: set[str],
    allowed_content_ref_ids: set[str] | None = None,
) -> dict[str, Any] | None:
    if not isinstance(raw_flow, dict):
        return None
    assigned_links = [
        link for link in _clean_link_list(raw_flow.get("link_urls"), MAX_LIVE_LINKS)
        if link in allowed_links
    ]
    allowed_refs = allowed_content_ref_ids or set()
    content_ref_ids = [
        ref_id
        for ref_id in [_clean_text(item, 80) for item in (raw_flow.get("content_ref_ids") or [])[:MAX_LIVE_LINKS]]
        if ref_id in allowed_refs
    ] if isinstance(raw_flow.get("content_ref_ids"), list) else []
    flow = {
        "client_id": _clean_text(raw_flow.get("client_id") or raw_flow.get("id"), 80),
        "campaign_code": _clean_text(raw_flow.get("campaign_code"), 80),
        "adset_code": _clean_text(raw_flow.get("adset_code"), 80),
        "audience_codes": [_clean_text(item, 80) for item in (raw_flow.get("audience_codes") or [])[:10]]
        if isinstance(raw_flow.get("audience_codes"), list)
        else [],
        "dataset_code": _clean_text(raw_flow.get("dataset_code"), 80),
        "budget_code": _clean_text(raw_flow.get("budget_code"), 80),
        "placement_code": _clean_text(raw_flow.get("placement_code"), 80),
        "campaign_mode": _clean_text(raw_flow.get("campaign_mode") or "new", 40),
        "meta_campaign_id": _clean_text(raw_flow.get("meta_campaign_id"), 80),
        "creative_mode": _clean_text(raw_flow.get("creative_mode") or "existing_post", 80),
        "handoff_status": _clean_text(raw_flow.get("handoff_status") or "DRAFT", 80),
        "content_note": _clean_text(raw_flow.get("content_note"), 800),
        "ai_note": _clean_text(raw_flow.get("ai_note"), 800),
        "operator_note": _clean_text(raw_flow.get("operator_note"), 800),
        "link_urls": assigned_links,
        "content_ref_ids": content_ref_ids,
    }
    return flow if flow["campaign_code"] or flow["adset_code"] or assigned_links or content_ref_ids else None


def _empty_live_store() -> dict[str, Any]:
    return {"version": 1, "latest_session_id": "", "sessions": {}}


def _resolve_live_context_path(store_path: Path | None) -> Path:
    if store_path is not None:
        return Path(store_path)
    configured = os.environ.get(LIVE_CONTEXT_ENV, "").strip()
    return Path(configured).resolve() if configured else DEFAULT_LIVE_CONTEXT_PATH


def _read_live_store(path: Path) -> dict[str, Any]:
    if not path.exists():
        return _empty_live_store()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise LivePlannerContextError("Không đọc được ngữ cảnh live của Planner.") from exc
    if not isinstance(data, dict) or not isinstance(data.get("sessions"), dict):
        return _empty_live_store()
    return data


def _write_live_store(path: Path, store: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def save_live_planner_context(
    raw_context: dict[str, Any],
    *,
    store_path: Path | None = None,
) -> dict[str, Any]:
    if not isinstance(raw_context, dict):
        raise LivePlannerContextError("Ngữ cảnh live phải là một đối tượng JSON.")
    session_id = _clean_text(raw_context.get("session_id"), 80)
    if not session_id:
        raise LivePlannerContextError("Thiếu mã phiên live của Planner.")
    links = _clean_link_list(raw_context.get("links"))
    selected = [link for link in _clean_link_list(raw_context.get("selected_links")) if link in set(links)]
    metadata = _clean_link_metadata(raw_context.get("link_metadata"), links)
    previews = _clean_creative_previews(raw_context.get("creative_previews"), links)
    content_refs = _clean_content_refs(raw_context.get("content_refs"))
    allowed_content_ref_ids = {item["id"] for item in content_refs}
    allowed_links = set(links)
    flows = []
    for raw_flow in list(raw_context.get("flows") or [])[:MAX_LIVE_FLOWS]:
        clean_flow = _clean_flow(raw_flow, allowed_links, allowed_content_ref_ids)
        if clean_flow:
            flows.append(clean_flow)

    active_posts: list[dict[str, str]] = []
    for index, link in enumerate(selected, start=1):
        preview = previews.get(link, {})
        meta = metadata.get(link, {})
        active_posts.append(
            {
                "position": index,
                "link": link,
                "page_id": preview.get("page_id") or meta.get("page_id", ""),
                "page_name": preview.get("page_name") or meta.get("page_name", ""),
                "message": preview.get("message", ""),
                "media_type": preview.get("media_type", ""),
                "preview_status": preview.get("status", ""),
            }
        )

    now = time.time()
    context = {
        "available": True,
        "session_id": session_id,
        "active_tab": _clean_text(raw_context.get("active_tab") or "planner", 40),
        "planner_mode": (
            _clean_text(raw_context.get("planner_mode") or "free", 20)
            if _clean_text(raw_context.get("planner_mode") or "free", 20) in PLANNER_MODES
            else "free"
        ),
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
        "updated_epoch": now,
        "links": links,
        "selected_links": selected,
        "selected_posts": active_posts,
        "link_metadata": metadata,
        "creative_previews": previews,
        "content_refs": content_refs,
        "flows": flows,
        "plan_note": _clean_text(raw_context.get("plan_note"), 2000),
        "plan_name": _clean_text(raw_context.get("plan_name"), 200),
        "plan_destination": clean_plan_destination(raw_context.get("plan_destination")),
        "ad_name": _clean_text(raw_context.get("ad_name"), 300),
        "draft_selection": raw_context.get("draft_selection")
        if isinstance(raw_context.get("draft_selection"), dict)
        else {},
        "summary": {
            "links_count": len(links),
            "content_refs_count": len(content_refs),
            "selected_count": len(selected),
            "flows_count": len(flows),
        },
    }

    path = _resolve_live_context_path(store_path)
    with _LIVE_CONTEXT_LOCK:
        store = _read_live_store(path)
        sessions = store.setdefault("sessions", {})
        sessions[session_id] = context
        ordered = sorted(
            sessions.items(),
            key=lambda item: float((item[1] or {}).get("updated_epoch") or 0),
            reverse=True,
        )
        store["sessions"] = dict(ordered[:MAX_LIVE_SESSIONS])
        store["latest_session_id"] = session_id
        _write_live_store(path, store)
    return context


def get_live_planner_context(
    *,
    session_id: str | None = None,
    store_path: Path | None = None,
) -> dict[str, Any]:
    path = _resolve_live_context_path(store_path)
    if not path.exists():
        return {"available": False, "reason": "Chưa có phiên Planner live nào được đồng bộ."}
    with _LIVE_CONTEXT_LOCK:
        store = _read_live_store(path)
    sessions = store.get("sessions") or {}
    requested_session = _clean_text(session_id, 80)
    selected_id = requested_session or _clean_text(store.get("latest_session_id"), 80)
    context = sessions.get(selected_id) if selected_id else None
    if not isinstance(context, dict):
        return {
            "available": False,
            "session_id": selected_id,
            "reason": "Không tìm thấy phiên Planner live này.",
        }
    result = dict(context)
    result["stale"] = (time.time() - float(result.get("updated_epoch") or 0)) > LIVE_CONTEXT_STALE_SECONDS
    result.pop("updated_epoch", None)
    return result


def _load_rules(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PlanningContextError("Không đọc được bộ quy tắc Meta Ads đã duyệt.") from exc
    if not isinstance(data, dict):
        raise PlanningContextError("Bộ quy tắc Meta Ads không hợp lệ.")
    return data


def _derive_focus(intent: str, requested: Any) -> list[str]:
    focus: list[str] = []
    if isinstance(requested, list):
        for item in requested:
            value = str(item or "").strip().lower()
            if value in FOCUS_AREAS and value not in focus:
                focus.append(value)
    lowered = str(intent or "").casefold()
    for area, keywords in FOCUS_KEYWORDS:
        if area not in focus and any(keyword in lowered for keyword in keywords):
            focus.append(area)
    if not focus:
        focus = ["audience", "funnel", "planner"]
    return focus[:7]


def _pick_rules(rules: dict[str, Any], focus: list[str]) -> list[dict[str, str]]:
    prefixes = {
        "audience": ("AUD-",),
        "budget": ("BUD-", "BID-", "FREQ-"),
        "placement": ("PLC-",),
        "publish": ("SAFE-",),
        "planner": ("SAFE-",),
        "funnel": ("AUD-", "SAFE-"),
        "creative": ("SAFE-",),
    }
    selected: list[dict[str, str]] = []
    seen: set[str] = set()
    for rule in rules.get("inference_rules") or []:
        if not isinstance(rule, dict):
            continue
        rule_id = str(rule.get("id") or "")
        if rule_id in seen:
            continue
        if any(rule_id.startswith(prefix) for area in focus for prefix in prefixes.get(area, ())):
            selected.append({"id": rule_id, "rule": str(rule.get("rule") or "")})
            seen.add(rule_id)
    return selected


def _summarize_catalog(catalog: dict[str, Any], limit: int) -> dict[str, Any]:
    def summarize(items: Any, fields: tuple[str, ...]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for item in list(items or [])[:limit]:
            if not isinstance(item, dict):
                continue
            result.append({field: item.get(field) for field in fields if item.get(field) not in {None, ""}})
        return result

    return {
        "counts": {
            "campaigns": len(catalog.get("campaigns") or []),
            "adsets": len(catalog.get("adsets") or []),
            "audiences": len(catalog.get("audiences") or []),
            "budgets": len(catalog.get("budgets") or []),
            "placements": len(catalog.get("placements") or []),
        },
        "campaigns": summarize(catalog.get("campaigns"), ("code", "name", "objectiveName")),
        "adsets": summarize(catalog.get("adsets"), ("code", "name", "campaignBundleCode", "performanceGoal", "conversionLocation", "funnelStage")),
        "audiences": summarize(
            catalog.get("audiences"),
            (
                "code",
                "name",
                "originLabel",
                "summary",
                "funnelStage",
                "metaAssetState",
                "metaAssetLabel",
                "metaAssetDetails",
            ),
        ),
        "budgets": summarize(catalog.get("budgets"), ("code", "name", "originLabel", "summary")),
        "placements": summarize(catalog.get("placements"), ("code", "name", "originLabel", "summary")),
    }


def _missing_information_prompts(focus: list[str]) -> list[str]:
    prompts: list[str] = []
    if "audience" in focus:
        prompts.extend(
            [
                "Nếu dùng Custom Audience, phải hỏi rõ nguồn, tài sản/Page/Pixel, điều kiện tương tác và khoảng lưu.",
                "Nếu dùng Lookalike, phải hỏi rõ nguồn đủ điều kiện và dải phần trăm, ví dụ 0-1% hoặc 1-2%.",
            ]
        )
    if "budget" in focus:
        prompts.append("Nếu người dùng nói số tiền nhưng chưa rõ daily/lifetime hoặc campaign/ad set, phải hỏi lại trước khi tạo preset.")
    if "placement" in focus:
        prompts.append("Nếu có Android/iOS, ghi vào note bàn giao; không nói là đã publish lên Meta khi backend chưa có mapping.")
    if "planner" in focus or "funnel" in focus:
        prompts.append("Chỉ gom nhiều ads vào cùng ad set khi objective, performance goal, audience, placement, budget/lịch và thiết lập bắt buộc giống nhau.")
    if "publish" in focus:
        prompts.append("Mọi tạo Meta phải đi qua review đã duyệt và tài sản tạo ra luôn PAUSED.")
    return prompts


def get_planning_context(
    *,
    intent: str = "",
    focus: list[str] | None = None,
    catalog_limit: int = 8,
    rules_path: Path = DEFAULT_BUSINESS_RULES_PATH,
    live_session_id: str | None = None,
    live_context_path: Path | None = None,
) -> dict[str, Any]:
    clean_intent = str(intent or "").strip()[:2000]
    try:
        clean_limit = int(catalog_limit)
    except (TypeError, ValueError) as exc:
        raise PlanningContextError("catalog_limit phải là số nguyên từ 1 đến 30.") from exc
    if not 1 <= clean_limit <= 30:
        raise PlanningContextError("catalog_limit phải là số nguyên từ 1 đến 30.")

    rules = _load_rules(Path(rules_path))
    selected_focus = _derive_focus(clean_intent, focus)
    catalog = public_catalog()
    budget_status = ((rules.get("budget_and_bidding") or {}).get("implementation_status") or {})
    placement_status = rules.get("placement_planning") or {}

    try:
        live_context = get_live_planner_context(
            session_id=live_session_id,
            store_path=live_context_path,
        )
    except LivePlannerContextError as exc:
        live_context = {"available": False, "reason": str(exc)}

    return {
        "intent": clean_intent,
        "focus": selected_focus,
        "knowledge_version": rules.get("knowledge_version"),
        "reviewed_at": rules.get("reviewed_at"),
        "operating_principles": [
            "Kết hợp kiến thức Meta Ads phổ thông với quy tắc Khải Hoàn đã duyệt; nếu mâu thuẫn, ưu tiên quy tắc trong source.",
            "Tool là nơi giao tiếp/giao việc giữa Content, quản lý và Ads thủ; không clone toàn bộ Ads Manager.",
            "GPT phải đọc catalog/context trước khi tạo bundle hoặc kế hoạch, chỉ dùng code/preset tồn tại.",
            "Thiếu thông tin quan trọng thì hỏi lại hoặc ghi CẦN ADS THỦ XÁC NHẬN; không tạo lụi.",
        ],
        "reasoning_checklist": [
            "Xác định mục tiêu và tầng phễu trước khi chọn bundle.",
            "Tách audience thành điều kiện thường, Custom Audience bao gồm, Custom Audience loại trừ và Lookalike.",
            "Tách placement thành thiết bị, nền tảng, vị trí hiển thị và note hệ điều hành.",
            "Tách budget thành cấp ngân sách, loại ngân sách, số tiền/tiền tệ, lịch, bid strategy và tần suất nếu có.",
            "Preview plan trước khi submit review; publish chỉ sau khi review đã được duyệt.",
        ],
        "selected_rules": _pick_rules(rules, selected_focus),
        "tool_capabilities": {
            "can_create_drafts": True,
            "can_create_presets": True,
            "can_submit_review": True,
            "can_publish_paused_after_approved_review": True,
            "can_activate_or_delete_meta_assets": False,
            "campaign_budget_publish": bool(budget_status.get("campaign_budget_publish")),
            "adset_budget_publish": bool(budget_status.get("adset_budget_publish")),
            "advanced_bid_strategy_mapping": bool(budget_status.get("advanced_bid_strategy_mapping")),
            "campaign_frequency_control_publish": bool(budget_status.get("campaign_frequency_control_publish")),
            "operating_system_note_publish": bool(placement_status.get("operating_system_note_publish")),
        },
        "missing_information_prompts": _missing_information_prompts(selected_focus),
        "catalog_summary": _summarize_catalog(catalog, clean_limit),
        "live_planner_context": live_context,
        "next_action_policy": [
            "Nếu chỉ tư vấn: trả lời ngắn, nêu giả định và phần cần xác nhận.",
            "Nếu tạo preset: hỏi/xác nhận đủ trường bắt buộc rồi dùng create_*_preset.",
            "Nếu lập kế hoạch: dùng preview_planner_plan trước submit_planner_review.",
            "Khi người dùng lập kế hoạch theo phễu (live_planner_context.planner_mode == 'funnel'), gọi get_funnel_map trước khi tư vấn, và nêu rõ tầng còn thiếu (gaps) cùng nguy cơ chồng lấn (overlaps) cho người dùng.",
            "Nếu publish lỗi: dùng list_meta_errors để báo lỗi theo tầng rồi mới ghi đề xuất cải tiến nếu cần.",
        ],
    }
