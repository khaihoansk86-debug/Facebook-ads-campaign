"""Autonomous learning loop: 2x/day Messenger quality scan, self-distilling Playbook lessons, quick repairs & Content briefs."""

from __future__ import annotations

import json
import os
import threading
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ads_core.ai_activity_service import (
    DEFAULT_AI_ACTIVITY_PATH,
    compact_ai_playbook,
    list_ai_activities,
    list_ai_playbook_items,
    record_ai_activity,
    record_ai_playbook_item,
)
from ads_core.cockpit_service import (
    DEFAULT_PROJECTS_PATH,
    DEFAULT_WATCHDOG_PATH,
    DEFAULT_WATCHDOG_POLICY_PATH,
    get_cockpit_analytics,
    list_meta_projects,
    run_camp_watchdog_check,
)
from ads_core.content_hub_bridge import (
    DEFAULT_FEEDBACK_LEDGER_PATH,
    list_content_hub_feedback,
    push_ads_feedback_to_content_hub,
    push_ads_intelligence_to_content_hub,
)
from ads_core.messenger_attribution_service import (
    DEFAULT_ATTRIBUTION_MAP_PATH,
    DEFAULT_INBOX_STORE_PATH,
    get_messenger_attribution_report,
    sync_page_inbox_conversations,
)
from ads_core.meta_service import MetaApiError, MetaClient, MetaConfig
from ads_core.page_audit_service import DEFAULT_PAGE_AUDITS_PATH

DEFAULT_LEARNING_DIGEST_DIR = (
    Path(__file__).resolve().parent.parent / ".web_state" / "learning_digests"
)
DEFAULT_PROJECT_ADS_SKILLS_PATH = (
    Path(__file__).resolve().parent.parent / ".web_state" / "project_ads_skills.json"
)
DEFAULT_LEARNING_SCHEDULE_PATH = (
    Path(__file__).resolve().parent.parent / ".web_state" / "learning_schedule.json"
)
_VN_TZ = timezone(timedelta(hours=7))
_DIGEST_LOCK = threading.RLock()


def _resolve_ads_skills_path(skills_path: Path | None = None) -> Path:
    if skills_path is not None:
        return Path(skills_path)
    env_p = str(os.environ.get("PROJECT_ADS_SKILLS_PATH") or "").strip()
    return Path(env_p) if env_p else DEFAULT_PROJECT_ADS_SKILLS_PATH


def _resolve_learning_schedule_path(schedule_path: Path | None = None) -> Path:
    if schedule_path is not None:
        return Path(schedule_path)
    env_p = str(os.environ.get("KH_LEARNING_SCHEDULE_PATH") or "").strip()
    return Path(env_p) if env_p else DEFAULT_LEARNING_SCHEDULE_PATH


def _parse_run_time_hm(value: Any, *, default: tuple[int, int] = (21, 0)) -> tuple[int, int]:
    if value is None or str(value).strip() == "":
        return default
    raw = str(value).strip()
    parts = raw.split(":")
    if len(parts) != 2:
        raise ValueError("Khung giờ tự học phải đúng định dạng HH:MM (ví dụ 21:00).")
    try:
        hour = int(parts[0])
        minute = int(parts[1])
    except ValueError as exc:
        raise ValueError("Khung giờ tự học phải là số hợp lệ (HH:MM).") from exc
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("Giờ phải từ 00-23 và phút từ 00-59.")
    return hour, minute


def get_daily_learning_schedule(*, schedule_path: Path | None = None) -> dict[str, Any]:
    """Return the fixed 1x/day self-learning schedule configuration & last execution receipt."""
    s_path = _resolve_learning_schedule_path(schedule_path)
    doc = _read_json_safe(s_path)
    env_time = str(os.environ.get("KH_DAILY_LEARNING_TIME") or "").strip()
    default_hm = _parse_run_time_hm(env_time, default=(21, 0)) if env_time else (21, 0)
    try:
        hour = int(doc.get("hour")) if doc.get("hour") is not None else default_hm[0]
        minute = int(doc.get("minute")) if doc.get("minute") is not None else default_hm[1]
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            hour, minute = default_hm
    except (TypeError, ValueError):
        hour, minute = default_hm
    return {
        "enabled": bool(doc.get("enabled", True)),
        "hour": hour,
        "minute": minute,
        "run_time": f"{hour:02d}:{minute:02d}",
        "timezone": "Asia/Ho_Chi_Minh",
        "last_run_date": str(doc.get("last_run_date") or ""),
        "last_run_at": str(doc.get("last_run_at") or ""),
        "last_trigger": str(doc.get("last_trigger") or ""),
        "last_status": str(doc.get("last_status") or ""),
    }


def save_daily_learning_schedule(
    payload: dict[str, Any],
    *,
    schedule_path: Path | None = None,
) -> dict[str, Any]:
    """Update the fixed 1x/day self-learning run time (HH:MM) and enabled state."""
    if not isinstance(payload, dict):
        raise ValueError("Dữ liệu cấu hình lịch tự học không hợp lệ.")
    s_path = _resolve_learning_schedule_path(schedule_path)
    with _DIGEST_LOCK:
        cur = get_daily_learning_schedule(schedule_path=s_path)
        if payload.get("run_time") is not None:
            hour, minute = _parse_run_time_hm(payload.get("run_time"), default=(cur["hour"], cur["minute"]))
        else:
            try:
                hour = int(payload.get("hour")) if payload.get("hour") is not None else cur["hour"]
                minute = int(payload.get("minute")) if payload.get("minute") is not None else cur["minute"]
            except (TypeError, ValueError) as exc:
                raise ValueError("Giờ/phút lịch tự học phải là số nguyên.") from exc
            if not (0 <= hour <= 23 and 0 <= minute <= 59):
                raise ValueError("Giờ phải từ 00-23 và phút từ 00-59.")
        updated = {
            **cur,
            "enabled": bool(payload.get("enabled", cur["enabled"])),
            "hour": hour,
            "minute": minute,
            "run_time": f"{hour:02d}:{minute:02d}",
            "updated_at": datetime.now(_VN_TZ).isoformat(timespec="seconds"),
        }
        _write_json_atomic(s_path, updated)
    return updated


def is_daily_learning_due(
    now_utc: datetime | None = None,
    *,
    schedule_path: Path | None = None,
) -> bool:
    """Return True iff the single daily self-learning slot has been reached today and hasn't run yet."""
    sched = get_daily_learning_schedule(schedule_path=schedule_path)
    if not sched.get("enabled", True):
        return False
    utc_now = now_utc or datetime.now(timezone.utc)
    if utc_now.tzinfo is None:
        utc_now = utc_now.replace(tzinfo=timezone.utc)
    vn_now = utc_now.astimezone(_VN_TZ)
    today_str = vn_now.strftime("%Y-%m-%d")
    if sched.get("last_run_date") == today_str:
        return False
    return (vn_now.hour, vn_now.minute) >= (int(sched["hour"]), int(sched["minute"]))


def _read_json_safe(path: Path) -> dict[str, Any]:
    if not Path(path).is_file():
        return {}
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else {}
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


def _format_money(val: Any, currency: str = "USD") -> str:
    if val is None:
        return "—"
    try:
        num = float(val)
    except (TypeError, ValueError):
        return "—"
    if str(currency or "USD").upper() == "VND":
        return f"{int(round(num)):,}đ"
    return f"${num:,.2f}"


def _build_audit_lookup(audits_path: Path) -> dict[str, dict[str, Any]]:
    doc = _read_json_safe(audits_path)
    out: dict[str, dict[str, Any]] = {}
    for rev in doc.get("reviews") or []:
        if not isinstance(rev, dict):
            continue
        for post in rev.get("posts") or []:
            if not isinstance(post, dict):
                continue
            pid = str(post.get("post_id") or "").strip()
            if pid and pid not in out:
                out[pid] = {
                    "post_id": pid,
                    "post_url": str(post.get("post_url") or ""),
                    "media_type": str(post.get("media_type") or ""),
                    "creative_angle": str(post.get("creative_angle") or ""),
                    "caption": " ".join(str(post.get("caption") or "").split())[:180],
                    "ocr_text": " ".join(str(post.get("ocr_text") or "").split())[:180],
                    "ads_score": post.get("ads_score"),
                    "mobile_note": str(post.get("mobile_note") or "")[:180],
                }
    return out


def score_ad_effectiveness(row: dict[str, Any]) -> tuple[str, str]:
    """Classify a Messaging ad into WINNER_SCALE, KILL_OR_REFRESH, or WATCH using real reply/lead quality."""
    status = str(row.get("status") or "").upper()
    spend_vnd = int(row.get("spend_vnd") or 0)
    started = int(row.get("started") or 0)
    replied = int(row.get("replied_7d") or 0)
    d2 = int(row.get("depth_2") or 0)
    booked = int(row.get("inbox_booked_or_phone") or 0) + int(row.get("leads") or 0)
    reply_rate = float(row.get("reply_rate_pct") or 0.0)
    cpr_vnd = row.get("cost_per_replied_vnd")

    if status in {"DISAPPROVED", "WITH_ISSUES"}:
        return "KILL_OR_REFRESH", f"Meta báo lỗi trạng thái ({status}) — tắt ngay để tránh ảnh hưởng TKQC."

    if booked >= 1 or (
        (started >= 3 or replied >= 2)
        and (cpr_vnd is not None and cpr_vnd <= 95000)
        and (reply_rate >= 45.0 or d2 >= 2)
    ):
        return (
            "WINNER_SCALE",
            f"{started} bắt đầu · {replied} rep ({reply_rate:.0f}%), {d2} sâu ≥2 vòng, {booked} đặt lịch/SĐT.",
        )

    if status == "ACTIVE" and (
        (spend_vnd >= 75000 and started == 0)
        or (spend_vnd >= 100000 and started >= 3 and reply_rate < 30.0 and booked == 0)
    ):
        reason = (
            f"Đã chi {spend_vnd:,}đ nhưng 0 tin nhắn bắt đầu."
            if started == 0
            else f"Đã chi {spend_vnd:,}đ, {started} tin nhưng chỉ {reply_rate:.0f}% rep (tin hỏi dạo)."
        )
        return "KILL_OR_REFRESH", reason

    return "WATCH", f"Đang theo dõi: {started} bắt đầu · {replied} rep · chi {spend_vnd:,}đ."


