"""Multi-Flow Conversation Router & Concurrent Staff Draft Generator.

Routes every Messenger thread into one of 6 isolated business flows:
  1. FLOW_NON_CUSTOMER       (Lọc rác & Tuyển dụng)
  2. FLOW_ESCALATE_SPECIALIST (Chuyển chuyên viên / Ảnh da / Thuốc)
  3. FLOW_BOOKING_CLOSE      (Chốt lịch / Lên đơn)
  4. FLOW_CLINIC_PROCEDURE   (Quy trình & Chuẩn bị)
  5. FLOW_PRICE_OBJECTION    (Báo giá & Gỡ rào cản)
  6. FLOW_AD_DISCOVERY       (Đón khách theo Ads / Nhu cầu)

Reuses Project Router + Project Sales Profile + Knowledge Voice rules so multi-project
rules never leak across brands while giving staff 1-click ready drafts per flow.
"""

from __future__ import annotations

from typing import Any

from ads_core.cockpit_service import DEFAULT_PROJECTS_PATH
from ads_core.project_router import resolve_page_route

FLOW_DEFINITIONS: tuple[dict[str, Any], ...] = (
    {"id": "FLOW_ESCALATE_SPECIALIST", "label": "Chuyển chuyên viên", "auto_mode": "HUMAN_HANDOFF", "priority": 1},
    {"id": "FLOW_BOOKING_CLOSE", "label": "Chốt lịch / Lên đơn", "auto_mode": "AUTO_OR_DRAFT", "priority": 2},
    {"id": "FLOW_CLINIC_PROCEDURE", "label": "Quy trình & Chuẩn bị", "auto_mode": "AUTO_OR_DRAFT", "priority": 3},
    {"id": "FLOW_PRICE_OBJECTION", "label": "Báo giá & Gỡ rào cản", "auto_mode": "AUTO_OR_DRAFT", "priority": 4},
    {"id": "FLOW_AD_DISCOVERY", "label": "Đón khách theo Ads", "auto_mode": "AUTO_OR_DRAFT", "priority": 5},
    {"id": "FLOW_NON_CUSTOMER", "label": "Lọc rác & Tuyển dụng", "auto_mode": "SCREEN_OUT", "priority": 6},
)

FLOW_META_BY_ID: dict[str, dict[str, Any]] = {f["id"]: f for f in FLOW_DEFINITIONS}

_PROCEDURE_KWS = (
    "chuẩn bị", "chuan bi", "kiêng", "kieng", "trước khi peel", "truoc khi peel",
    "sau peel", "bong tróc", "bong troc", "không bong", "nghỉ làm", "nghi lam",
    "bao lâu", "mấy buổi", "hiệu quả không", "có đau", "sưng không", "rát không",
)
_RECRUIT_KWS = ("tuyển ktv", "tuyển kỹ thuật", "còn tuyển", "tuyển dụng", "xin việc", "ứng tuyển", "học việc")


def _extract_last_customer_context(conv: dict[str, Any]) -> tuple[str, bool, list[dict[str, Any]]]:
    msgs = list(conv.get("messages") or [])
    last_cust = ""
    has_att = False
    cust_seen = 0
    for m in reversed(msgs):
        if not isinstance(m, dict):
            continue
        if m.get("sender_role") == "customer":
            txt = str(m.get("text") or "").strip()
            if not last_cust and txt:
                last_cust = txt
            if not txt or bool(m.get("attachments")):
                has_att = True
            cust_seen += 1
            if cust_seen >= 3 and last_cust:
                break
        elif last_cust:
            # Stop once we cross back to an earlier Page reply after capturing customer's latest burst
            break
    if not last_cust:
        last_cust = str(conv.get("opening_text") or conv.get("snippet") or "").strip()
    return last_cust, has_att, msgs