def get_learning_digest_state(*, digest_dir: Path = DEFAULT_LEARNING_DIGEST_DIR) -> dict[str, Any]:
    latest = _read_json_safe(Path(digest_dir) / "latest.json")
    return latest


def due_digest_slot(
    now_utc: datetime | None = None,
    *,
    digest_dir: Path = DEFAULT_LEARNING_DIGEST_DIR,
    morning_hm: tuple[int, int] = (9, 30),
    evening_hm: tuple[int, int] = (20, 30),
) -> str | None:
    """Return 'morning' (09:30 VN) or 'evening' (20:30 VN) if that daily Inbox scan slot hasn't run yet."""
    utc_now = now_utc or datetime.now(timezone.utc)
    if utc_now.tzinfo is None:
        utc_now = utc_now.replace(tzinfo=timezone.utc)
    vn_now = utc_now.astimezone(_VN_TZ)
    today_str = vn_now.strftime("%Y-%m-%d")
    hm = (vn_now.hour, vn_now.minute)

    state = _read_json_safe(Path(digest_dir) / "latest.json")
    sched = state.get("schedule_state") if isinstance(state.get("schedule_state"), dict) else {}

    if hm >= evening_hm and sched.get("last_evening_date") != today_str:
        return "evening"
    if hm >= morning_hm and sched.get("last_morning_date") != today_str:
        return "morning"
    return None


def _compare_with_previous(current_summary: dict[str, Any], prev_digest: dict[str, Any] | None) -> list[str]:
    if not isinstance(prev_digest, dict):
        return []
    prev_sum = prev_digest.get("summary") or {}
    if not prev_sum:
        return []
    notes: list[str] = []
    cur_rep = int(current_summary.get("meta_replied") or 0)
    prev_rep = int(prev_sum.get("meta_replied") or 0)
    cur_bk = int(current_summary.get("inbox_booked_or_phone") or 0)
    prev_bk = int(prev_sum.get("inbox_booked_or_phone") or 0)
    prev_at = str(prev_digest.get("date_vn") or prev_digest.get("generated_at") or "")[:16]
    if cur_rep != prev_rep or cur_bk != prev_bk:
        delta_rep = cur_rep - prev_rep
        sign = "+" if delta_rep >= 0 else ""
        notes.append(
            f"So với lần quét `{prev_at}`: Tin có rep 7d `{cur_rep}` ({sign}{delta_rep}), Khách đặt lịch/SĐT `{cur_bk}` (trước `{prev_bk}`)."
        )
    return notes


def run_inbox_and_content_digest(
    config: MetaConfig,
    *,
    slot_label: str = "manual",
    page_id: str = "",
    project_id: str = "",
    ad_account_id: str = "",
    sync_inbox: bool = True,
    sync_content_hub: bool = True,
    auto_distill_playbook: bool = True,
    auto_fix_disapproved: bool = False,
    now_utc: datetime | None = None,
    client: MetaClient | None = None,
    digest_dir: Path = DEFAULT_LEARNING_DIGEST_DIR,
    store_path: Path = DEFAULT_INBOX_STORE_PATH,
    attribution_path: Path = DEFAULT_ATTRIBUTION_MAP_PATH,
    projects_path: Path = DEFAULT_PROJECTS_PATH,
    activity_store: Path = DEFAULT_AI_ACTIVITY_PATH,
    audits_path: Path = DEFAULT_PAGE_AUDITS_PATH,
    feedback_ledger_path: Path = DEFAULT_FEEDBACK_LEDGER_PATH,
    watchdog_path: Path = DEFAULT_WATCHDOG_PATH,
    policy_path: Path = DEFAULT_WATCHDOG_POLICY_PATH,
    knowledge_dir: Path | None = None,
    knowledge_index_path: Path | None = None,
    ads_skills_path: Path | None = None,
) -> dict[str, Any]:
    """Run 2x/day Messenger attribution + Watchdog scan, distill Playbook rules & build Content Creative Brief."""
    config.validate()
    api = client or MetaClient(config)
    utc_now = now_utc or datetime.now(timezone.utc)
    if utc_now.tzinfo is None:
        utc_now = utc_now.replace(tzinfo=timezone.utc)
    vn_now = utc_now.astimezone(_VN_TZ)
    date_vn = vn_now.strftime("%Y-%m-%d")
    norm_slot = str(slot_label or "manual").strip().lower()
    if norm_slot not in {"morning", "evening", "manual"}:
        norm_slot = "manual"

    sync_info: dict[str, Any] = {"synced": 0, "skipped": not sync_inbox}
    if sync_inbox:
        try:
            sync_info = sync_page_inbox_conversations(
                config,
                page_id=page_id,
                limit=30,
                ad_account_id=ad_account_id,
                project_id=project_id,
                client=api,
                store_path=store_path,
                attribution_path=attribution_path,
                projects_path=projects_path,
                activity_store=activity_store,
            )
        except Exception as exc:
            sync_info = {"synced": 0, "error": str(exc)[:200]}

    try:
        wd_doc = run_camp_watchdog_check(
            config,
            client=api,
            watchdog_path=watchdog_path,
            policy_path=policy_path,
            activity_store=activity_store,
        )
    except Exception:
        wd_doc = _read_json_safe(watchdog_path)

    report = get_messenger_attribution_report(
        config,
        page_id=page_id,
        date_preset="last_7d",
        ad_account_id=ad_account_id,
        project_id=project_id,
        client=api,
        store_path=store_path,
        attribution_path=attribution_path,
        projects_path=projects_path,
    )

    audit_lookup = _build_audit_lookup(audits_path)
    ad_rows = list(report.get("ad_funnel_rows") or [])
    campaign_rows = list(report.get("campaign_rows") or [])
    ad_story_map: dict[str, str] = {}
    for opt in report.get("ads_options") or []:
        if isinstance(opt, dict) and opt.get("ad_id"):
            ad_story_map[str(opt["ad_id"])] = str(opt.get("post_url") or "")

    winners: list[dict[str, Any]] = []
    losers: list[dict[str, Any]] = []
    watching: list[dict[str, Any]] = []
    scored_ads: list[dict[str, Any]] = []

    for r in ad_rows:
        tier, reason = score_ad_effectiveness(r)
        item = dict(r)
        item["tier"] = tier
        item["verdict_reason"] = reason
        # Enrich with local Vision OCR/caption when post_id matches
        for pid, pinfo in audit_lookup.items():
            if pid in (item.get("ad_name") or "") or (item.get("ad_id") and pid in ad_story_map.get(item["ad_id"], "")):
                item["creative_context"] = pinfo
                break
        scored_ads.append(item)
        if tier == "WINNER_SCALE":
            winners.append(item)
        elif tier == "KILL_OR_REFRESH":
            losers.append(item)
        else:
            watching.append(item)

    winners.sort(key=lambda x: (-(x.get("inbox_booked_or_phone", 0)), -(x.get("replied_7d", 0)), x.get("cost_per_replied_vnd") or 99999999))
    losers.sort(key=lambda x: -(x.get("spend_vnd") or 0))

    # Build quick repair candidates (Watchdog HIGH + losing active ads)
    quick_repairs: list[dict[str, Any]] = []
    seen_rep_ids: set[str] = set()
    for al in wd_doc.get("alerts") or []:
        if al.get("severity") == "HIGH" and al.get("object_id"):
            oid = str(al["object_id"])
            if oid not in seen_rep_ids:
                seen_rep_ids.add(oid)
                quick_repairs.append({
                    "object_id": oid,
                    "object_type": al.get("object_type") or "ad",
                    "name": al.get("ad_name") or al.get("adset_name") or oid,
                    "action": "PAUSE",
                    "code": al.get("code") or "WATCHDOG_HIGH",
                    "reason": f"{al.get('title')}: {al.get('detail')}",
                    "auto_disapproved": al.get("code") == "AD_DISAPPROVED",
                })
    for l_ad in losers:
        oid = str(l_ad.get("ad_id") or "")
        if oid and oid not in seen_rep_ids and str(l_ad.get("status") or "").upper() == "ACTIVE":
            seen_rep_ids.add(oid)
            quick_repairs.append({
                "object_id": oid,
                "object_type": "ad",
                "name": l_ad.get("ad_name") or oid,
                "action": "PAUSE",
                "code": "LOW_INBOX_ROI",
                "reason": l_ad.get("verdict_reason") or "Đốt ngân sách không ra tin nhắn chất lượng.",
                "auto_disapproved": False,
            })

    executed_repairs: list[str] = []
    if auto_fix_disapproved:
        for qr in quick_repairs:
            if qr.get("auto_disapproved") and qr.get("object_id"):
                try:
                    api.post(str(qr["object_id"]), status="PAUSED")
                    executed_repairs.append(f"Auto-Pause bài lỗi {qr['name']} ({qr['object_id']})")
                    record_ai_activity(
                        "learning_loop_autofix",
                        actor="Watchdog 24/24",
                        access="write",
                        status="OK",
                        page_id=page_id or config.page_id,
                        summary=f"Tự động PAUSE bài lỗi {qr['name']}: {qr['reason']}",
                        metadata={"object_id": qr["object_id"], "code": qr["code"]},
                        store_path=activity_store,
                    )
                except MetaApiError:
                    pass

    # Build Content Creative Brief
    winning_directives: list[dict[str, Any]] = []
    for w in winners[:4]:
        ctx = w.get("creative_context") or {}
        winning_directives.append({
            "ad_id": w["ad_id"],
            "ad_name": w["ad_name"],
            "campaign_name": w.get("campaign_name", ""),
            "started": w["started"],
            "replied_7d": w["replied_7d"],
            "reply_rate_pct": w["reply_rate_pct"],
            "cost_per_replied": _format_money(w.get("cost_per_replied"), w.get("currency", "USD")),
            "booked_or_phone": w.get("inbox_booked_or_phone", 0),
            "angle": ctx.get("creative_angle") or "Nhắm đúng nỗi đau & CTA gửi ảnh da mộc",
            "hook_or_caption": ctx.get("ocr_text") or ctx.get("caption") or w["ad_name"],
            "directive": f"Nhân bản 2–3 Reel/ảnh mới xoay quanh góc '{w['ad_name']}'; giữ nút Nhận tin nhắn (MESSAGE_PAGE) & CTA gửi ảnh da mộc.",
        })

    avoid_directives: list[dict[str, Any]] = []
    for l_ad in losers[:4]:
        avoid_directives.append({
            "ad_id": l_ad["ad_id"],
            "ad_name": l_ad["ad_name"],
            "reason": l_ad.get("verdict_reason") or "",
            "directive": f"Ngưng sản xuất thêm theo mẫu '{l_ad['ad_name']}'; tránh thiếu giá rõ hoặc ảnh dễ vi phạm chính sách.",
        })

    # Push fresh Content Hub feedback without duplicate noise in 24h
    hub_pushed = 0
    hub_http_enabled = (
        str(os.environ.get("KH_AUTO_SYNC_HUB") or "").strip() == "1"
        and bool(str(os.environ.get("CONTENT_HUB_URL") or "").strip())
    )
    if sync_content_hub:
        recent_fb = list_content_hub_feedback(limit=40, ledger_path=feedback_ledger_path).get("items") or []
        seen_fb = {(str(x.get("ad_id") or ""), str(x.get("verdict") or "")) for x in recent_fb}
        for w in winners[:3]:
            if (w["ad_id"], "WINNER") in seen_fb:
                continue
            try:
                push_ads_feedback_to_content_hub(
                    verdict="WINNER",
                    summary=f"[Quét 2 lần/ngày] {w['ad_name']}: {w.get('verdict_reason')}",
                    post_id=w["ad_id"],
                    page_id=page_id or config.page_id,
                    campaign_id=w.get("campaign_id", ""),
                    ad_id=w["ad_id"],
                    ad_name=w["ad_name"],
                    spend=w.get("spend"),
                    cost_per_result=w.get("cost_per_replied"),
                    requested_by="Learning Loop 2x/day",
                    timeout=1.5,
                    push_http=hub_http_enabled,
                    ledger_path=feedback_ledger_path,
                )
                hub_pushed += 1
            except Exception:
                pass
        for l_ad in losers[:3]:
            if (l_ad["ad_id"], "LOSER") in seen_fb:
                continue
            try:
                push_ads_feedback_to_content_hub(
                    verdict="LOSER",
                    summary=f"[Cần đổi creative] {l_ad['ad_name']}: {l_ad.get('verdict_reason')}",
                    post_id=l_ad["ad_id"],
                    page_id=page_id or config.page_id,
                    campaign_id=l_ad.get("campaign_id", ""),
                    ad_id=l_ad["ad_id"],
                    ad_name=l_ad["ad_name"],
                    spend=l_ad.get("spend"),
                    cost_per_result=l_ad.get("cost_per_replied"),
                    requested_by="Learning Loop 2x/day",
                    timeout=1.5,
                    push_http=hub_http_enabled,
                    ledger_path=feedback_ledger_path,
                )
                hub_pushed += 1
            except Exception:
                pass

    hub_intel_sync: dict[str, Any] = {"delivered_to_hub": False}
    if sync_content_hub and hub_http_enabled:
        try:
            intel_pkt = build_hub_intelligence_packet(
                project_id=project_id or "ALL",
                page_id=page_id or "",
                days=7,
                config=config,
                client=api,
                live=False,
                digest_dir=digest_dir,
                store_path=store_path,
                projects_path=projects_path,
                activity_store=activity_store,
                watchdog_path=watchdog_path,
                ads_skills_path=ads_skills_path,
                messenger_report=report,
            )
            hub_intel_sync = push_ads_intelligence_to_content_hub(
                intel_pkt,
                timeout=4.0,
                push_http=True,
            )
        except Exception:
            hub_intel_sync = {"delivered_to_hub": False}

    with _DIGEST_LOCK:
        prev_doc = _read_json_safe(Path(digest_dir) / "latest.json")
        prev_digest = prev_doc.get("latest_digest") if isinstance(prev_doc.get("latest_digest"), dict) else None
        comparisons = _compare_with_previous(report.get("summary") or {}, prev_digest)

        distilled_items: list[str] = []
        if auto_distill_playbook:
            existing_pb = list_ai_playbook_items(limit=120, store_path=activity_store).get("items") or []
            existing_titles = {str(it.get("title") or "").strip().lower() for it in existing_pb}
            open_titles = {
                str(it.get("title") or "").strip().lower()
                for it in existing_pb
                if str(it.get("status") or "").upper() in {"OPEN", "ACTIVE"}
            }
            if winners:
                top_w = winners[0]
                rule_title = f"Creative kéo tin chất lượng nhất: {top_w['ad_name']}"
                if rule_title.lower() not in existing_titles:
                    record_ai_playbook_item(
                        title=rule_title,
                        content=(
                            f"Đúc kết từ quét Inbox ({date_vn}): {top_w.get('verdict_reason')} "
                            f"(Giá/tin rep {_format_money(top_w.get('cost_per_replied'), top_w.get('currency', 'USD'))}). "
                            "Ưu tiên giữ chạy chính và giao Content quay 2-3 biến thể cùng góc."
                        ),
                        kind="RULE",
                        project_id=project_id if project_id and project_id != "ALL" else "",
                        page_id=page_id or config.page_id,
                        account_id=ad_account_id or config.ad_account_id,
                        actor="Learning Loop 2x/day",
                        tags=["winner_creative", "auto_distilled"],
                        store_path=activity_store,
                    )
                    distilled_items.append(rule_title)
            for l_ad in losers[:2]:
                cp_title = f"Xử lý bài kém hiệu quả: {l_ad['ad_name']}"
                if cp_title.lower() not in open_titles:
                    record_ai_playbook_item(
                        title=cp_title,
                        content=f"{l_ad.get('verdict_reason')} Cần kiểm tra tắt/thay bằng bài mới sẵn nút MESSAGE_PAGE.",
                        kind="CHECKPOINT",
                        project_id=project_id if project_id and project_id != "ALL" else "",
                        page_id=page_id or config.page_id,
                        account_id=ad_account_id or config.ad_account_id,
                        due_at=date_vn,
                        actor="Learning Loop 2x/day",
                        tags=["kill_or_refresh"],
                        store_path=activity_store,
                    )
                    distilled_items.append(cp_title)
            compact_ai_playbook(store_path=activity_store)

        slot_vi = "Ca Sáng (09:30)" if norm_slot == "morning" else ("Ca Tối (20:30)" if norm_slot == "evening" else "Quét theo yêu cầu")
        sum_obj = report.get("summary") or {}
        synced_n = int(sync_info.get("synced_count") or sync_info.get("synced") or 0)
        lines = [
            f"# BẢN TIN TÍN NHẮN & ĐÚC KẾT CONTENT — {date_vn} ({slot_vi})",
            f"- **Đồng bộ Inbox:** {synced_n} hội thoại · **Khách cần rep:** {sum_obj.get('inbox_needs_reply', 0)} (trễ >10p: {sum_obj.get('inbox_sla_10m', 0)})",
            f"- **Hiệu quả 7d theo Meta + Inbox:** {sum_obj.get('meta_started', 0)} tin bắt đầu · **{sum_obj.get('meta_replied', 0)} tin có rep** · **{sum_obj.get('meta_depth_2', 0)} sâu ≥2 vòng** · **{sum_obj.get('inbox_booked_or_phone', 0)} đặt lịch/SĐT**",
        ]
        if comparisons:
            lines.extend(["", "## Tiến triển so với lần quét trước"])
            lines.extend(f"- {c}" for c in comparisons)

        lines.extend(["", "## Hiệu quả Tin nhắn theo Chiến dịch (7d)"])
        if campaign_rows:
            for c in campaign_rows:
                lines.append(
                    f"- **{c['campaign_name']}**: Chi {_format_money(c['spend'], c['currency'])} · {c['started']} tin · "
                    f"**{c['replied_7d']} rep ({c['reply_rate_pct']}%)** · Giá/rep {_format_money(round(c['spend'] / c['replied_7d'], 2) if c['replied_7d'] else None, c['currency'])} · "
                    f"Đặt lịch/SĐT: {c['inbox_booked_or_phone']}"
                )
        else:
            lines.append("- Chưa có chiến dịch phát sinh tin nhắn trong kỳ.")

        lines.extend(["", "## Chỉ đạo cho Content làm Creative theo (Đúc kết thực chiến)"])
        if winning_directives:
            lines.append("### 1. Góc ĐANG THẮNG (Nhân bản tiếp):")
            for w in winning_directives:
                lines.append(f"- **{w['ad_name']}** ({w['started']} tin, {w['replied_7d']} rep `{w['reply_rate_pct']}%`, `{w['cost_per_replied']}/rep`): {w['directive']}")
        else:
            lines.append("- Chưa có bài đạt ngưỡng WINNER rõ rệt (cần tích lũy thêm hội thoại).")

        if avoid_directives:
            lines.append("### 2. Góc ĐANG LỖ / LỖI (Tránh lặp lại):")
            for a in avoid_directives:
                lines.append(f"- **{a['ad_name']}**: {a['reason']} → {a['directive']}")

        if quick_repairs:
            lines.extend(["", "## Đề xuất Sửa chữa nhanh"])
            for qr in quick_repairs:
                lines.append(f"- [{qr['code']}] **{qr['action']} {qr['name']}**: {qr['reason']}")

        # Isolate learned knowledge artifacts when callers pass a custom digest_dir (e.g. unit tests)
        is_custom_dig_dir = Path(digest_dir).resolve() != DEFAULT_LEARNING_DIGEST_DIR.resolve()
        eff_kb_dir = knowledge_dir or (Path(digest_dir) / "project_knowledge" if is_custom_dig_dir else None)
        eff_kb_idx = knowledge_index_path or (Path(digest_dir) / "project_reply_knowledge.json" if is_custom_dig_dir else None)
        eff_skills_idx = ads_skills_path or (Path(digest_dir) / "project_ads_skills.json" if is_custom_dig_dir else None)
        eff_store_path = (
            Path(digest_dir) / "messenger_inbox.json"
            if (is_custom_dig_dir and Path(store_path).resolve() == Path(DEFAULT_INBOX_STORE_PATH).resolve())
            else store_path
        )

        dual_learn = run_dual_self_learning_cycle(
            config=config,
            project_id=project_id or "ALL",
            client=api,
            messenger_report=report,
            store_path=eff_store_path,
            projects_path=projects_path,
            activity_store=activity_store,
            knowledge_dir=eff_kb_dir,
            knowledge_index_path=eff_kb_idx,
            ads_skills_path=eff_skills_idx,
            auto_distill_playbook=auto_distill_playbook,
            use_llm=False,
        )
        for t in dual_learn.get("distilled_playbook_titles") or []:
            if t not in distilled_items:
                distilled_items.append(t)

        learned_skills = dual_learn.get("project_skills") or []
        learned_voices = dual_learn.get("project_voices") or []
        if learned_skills or learned_voices:
            lines.extend(["", "## Tự học Đúc kết: Skill Chỉnh Camp & Giọng văn Dự án"])
            for sk in learned_skills:
                lines.append(f"- **[Skill Ads · {sk.get('project_name')}]** (`{sk.get('filename')}`): {sk.get('headline_summary')}")
            for vc in learned_voices:
                tp = vc.get("tone_profile") or {}
                lines.append(
                    f"- **[Giọng văn · {vc.get('project_name')}]** (`{Path(vc.get('markdown_path', '')).name}`): "
                    f"xưng `{tp.get('brand_self_ref', 'bên em')}` / gọi `{tp.get('customer_address', 'chị')}` "
                    f"(học từ {vc.get('learned_conversations_count', 0)} hội thoại)"
                )

        md = "\n".join(lines) + "\n"
        Path(digest_dir).mkdir(parents=True, exist_ok=True)
        md_file = Path(digest_dir) / f"{date_vn}-{norm_slot}.md"
        md_file.write_text(md, encoding="utf-8")

        digest_payload = {
            "generated_at": vn_now.isoformat(timespec="seconds"),
            "date_vn": date_vn,
            "slot": norm_slot,
            "slot_label": slot_vi,
            "sync_info": sync_info,
            "summary": sum_obj,
            "comparisons": comparisons,
            "campaign_rows": campaign_rows,
            "winners": winners,
            "losers": losers,
            "watching": watching,
            "content_creative_brief": {
                "winning_directives": winning_directives,
                "avoid_directives": avoid_directives,
            },
            "quick_repairs": quick_repairs,
            "executed_repairs": executed_repairs,
            "distilled_playbook_titles": distilled_items,
            "learned_ads_skills": [
                {
                    "project_id": s.get("project_id"),
                    "project_name": s.get("project_name"),
                    "filename": s.get("filename"),
                    "headline_summary": s.get("headline_summary"),
                    "rules": (s.get("rules") or [])[:5],
                    "markdown": s.get("markdown") or "",
                }
                for s in learned_skills
            ],
            "learned_project_voices": [
                {
                    "project_id": v.get("project_id"),
                    "project_name": v.get("project_name"),
                    "filename": Path(v.get("markdown_path") or "").name,
                    "learned_conversations_count": v.get("learned_conversations_count", 0),
                    "tone_profile": v.get("tone_profile") or {},
                }
                for v in learned_voices
            ],
            "content_hub_pushed": hub_pushed,
            "content_hub_intelligence_sync": hub_intel_sync,
            "markdown": md,
            "file_path": str(md_file),
        }

        sched_state = dict(prev_doc.get("schedule_state") or {})
        sched_state.setdefault("morning_time_vn", "09:30")
        sched_state.setdefault("evening_time_vn", "20:30")
        if norm_slot == "morning":
            sched_state["last_morning_date"] = date_vn
            sched_state["last_morning_at"] = digest_payload["generated_at"]
        elif norm_slot == "evening":
            sched_state["last_evening_date"] = date_vn
            sched_state["last_evening_at"] = digest_payload["generated_at"]

        history = list(prev_doc.get("history") or [])
        history.insert(0, {
            "generated_at": digest_payload["generated_at"],
            "date_vn": date_vn,
            "slot": norm_slot,
            "slot_label": slot_vi,
            "meta_started": sum_obj.get("meta_started", 0),
            "meta_replied": sum_obj.get("meta_replied", 0),
            "booked_or_phone": sum_obj.get("inbox_booked_or_phone", 0),
            "winners_count": len(winners),
            "losers_count": len(losers),
            "quick_repairs_count": len(quick_repairs),
            "distilled_count": len(distilled_items),
        })

        store_doc = {
            "version": 1,
            "schedule_state": sched_state,
            "latest_digest": digest_payload,
            "history": history[:30],
        }
        _write_json_atomic(Path(digest_dir) / "latest.json", store_doc)

    record_ai_activity(
        "learning_loop_digest",
        actor="Watchdog 24/24" if norm_slot in {"morning", "evening"} else "Operator / AI",
        access="read",
        status="OK",
        page_id=page_id or config.page_id,
        summary=(
            f"[{slot_vi}] Quét {sum_obj.get('meta_started', 0)} tin ({sum_obj.get('meta_replied', 0)} rep, "
            f"{sum_obj.get('inbox_booked_or_phone', 0)} đặt lịch) · {len(winners)} thắng · {len(losers)} cần sửa · "
            f"đúc kết {len(distilled_items)} mục Playbook."
        ),
        metadata={"slot": norm_slot, "winners": len(winners), "losers": len(losers), "hub_pushed": hub_pushed},
        store_path=activity_store,
    )
    return deepcopy(store_doc)