def classify_conversation_flow(
    conv: dict[str, Any],
    *,
    scripts_doc: dict[str, Any] | None = None,
    knowledge_index: dict[str, Any] | None = None,
    projects_path=DEFAULT_PROJECTS_PATH,
) -> dict[str, Any]:
    """Classify a conversation into its active business flow and generate a ready staff/auto reply draft."""
    from ads_core.messenger_attribution_service import detect_specialist_escalation
    from ads_core.messenger_knowledge_service import (
        _detect_topic_labels,
        _infer_customer_pronouns,
        _sanitize_brand_voice_reply,
        resolve_project_sales_profile,
    )

    page_id = str(conv.get("page_id") or "").strip()
    req_proj = str(conv.get("project_id") or "").strip()
    route = resolve_page_route(page_id, project_id=req_proj, projects_path=projects_path)
    pid = route["project_id"]
    proj_obj = route["project"]

    knowledge = {}
    if isinstance(knowledge_index, dict):
        knowledge = dict((knowledge_index.get("projects") or {}).get(pid) or {})

    sales_profile = resolve_project_sales_profile(proj_obj, project_id=pid, page_id=page_id, knowledge=knowledge)
    model_kind = sales_profile["model"]
    last_cust, has_att, msgs = _extract_last_customer_context(conv)
    low = " ".join(last_cust.lower().split())
    brand_self, cust_addr = _infer_customer_pronouns(msgs, last_cust, knowledge.get("tone_profile"))

    quality_stage = str(conv.get("quality_stage") or "").upper()
    ad_id = str(conv.get("referral_ad_id") or (conv.get("attribution") or {}).get("ad_id") or "").strip()
    ad_rules = (scripts_doc or {}).get("ad_rules") or {}
    ad_rule = ad_rules.get(ad_id) if ad_id else None

    # 1. Non-customer screening (recruitment / spam)
    if quality_stage == "JUNK":
        is_recruit = any(k in low for k in _RECRUIT_KWS)
        draft = (
            f"Dạ cảm ơn {cust_addr} đã quan tâm nha, hiện {brand_self} chưa có nhu cầu tuyển thêm vị trí này ạ. Khi nào có đợt tuyển bên mình sẽ đăng tin trên Page nhé!"
            if is_recruit
            else ""
        )
        meta = FLOW_META_BY_ID["FLOW_NON_CUSTOMER"]
        return {
            "flow_id": meta["id"],
            "flow_label": meta["label"],
            "auto_mode": meta["auto_mode"],
            "escalation_reason": "",
            "suggested_staff_reply": draft,
            "flow_quick_replies": [],
        }

    # 2. Specialist / Clinical / Photo escalation
    esc_reason = str(conv.get("escalation_reason") or "").strip() or detect_specialist_escalation(last_cust, has_attachment=has_att)
    if esc_reason:
        if has_att and any(k in low for k in ("peel", "peed", "da", "nặn", "mụn")):
            draft = (
                f"Dạ c xem ảnh thấy nền da {cust_addr} vẫn chăm sóc/peel dịu nhẹ được nha, nhưng để chính xác nhất {cust_addr} ghé bên {brand_self} soi da trực tiếp miễn phí rồi kỹ thuật viên chọn đúng gói cho yên tâm ạ. {cust_addr.capitalize()} tiện ghé khung mấy giờ nè?"
            )
            qrs = [
                {"title": "Đặt lịch soi da hôm nay", "payload": "FLOW_BOOK_SKIN_CHECK"},
                {"title": "Tư vấn gói phù hợp", "payload": "FLOW_ASK_PACKAGE"},
            ]
        elif "thuốc" in esc_reason.lower() or "date" in esc_reason.lower() or "đơn hàng" in esc_reason.lower():
            draft = f"Dạ để {brand_self} nhờ dược sĩ / kho kiểm tra chính xác rồi báo lại cho {cust_addr} liền nha!"
            qrs = []
        else:
            draft = f"Dạ ca này để chuyên viên bên {brand_self} xem kỹ tình trạng rồi tư vấn trực tiếp cho {cust_addr} an toàn nhất nha!"
            qrs = []
        meta = FLOW_META_BY_ID["FLOW_ESCALATE_SPECIALIST"]
        return {
            "flow_id": meta["id"],
            "flow_label": meta["label"],
            "auto_mode": meta["auto_mode"],
            "escalation_reason": esc_reason,
            "suggested_staff_reply": _sanitize_brand_voice_reply(draft, brand_self=brand_self, cust_addr=cust_addr),
            "flow_quick_replies": qrs,
        }

    # 3. Booking / Order Close flow
    has_book = bool(conv.get("has_booking_signal")) or any(
        k in low for k in ("đặt lịch", "dat lich", "địa chỉ", "dia chi", "ở đâu", "mấy giờ", "ship cho", "chốt")
    )
    if has_book or quality_stage == "BOOKED_OR_PHONE":
        addr_note = f" tại {sales_profile['address']}" if sales_profile.get("address") else ""
        if model_kind == "PIXEL_ECOM":
            draft = f"Dạ ok {cust_addr}, cho {brand_self} xin tên, SĐT và địa chỉ nhận hàng để bên em kiểm tra size & lên đơn giao sớm nha!"
        else:
            draft = f"Dạ {cust_addr} ghé{addr_note} nhé. {cust_addr.capitalize()} cho {brand_self} xin SĐT + khung giờ tiện nhất để bên mình {sales_profile['booking_noun']} đón mình chu đáo ạ!"
        meta = FLOW_META_BY_ID["FLOW_BOOKING_CLOSE"]
        return {
            "flow_id": meta["id"],
            "flow_label": meta["label"],
            "auto_mode": meta["auto_mode"],
            "escalation_reason": "",
            "suggested_staff_reply": _sanitize_brand_voice_reply(draft, brand_self=brand_self, cust_addr=cust_addr),
            "flow_quick_replies": [],
        }

    # 4. Clinic Procedure / Preparation / Fear-relief flow
    if any(k in low for k in _PROCEDURE_KWS):
        if "peel" in low and any(k in low for k in ("chuẩn bị", "chuan bi", "kiêng", "kieng", "trước khi", "truoc khi")):
            draft = (
                f"Dạ trước khi peel {cust_addr} chỉ cần ngưng treatment mạnh (retinol, AHA/BHA, tẩy tế bào chết) tầm 3–5 ngày cho da dịu, hôm đi làm để mặt sạch bình thường là được nha. {cust_addr.capitalize()} định ngày nào ghé để {brand_self} {sales_profile['closing_cta']} cho mình ạ?"
            )
        elif any(k in low for k in ("bong", "nghỉ làm", "sưng", "rát", "đau")):
            draft = (
                f"Dạ bên {brand_self} làm quy trình dịu nhẹ ({sales_profile['trust_anchor']}), không bong tróc mảng lớn nên {cust_addr} đi làm sinh hoạt bình thường ngay hôm sau nha. Da mình đang bị mụn ẩn hay thâm để {brand_self} báo đúng liệu trình ạ?"
            )
        else:
            draft = (
                f"Dạ quy trình bên {brand_self} làm nhẹ êm ({sales_profile['trust_anchor']}) nha {cust_addr}. Mình tiện ghé khung nào để {brand_self} {sales_profile['closing_cta']} cho mình yên tâm nhất ạ?"
            )
        meta = FLOW_META_BY_ID["FLOW_CLINIC_PROCEDURE"]
        return {
            "flow_id": meta["id"],
            "flow_label": meta["label"],
            "auto_mode": meta["auto_mode"],
            "escalation_reason": "",
            "suggested_staff_reply": _sanitize_brand_voice_reply(draft, brand_self=brand_self, cust_addr=cust_addr),
            "flow_quick_replies": [
                {"title": "Đặt lịch soi da hôm nay", "payload": "FLOW_BOOK_TODAY"},
                {"title": "Xem bảng giá gói", "payload": "FLOW_ASK_PRICE"},
            ],
        }

    # 5. Pricing & Objection handling (never cold-dump ceiling prices alone)
    if bool(conv.get("asked_price")) or any(k in low for k in ("giá", "bao nhiêu", "bnhiu", "bn", "chi phí", "combo")):
        tp = knowledge.get("tone_profile") or {}
        anchors = list(tp.get("top_price_anchors") or [])
        if model_kind == "SPA_MESSAGING" and pid == "khai-hoan-skincare":
            draft = (
                f"Dạ bên {brand_self} có các gói từ cơ bản đến chuyên sâu: lấy nhân mụn chuẩn y khoa 300k, combo mụn + peel không bong 550k–700k ({sales_profile['trust_anchor']}) nha {cust_addr}. "
                f"Da mình đang muốn lấy mụn hay peel thâm để {brand_self} giữ lịch {sales_profile['closing_cta']} ạ?"
            )
        elif anchors:
            sample = " / ".join(anchors[:3])
            draft = f"Dạ bên {brand_self} có mức giá {sample} ({sales_profile['trust_anchor']}) nha {cust_addr}. {cust_addr.capitalize()} cho {brand_self} biết thêm nhu cầu để tư vấn gói nhẹ chi phí nhất ạ!"
        else:
            draft = f"Dạ giá tùy tình trạng thực tế nha {cust_addr}, mời mình {sales_profile['closing_cta']} ({sales_profile['trust_anchor']}) để {brand_self} báo gói vừa túi tiền nhất ạ!"
        meta = FLOW_META_BY_ID["FLOW_PRICE_OBJECTION"]
        return {
            "flow_id": meta["id"],
            "flow_label": meta["label"],
            "auto_mode": meta["auto_mode"],
            "escalation_reason": "",
            "suggested_staff_reply": _sanitize_brand_voice_reply(draft, brand_self=brand_self, cust_addr=cust_addr),
            "flow_quick_replies": [
                {"title": "Mình muốn trị mụn", "payload": "FLOW_ACNE"},
                {"title": "Mình muốn peel sáng da", "payload": "FLOW_PEEL"},
                {"title": "Đặt lịch soi da ngay", "payload": "FLOW_BOOK"},
            ],
        }

    # 6. Ad Creative / Discovery Greeting Flow
    if isinstance(ad_rule, dict) and ad_rule.get("greeting_text"):
        draft = str(ad_rule["greeting_text"])
        qrs = list(ad_rule.get("quick_replies") or [])
    else:
        topics = _detect_topic_labels(last_cust)
        primary = topics[0] if topics else "general"
        if primary == "hair_removal":
            draft = f"Dạ chào {cust_addr}, gói triệt lông bên {brand_self} có bảo hành 2 năm trong phòng riêng kín đáo nha. Không biết mình đang quan tâm triệt vùng nào để {brand_self} báo giá ưu đãi Tết ạ?"
        else:
            draft = f"Dạ chào {cust_addr}, mình đang quan tâm {sales_profile['discovery_focus']} để {brand_self} tư vấn đúng gói nhẹ chi phí nhất nha?"
        qrs = []

    meta = FLOW_META_BY_ID["FLOW_AD_DISCOVERY"]
    return {
        "flow_id": meta["id"],
        "flow_label": meta["label"],
        "auto_mode": meta["auto_mode"],
        "escalation_reason": "",
        "suggested_staff_reply": _sanitize_brand_voice_reply(draft, brand_self=brand_self, cust_addr=cust_addr),
        "flow_quick_replies": qrs,
    }