def execute_quick_repairs(
    config: MetaConfig,
    object_ids: list[str] | None = None,
    *,
    client: MetaClient | None = None,
    digest_dir: Path = DEFAULT_LEARNING_DIGEST_DIR,
    activity_store: Path = DEFAULT_AI_ACTIVITY_PATH,
) -> dict[str, Any]:
    """Pause selected or all quick-repair candidates from the latest digest & log to Playbook/Activity."""
    config.validate()
    api = client or MetaClient(config)
    doc = _read_json_safe(Path(digest_dir) / "latest.json")
    latest = doc.get("latest_digest") if isinstance(doc.get("latest_digest"), dict) else {}
    candidates = list(latest.get("quick_repairs") or [])
    wanted = {str(x).strip() for x in (object_ids or []) if str(x).strip()}
    targets = [c for c in candidates if not wanted or str(c.get("object_id") or "") in wanted]

    done: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    for t in targets:
        oid = str(t.get("object_id") or "")
        if not oid:
            continue
        try:
            api.post(oid, status="PAUSED")
            chk = api.get(oid, fields="id,name,status,effective_status")
            done.append({"object_id": oid, "name": t.get("name"), "status": chk.get("effective_status", "PAUSED")})
            record_ai_activity(
                "cockpit_quick_repair",
                actor="Operator UI",
                access="write",
                status="OK",
                page_id=config.page_id,
                summary=f"Sửa nhanh PAUSE '{t.get('name')}': {t.get('reason')}",
                metadata={"object_id": oid, "code": t.get("code", "")},
                store_path=activity_store,
            )
        except MetaApiError as exc:
            failed.append({"object_id": oid, "name": t.get("name"), "error": str(exc)})
    return {"repaired": done, "failed": failed, "repaired_count": len(done)}


def _extract_ads_skill_rules(
    project_obj: dict[str, Any],
    *,
    analytics_data: dict[str, Any] | None = None,
    messenger_report: dict[str, Any] | None = None,
    recent_activities: list[dict[str, Any]] | None = None,
    conversations: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], list[dict[str, str]], list[str]]:
    """Derive concrete campaign-analysis & tuning rules from breakdowns, verdicts & recent adjustments."""
    pid = str(project_obj.get("project_id") or "")
    pname = str(project_obj.get("name") or pid)
    an = analytics_data or {}
    rep = messenger_report or {}
    an_sum = an.get("summary") or {}

    camp_rows = [
        c for c in (rep.get("campaign_rows") or [])
        if str(c.get("project_id") or "") == pid
    ]
    ad_rows = [
        a for a in (rep.get("ad_funnel_rows") or [])
        if str(a.get("project_id") or "") == pid
    ]

    spend_vnd = int(an_sum.get("spend_vnd") or sum(int(c.get("spend_vnd") or 0) for c in camp_rows))
    msg_cnt = int(an_sum.get("messages") or sum(int(c.get("started") or 0) for c in camp_rows))
    lead_cnt = int(an_sum.get("leads") or 0) + int(an_sum.get("purchases") or 0)
    avg_cpm_vnd = int(an_sum.get("cpm_vnd") or 0)
    avg_ctr = float(an_sum.get("ctr") or 0.0)
    avg_cpr_vnd = int(round(spend_vnd / msg_cnt)) if msg_cnt > 0 and spend_vnd > 0 else 0

    cur = str(an.get("currency") or "USD").upper()
    fx_rate = 25400 if cur == "USD" else 1

    def _to_vnd(row: dict[str, Any]) -> int:
        if row.get("spend_vnd") is not None:
            return int(row.get("spend_vnd") or 0)
        return int(round(float(row.get("spend") or 0) * fx_rate))

    rules: list[dict[str, str]] = []

    # 1. Placement learning (Reels vs Feed vs Story)
    placements = [p for p in (an.get("placement_breakdown") or []) if float(p.get("spend") or 0) > 0]
    scored_pl = [p for p in placements if int(p.get("messages") or 0) > 0 or int(p.get("leads") or 0) > 0]
    if scored_pl:
        best_pl = min(
            scored_pl,
            key=lambda p: float(p.get("spend") or 0) / max(1, int(p.get("messages") or 0) + int(p.get("leads") or 0)),
        )
        best_pl_name = str(best_pl.get("placement") or best_pl.get("label") or best_pl.get("key") or "Vị trí chính")
        best_pl_cnt = int(best_pl.get("messages") or 0) + int(best_pl.get("leads") or 0)
        best_pl_cost = float(best_pl.get("spend") or 0) / max(1, best_pl_cnt)
        ctr_note = f" · CTR {best_pl['ctr']}%" if best_pl.get("ctr") else ""
        rules.append({
            "code": "PLACEMENT_WIN",
            "title": f"Vị trí hiệu quả nhất: {best_pl_name}",
            "detail": f"Mang về {best_pl_cnt} KQ với giá TB {_format_money(best_pl_cost, cur)}/KQ (chiếm {best_pl.get('spend_share_pct', 0)}% chi tiêu{ctr_note}). Ưu tiên giữ vị trí này khi lên nhóm mới.",
        })
    waste_pl = [
        p for p in placements
        if int(p.get("messages") or 0) == 0 and int(p.get("leads") or 0) == 0 and _to_vnd(p) >= 40000
    ]
    if waste_pl:
        wp = max(waste_pl, key=lambda p: float(p.get("spend") or 0))
        wp_name = str(wp.get("placement") or wp.get("label") or wp.get("key") or "Vị trí phụ")
        rules.append({
            "code": "PLACEMENT_WASTE",
            "title": f"Vị trí đốt tiền 0 KQ: {wp_name}",
            "detail": f"Đã chi {_format_money(wp.get('spend'), cur)} nhưng 0 tin/đơn -> Cân nhắc bỏ chọn ở các camp test T2/T3.",
        })

    # 2. Age x Gender learning
    demos = [
        d for d in (an.get("age_gender_breakdown") or an.get("demo_breakdown") or [])
        if float(d.get("spend") or 0) > 0
    ]
    scored_dm = [d for d in demos if int(d.get("messages") or 0) > 0 or int(d.get("leads") or 0) > 0]
    if scored_dm:
        best_dm = min(
            scored_dm,
            key=lambda d: float(d.get("spend") or 0) / max(1, int(d.get("messages") or 0) + int(d.get("leads") or 0)),
        )
        rules.append({
            "code": "DEMO_WIN",
            "title": f"Nhóm Tuổi/Giới thắng: {best_dm.get('label') or best_dm.get('key') or 'Nhóm chính'}",
            "detail": f"Đạt {int(best_dm.get('messages') or 0) + int(best_dm.get('leads') or 0)} KQ trên {_format_money(best_dm.get('spend'), cur)} chi tiêu.",
        })
    waste_dm = [
        d for d in demos
        if int(d.get("messages") or 0) == 0 and int(d.get("leads") or 0) == 0 and _to_vnd(d) >= 50000
    ]
    if waste_dm:
        wdm = max(waste_dm, key=lambda d: float(d.get("spend") or 0))
        rules.append({
            "code": "DEMO_WASTE",
            "title": f"Thu hẹp độ tuổi lãng phí: {wdm.get('label') or wdm.get('key') or 'Nhóm phụ'}",
            "detail": f"Đốt {_format_money(wdm.get('spend'), cur)} không ra tin nhắn -> Chặn/giảm dải tuổi này nếu chạy khóa cứng.",
        })

    # 3. Geo leakage detection
    regions = an.get("region_breakdown") or []
    if len(regions) >= 4:
        top_rg = regions[0]
        if float(top_rg.get("spend_share_pct") or 0) < 70.0:
            rules.append({
                "code": "GEO_LEAK",
                "title": "Cảnh báo tràn vùng phân phối",
                "detail": f"Tỉnh chính '{top_rg.get('region')}' chỉ chiếm {top_rg.get('spend_share_pct')}% ngân sách -> Kiểm tra bắt buộc cờ individual_setting.geo=0 & location_types=['home'].",
            })

    # 4. Campaign & Creative verdicts (Effective vs Spam vs Drop)
    spam_camps = [c for c in camp_rows if c.get("verdict_code") == "SPAM_HEAVY"]
    eff_camps = [c for c in camp_rows if c.get("verdict_code") == "EFFECTIVE"]
    if eff_camps:
        ec = eff_camps[0]
        rules.append({
            "code": "CAMP_EFFECTIVE",
            "title": f"Camp hiệu quả: {ec.get('campaign_name')}",
            "detail": f"{ec.get('inbox_potential', 0)} khách tiềm năng ({ec.get('inbox_booked_or_phone', 0)} SĐT/lịch) · {ec.get('inbox_junk', 0)} rác. Ưu tiên giữ ngân sách và nhân bản góc creative đang thắng.",
        })
    if spam_camps:
        sc = spam_camps[0]
        rules.append({
            "code": "CAMP_SPAM",
            "title": f"Camp nhiễm tin rác ({sc.get('junk_rate_pct', 0)}%): {sc.get('campaign_name')}",
            "detail": f"{sc.get('inbox_junk', 0)}/{sc.get('inbox_matched', 0)} inbox là rác -> Lọc chặn user rác, loại trừ tệp tương tác dạo và thu hẹp target/bài viết.",
        })

    # Creative winners, BOOKED_OR_PHONE conversion rate & closing-gap diagnostics
    total_booked = sum(int(a.get("inbox_booked_or_phone") or 0) for a in ad_rows)
    total_matched = sum(int(a.get("inbox_matched") or 0) for a in ad_rows)
    if total_booked == 0:
        total_booked = sum(int(c.get("inbox_booked_or_phone") or 0) for c in camp_rows)
        total_matched = max(total_matched, sum(int(c.get("inbox_matched") or 0) for c in camp_rows))
    booking_conv_pct = round((total_booked * 100.0) / max(1, total_matched), 1) if total_matched > 0 else 0.0

    scored_ads = sorted(
        ad_rows,
        key=lambda a: (-(int(a.get("inbox_booked_or_phone") or 0) * 3 + int(a.get("depth_2") or 0)), int(a.get("spend_vnd") or 0)),
    )
    if scored_ads and (int(scored_ads[0].get("inbox_booked_or_phone") or 0) > 0 or int(scored_ads[0].get("depth_2") or 0) > 0):
        wa = scored_ads[0]
        wa_booked = int(wa.get("inbox_booked_or_phone") or 0)
        wa_match = max(1, int(wa.get("inbox_matched") or 0)) if wa.get("inbox_matched") else max(1, int(wa.get("started") or 0))
        wa_conv = round((wa_booked * 100.0) / wa_match, 1) if wa_booked > 0 else 0.0
        code_w = "CREATIVE_BOOKING_WIN" if wa_booked > 0 else "CREATIVE_WIN"
        rules.append({
            "code": code_w,
            "title": f"Creative chủ lực: {wa.get('ad_name')}",
            "detail": (
                f"{wa.get('started', 0)} mở chat · {wa.get('depth_2', 0)} chat sâu · "
                f"{wa_booked} chốt SĐT/lịch ({wa_conv}% chuyển đổi chốt)."
            ),
        })

    # Analyze missing_close across recent conversations for this project
    missing_close_count = 0
    passive_close_count = 0
    if conversations:
        try:
            from ads_core.messenger_knowledge_service import analyze_conversation_closing_gap
            for conv in conversations[:80]:
                if not isinstance(conv, dict):
                    continue
                st_q = str(conv.get("quality_stage") or "").upper()
                mo_q = str(conv.get("manual_outcome") or "").upper()
                if st_q == "JUNK" or mo_q in {"JUNK", "BOOKED_OR_PHONE"}:
                    continue
                gap = analyze_conversation_closing_gap(conv)
                if gap.get("needs_closing"):
                    missing_close_count += 1
                    if gap.get("gap_code") == "PASSIVE_WEAK_CTA":
                        passive_close_count += 1
        except Exception:
            pass
    if missing_close_count >= 2:
        rules.append({
            "code": "CLOSING_GAP",
            "title": f"Lỗ hổng chốt đơn/lịch: {missing_close_count} ca thiếu CTA dứt điểm",
            "detail": (
                f"Phát hiện {missing_close_count} hội thoại (trong đó {passive_close_count} ca kết bằng 'Dạ vâng/Chị tham khảo') "
                "đã tư vấn nhưng chưa chốt SĐT/giờ hẹn hoặc chưa gửi phương án chốt rõ. Bắt buộc chốt lại bằng 1 câu CTA xin SĐT + lịch/địa chỉ."
            ),
        })

    # 5. Recent operator / Watchdog tuning history
    tuning_notes: list[str] = []
    for act in (recent_activities or [])[:25]:
        tname = str(act.get("tool_name") or "")
        if tname in {"object_control", "cockpit_budget_edit", "watchdog_autopause", "learning_loop_autofix", "messenger_ad_auto_script"}:
            ts = str(act.get("timestamp") or "")[:16].replace("T", " ")
            sum_txt = str(act.get("summary") or "").strip()
            if sum_txt and len(tuning_notes) < 5:
                tuning_notes.append(f"`{ts}` · {sum_txt}")

    benchmarks = {
        "project_id": pid,
        "project_name": pname,
        "spend_vnd": spend_vnd,
        "messages": msg_cnt,
        "leads_or_orders": lead_cnt,
        "booked_or_phone": total_booked,
        "closing_conversion_pct": booking_conv_pct,
        "missing_close_count": missing_close_count,
        "avg_cpr_vnd": avg_cpr_vnd,
        "avg_cpm_vnd": avg_cpm_vnd,
        "avg_ctr": avg_ctr,
        "effective_campaigns": len(eff_camps),
        "spam_campaigns": len(spam_camps),
    }
    return benchmarks, rules, tuning_notes