def summarize_flow_breakdown(conversations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Aggregate conversation counts, pending replies, and bookings across all 6 messaging flows."""
    acc: dict[str, dict[str, Any]] = {
        f["id"]: {
            "flow_id": f["id"],
            "flow_label": f["label"],
            "auto_mode": f["auto_mode"],
            "priority": f["priority"],
            "count": 0,
            "needs_reply_count": 0,
            "booked_count": 0,
            "deep_count": 0,
            "drop_count": 0,
        }
        for f in FLOW_DEFINITIONS
    }
    for c in conversations or []:
        if not isinstance(c, dict):
            continue
        fid = str(c.get("flow_id") or "FLOW_AD_DISCOVERY")
        if fid not in acc:
            fid = "FLOW_AD_DISCOVERY"
        slot = acc[fid]
        slot["count"] += 1
        if c.get("needs_reply"):
            slot["needs_reply_count"] += 1
        st = str(c.get("quality_stage") or "")
        if st == "BOOKED_OR_PHONE":
            slot["booked_count"] += 1
        elif st == "DEEP_ENGAGED":
            slot["deep_count"] += 1
        elif st == "PRICE_ONLY_OR_DROP":
            slot["drop_count"] += 1

    rows = [v for v in acc.values() if v["count"] > 0]
    rows.sort(key=lambda r: (-r["needs_reply_count"], r["priority"], -r["count"]))
    return rows