def distill_project_ads_skill(
    project_id: str,
    *,
    config: MetaConfig | None = None,
    client: MetaClient | None = None,
    analytics_data: dict[str, Any] | None = None,
    messenger_report: dict[str, Any] | None = None,
    store_path: Path = DEFAULT_INBOX_STORE_PATH,
    projects_path: Path = DEFAULT_PROJECTS_PATH,
    activity_store: Path = DEFAULT_AI_ACTIVITY_PATH,
    knowledge_dir: Path | None = None,
    skills_path: Path | None = None,
) -> dict[str, Any]:
    """Self-learn & compact a Project's Ads Analysis & Camp Tuning Skill file (`<project_id>_ads_skill.md`)."""
    from ads_core.messenger_knowledge_service import _resolve_knowledge_dir, _write_text_atomic

    pid = str(project_id or "").strip()
    if not pid or pid == "ALL":
        raise ValueError("Cần project_id cụ thể để đúc kết Skill Ads Dự án.")

    projects = list_meta_projects(projects_path=projects_path)
    proj_obj = next((p for p in projects if p["project_id"] == pid), None)
    if not proj_obj:
        raise ValueError(f"Không tìm thấy Dự án '{pid}'.")

    an = analytics_data
    if an is None and config is not None and config.access_token:
        try:
            an = get_cockpit_analytics(
                config,
                date_preset="last_7d",
                campaign_status="ALL",
                project_id=pid,
                projects_path=projects_path,
                client=client,
            )
        except Exception:
            an = {}

    rep = messenger_report
    if rep is None and config is not None and config.access_token:
        try:
            rep = get_messenger_attribution_report(
                config,
                date_preset="last_7d",
                project_id=pid,
                projects_path=projects_path,
                client=client,
            )
        except Exception:
            rep = {}

    proj_convs: list[dict[str, Any]] = []
    try:
        from ads_core.inbox_shard_store import is_sharded_store, read_inbox_view
        st_p = Path(store_path)
        if is_sharded_store(st_p) or st_p.is_file():
            ib_doc = read_inbox_view(st_p)
            page_set = {str(x) for x in (proj_obj.get("page_ids") or [])}
            all_c = list((ib_doc.get("conversations") or {}).values()) if isinstance(ib_doc, dict) else []
            all_c.sort(key=lambda c: str(c.get("updated_time") or ""), reverse=True)
            for c in all_c:
                if not isinstance(c, dict):
                    continue
                cpid = str(c.get("project_id") or "")
                cpg = str(c.get("page_id") or "")
                if cpid == pid or (not cpid and cpg in page_set):
                    proj_convs.append(c)
    except Exception:
        proj_convs = []

    acts = list_ai_activities(limit=30, store_path=activity_store).get("activities") or []
    benchmarks, rules, tuning_notes = _extract_ads_skill_rules(
        proj_obj,
        analytics_data=an,
        messenger_report=rep,
        recent_activities=acts,
        conversations=proj_convs,
    )

    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    k_dir = _resolve_knowledge_dir(knowledge_dir)
    md_path = k_dir / f"{pid}_ads_skill.md"

    lines = [
        f"# Skill Tự học Phân tích & Chỉnh Camp — {proj_obj.get('name') or pid}",
        "",
        f"- **Project ID:** `{pid}` · **Mô hình:** `{proj_obj.get('model') or 'SPA_MESSAGING'}` · **Cập nhật:** `{now_iso}`",
        f"- **Chuẩn 7 ngày Dự án:** Chi `{benchmarks['spend_vnd']:,}đ` · `{benchmarks['messages']}` tin · `{benchmarks['booked_or_phone']}` chốt SĐT/lịch (`{benchmarks['closing_conversion_pct']}%`) · `{benchmarks['missing_close_count']}` ca thiếu chốt · Giá/tin TB `{benchmarks['avg_cpr_vnd']:,}đ` · CTR `{benchmarks['avg_ctr']}%`",
        "",
        "## 1. Quy tắc Phân tích & Chỉnh Camp rút ra từ Dữ liệu Thật",
    ]
    if rules:
        for r in rules[:8]:
            lines.append(f"- **[{r['code']}] {r['title']}:** {r['detail']}")
    else:
        lines.append("- *Chưa có đủ dữ liệu phân phối 7 ngày trong Dự án — tiếp tục thu thập thêm lượt hiển thị & hội thoại.*")

    lines.extend(["", "## 2. Nhật ký Chỉnh Camp & Tác vụ gần nhất"])
    if tuning_notes:
        for tn in tuning_notes[:5]:
            lines.append(f"- {tn}")
    else:
        lines.append("- Chưa ghi nhận thao tác chỉnh sửa mới trên Dự án này.")

    md_text = "\n".join(lines[:48]) + "\n"
    _write_text_atomic(md_path, md_text)
    if knowledge_dir is None:
        try:
            from ads_core.project_module_service import sync_learned_files_to_module
            sync_learned_files_to_module(pid)
        except Exception:
            pass

    headline = (
        rules[0]["title"] + (" | " + rules[1]["title"] if len(rules) > 1 else "")
        if rules
        else f"Chuẩn 7d: {benchmarks['messages']} tin · chi {benchmarks['spend_vnd']:,}đ"
    )
    skill_record = {
        "ok": True,
        "project_id": pid,
        "project_name": proj_obj.get("name") or pid,
        "model": proj_obj.get("model") or "SPA_MESSAGING",
        "filename": md_path.name,
        "markdown_path": str(md_path),
        "learned_at": now_iso,
        "benchmarks": benchmarks,
        "rules": rules,
        "tuning_notes": tuning_notes,
        "headline_summary": headline,
        "markdown": md_text,
    }

    s_path = _resolve_ads_skills_path(skills_path)
    with _DIGEST_LOCK:
        doc = _read_json_safe(s_path)
        pmap = dict(doc.get("projects") or {})
        pmap[pid] = skill_record
        doc["projects"] = pmap
        doc["updated_at"] = now_iso
        _write_json_atomic(s_path, doc)

    return skill_record


def get_ads_skill_overview(
    *,
    project_id: str = "ALL",
    projects_path: Path = DEFAULT_PROJECTS_PATH,
    knowledge_dir: Path | None = None,
    skills_path: Path | None = None,
) -> dict[str, Any]:
    """Return all self-learned Ads Analysis & Camp Tuning skill files per Project."""
    from ads_core.messenger_knowledge_service import _resolve_knowledge_dir

    projects = list_meta_projects(projects_path=projects_path)
    s_doc = _read_json_safe(_resolve_ads_skills_path(skills_path))
    stored = dict(s_doc.get("projects") or {})
    k_dir = _resolve_knowledge_dir(knowledge_dir)

    items: list[dict[str, Any]] = []
    for p in projects:
        pid = p["project_id"]
        if project_id and project_id != "ALL" and pid != project_id:
            continue
        rec = stored.get(pid) or {}
        md_file = Path(rec.get("markdown_path") or (k_dir / f"{pid}_ads_skill.md"))
        md_exists = md_file.is_file()
        md_txt = str(rec.get("markdown") or "")
        if not md_txt and md_exists:
            try:
                md_txt = md_file.read_text(encoding="utf-8")
            except OSError:
                md_txt = ""
        items.append({
            "project_id": pid,
            "project_name": p.get("name") or pid,
            "model": p.get("model") or "SPA_MESSAGING",
            "file_exists": md_exists,
            "filename": md_file.name,
            "markdown_path": str(md_file),
            "learned_at": rec.get("learned_at") or "",
            "benchmarks": rec.get("benchmarks") or {},
            "rules": rec.get("rules") or [],
            "headline_summary": rec.get("headline_summary") or "",
            "markdown": md_txt[:4000],
        })
    return {"knowledge_dir": str(k_dir), "items": items}


def build_hub_intelligence_packet(
    *,
    project_id: str = "ALL",
    page_id: str = "",
    channel_id: str = "",
    days: int = 7,
    config: MetaConfig | None = None,
    client: MetaClient | None = None,
    live: bool = False,
    digest_dir: Path = DEFAULT_LEARNING_DIGEST_DIR,
    store_path: Path = DEFAULT_INBOX_STORE_PATH,
    projects_path: Path = DEFAULT_PROJECTS_PATH,
    activity_store: Path = DEFAULT_AI_ACTIVITY_PATH,
    watchdog_path: Path = DEFAULT_WATCHDOG_PATH,
    ads_skills_path: Path | None = None,
    messenger_report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble strictly project/page/channel-scoped Ads + Inbox + Closing-Gap + Playbook intelligence for Content Hub."""
    from ads_core.cockpit_service import get_camp_watchdog_status
    from ads_core.inbox_shard_store import is_sharded_store, read_inbox_view
    from ads_core.messenger_knowledge_service import analyze_conversation_closing_gap
    from ads_core.project_module_service import get_project_module
    from ads_core.project_router import build_routing_table

    rt = build_routing_table(projects_path=projects_path)
    all_projects = list(rt.get("projects") or [])
    by_page = dict(rt.get("by_page") or {})

    req_pid = str(project_id or "ALL").strip()
    if req_pid.lower() in {"", "all"}:
        req_pid = "ALL"
    req_page = str(page_id or "").strip()
    req_channel = str(channel_id or "").strip()

    proj_modules: dict[str, dict[str, Any]] = {}
    channel_to_proj: dict[str, str] = {}
    for p in all_projects:
        pid_i = str(p.get("project_id") or "").strip()
        if not pid_i:
            continue
        mod_i = get_project_module(pid_i, meta_projects_path=projects_path)
        proj_modules[pid_i] = mod_i
        hub_db = (mod_i.get("manifest") or {}).get("hub_database") or {}
        for ch_id in (hub_db.get("channels") or []):
            ch_s = str(ch_id or "").strip()
            if ch_s:
                channel_to_proj[ch_s] = pid_i

    if req_pid == "ALL" and req_page and req_page in by_page:
        req_pid = str(by_page[req_page].get("project_id") or "ALL")
    if req_pid == "ALL" and req_channel and req_channel in channel_to_proj:
        req_pid = channel_to_proj[req_channel]

    target_projects = [
        p for p in all_projects
        if req_pid == "ALL" or str(p.get("project_id") or "") == req_pid
    ]

    rep = messenger_report
    if live and rep is None and config is not None and config.access_token:
        try:
            rep = get_messenger_attribution_report(
                config,
                page_id=req_page,
                date_preset="last_7d",
                project_id=req_pid if req_pid != "ALL" else "",
                client=client,
                store_path=store_path,
                projects_path=projects_path,
            )
        except Exception:
            rep = None

    dig_state = get_learning_digest_state(digest_dir=digest_dir)
    latest_dig = dig_state.get("latest_digest") if isinstance(dig_state.get("latest_digest"), dict) else {}
    wd_doc = get_camp_watchdog_status(watchdog_path=watchdog_path)
    skills_ov = get_ads_skill_overview(
        project_id=req_pid,
        projects_path=projects_path,
        skills_path=ads_skills_path,
    )
    skills_by_pid = {
        str(item.get("project_id") or ""): item
        for item in (skills_ov.get("items") or [])
        if isinstance(item, dict)
    }
    pb_items = list_ai_playbook_items(limit=60, store_path=activity_store).get("items") or []

    scoped_page_ids: set[str] = set()
    for p in target_projects:
        for pg in (p.get("page_ids") or []):
            if not req_page or str(pg) == req_page:
                scoped_page_ids.add(str(pg))
    if req_page:
        scoped_page_ids.add(req_page)

    convs_all: list[dict[str, Any]] = []
    st_p = Path(store_path)
    if is_sharded_store(st_p) or st_p.is_file():
        ib_doc = read_inbox_view(st_p, page_ids=scoped_page_ids if scoped_page_ids else None)
        convs_all = [c for c in (ib_doc.get("conversations") or {}).values() if isinstance(c, dict)]
        convs_all.sort(key=lambda c: str(c.get("updated_time") or ""), reverse=True)

    camp_rows_src = (rep.get("campaign_rows") if isinstance(rep, dict) else None) or (latest_dig.get("campaign_rows") or [])
    winners_src = []
    losers_src = []
    watching_src = []
    if isinstance(rep, dict) and rep.get("ad_funnel_rows"):
        for r in (rep.get("ad_funnel_rows") or []):
            t_code, r_msg = score_ad_effectiveness(r)
            item = {**r, "verdict_reason": r_msg}
            if t_code == "WINNER_SCALE":
                winners_src.append(item)
            elif t_code == "KILL_OR_REFRESH":
                losers_src.append(item)
            else:
                watching_src.append(item)
    else:
        winners_src = list(latest_dig.get("winners") or [])
        losers_src = list(latest_dig.get("losers") or [])
        watching_src = list(latest_dig.get("watching") or [])

    project_packets: list[dict[str, Any]] = []
    tot_spend = 0
    tot_started = 0
    tot_replied = 0
    tot_booked = 0
    tot_missing_close = 0
    tot_rev = 0
    tot_alerts = 0

    for p in target_projects:
        pid_i = str(p.get("project_id") or "")
        pname_i = str(p.get("name") or pid_i)
        pg_set = {str(x) for x in (p.get("page_ids") or [])}
        if req_page and req_page not in pg_set and pid_i != req_pid:
            continue
        mod_i = proj_modules.get(pid_i) or {}
        man_i = mod_i.get("manifest") or p
        hub_cfg = man_i.get("hub_database") or {}

        p_camps = [c for c in camp_rows_src if str(c.get("project_id") or "") == pid_i or (not c.get("project_id") and str(c.get("page_id") or "") in pg_set)]
        p_win = [w for w in winners_src if str(w.get("project_id") or "") == pid_i or (not w.get("project_id") and str(w.get("page_id") or "") in pg_set)]
        p_lose = [l for l in losers_src if str(l.get("project_id") or "") == pid_i or (not l.get("project_id") and str(l.get("page_id") or "") in pg_set)]
        p_watch = [w for w in watching_src if str(w.get("project_id") or "") == pid_i or (not w.get("project_id") and str(w.get("page_id") or "") in pg_set)]

        p_convs = [
            c for c in convs_all
            if str(c.get("project_id") or "") == pid_i or str(c.get("page_id") or "") in pg_set
        ]
        if req_page:
            p_convs = [c for c in p_convs if str(c.get("page_id") or "") == req_page]

        p_booked_inbox = 0
        p_needs_reply = 0
        p_rev_vnd = 0
        p_gap_examples: list[dict[str, str]] = []
        p_gap_count = 0
        for c in p_convs[:120]:
            st_q = str(c.get("quality_stage") or "").upper()
            mo_q = str(c.get("manual_outcome") or "").upper()
            if st_q == "BOOKED_OR_PHONE" or mo_q in {"BOOKED", "BOOKED_OR_PHONE"}:
                p_booked_inbox += 1
            p_rev_vnd += int(c.get("revenue_vnd") or 0)
            if c.get("needs_reply"):
                p_needs_reply += 1
            if st_q != "JUNK" and mo_q not in {"JUNK", "BOOKED", "BOOKED_OR_PHONE"}:
                gap = analyze_conversation_closing_gap(c)
                if gap.get("needs_closing"):
                    p_gap_count += 1
                    if len(p_gap_examples) < 4:
                        p_gap_examples.append({
                            "customer_name": str(c.get("customer_name") or ""),
                            "gap_code": str(gap.get("gap_code") or ""),
                            "gap_label": str(gap.get("gap_label") or ""),
                            "recommended_action": str(gap.get("recommended_action") or ""),
                        })

        sk = skills_by_pid.get(pid_i) or {}
        bm = sk.get("benchmarks") or {}
        spend_v = int(sum(int(c.get("spend_vnd") or 0) for c in p_camps) or bm.get("spend_vnd") or 0)
        started_v = int(sum(int(c.get("started") or 0) for c in p_camps) or bm.get("messages") or 0)
        replied_v = int(sum(int(c.get("replied_7d") or 0) for c in p_camps) or 0)
        booked_v = max(p_booked_inbox, int(bm.get("booked_or_phone") or 0))
        missing_v = max(p_gap_count, int(bm.get("missing_close_count") or 0))
        conv_pct = round((booked_v * 100.0) / max(1, len(p_convs)), 1) if p_convs else float(bm.get("closing_conversion_pct") or 0.0)

        p_alerts = [
            {
                "severity": str(a.get("severity") or ""),
                "code": str(a.get("code") or ""),
                "title": str(a.get("title") or ""),
                "detail": str(a.get("detail") or ""),
            }
            for a in (wd_doc.get("alerts") or [])
            if str(a.get("project_id") or "") == pid_i
        ]
        p_rules = [
            {
                "kind": str(it.get("kind") or ""),
                "title": str(it.get("title") or ""),
                "content": str(it.get("content") or "")[:240],
                "due_at": str(it.get("due_at") or ""),
            }
            for it in pb_items
            if str(it.get("status") or "").upper() in {"ACTIVE", "OPEN"}
            and (str(it.get("project_id") or "") == pid_i or str(it.get("page_id") or "") in pg_set)
        ][:8]

        tot_spend += spend_v
        tot_started += started_v
        tot_replied += replied_v
        tot_booked += booked_v
        tot_missing_close += missing_v
        tot_rev += p_rev_vnd
        tot_alerts += len(p_alerts)

        def _compact_ad(row: dict[str, Any]) -> dict[str, Any]:
            return {
                "ad_id": str(row.get("ad_id") or ""),
                "ad_name": str(row.get("ad_name") or ""),
                "status": str(row.get("status") or ""),
                "spend_vnd": int(row.get("spend_vnd") or 0),
                "started": int(row.get("started") or 0),
                "replied_7d": int(row.get("replied_7d") or 0),
                "reply_rate_pct": float(row.get("reply_rate_pct") or 0.0),
                "depth_2": int(row.get("depth_2") or 0),
                "booked_or_phone": int(row.get("inbox_booked_or_phone") or 0),
                "cost_per_replied_vnd": row.get("cost_per_replied_vnd"),
                "verdict_reason": str(row.get("verdict_reason") or ""),
            }

        project_packets.append({
            "project_id": pid_i,
            "project_name": pname_i,
            "model": str(man_i.get("model") or "HYBRID"),
            "geo_mode": str(mod_i.get("geo_mode") or man_i.get("geo_mode") or "locked_radius"),
            "page_ids": sorted(pg_set),
            "ad_account_ids": [str(x) for x in (man_i.get("ad_account_ids") or []) if str(x).strip()],
            "hub_channels": [str(x) for x in (hub_cfg.get("channels") or []) if str(x).strip()],
            "metrics_7d": {
                "spend_vnd": spend_v,
                "meta_started": started_v,
                "meta_replied": replied_v,
                "reply_rate_pct": round((replied_v * 100.0) / max(1, started_v), 1) if started_v else 0.0,
                "booked_or_phone": booked_v,
                "closing_conversion_pct": conv_pct,
                "missing_close_count": missing_v,
                "inbox_conversations_count": len(p_convs),
                "inbox_needs_reply": p_needs_reply,
                "manual_revenue_vnd": p_rev_vnd,
                "avg_cpr_vnd": int(bm.get("avg_cpr_vnd") or (round(spend_v / started_v) if started_v and spend_v else 0)),
                "avg_ctr": float(bm.get("avg_ctr") or 0.0),
            },
            "campaigns": [
                {
                    "campaign_name": str(c.get("campaign_name") or ""),
                    "spend_vnd": int(c.get("spend_vnd") or 0),
                    "started": int(c.get("started") or 0),
                    "replied_7d": int(c.get("replied_7d") or 0),
                    "booked_or_phone": int(c.get("inbox_booked_or_phone") or 0),
                    "verdict_code": str(c.get("verdict_code") or ""),
                }
                for c in p_camps[:8]
            ],
            "winners": [_compact_ad(w) for w in p_win[:5]],
            "losers": [_compact_ad(l) for l in p_lose[:5]],
            "watching": [_compact_ad(w) for w in p_watch[:5]],
            "closing_gap_examples": p_gap_examples,
            "ads_skill_rules": list(sk.get("rules") or [])[:6],
            "playbook_rules": p_rules,
            "watchdog_alerts": p_alerts,
            "ads_playbook_excerpt": str(mod_i.get("ads_playbook_md") or "").replace("<!-- AUTO-LEARNED:START -->", "").replace("<!-- AUTO-LEARNED:END -->", "").strip()[:900],
        })

    return {
        "ok": True,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "window_days": max(1, min(int(days or 7), 56)),
        "scope": {"project_id": req_pid, "page_id": req_page, "channel_id": req_channel},
        "summary": {
            "projects_count": len(project_packets),
            "spend_vnd": tot_spend,
            "meta_started": tot_started,
            "meta_replied": tot_replied,
            "reply_rate_pct": round((tot_replied * 100.0) / max(1, tot_started), 1) if tot_started else 0.0,
            "booked_or_phone": tot_booked,
            "missing_close_count": tot_missing_close,
            "manual_revenue_vnd": tot_rev,
            "watchdog_status": str(wd_doc.get("status") or "UNKNOWN"),
            "active_alerts_count": tot_alerts,
        },
        "projects": project_packets,
        "routing_map": {
            "by_page": {pg: info.get("project_id") for pg, info in by_page.items()},
            "by_channel": channel_to_proj,
        },
        "latest_digest_at": str(latest_dig.get("generated_at") or ""),
    }


def run_dual_self_learning_cycle(
    *,
    config: MetaConfig | None = None,
    project_id: str = "ALL",
    client: MetaClient | None = None,
    messenger_report: dict[str, Any] | None = None,
    store_path: Path = DEFAULT_INBOX_STORE_PATH,
    projects_path: Path = DEFAULT_PROJECTS_PATH,
    activity_store: Path = DEFAULT_AI_ACTIVITY_PATH,
    knowledge_dir: Path | None = None,
    knowledge_index_path: Path | None = None,
    ads_skills_path: Path | None = None,
    auto_distill_playbook: bool = True,
    use_llm: bool = True,
) -> dict[str, Any]:
    """Run BOTH self-learning loops (Ads Skill + Project Voice) across Projects & compact into Playbook."""
    from ads_core.messenger_knowledge_service import synthesize_project_reply_knowledge

    projects = list_meta_projects(projects_path=projects_path)
    targets = (
        [p["project_id"] for p in projects]
        if not project_id or project_id == "ALL"
        else [p["project_id"] for p in projects if p["project_id"] == project_id]
    )

    voices: list[dict[str, Any]] = []
    skills: list[dict[str, Any]] = []
    distilled_titles: list[str] = []

    existing_pb = list_ai_playbook_items(limit=120, store_path=activity_store).get("items") or []
    existing_titles = {str(it.get("title") or "").strip().lower() for it in existing_pb}

    shared_rep = messenger_report
    if shared_rep is None and config is not None and config.access_token:
        try:
            shared_rep = get_messenger_attribution_report(
                config,
                date_preset="last_7d",
                project_id=project_id if project_id and project_id != "ALL" else "",
                store_path=store_path,
                projects_path=projects_path,
                client=client,
            )
        except Exception:
            shared_rep = None

    shared_an_all: dict[str, Any] | None = None
    if len(targets) > 1 and config is not None and config.access_token:
        try:
            shared_an_all = get_cockpit_analytics(
                config,
                date_preset="last_7d",
                campaign_status="ALL",
                project_id="",
                projects_path=projects_path,
                client=client,
            )
        except Exception:
            shared_an_all = None

    for pid in targets:
        try:
            v_res = synthesize_project_reply_knowledge(
                pid,
                store_path=store_path,
                projects_path=projects_path,
                knowledge_dir=knowledge_dir,
                index_path=knowledge_index_path,
                activity_store=activity_store,
                use_llm=use_llm,
            )
            voices.append(v_res)
        except Exception:
            pass

        try:
            an_for_pid = None
            if shared_an_all is not None:
                pid_ads = [a for a in (shared_an_all.get("ads") or []) if str(a.get("project_id") or "") == pid and float(a.get("spend") or 0) > 0]
                if not pid_ads:
                    an_for_pid = {"ads": [], "summary": {"spend_vnd": 0, "messages": 0, "leads": 0, "purchases": 0, "cpm_vnd": 0, "ctr": 0.0}}
            s_res = distill_project_ads_skill(
                pid,
                config=config,
                client=client,
                analytics_data=an_for_pid,
                messenger_report=shared_rep,
                store_path=store_path,
                projects_path=projects_path,
                activity_store=activity_store,
                knowledge_dir=knowledge_dir,
                skills_path=ads_skills_path,
            )
            skills.append(s_res)
            if auto_distill_playbook and s_res.get("rules"):
                top_r = next(
                    (r for r in s_res["rules"] if r["code"] in {"CAMP_SPAM", "CLOSING_GAP", "GEO_LEAK", "PLACEMENT_WASTE", "DEMO_WASTE", "CREATIVE_BOOKING_WIN", "PLACEMENT_WIN", "DEMO_WIN"}),
                    None,
                )
                if top_r is not None:
                    pb_title = f"[{s_res['project_name']}] {top_r['title']}"
                    if pb_title.lower() not in existing_titles:
                        record_ai_playbook_item(
                            title=pb_title,
                            content=top_r["detail"],
                            kind="RULE",
                            project_id=pid,
                            actor="Dual Self-Learner",
                            tags=["auto_skill", top_r["code"].lower()],
                            store_path=activity_store,
                        )
                        existing_titles.add(pb_title.lower())
                        distilled_titles.append(pb_title)
        except Exception:
            pass

    if auto_distill_playbook and distilled_titles:
        compact_ai_playbook(store_path=activity_store)

    return {
        "ok": True,
        "project_voices": voices,
        "project_skills": skills,
        "distilled_playbook_titles": distilled_titles,
    }


def run_scheduled_daily_learning(
    *,
    config: MetaConfig | None = None,
    now_utc: datetime | None = None,
    force: bool = False,
    trigger: str = "scheduled",
    sync_inbox: bool = True,
    use_llm: bool = True,
    client: MetaClient | None = None,
    schedule_path: Path | None = None,
    store_path: Path = DEFAULT_INBOX_STORE_PATH,
    projects_path: Path = DEFAULT_PROJECTS_PATH,
    activity_store: Path = DEFAULT_AI_ACTIVITY_PATH,
    knowledge_dir: Path | None = None,
    knowledge_index_path: Path | None = None,
    ads_skills_path: Path | None = None,
) -> dict[str, Any]:
    """Run the 1x/day dual self-learning cycle at the configured VN time window and stamp receipt."""
    s_path = _resolve_learning_schedule_path(schedule_path)
    utc_now = now_utc or datetime.now(timezone.utc)
    if utc_now.tzinfo is None:
        utc_now = utc_now.replace(tzinfo=timezone.utc)
    vn_now = utc_now.astimezone(_VN_TZ)
    today_str = vn_now.strftime("%Y-%m-%d")

    with _DIGEST_LOCK:
        sched = get_daily_learning_schedule(schedule_path=s_path)
        if not force and not is_daily_learning_due(utc_now, schedule_path=s_path):
            return {"ok": True, "ran": False, "skipped_reason": "not_due", "schedule": sched}

        if sync_inbox and config is not None and config.access_token:
            try:
                sync_page_inbox_conversations(
                    config,
                    limit=25,
                    store_path=store_path,
                    projects_path=projects_path,
                    client=client,
                )
            except Exception:
                pass

        res = run_dual_self_learning_cycle(
            config=config,
            project_id="ALL",
            client=client,
            store_path=store_path,
            projects_path=projects_path,
            activity_store=activity_store,
            knowledge_dir=knowledge_dir,
            knowledge_index_path=knowledge_index_path,
            ads_skills_path=ads_skills_path,
            auto_distill_playbook=True,
            use_llm=use_llm,
        )
        updated_sched = {
            **sched,
            "last_run_date": today_str,
            "last_run_at": vn_now.isoformat(timespec="seconds"),
            "last_trigger": str(trigger or "scheduled"),
            "last_status": "ok" if res.get("ok") else "error",
        }
        _write_json_atomic(s_path, updated_sched)

        record_ai_activity(
            tool_name="daily_self_learning_cycle",
            summary=(
                f"Tự học hằng ngày ({updated_sched['run_time']} VN · {updated_sched['last_trigger']}): "
                f"{len(res.get('project_skills') or [])} Skill Ads & "
                f"{len(res.get('project_voices') or [])} Giọng văn Dự án, "
                f"đúc kết {len(res.get('distilled_playbook_titles') or [])} quy tắc mới."
            ),
            status="success",
            actor="Daily Self-Learning Scheduler",
            metadata={"project_id": "ALL", "run_time": updated_sched["run_time"], "date": today_str, "trigger": updated_sched["last_trigger"]},
            store_path=activity_store,
        )
        if str(os.environ.get("KH_AUTO_SYNC_HUB") or "").strip() == "1" and str(os.environ.get("CONTENT_HUB_URL") or "").strip():
            try:
                pkt = build_hub_intelligence_packet(
                    project_id="ALL",
                    days=7,
                    config=config,
                    client=client,
                    live=False,
                    store_path=store_path,
                    projects_path=projects_path,
                    activity_store=activity_store,
                    ads_skills_path=ads_skills_path,
                )
                push_ads_intelligence_to_content_hub(pkt, timeout=4.0, push_http=True)
            except Exception:
                pass
        return {**res, "ran": True, "schedule": updated_sched}
