"""Real Messenger Inbox Sync, Honest Ad Attribution & Conversation Outcome Analysis.

Truthfulness rules:
- Layer 1 (Meta Insights depth metrics per Ad): 100% deterministic from Meta Graph API
  (welcome views -> started -> first_reply -> replied_7d -> depth_2 -> depth_3 -> block -> meta_lead).
- Layer 2 (Page Conversations -> Ad Attribution):
  1. `WEBHOOK` / `MANUAL`: 100% verified from Messenger referral.ad_id or operator confirmation.
  2. `CONTENT_MATCH`: Explicitly labeled suggestion based on opening topic vs Ad/Creative copy on that Page.
  3. `UNATTRIBUTED`: Never guessed when customer message is generic (e.g. "Giá dịch vụ là bao nhiêu?").
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ads_core.ai_activity_service import DEFAULT_AI_ACTIVITY_PATH, record_ai_activity
from ads_core.cockpit_service import (
    DEFAULT_PROJECTS_PATH,
    _extract_action_count,
    _to_vnd_approx,
    get_cockpit_analytics,
    list_meta_projects,
)
from ads_core.inbox_shard_store import (
    DEFAULT_INBOX_STORE_PATH,
    get_active_page_ids_needing_reply,
    read_inbox_view,
    read_single_conversation,
    update_single_conversation,
    upsert_page_conversations,
)
from ads_core.meta_service import MetaApiError, MetaClient, MetaConfig, MetaValidationError
from ads_core.project_router import (
    DEFAULT_SYNC_CURSOR_PATH,
    build_routing_table,
    fetch_all_managed_pages,
    resolve_page_route,
    select_round_robin_page_batch,
)

DEFAULT_ATTRIBUTION_MAP_PATH = Path(__file__).resolve().parent.parent / ".web_state" / "messenger_attributions.json"
DEFAULT_MESSENGER_SCRIPTS_PATH = Path(__file__).resolve().parent.parent / ".web_state" / "messenger_scripts.json"
_INBOX_LOCK = threading.RLock()
_ATTR_LOCK = threading.RLock()
_SCRIPTS_LOCK = threading.RLock()


def _prune_time_ledger(ledger: dict[str, Any], now_dt: datetime, *, max_age_hours: float = 72.0) -> dict[str, str]:
    cutoff = now_dt - timedelta(hours=max_age_hours)
    cleaned: dict[str, str] = {}
    for k, v in (ledger or {}).items():
        ts_str = str(v or "").strip()
        if not ts_str:
            continue
        try:
            dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            if dt >= cutoff:
                cleaned[str(k)] = ts_str
        except ValueError:
            cleaned[str(k)] = ts_str
    return cleaned

_VN_PHONE_RE = re.compile(r"(?<!\d)(?:\+?84|0)(?:3|5|7|8|9)(?:[\s.\-]*\d){8}(?!\d)")

_GENERIC_OPENERS = {
    "bắt đầu",
    "bat dau",
    "giá dịch vụ chăm sóc da là bao nhiêu?",
    "gia dich vu cham soc da la bao nhieu?",
    "xin chào",
    "chào shop",
    "hello",
    "hi",
    "ad ơi",
    "shop ơi",
    "tư vấn giúp mình",
    "tư vấn giúp em",
}

_BOOKING_PHRASES = (
    "đặt lịch",
    "dat lich",
    "hẹn",
    "hen lich",
    "ghé tiệm",
    "qua tiệm",
    "qua spa",
    "làm luôn",
    "chốt",
    "chuyển khoản",
    "đặt cọc",
    "cọc",
    "mai qua",
    "chiều qua",
    "sáng qua",
    "tối qua",
    "giữ lịch",
    "book",
    "em qua",
    "em ghé",
    "ghé mua",
    "qua lấy",
)

_BOOKING_TIME_RE = re.compile(
    r"(?:đặt|dat|qua|ghé|ghe|tới|toi)\s+(?:\d{1,2}\s*(?:h|giờ|:)|mai|ngày mai|chiều|chieu|sáng|sang|trưa|trua|tối|toi)",
    re.IGNORECASE,
)

_PRICE_PHRASES = (
    "giá",
    "bao nhiêu",
    "bn",
    "chi phí",
    "nhiêu tiền",
    "khuyến mãi",
    "ưu đãi",
)

_SPAM_KEYWORDS = (
    "tuyển ctv",
    "tuyển cộng tác",
    "tuyển dụng",
    "tuyển ktv",
    "tuyển kỹ thuật viên",
    "tuyển nhân viên",
    "còn tuyển",
    "xin việc",
    "ứng tuyển",
    "học việc",
    "cộng tác viên",
    "cho vay",
    "vay tiền",
    "giải ngân",
    "tài xỉu",
    "nổ hũ",
    "xổ số",
    "lô đề",
    "cá cược",
    "sim số đẹp",
    "bán sim",
    "chạy ads",
    "tăng like",
    "tăng follow",
    "dịch vụ seo",
    "kéo mem",
    "seeding",
    "kiếm tiền online",
    "thu nhập thụ động",
    "chứng khoán",
    "nhầm máy",
    "nhầm số",
    "lộn số",
    "đừng nhắn nữa",
    "đừng làm phiền",
    "lừa đảo",
    "bán bảo hiểm",
    "bảo hiểm nhân thọ",
)

_URL_RE = re.compile(r"(?:https?://|bit\.ly/|t\.me/|zalo\.me/|tinyurl\.com/)", re.IGNORECASE)
_ALNUM_VI_RE = re.compile(r"[0-9a-zA-ZÀ-ỹ]+")

_TOPIC_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("peel_no_peel", ("peel", "bong tróc", "không bong", "nghỉ làm", "nghi lam", "tảo", "550", "700")),
    ("detox_co2", ("detox co2", "detox co₂", "detox mặt", "detox mat", "co2")),
    ("hidden_acne", ("mụn ẩn", "mun an", "bít tắc", "bit tac", "đẩy mụn", "nặn mụn", "nan mun", "lấy nhân mụn", "lay nhan mun")),
    ("meso_needle_free", ("meso", "0 kim", "không kim", "tráo tinh chất", "tinh chất", "căng bóng", "4 buổi")),
    ("hair_removal", ("triệt lông", "triet long", "diode", "nách", "bikini")),
    ("recovery_clinic", ("phục hồi", "phuc hoi", "nhà thuốc", "chuẩn y khoa", "nhẹ nhàng", "nhạy cảm")),
    ("fashion_lyia", ("váy", "đầm", "áo thun", "áo sơ mi", "áo kiểu", "áo khoác", "chân váy", "size", "quần", "lyia", "set đồ")),
]

_STOP_TOKENS = {"the", "and", "cho", "cua", "voi", "lam", "duoc", "khong", "bao", "nhieu", "khai", "hoan", "phan", "thiet", "t2", "t3", "t1", "test", "reel", "reels"}


def get_webhook_verify_token() -> str:
    return str(os.environ.get("META_WEBHOOK_VERIFY_TOKEN") or "khaihoan_webhook_verify").strip()


def _read_json_dict(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}


def _write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _mask_phone(raw_phone: str) -> str:
    digits = re.sub(r"\D", "", raw_phone or "")
    if len(digits) < 7:
        return "***"
    return f"{digits[:4]}***{digits[-3:]}"


_ORDER_CONFIRM_RE = re.compile(
    r"(?:đơn\s+của|chốt\s+đơn|cảm\s+ơn\s+(?:e|em|bạn|chị|c|b)\s+đã\s+mua)",
    re.IGNORECASE,
)
_ORDER_PAID_OR_LABELED_RE = re.compile(
    r"(?:order\s+status\s+marked\s+as\s+ordered|m\s+nhận\s+được\s+rồi|đã\s+nhận\s+(?:được\s+)?ck|chốt\s+đơn|đơn\s+của|mai\s+c\s+gửi|đơn\s+đang\s+giao)",
    re.IGNORECASE,
)
_ORDER_CANCELLED_RE = re.compile(
    r"(?:mẫu\s+này\s+hết\s+rồi|hết\s+hàng|hủy\s+đơn|huỷ\s+đơn)",
    re.IGNORECASE,
)
_ORDER_TOTAL_RE = re.compile(
    r"(?<!đơn\s)(?:tổng\s*(?:cộng|bill|đơn)?\s*[:=]?\s*)(\d+(?:[.,]\d+)?)\s*(k|tr|triệu|trieu|000đ|000d|đ)\b",
    re.IGNORECASE,
)
_ORDER_SINGLE_AMOUNT_RE = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*(k|tr|triệu|trieu)\b",
    re.IGNORECASE,
)


def _parse_vnd_amount(num_raw: str, unit_raw: str) -> int:
    s = str(num_raw or "").strip()
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", s):
        s = re.sub(r"[.,]", "", s)
    else:
        s = s.replace(",", ".")
    try:
        val = float(s)
    except ValueError:
        return 0
    unit = str(unit_raw or "").lower()
    if unit in {"tr", "triệu", "trieu"}:
        return int(round(val * 1_000_000))
    if unit in {"k", "000đ", "000d"}:
        return int(round(val * 1_000))
    return int(round(val))


def _extract_confirmed_order_vnd(messages: list[dict[str, Any]], *, page_id: str) -> int:
    explicit_page_vnd = 0
    thread_total_vnd = 0
    confirmed = False
    cancelled = False

    for m in messages:
        role = str(m.get("sender_role") or "")
        if not role:
            from_id = str((m.get("from") or {}).get("id") or "")
            role = "page" if from_id == str(page_id) else "customer"
        txt = str(m.get("text") or m.get("message") or "").strip()
        if not txt:
            continue
        low = txt.lower()
        if "đơn trên " not in low and "freeship" not in low:
            m_tot = list(_ORDER_TOTAL_RE.finditer(txt))
            if m_tot:
                last_m = m_tot[-1]
                thread_total_vnd = _parse_vnd_amount(last_m.group(1), last_m.group(2))
        elif "tổng " in low and _ORDER_CONFIRM_RE.search(txt):
            m_tot = list(_ORDER_TOTAL_RE.finditer(txt))
            if m_tot:
                last_m = m_tot[-1]
                thread_total_vnd = _parse_vnd_amount(last_m.group(1), last_m.group(2))

        if role != "page":
            continue
        if _ORDER_CANCELLED_RE.search(txt):
            cancelled = True
            explicit_page_vnd = 0
            continue
        if _ORDER_PAID_OR_LABELED_RE.search(txt):
            confirmed = True
            cancelled = False
        if _ORDER_CONFIRM_RE.search(txt):
            m_tot = list(_ORDER_TOTAL_RE.finditer(txt))
            if m_tot:
                last_m = m_tot[-1]
                explicit_page_vnd = _parse_vnd_amount(last_m.group(1), last_m.group(2))
            else:
                m_one = list(_ORDER_SINGLE_AMOUNT_RE.finditer(txt))
                if len(m_one) == 1:
                    explicit_page_vnd = _parse_vnd_amount(m_one[0].group(1), m_one[0].group(2))

    if cancelled:
        return 0
    if explicit_page_vnd > 0:
        return explicit_page_vnd
    if confirmed and thread_total_vnd > 0:
        return thread_total_vnd
    return 0


def _is_automated_meta_greeting(text: str) -> bool:
    """Detect built-in Meta automated greeting lines so they do not mask customer price/service questions."""
    low = " ".join(str(text or "").strip().lower().split())
    if not low:
        return False
    return (
        "replied to your automated welcome message" in low
        or "chúng tôi có thể giúp gì cho bạn?" in low
        or "bạn có thắc mắc nào cần trao đổi thêm với chúng tôi không?" in low
    )


def _classify_conversation_quality(
    messages: list[dict[str, Any]],
    *,
    page_id: str,
    manual_outcome: str = "",
) -> dict[str, Any]:
    ordered = sorted(messages, key=lambda m: str(m.get("created_time") or ""))
    cust_texts: list[str] = []
    all_texts: list[str] = []
    phones_found: list[str] = []
    cust_turns = 0
    page_turns = 0
    last_sender = ""

    for m in ordered:
        text = str(m.get("text") or m.get("message") or "").strip()
        role = str(m.get("sender_role") or "")
        if not role:
            from_id = str((m.get("from") or {}).get("id") or "")
            role = "page" if from_id == str(page_id) else "customer"
        if role == "customer":
            cust_turns += 1
            if text:
                cust_texts.append(text)
            for match in _VN_PHONE_RE.findall(text):
                phones_found.append(match)
        else:
            if _is_automated_meta_greeting(text):
                continue
            page_turns += 1
            # Do not count Page footer phone numbers as customer phones, but check booking confirmation text
        if text:
            all_texts.append(text.lower())
        last_sender = role

    joined_cust = " ".join(t.lower() for t in cust_texts)
    joined_all = " ".join(all_texts)
    has_phone = len(phones_found) > 0
    detected_order_vnd = _extract_confirmed_order_vnd(ordered, page_id=page_id)
    has_booking_signal = (
        any(p in joined_cust for p in _BOOKING_PHRASES)
        or bool(_BOOKING_TIME_RE.search(joined_cust))
        or detected_order_vnd > 0
        or (cust_turns >= 2 and any(p in joined_all for p in ("hẹn bạn", "hẹn chị", "lịch hẹn", "đặt lịch", "chốt đơn")))
    )
    asked_price = any(p in joined_cust for p in _PRICE_PHRASES)
    has_service_topic = bool(_extract_topic_tags(joined_cust))
    last_cust_text = cust_texts[-1] if cust_texts else ""
    needs_reply = (
        last_sender == "customer"
        and cust_turns > 0
        and not (page_turns >= 1 and _is_closing_ack_message(last_cust_text))
    )

    alnum_tokens = _ALNUM_VI_RE.findall(joined_cust)
    joined_alnum = "".join(alnum_tokens)
    spam_hits = [kw for kw in _SPAM_KEYWORDS if kw in joined_cust]
    has_spam_url = bool(_URL_RE.search(joined_cust)) and not has_service_topic
    is_gibberish_only = (
        cust_turns >= 1
        and cust_turns <= 2
        and not has_phone
        and not has_booking_signal
        and not asked_price
        and not has_service_topic
        and (
            (len(cust_texts) > 0 and len(joined_alnum) <= 2)
            or (len(cust_texts) == 0 and page_turns == 0)
            or (len(alnum_tokens) == 1 and len(joined_alnum) <= 3 and joined_alnum not in {"hi", "alo", "ib"})
        )
    )
    auto_spam_reason = ""
    if spam_hits:
        auto_spam_reason = f"Chứa từ khóa rác/quảng cáo dạo: '{spam_hits[0]}'"
    elif has_spam_url:
        auto_spam_reason = "Gửi link ngoài không liên quan dịch vụ"
    elif is_gibberish_only:
        auto_spam_reason = "Nhắn rỗng / icon / ký tự ngắn vô nghĩa không có nhu cầu"

    ov = str(manual_outcome or "").strip().upper()
    potential_reason = ""
    spam_reason = ""

    if ov in {"BOOKED", "CONVERTED", "BOOKED_OR_PHONE"}:
        stage = "BOOKED_OR_PHONE"
        stage_label = "Đã chốt / Đặt lịch"
        lead_tier = "POTENTIAL"
        potential_reason = "Đã xác nhận chốt lịch / SĐT"
    elif ov in {"JUNK", "SPAM", "UNQUALIFIED"}:
        stage = "JUNK"
        stage_label = "Tin rác / Chặn User"
        lead_tier = "JUNK"
        spam_reason = auto_spam_reason or "Đánh dấu thủ công là tin rác / spam"
    elif ov == "DEEP_ENGAGED":
        stage = "DEEP_ENGAGED"
        stage_label = "Tư vấn sâu"
        lead_tier = "POTENTIAL"
        potential_reason = "Đánh dấu khách tiềm năng tư vấn sâu"
    elif ov == "PRICE_ONLY_OR_DROP":
        stage = "PRICE_ONLY_OR_DROP"
        stage_label = "Chỉ hỏi giá / Không chốt"
        lead_tier = "NURTURE"
    elif auto_spam_reason and ov != "NOT_JUNK":
        stage = "JUNK"
        stage_label = "Tin rác / Chặn User"
        lead_tier = "JUNK"
        spam_reason = auto_spam_reason
    elif has_phone or (has_booking_signal and cust_turns >= 2):
        stage = "BOOKED_OR_PHONE"
        stage_label = "Có SĐT / Hẹn lịch"
        lead_tier = "POTENTIAL"
        potential_reason = (
            f"Để lại SĐT ({_mask_phone(phones_found[0])})" if has_phone else f"Hẹn lịch qua {cust_turns} lượt chat"
        )
    elif cust_turns >= 2 and (cust_turns + page_turns) >= 4:
        stage = "DEEP_ENGAGED"
        stage_label = "Tư vấn sâu"
        lead_tier = "POTENTIAL"
        potential_reason = f"Tư vấn sâu {cust_turns} lượt khách / {page_turns} lượt Page"
    elif cust_turns <= 1:
        stage = "PRICE_ONLY_OR_DROP"
        stage_label = "Hỏi giá / Dừng sớm" if asked_price else "Mới nhắn 1 lượt"
        lead_tier = "NURTURE"
    else:
        stage = "DEEP_ENGAGED"
        stage_label = "Khách tiềm năng"
        lead_tier = "POTENTIAL"
        potential_reason = f"Tương tác {cust_turns} lượt về dịch vụ"

    return {
        "quality_stage": stage,
        "quality_label": stage_label,
        "lead_tier": lead_tier,
        "spam_reason": spam_reason,
        "potential_reason": potential_reason,
        "customer_turns": cust_turns,
        "page_turns": page_turns,
        "has_phone": has_phone,
        "phone_masked": _mask_phone(phones_found[0]) if phones_found else "",
        "has_booking_signal": has_booking_signal,
        "detected_order_vnd": detected_order_vnd,
        "asked_price": asked_price,
        "needs_reply": needs_reply,
        "opening_text": cust_texts[0] if cust_texts else "",
        "customer_summary_text": " · ".join(cust_texts[:3])[:260],
    }


def _extract_topic_tags(text: str) -> set[str]:
    low = str(text or "").lower()
    tags: set[str] = set()
    for tag, kws in _TOPIC_RULES:
        if any(k in low for k in kws):
            tags.add(tag)
    return tags


def _resolve_conversation_attribution(
    conv: dict[str, Any],
    *,
    ads_catalog: list[dict[str, Any]],
    attributions: dict[str, Any],
) -> dict[str, Any]:
    conv_id = str(conv.get("conv_id") or "")
    page_id = str(conv.get("page_id") or "")
    psid = str(conv.get("psid") or "")
    ads_by_id = {str(a.get("ad_id") or ""): a for a in ads_catalog if a.get("ad_id")}

    # 1. Exact Manual override or Live Webhook referral (100% verified)
    for key in (f"conv:{conv_id}", f"{page_id}:{psid}"):
        rec = attributions.get(key)
        if isinstance(rec, dict) and rec.get("ad_id"):
            aid = str(rec["ad_id"])
            ad_meta = ads_by_id.get(aid) or {}
            src = str(rec.get("source") or "MANUAL").upper()
            return {
                "source": src,
                "source_label": "Xác thực Webhook 100%" if src == "WEBHOOK" else "Đã xác nhận tay 100%",
                "confidence": 100,
                "ad_id": aid,
                "ad_name": ad_meta.get("ad_name") or rec.get("ad_name") or f"Ad {aid}",
                "adset_id": ad_meta.get("adset_id") or rec.get("adset_id") or "",
                "adset_name": ad_meta.get("adset_name") or rec.get("adset_name") or "",
                "campaign_id": ad_meta.get("campaign_id") or rec.get("campaign_id") or "",
                "campaign_name": ad_meta.get("campaign_name") or rec.get("campaign_name") or "",
                "reason": rec.get("reason") or ("Meta Webhook referral.ad_id" if src == "WEBHOOK" else "Người vận hành xác nhận nguồn Ads."),
            }

    # 2. Honest content & topic matching ONLY when customer message carries specific topic signals
    cust_text = str(conv.get("customer_summary_text") or conv.get("opening_text") or "").strip()
    low_cust = cust_text.lower()
    if not cust_text or low_cust in _GENERIC_OPENERS:
        return {
            "source": "UNATTRIBUTED",
            "source_label": "Chưa rõ bài (Câu mở chung)",
            "confidence": 0,
            "ad_id": "",
            "ad_name": "",
            "adset_id": "",
            "adset_name": "",
            "campaign_id": "",
            "campaign_name": "",
            "reason": "Khách nhắn câu mặc định/chung nên chưa phân biệt được bài Ads nếu chưa gắn Webhook.",
        }

    cust_topics = _extract_topic_tags(low_cust)
    # Candidate ads on this page that actually delivered spend or messages
    page_ads = [
        a for a in ads_catalog
        if (not a.get("page_id") or str(a.get("page_id")) == page_id)
        and (float(a.get("spend") or 0) > 0 or int(a.get("messages") or 0) > 0)
        and str(a.get("purpose_tag") or "") != "T1_VIDEO"
    ]
    if not page_ads or not cust_topics:
        return {
            "source": "UNATTRIBUTED",
            "source_label": "Chưa gắn nguồn Ads",
            "confidence": 0,
            "ad_id": "",
            "ad_name": "",
            "adset_id": "",
            "adset_name": "",
            "campaign_id": "",
            "campaign_name": "",
            "reason": "Không đủ từ khóa chủ đề để suy luận chắc chắn bài Ads nguồn.",
        }

    scored: list[tuple[float, dict[str, Any], str]] = []
    for ad in page_ads:
        ad_blob = f"{ad.get('ad_name', '')} {ad.get('adset_name', '')} {ad.get('campaign_name', '')}".lower()
        ad_topics = _extract_topic_tags(ad_blob)
        overlap = cust_topics & ad_topics
        if not overlap:
            continue
        score = float(len(overlap)) * 30.0
        # Exact multi-word service cues
        if "detox_co2" in overlap:
            score += 25.0
        if "không bong" in low_cust and "không bong" in ad_blob and (int(ad.get("messages") or 0) > 0 or "550" in low_cust or "700" in low_cust):
            score += 20.0
        if "sợ peel" in low_cust or "nghỉ làm" in low_cust:
            if "sợ peel" in ad_blob or "nghỉ làm" in ad_blob:
                score += 20.0
        if "550" in low_cust or "700" in low_cust:
            if "550" in ad_blob or "700" in ad_blob:
                score += 25.0
        # Ground suggestion against actual Meta Insights messaging delivery (prefer ads with real started chats)
        msg_cnt = int(ad.get("messages") or 0)
        if msg_cnt > 0:
            score += 22.0 + min(12.0, float(msg_cnt) * 0.75)
        if ad.get("status") == "ACTIVE":
            score += 5.0
        scored.append((score, ad, ", ".join(sorted(overlap))))

    if not scored:
        return {
            "source": "UNATTRIBUTED",
            "source_label": "Chưa gắn nguồn Ads",
            "confidence": 0,
            "ad_id": "",
            "ad_name": "",
            "adset_id": "",
            "adset_name": "",
            "campaign_id": "",
            "campaign_name": "",
            "reason": "Chủ đề tin nhắn chưa khớp bài Ads Messenger nào đang ghi nhận chi tiêu.",
        }

    scored.sort(key=lambda x: (-x[0], -int(x[1].get("messages") or 0), -float(x[1].get("spend") or 0)))
    best_score, best_ad, matched_topics = scored[0]
    ambiguous = len(scored) > 1 and abs(best_score - scored[1][0]) < 8.0 and scored[1][1].get("campaign_id") == best_ad.get("campaign_id")
    conf = min(85, max(55, int(round(best_score)))) if not ambiguous else 50
    note = f"Gợi ý theo chủ đề ({matched_topics})" + (
        f" — có thể trùng với '{scored[1][1].get('ad_name')}'" if ambiguous else ""
    )
    return {
        "source": "CONTENT_MATCH",
        "source_label": f"Gợi ý nội dung ({conf}%)",
        "confidence": conf,
        "ad_id": str(best_ad.get("ad_id") or ""),
        "ad_name": str(best_ad.get("ad_name") or ""),
        "adset_id": str(best_ad.get("adset_id") or ""),
        "adset_name": str(best_ad.get("adset_name") or ""),
        "campaign_id": str(best_ad.get("campaign_id") or ""),
        "campaign_name": str(best_ad.get("campaign_name") or ""),
        "reason": note,
    }


def _parse_iso_dt(ts: str) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def record_messenger_webhook_payload(
    payload: dict[str, Any],
    *,
    attribution_path: Path = DEFAULT_ATTRIBUTION_MAP_PATH,
    store_path: Path = DEFAULT_INBOX_STORE_PATH,
    activity_store: Path = DEFAULT_AI_ACTIVITY_PATH,
) -> dict[str, Any]:
    """Ingest real-time Meta Messenger Webhook events (`referral.ad_id`) for 100% Ad Attribution."""
    if not isinstance(payload, dict):
        raise MetaValidationError("Payload webhook không hợp lệ.")
    entries = payload.get("entry") or []
    recorded: list[dict[str, Any]] = []
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")

    with _ATTR_LOCK:
        attr_doc = _read_json_dict(attribution_path)
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            page_id = str(entry.get("id") or "").strip()
            for ev in (entry.get("messaging") or []):
                if not isinstance(ev, dict):
                    continue
                sender_id = str(((ev.get("sender") or {}).get("id") or "")).strip()
                if not sender_id or sender_id == page_id:
                    continue
                referral = (
                    ev.get("referral")
                    or (ev.get("postback") or {}).get("referral")
                    or (ev.get("message") or {}).get("referral")
                    or {}
                )
                if not isinstance(referral, dict):
                    continue
                ad_id = str(referral.get("ad_id") or "").strip()
                if not ad_id:
                    continue
                key = f"{page_id}:{sender_id}" if page_id else sender_id
                rec = {
                    "key": key,
                    "page_id": page_id,
                    "psid": sender_id,
                    "ad_id": ad_id,
                    "ref": str(referral.get("ref") or ""),
                    "ad_source": str(referral.get("source") or "ADS"),
                    "source": "WEBHOOK",
                    "confidence": 100,
                    "reason": f"Meta Webhook referral.ad_id ({ad_id})",
                    "captured_at": now_iso,
                }
                attr_doc[key] = rec
                recorded.append(rec)
        if recorded:
            _write_json_atomic(attribution_path, attr_doc)

    if recorded:
        by_pg: dict[str, dict[str, dict[str, Any]]] = {}
        pages_recorded = {r["page_id"] for r in recorded if r.get("page_id")}
        scoped_doc = read_inbox_view(store_path, page_ids=pages_recorded or None)
        convs = scoped_doc.get("conversations") if isinstance(scoped_doc.get("conversations"), dict) else {}
        for r in recorded:
            for cid, c in convs.items():
                if str(c.get("page_id") or "") == r["page_id"] and str(c.get("psid") or "") == r["psid"]:
                    c_upd = dict(c)
                    c_upd["manual_ad_id"] = r["ad_id"]
                    c_upd["attribution_source"] = "WEBHOOK"
                    by_pg.setdefault(r["page_id"], {})[cid] = c_upd
        for pg_id, upd_map in by_pg.items():
            upsert_page_conversations(store_path, pg_id, upd_map)
        record_ai_activity(
            "messenger_webhook_referral",
            actor="Meta Webhook",
            access="write",
            status="OK",
            page_id=recorded[0]["page_id"],
            summary=f"Ghi nhận {len(recorded)} referral ad_id từ Messenger Webhook.",
            metadata={"recorded": recorded},
            store_path=activity_store,
        )
    return {"recorded_count": len(recorded), "recorded": recorded}


def sync_page_inbox_conversations(
    config: MetaConfig,
    *,
    page_id: str = "",
    limit: int = 30,
    ad_account_id: str = "",
    project_id: str = "",
    round_robin: bool = False,
    batch_size: int = 0,
    cursor_path: Path = DEFAULT_SYNC_CURSOR_PATH,
    client: MetaClient | None = None,
    store_path: Path = DEFAULT_INBOX_STORE_PATH,
    attribution_path: Path = DEFAULT_ATTRIBUTION_MAP_PATH,
    projects_path: Path = DEFAULT_PROJECTS_PATH,
    activity_store: Path = DEFAULT_AI_ACTIVITY_PATH,
) -> dict[str, Any]:
    """Pull real Messenger conversations from connected Page Access Tokens (cursor-paginated, sharded by Page)."""
    config.validate()
    api = client or MetaClient(config)
    req_limit = max(5, min(50, int(limit or 30)))

    try:
        raw_pages = fetch_all_managed_pages(
            api,
            fields="id,name,access_token,tasks",
            limit_per_page=100,
        )
    except MetaApiError as exc:
        raise MetaValidationError(f"Không đọc được danh sách Page từ Token Meta: {exc}") from exc

    projects = list_meta_projects(projects_path=projects_path)
    proj_obj = next((p for p in projects if p["project_id"] == project_id), None) if project_id and project_id != "ALL" else None

    target_pages: list[dict[str, Any]] = []
    req_pg = str(page_id or "").strip()
    for p in raw_pages:
        if not isinstance(p, dict) or not p.get("id"):
            continue
        pid = str(p["id"])
        if req_pg and req_pg != "ALL" and pid != req_pg:
            continue
        if not req_pg and proj_obj and proj_obj.get("page_ids") and pid not in proj_obj["page_ids"]:
            continue
        if p.get("access_token"):
            target_pages.append(p)

    if not target_pages and not req_pg:
        # Fallback to default config.page_id if present in me/accounts
        target_pages = [p for p in raw_pages if str(p.get("id") or "") == config.page_id and p.get("access_token")]

    if not target_pages:
        raise MetaValidationError("Không tìm thấy Page nào có Page Access Token (cần quyền pages_messaging) để đọc Inbox.")

    batch_meta: dict[str, Any] = {}
    if round_robin and not req_pg:
        effective_batch = batch_size or int(os.environ.get("KH_SYNC_BATCH_SIZE") or 15)
        target_pages, batch_meta = select_round_robin_page_batch(
            target_pages,
            batch_size=effective_batch,
            cursor_path=cursor_path,
        )

    analytics = get_cockpit_analytics(
        config,
        date_preset="last_14d",
        campaign_status="ALL",
        ad_account_id=ad_account_id or "ALL",
        project_id=project_id,
        projects_path=projects_path,
        client=api,
    )
    ads_catalog = analytics.get("ads") or []

    attributions = _read_json_dict(attribution_path)
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    synced_count = 0
    changed_count = 0
    errors: list[str] = []

    def _fetch_one_page(pg: dict[str, Any]) -> tuple[str, str, list[dict[str, Any]] | None, str]:
        pid = str(pg["id"])
        pname = str(pg.get("name") or pid)
        p_cfg = MetaConfig(
            access_token=str(pg["access_token"]),
            api_version=config.api_version,
            ad_account_id=config.ad_account_id,
            page_id=pid,
            adset_template_map={},
            default_adset_template_id="",
            allow_default_template=False,
            test_mode=False,
        )
        if client is not None and hasattr(client, "with_access_token"):
            p_api = client.with_access_token(str(pg["access_token"]))
        elif client is None or isinstance(client, MetaClient):
            p_api = MetaClient(p_cfg)
        else:
            p_api = client
        try:
            raw_convs = p_api.get(
                f"{pid}/conversations",
                platform="messenger",
                fields="id,link,updated_time,message_count,unread_count,snippet,participants,messages.limit(25){id,message,from,created_time}",
                limit=req_limit,
            ).get("data", [])
            return pid, pname, raw_convs, ""
        except MetaApiError as exc:
            return pid, pname, None, f"Page {pname}: {exc}"

    # Fetch Meta API OUTSIDE shard locks; bounded parallel threads for real network MetaClient
    if client is None and len(target_pages) >= 2:
        with ThreadPoolExecutor(max_workers=min(6, len(target_pages))) as pool:
            fetched_pages = list(pool.map(_fetch_one_page, target_pages))
    else:
        fetched_pages = [_fetch_one_page(pg) for pg in target_pages]

    for pid, pname, raw_convs, err_msg in fetched_pages:
        if err_msg or raw_convs is None:
            if err_msg:
                errors.append(err_msg)
            continue

        existing_doc = read_inbox_view(store_path, page_ids={pid})
        existing_convs = existing_doc.get("conversations") or {}
        page_updates: dict[str, dict[str, Any]] = {}

        for c in raw_convs:
            cid = str(c.get("id") or "").strip()
            if not cid:
                continue
            parts = (c.get("participants") or {}).get("data") or []
            cust = next((pt for pt in parts if str(pt.get("id") or "") != pid), {})
            psid = str(cust.get("id") or "")
            cname = str(cust.get("name") or "Khách Messenger")
            prev = existing_convs.get(cid) if isinstance(existing_convs.get(cid), dict) else {}
            prev_ch_by_id = {
                str(pm.get("id") or ""): str(pm.get("channel") or "")
                for pm in (prev.get("messages") or [])
                if isinstance(pm, dict) and pm.get("id") and pm.get("channel")
            }
            raw_msgs = (c.get("messages") or {}).get("data") or []
            msgs_clean = []
            for m in sorted(raw_msgs, key=lambda x: str(x.get("created_time") or "")):
                mid_str = str(m.get("id") or "")
                msg_item = {
                    "id": mid_str,
                    "sender_role": "page" if str((m.get("from") or {}).get("id") or "") == pid else "customer",
                    "sender_name": str((m.get("from") or {}).get("name") or ""),
                    "text": str(m.get("message") or ""),
                    "created_time": str(m.get("created_time") or ""),
                }
                if mid_str and prev_ch_by_id.get(mid_str):
                    msg_item["channel"] = prev_ch_by_id[mid_str]
                msgs_clean.append(msg_item)
            manual_outcome = str(prev.get("manual_outcome") or "")
            revenue_vnd = int(prev.get("revenue_vnd") or 0)
            notes = str(prev.get("notes") or "")
            capi_events = list(prev.get("capi_events") or [])

            qual = _classify_conversation_quality(msgs_clean, page_id=pid, manual_outcome=manual_outcome)
            started_time = msgs_clean[0]["created_time"] if msgs_clean else str(c.get("updated_time") or "")
            conv_entry = {
                "conv_id": cid,
                "page_id": pid,
                "page_name": pname,
                "psid": psid,
                "customer_name": cname,
                "link": f"https://www.facebook.com{c.get('link')}" if str(c.get("link") or "").startswith("/") else str(c.get("link") or ""),
                "updated_time": str(c.get("updated_time") or ""),
                "started_time": started_time,
                "message_count": int(c.get("message_count") or len(msgs_clean)),
                "unread_count": int(c.get("unread_count") or 0),
                "snippet": str(c.get("snippet") or ""),
                "messages": msgs_clean,
                "manual_outcome": manual_outcome,
                "revenue_vnd": revenue_vnd,
                "notes": notes,
                "capi_events": capi_events,
                **qual,
            }
            conv_entry["attribution"] = _resolve_conversation_attribution(
                conv_entry,
                ads_catalog=ads_catalog,
                attributions=attributions,
            )
            if (
                not prev
                or str(prev.get("updated_time") or "") != conv_entry["updated_time"]
                or len(prev.get("messages") or []) != len(msgs_clean)
            ):
                changed_count += 1
            page_updates[cid] = conv_entry
            synced_count += 1

        upsert_page_conversations(store_path, pid, page_updates, synced_at=now_iso)

    if changed_count > 0 or errors:
        record_ai_activity(
            "messenger_inbox_sync",
            actor="Operator UI",
            access="read",
            status="WARN" if errors else "OK",
            page_id=target_pages[0]["id"],
            summary=f"Đồng bộ {synced_count} hội thoại ({changed_count} mới/cập nhật) từ {len(target_pages)} Page.",
            metadata={"synced": synced_count, "changed": changed_count, "errors": errors, "batch": batch_meta},
            store_path=activity_store,
        )
    return {
        "synced_count": synced_count,
        "changed_count": changed_count,
        "pages_synced": [p["id"] for p in target_pages],
        "batch": batch_meta,
        "errors": errors,
        "last_synced_at": now_iso,
    }


def update_conversation_attribution_and_outcome(
    conv_id: str,
    payload: dict[str, Any],
    *,
    config: MetaConfig | None = None,
    client: MetaClient | None = None,
    store_path: Path = DEFAULT_INBOX_STORE_PATH,
    attribution_path: Path = DEFAULT_ATTRIBUTION_MAP_PATH,
    activity_store: Path = DEFAULT_AI_ACTIVITY_PATH,
) -> dict[str, Any]:
    """Allow operator to confirm exact source Ad and/or mark conversation outcome + revenue VNĐ."""
    cid = str(conv_id or "").strip()
    if not cid:
        raise MetaValidationError("Thiếu conv_id.")
    if not isinstance(payload, dict):
        raise MetaValidationError("Dữ liệu cập nhật hội thoại không hợp lệ.")

    ad_id = str(payload.get("ad_id") or "").strip()
    manual_outcome = str(payload.get("manual_outcome") or "").strip().upper()
    if manual_outcome and manual_outcome not in {"", "BOOKED", "CONVERTED", "BOOKED_OR_PHONE", "DEEP_ENGAGED", "PRICE_ONLY_OR_DROP", "JUNK"}:
        raise MetaValidationError("Trạng thái hiệu quả không hợp lệ.")
    try:
        revenue_vnd = max(0, int(round(float(payload.get("revenue_vnd") or 0))))
    except (TypeError, ValueError):
        revenue_vnd = 0
    notes = str(payload.get("notes") or "").strip()

    ad_lookup: dict[str, dict[str, Any]] = {}
    if ad_id and config is not None:
        try:
            an = get_cockpit_analytics(config, date_preset="last_30d", campaign_status="ALL", ad_account_id="ALL", client=client)
            ad_lookup = {str(a.get("ad_id") or ""): a for a in (an.get("ads") or [])}
        except MetaApiError:
            ad_lookup = {}

    def _mutate_outcome(conv: dict[str, Any]) -> dict[str, Any]:
        if "manual_outcome" in payload:
            conv["manual_outcome"] = manual_outcome
        if "revenue_vnd" in payload:
            conv["revenue_vnd"] = revenue_vnd
        if "notes" in payload:
            conv["notes"] = notes

        qual = _classify_conversation_quality(
            conv.get("messages") or [],
            page_id=str(conv.get("page_id") or ""),
            manual_outcome=str(conv.get("manual_outcome") or ""),
        )
        conv.update(qual)

        if "ad_id" in payload:
            with _ATTR_LOCK:
                attr_doc = _read_json_dict(attribution_path)
                page_id = str(conv.get("page_id") or "")
                psid = str(conv.get("psid") or "")
                if ad_id:
                    ad_meta = ad_lookup.get(ad_id) or {}
                    rec = {
                        "page_id": page_id,
                        "psid": psid,
                        "conv_id": cid,
                        "ad_id": ad_id,
                        "ad_name": ad_meta.get("ad_name") or str(payload.get("ad_name") or f"Ad {ad_id}"),
                        "adset_id": ad_meta.get("adset_id") or "",
                        "adset_name": ad_meta.get("adset_name") or "",
                        "campaign_id": ad_meta.get("campaign_id") or "",
                        "campaign_name": ad_meta.get("campaign_name") or "",
                        "source": "MANUAL",
                        "confidence": 100,
                        "reason": "Người vận hành xác nhận nguồn Ads.",
                        "captured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    }
                    attr_doc[f"conv:{cid}"] = rec
                    if page_id and psid:
                        attr_doc[f"{page_id}:{psid}"] = rec
                    conv["attribution"] = {
                        "source": "MANUAL",
                        "source_label": "Đã xác nhận tay 100%",
                        "confidence": 100,
                        "ad_id": rec["ad_id"],
                        "ad_name": rec["ad_name"],
                        "adset_id": rec["adset_id"],
                        "adset_name": rec["adset_name"],
                        "campaign_id": rec["campaign_id"],
                        "campaign_name": rec["campaign_name"],
                        "reason": rec["reason"],
                    }
                else:
                    attr_doc.pop(f"conv:{cid}", None)
                    if page_id and psid:
                        attr_doc.pop(f"{page_id}:{psid}", None)
                    conv["attribution"] = _resolve_conversation_attribution(
                        conv,
                        ads_catalog=list(ad_lookup.values()),
                        attributions=attr_doc,
                    )
                _write_json_atomic(attribution_path, attr_doc)
        return conv

    conv = update_single_conversation(store_path, cid, _mutate_outcome)
    if not isinstance(conv, dict):
        raise MetaValidationError("Không tìm thấy hội thoại trong kho đồng bộ.")

    record_ai_activity(
        "messenger_outcome_update",
        actor="Operator UI",
        access="write",
        status="OK",
        page_id=str(conv.get("page_id") or ""),
        summary=f"Cập nhật hội thoại '{conv.get('customer_name')}': {conv.get('quality_label')} · Doanh thu {conv.get('revenue_vnd', 0):,}đ.",
        metadata={"conv_id": cid, "ad_id": (conv.get("attribution") or {}).get("ad_id"), "revenue_vnd": conv.get("revenue_vnd", 0)},
        store_path=activity_store,
    )
    return {"conversation": conv}


def _normalize_vn_phone_for_capi(raw_phone: str) -> str:
    digits = re.sub(r"\D", "", raw_phone or "")
    if digits.startswith("0") and len(digits) >= 9:
        digits = "84" + digits[1:]
    return digits


_VALID_CAPI_EVENTS = {
    "purchase": "Purchase",
    "ordercreated": "OrderCreated",
    "schedule": "LeadSubmitted",
    "lead": "LeadSubmitted",
    "leadsubmitted": "LeadSubmitted",
    "completeregistration": "CompleteRegistration",
}


def send_messenger_conversion_event(
    conv_id: str,
    payload: dict[str, Any],
    *,
    config: MetaConfig,
    client: MetaClient | None = None,
    store_path: Path = DEFAULT_INBOX_STORE_PATH,
    activity_store: Path = DEFAULT_AI_ACTIVITY_PATH,
) -> dict[str, Any]:
    """Dispatch a real Meta Business Messaging CAPI event (Purchase/Schedule/Lead) linked to PSID + Page Dataset."""
    config.validate()
    cid = str(conv_id or "").strip()
    if not cid:
        raise MetaValidationError("Thiếu conv_id.")
    if not isinstance(payload, dict):
        raise MetaValidationError("Dữ liệu gửi CAPI không hợp lệ.")

    dataset_id = str(payload.get("dataset_id") or payload.get("pixel_id") or "").strip()
    if not dataset_id.isdigit():
        raise MetaValidationError("Cần chọn Dataset / Pixel (chỉ gồm chữ số) để bắn CAPI lên Meta.")

    raw_ev = str(payload.get("event_name") or "Purchase").strip()
    ev_key = re.sub(r"[^a-z]", "", raw_ev.lower())
    event_name = _VALID_CAPI_EVENTS.get(ev_key)
    if not event_name:
        raise MetaValidationError("Loại sự kiện CAPI phải là Purchase, Schedule, Lead hoặc CompleteRegistration.")

    try:
        value_vnd = max(0, int(round(float(payload.get("value_vnd") if payload.get("value_vnd") is not None else (payload.get("revenue_vnd") or 0)))))
    except (TypeError, ValueError):
        value_vnd = 0
    if event_name == "Purchase" and value_vnd <= 0:
        raise MetaValidationError("Sự kiện Purchase cần Doanh thu (VNĐ) > 0 để Meta tối ưu ROAS đúng.")

    test_event_code = str(payload.get("test_event_code") or "").strip()

    conv = read_single_conversation(store_path, cid)
    if not isinstance(conv, dict):
        raise MetaValidationError("Không tìm thấy hội thoại trong kho đồng bộ.")

    page_id = str(conv.get("page_id") or "").strip()
    psid = str(conv.get("psid") or "").strip()
    if not page_id or not psid:
        raise MetaValidationError("Hội thoại thiếu page_id hoặc PSID khách hàng để khớp với Meta Dataset.")

    user_data: dict[str, Any] = {
        "page_id": page_id,
        "page_scoped_user_id": psid,
    }
    phones: list[str] = []
    for m in conv.get("messages") or []:
        if m.get("sender_role") == "customer":
            for ph in _VN_PHONE_RE.findall(str(m.get("text") or "")):
                norm = _normalize_vn_phone_for_capi(ph)
                if norm and norm not in phones:
                    phones.append(norm)
    if phones:
        user_data["ph"] = [hashlib.sha256(p.encode("utf-8")).hexdigest() for p in phones[:2]]

    ad_name = str((conv.get("attribution") or {}).get("ad_name") or "").strip()
    ad_id = str((conv.get("attribution") or {}).get("ad_id") or "").strip()
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat(timespec="seconds")
    event_id = "kh_" + hashlib.sha256(f"{cid}|{dataset_id}|{event_name}|{value_vnd}".encode("utf-8")).hexdigest()[:20]

    custom_data: dict[str, Any] = {
        "currency": "VND",
        "value": value_vnd,
    }
    if ad_name:
        custom_data["content_name"] = ad_name[:120]
    if ad_id:
        custom_data["content_ids"] = [ad_id]

    event_obj: dict[str, Any] = {
        "event_name": event_name,
        "event_time": int(now_dt.timestamp()),
        "event_id": event_id,
        "action_source": "business_messaging",
        "messaging_channel": "messenger",
        "user_data": user_data,
        "custom_data": custom_data,
    }

    api = client or MetaClient(config)
    post_params: dict[str, Any] = {"data": [event_obj]}
    if test_event_code:
        post_params["test_event_code"] = test_event_code
    meta_resp = api.post(f"{dataset_id}/events", **post_params)

    receipt = {
        "dataset_id": dataset_id,
        "event_name": event_name,
        "value_vnd": value_vnd,
        "currency": "VND",
        "event_id": event_id,
        "events_received": int(meta_resp.get("events_received") or 0),
        "fbtrace_id": str(meta_resp.get("fbtrace_id") or ""),
        "test_event_code": test_event_code,
        "sent_at": now_iso,
    }

    def _append_capi_receipt(c_now: dict[str, Any]) -> dict[str, Any]:
        events_list = list(c_now.get("capi_events") or [])
        events_list.insert(0, receipt)
        c_now["capi_events"] = events_list[:20]
        if value_vnd > 0 and int(c_now.get("revenue_vnd") or 0) == 0:
            c_now["revenue_vnd"] = value_vnd
        if event_name in {"Purchase", "Schedule"} and not c_now.get("manual_outcome"):
            c_now["manual_outcome"] = "BOOKED"
            qual = _classify_conversation_quality(
                c_now.get("messages") or [],
                page_id=str(c_now.get("page_id") or ""),
                manual_outcome=c_now["manual_outcome"],
            )
            c_now.update(qual)
        return c_now

    conv = update_single_conversation(store_path, cid, _append_capi_receipt)
    if not isinstance(conv, dict):
        raise MetaValidationError("Hội thoại đã bị thay đổi trong lúc gửi CAPI.")

    record_ai_activity(
        "messenger_capi_event",
        actor="Operator UI",
        access="write",
        status="OK",
        page_id=str(conv.get("page_id") or ""),
        summary=f"Bắn Meta CAPI {event_name} ({value_vnd:,}đ) cho '{conv.get('customer_name')}' -> Dataset {dataset_id} (received={receipt['events_received']}).",
        metadata={"conv_id": cid, "dataset_id": dataset_id, "event_name": event_name, "value_vnd": value_vnd, "event_id": event_id},
        store_path=activity_store,
    )
    return {"conversation": conv, "receipt": receipt, "meta_response": meta_resp}


def get_messenger_attribution_report(
    config: MetaConfig,
    *,
    page_id: str = "",
    date_preset: str = "last_7d",
    ad_account_id: str = "",
    project_id: str = "",
    client: MetaClient | None = None,
    store_path: Path = DEFAULT_INBOX_STORE_PATH,
    attribution_path: Path = DEFAULT_ATTRIBUTION_MAP_PATH,
    projects_path: Path = DEFAULT_PROJECTS_PATH,
) -> dict[str, Any]:
    """Return combined Layer 1 (Meta Insights depth funnel) + Layer 2/3 (Real Inbox attribution & outcome report)."""
    config.validate()
    api = client or MetaClient(config)
    analytics = get_cockpit_analytics(
        config,
        date_preset=date_preset,
        campaign_status="ALL",
        ad_account_id=ad_account_id or "ALL",
        project_id=project_id,
        projects_path=projects_path,
        client=api,
    )
    ads_catalog = analytics.get("ads") or []
    projects = analytics.get("projects") or []
    proj_obj = next((p for p in projects if p["project_id"] == project_id), None) if project_id and project_id != "ALL" else None
    page_to_proj: dict[str, dict[str, str]] = {}
    for p in projects:
        pid_proj = str(p.get("project_id") or "")
        pname_proj = str(p.get("name") or p.get("project_name") or pid_proj)
        for pgid in (p.get("page_ids") or []):
            page_to_proj.setdefault(str(pgid), {"project_id": pid_proj, "project_name": pname_proj})
    ad_proj_by_id = {
        str(a.get("ad_id") or ""): {
            "project_id": str(a.get("project_id") or ""),
            "project_name": str(a.get("project_name") or ""),
        }
        for a in ads_catalog
        if a.get("ad_id")
    }

    req_pg = str(page_id or "").strip()
    allowed_pgs = set(proj_obj.get("page_ids") or []) if proj_obj else set()
    scoped_pages = {req_pg} if req_pg else (allowed_pgs or None)
    inbox_doc = read_inbox_view(store_path, page_ids=scoped_pages)
    attributions = _read_json_dict(attribution_path)
    raw_convs = list((inbox_doc.get("conversations") or {}).values())
    scripts_doc_live = _read_scripts_store(_resolve_scripts_path())
    from ads_core.messenger_flow_router import classify_conversation_flow
    from ads_core.messenger_knowledge_service import _resolve_knowledge_index_path
    kb_index_doc = _read_json_dict(_resolve_knowledge_index_path())

    now_dt = datetime.now(timezone.utc)
    filtered_convs: list[dict[str, Any]] = []
    for c in raw_convs:
        if not isinstance(c, dict):
            continue
        pid = str(c.get("page_id") or "")
        if req_pg and req_pg != "ALL" and pid != req_pg:
            continue
        if not req_pg and allowed_pgs and pid not in allowed_pgs:
            continue
        # Dynamically re-classify spam/potential + attribution against current catalog/webhook map
        c_copy = dict(c)
        qual = _classify_conversation_quality(
            c_copy.get("messages") or [],
            page_id=pid,
            manual_outcome=str(c_copy.get("manual_outcome") or ""),
        )
        c_copy.update(qual)
        attr = _resolve_conversation_attribution(c_copy, ads_catalog=ads_catalog, attributions=attributions)
        c_copy["attribution"] = attr
        matched_ad_proj = ad_proj_by_id.get(str(attr.get("ad_id") or "")) or {}
        pg_proj = page_to_proj.get(pid) or {}
        c_copy["project_id"] = matched_ad_proj.get("project_id") or pg_proj.get("project_id") or "unassigned"
        c_copy["project_name"] = matched_ad_proj.get("project_name") or pg_proj.get("project_name") or "Chưa gắn Dự án"
        wait_mins = 0
        if c_copy.get("needs_reply"):
            uts = str(c_copy.get("updated_time") or "")
            if uts:
                try:
                    udt = datetime.fromisoformat(uts.replace("Z", "+00:00"))
                    if udt.tzinfo is None:
                        udt = udt.replace(tzinfo=timezone.utc)
                    wait_mins = max(0, int((now_dt - udt).total_seconds() // 60))
                except ValueError:
                    wait_mins = 0
        c_copy["wait_minutes"] = wait_mins
        c_copy["needs_reply_sla_10m"] = bool(c_copy.get("needs_reply") and wait_mins >= 10)
        flow_info = classify_conversation_flow(
            c_copy,
            scripts_doc=scripts_doc_live,
            knowledge_index=kb_index_doc,
        )
        c_copy["flow_id"] = flow_info["flow_id"]
        c_copy["flow_label"] = flow_info["flow_label"]
        c_copy["flow_auto_mode"] = flow_info["auto_mode"]
        c_copy["suggested_staff_reply"] = flow_info["suggested_staff_reply"]
        c_copy["flow_quick_replies"] = flow_info["flow_quick_replies"]
        if not c_copy.get("escalation_reason") and flow_info.get("escalation_reason"):
            c_copy["escalation_reason"] = flow_info["escalation_reason"]
        filtered_convs.append(c_copy)

    filtered_convs.sort(key=lambda x: str(x.get("updated_time") or ""), reverse=True)

    # Roll up synced Inbox counts by ad_id
    inbox_by_ad: dict[str, dict[str, Any]] = {}
    for c in filtered_convs:
        attr = c.get("attribution") or {}
        aid = str(attr.get("ad_id") or "")
        if not aid:
            continue
        slot = inbox_by_ad.setdefault(aid, {
            "verified": 0,
            "suggested": 0,
            "booked_or_phone": 0,
            "deep_engaged": 0,
            "price_drop": 0,
            "junk": 0,
            "needs_reply": 0,
            "revenue_vnd": 0,
        })
        if attr.get("source") in {"WEBHOOK", "MANUAL"}:
            slot["verified"] += 1
        elif attr.get("source") == "CONTENT_MATCH":
            slot["suggested"] += 1
        st = c.get("quality_stage")
        if st == "BOOKED_OR_PHONE":
            slot["booked_or_phone"] += 1
        elif st == "DEEP_ENGAGED":
            slot["deep_engaged"] += 1
        elif st == "PRICE_ONLY_OR_DROP":
            slot["price_drop"] += 1
        elif st == "JUNK":
            slot["junk"] += 1
        if c.get("needs_reply"):
            slot["needs_reply"] += 1
        slot["revenue_vnd"] += int(c.get("revenue_vnd") or 0)

    # Layer 1 + Layer 2 per Ad (Messaging & Lead ads)
    ad_funnel_rows: list[dict[str, Any]] = []
    camp_acc: dict[str, dict[str, Any]] = {}
    for ad in ads_catalog:
        aid = str(ad.get("ad_id") or "")
        ib = inbox_by_ad.get(aid) or {}
        is_live_msg_ad = (
            str(ad.get("status") or "").upper() == "ACTIVE"
            and ad.get("purpose_tag") in {"T2_MESSAGES", "T3_RETARGET"}
        )
        has_msg_activity = (
            int(ad.get("messages") or 0) > 0
            or int(ad.get("msg_connections") or 0) > 0
            or int(ad.get("msg_replied_7d") or 0) > 0
            or int(ad.get("msg_welcome_views") or 0) > 0
            or is_live_msg_ad
            or bool(ib)
        )
        if not has_msg_activity:
            continue
        started = int(ad.get("messages") or 0)
        replied = int(ad.get("msg_replied_7d") or 0)
        d2 = int(ad.get("msg_depth_2") or 0)
        d3 = int(ad.get("msg_depth_3") or 0)
        blocks = int(ad.get("msg_blocks") or 0)
        leads = int(ad.get("leads") or 0)
        sp = float(ad.get("spend") or 0)
        sp_vnd = int(ad.get("spend_vnd") or _to_vnd_approx(sp, ad.get("currency", "USD")))
        ib_book = ib.get("booked_or_phone", 0)
        ib_deep = ib.get("deep_engaged", 0)
        ib_drop = ib.get("price_drop", 0)
        ib_junk = ib.get("junk", 0)
        ib_potential = ib_book + ib_deep
        row = {
            "ad_id": aid,
            "ad_name": ad.get("ad_name") or aid,
            "status": ad.get("status") or "",
            "campaign_id": ad.get("campaign_id") or "",
            "campaign_name": ad.get("campaign_name") or "",
            "adset_id": ad.get("adset_id") or "",
            "adset_name": ad.get("adset_name") or "",
            "funnel_tag": ad.get("funnel_tag") or "",
            "project_id": ad.get("project_id") or "unassigned",
            "project_name": ad.get("project_name") or "Chưa gắn Dự án",
            "account_name": ad.get("account_name") or "",
            "currency": ad.get("currency") or "USD",
            "spend": sp,
            "spend_vnd": sp_vnd,
            "welcome_views": int(ad.get("msg_welcome_views") or 0),
            "msg_connections": int(ad.get("msg_connections") or 0),
            "started": started,
            "first_replies": int(ad.get("msg_first_replies") or 0),
            "replied_7d": replied,
            "depth_2": d2,
            "depth_3": d3,
            "blocks": blocks,
            "leads": leads,
            "reply_rate_pct": round(min(100.0, (replied / started) * 100), 1) if started > 0 else 0.0,
            "depth2_rate_pct": round((d2 / started) * 100, 1) if started > 0 else 0.0,
            "cost_per_started": round(sp / started, 2) if started > 0 else None,
            "cost_per_replied": round(sp / replied, 2) if replied > 0 else None,
            "cost_per_replied_vnd": int(round(sp_vnd / replied)) if replied > 0 else None,
            "inbox_verified": ib.get("verified", 0),
            "inbox_suggested": ib.get("suggested", 0),
            "inbox_booked_or_phone": ib_book,
            "inbox_deep_engaged": ib_deep,
            "inbox_potential": ib_potential,
            "inbox_price_drop": ib_drop,
            "inbox_junk": ib_junk,
            "inbox_needs_reply": ib.get("needs_reply", 0),
            "manual_revenue_vnd": ib.get("revenue_vnd", 0),
        }
        ad_funnel_rows.append(row)

        cid = row["campaign_id"] or "unknown"
        cs = camp_acc.setdefault(cid, {
            "campaign_id": cid,
            "campaign_name": row["campaign_name"],
            "project_id": row["project_id"],
            "project_name": row["project_name"],
            "account_name": row["account_name"],
            "currency": row["currency"],
            "spend": 0.0,
            "spend_vnd": 0,
            "welcome_views": 0,
            "started": 0,
            "replied_7d": 0,
            "depth_2": 0,
            "depth_3": 0,
            "blocks": 0,
            "leads": 0,
            "inbox_booked_or_phone": 0,
            "inbox_deep_engaged": 0,
            "inbox_potential": 0,
            "inbox_price_drop": 0,
            "inbox_junk": 0,
            "inbox_matched": 0,
            "manual_revenue_vnd": 0,
            "ad_count": 0,
        })
        cs["spend"] = round(cs["spend"] + sp, 2)
        cs["spend_vnd"] += sp_vnd
        cs["welcome_views"] += row["welcome_views"]
        cs["started"] += started
        cs["replied_7d"] += replied
        cs["depth_2"] += d2
        cs["depth_3"] += d3
        cs["blocks"] += blocks
        cs["leads"] += leads
        cs["inbox_booked_or_phone"] += ib_book
        cs["inbox_deep_engaged"] += ib_deep
        cs["inbox_potential"] += ib_potential
        cs["inbox_price_drop"] += ib_drop
        cs["inbox_junk"] += ib_junk
        cs["inbox_matched"] += ib_potential + ib_drop + ib_junk
        cs["manual_revenue_vnd"] += row["manual_revenue_vnd"]
        cs["ad_count"] += 1

    campaign_rows = []
    for cs in camp_acc.values():
        st = cs["started"]
        rp = cs["replied_7d"]
        matched = cs["inbox_matched"]
        pot = cs["inbox_potential"]
        junk = cs["inbox_junk"]
        drop = cs["inbox_price_drop"]
        cs["reply_rate_pct"] = round(min(100.0, (rp / st) * 100), 1) if st > 0 else 0.0
        cs["depth2_rate_pct"] = round((cs["depth_2"] / st) * 100, 1) if st > 0 else 0.0
        cs["cost_per_replied_vnd"] = int(round(cs["spend_vnd"] / rp)) if rp > 0 else None
        cs["cost_per_potential_vnd"] = int(round(cs["spend_vnd"] / pot)) if pot > 0 else None
        cs["potential_rate_pct"] = round((pot / matched) * 100, 1) if matched > 0 else 0.0
        cs["junk_rate_pct"] = round((junk / matched) * 100, 1) if matched > 0 else 0.0
        if (junk >= 2 and cs["junk_rate_pct"] >= 50) or (cs["blocks"] >= 2 and pot == 0) or (st >= 4 and cs["depth_2"] == 0 and pot == 0 and junk >= 1):
            cs["verdict_code"] = "SPAM_HEAVY"
            cs["verdict_label"] = "Toàn tin rác / Spam"
            cs["verdict_reason"] = f"{junk}/{matched} inbox là rác ({cs['junk_rate_pct']}%) · chặn user rác & rà lại tệp/vị trí."
        elif cs["inbox_booked_or_phone"] > 0 or pot >= 2 or (st >= 2 and cs["depth2_rate_pct"] >= 45 and junk == 0):
            cs["verdict_code"] = "EFFECTIVE"
            cs["verdict_label"] = "Camp Hiệu quả"
            cs["verdict_reason"] = f"{pot} tin tiềm năng ({cs['inbox_booked_or_phone']} SĐT/lịch, {cs['depth_2']} chat sâu) -> Giữ/dồn ngân sách."
        elif drop >= 2 and pot == 0:
            cs["verdict_code"] = "DROP_HEAVY"
            cs["verdict_label"] = "Hỏi giá rồi im"
            cs["verdict_reason"] = f"{drop} ca hỏi giá rồi trôi, 0 tiềm năng -> Sửa kịch bản chào giữ nhiệt."
        else:
            cs["verdict_code"] = "WATCHING"
            cs["verdict_label"] = "Đang theo dõi"
            cs["verdict_reason"] = "Cần thêm dữ liệu hội thoại để kết luận."
        campaign_rows.append(cs)
    campaign_rows.sort(key=lambda x: (-x["inbox_potential"], -x["spend_vnd"], -x["started"]))
    ad_funnel_rows.sort(key=lambda x: (-x["spend_vnd"], -x["started"]))

    # Pages list for UI selector (cursor-paginated so 100+ Pages load cleanly)
    pages_list: list[dict[str, str]] = []
    try:
        for p in fetch_all_managed_pages(api, fields="id,name", limit_per_page=100, ttl_seconds=180.0):
            if isinstance(p, dict) and p.get("id"):
                pid_str = str(p["id"])
                pg_proj = page_to_proj.get(pid_str) or {}
                pages_list.append({
                    "id": pid_str,
                    "name": str(p.get("name") or pid_str),
                    "project_id": pg_proj.get("project_id") or "",
                })
    except MetaApiError:
        pass

    inbox_potential_total = sum(1 for c in filtered_convs if c.get("quality_stage") in {"BOOKED_OR_PHONE", "DEEP_ENGAGED"})
    inbox_junk_total = sum(1 for c in filtered_convs if c.get("quality_stage") == "JUNK")
    summary = {
        "total_ads": len(ad_funnel_rows),
        "meta_started": sum(r["started"] for r in ad_funnel_rows),
        "meta_replied": sum(r["replied_7d"] for r in ad_funnel_rows),
        "meta_depth_2": sum(r["depth_2"] for r in ad_funnel_rows),
        "meta_depth_3": sum(r["depth_3"] for r in ad_funnel_rows),
        "meta_leads": sum(r["leads"] for r in ad_funnel_rows),
        "meta_blocks": sum(r["blocks"] for r in ad_funnel_rows),
        "inbox_total": len(filtered_convs),
        "inbox_verified": sum(1 for c in filtered_convs if (c.get("attribution") or {}).get("source") in {"WEBHOOK", "MANUAL"}),
        "inbox_suggested": sum(1 for c in filtered_convs if (c.get("attribution") or {}).get("source") == "CONTENT_MATCH"),
        "inbox_unattributed": sum(1 for c in filtered_convs if (c.get("attribution") or {}).get("source") == "UNATTRIBUTED"),
        "inbox_booked_or_phone": sum(1 for c in filtered_convs if c.get("quality_stage") == "BOOKED_OR_PHONE"),
        "inbox_deep_engaged": sum(1 for c in filtered_convs if c.get("quality_stage") == "DEEP_ENGAGED"),
        "inbox_potential": inbox_potential_total,
        "inbox_price_drop": sum(1 for c in filtered_convs if c.get("quality_stage") == "PRICE_ONLY_OR_DROP"),
        "inbox_junk": inbox_junk_total,
        "inbox_needs_reply": sum(1 for c in filtered_convs if c.get("needs_reply")),
        "inbox_sla_10m": sum(1 for c in filtered_convs if c.get("needs_reply_sla_10m")),
        "effective_campaigns_count": sum(1 for c in campaign_rows if c.get("verdict_code") == "EFFECTIVE"),
        "spam_campaigns_count": sum(1 for c in campaign_rows if c.get("verdict_code") == "SPAM_HEAVY"),
        "capi_sent_count": sum(len(c.get("capi_events") or []) for c in filtered_convs),
        "manual_revenue_vnd": sum(int(c.get("revenue_vnd") or 0) for c in filtered_convs),
    }

    return {
        "last_synced_at": inbox_doc.get("last_synced_at") or "",
        "webhook_verify_token": get_webhook_verify_token(),
        "date_preset": date_preset,
        "page_id": req_pg or "ALL",
        "project_id": project_id or "ALL",
        "pages": pages_list,
        "projects": projects,
        "available_pixels": analytics.get("available_pixels") or [],
        "ads_options": [
            {"ad_id": a["ad_id"], "ad_name": a["ad_name"], "campaign_name": a["campaign_name"], "funnel_tag": a["funnel_tag"]}
            for a in ads_catalog
            if a.get("purpose_tag") != "T1_VIDEO"
        ],
        "summary": summary,
        "campaign_rows": campaign_rows,
        "ad_funnel_rows": ad_funnel_rows,
        "conversations": filtered_convs,
        "distillation": compute_inbox_distillation(
            filtered_convs,
            ad_funnel_rows,
            campaign_rows=campaign_rows,
            scripts_doc=scripts_doc_live,
            projects=projects,
        ),
    }


def _resolve_scripts_path(scripts_path: Path | None = None) -> Path:
    if scripts_path is not None and scripts_path != DEFAULT_MESSENGER_SCRIPTS_PATH:
        return scripts_path
    override = str(os.environ.get("MESSENGER_SCRIPTS_PATH") or "").strip()
    return Path(override) if override else (scripts_path or DEFAULT_MESSENGER_SCRIPTS_PATH)


def _default_canned_replies(project_id: str = "", model_kind: str = "") -> list[dict[str, str]]:
    try:
        from ads_core.project_module_service import resolve_project_canned_replies
        return resolve_project_canned_replies(project_id=project_id, model_kind=model_kind or "HYBRID")
    except Exception:
        return [
            {
                "id": "canned_price_need",
                "title": "Hỏi nhu cầu & Báo giá đúng phân loại",
                "category": "Tư vấn",
                "text": "Dạ chào anh/chị, mình đang quan tâm sản phẩm/dịch vụ nào để bên em báo đúng giá & ưu đãi hôm nay cho mình ạ?",
            },
            {
                "id": "canned_close_order",
                "title": "Xin SĐT & Xác nhận lịch / đơn",
                "category": "Chốt đơn / Lịch",
                "text": "Dạ để bên em giữ ưu đãi và xác nhận sớm cho mình, anh/chị cho em xin SĐT (và khung giờ hoặc địa chỉ nếu cần giao) nha!",
            },
        ]


def _normalize_quick_replies(raw: Any) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    if not isinstance(raw, list):
        return out
    for idx, item in enumerate(raw[:3]):
        if isinstance(item, dict):
            title = str(item.get("title") or "").strip()[:20]
            payload = str(item.get("payload") or "").strip()[:120]
        else:
            title = str(item or "").strip()[:20]
            payload = ""
        if not title:
            continue
        out.append({"title": title, "payload": payload or f"QR_{idx + 1}"})
    return out


def _read_scripts_store(scripts_path: Path | None = None) -> dict[str, Any]:
    path = _resolve_scripts_path(scripts_path)
    doc = _read_json_dict(path)
    if not doc:
        return {
            "version": 1,
            "ad_rules": {},
            "canned_replies": _default_canned_replies(),
            "ice_breakers": {},
            "auto_reply_sent": {},
        }
    doc.setdefault("ad_rules", {})
    if not isinstance(doc.get("canned_replies"), list) or not doc["canned_replies"]:
        doc["canned_replies"] = _default_canned_replies()
    doc.setdefault("ice_breakers", {})
    doc.setdefault("auto_reply_sent", {})
    doc.setdefault("silent_followup_sent", {})
    return doc


def list_messenger_scripts(
    *,
    scripts_path: Path | None = None,
    project_id: str = "",
    model_kind: str = "",
) -> dict[str, Any]:
    path = _resolve_scripts_path(scripts_path)
    with _SCRIPTS_LOCK:
        doc = _read_scripts_store(path)
    canned = doc.get("canned_replies") or []
    clean_pid = str(project_id or "").strip().lower()
    if clean_pid and clean_pid not in {"all", "khai-hoan-skincare"}:
        try:
            from ads_core.project_module_service import resolve_project_canned_replies
            proj_canned = resolve_project_canned_replies(project_id=clean_pid, model_kind=model_kind)
            custom_for_proj = [
                it for it in canned
                if isinstance(it, dict) and str(it.get("project_id") or "").strip().lower() == clean_pid
            ]
            canned = custom_for_proj or proj_canned
        except Exception:
            pass
    return {
        "ad_rules": doc.get("ad_rules") or {},
        "canned_replies": canned,
        "ice_breakers": doc.get("ice_breakers") or {},
        "auto_reply_sent_count": len(doc.get("auto_reply_sent") or {}),
    }


def save_messenger_script(
    payload: dict[str, Any],
    *,
    scripts_path: Path | None = None,
    activity_store: Path = DEFAULT_AI_ACTIVITY_PATH,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise MetaValidationError("Dữ liệu kịch bản tin nhắn không hợp lệ.")
    path = _resolve_scripts_path(scripts_path)
    kind = str(payload.get("kind") or "ad_rule").strip().lower()
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")

    with _SCRIPTS_LOCK:
        doc = _read_scripts_store(path)
        if kind == "canned_reply":
            cid = str(payload.get("id") or "").strip() or ("canned_" + hashlib.sha1(f"{now_iso}|{payload.get('title','')}".encode("utf-8")).hexdigest()[:8])
            title = str(payload.get("title") or "").strip()[:120]
            text = str(payload.get("text") or "").strip()[:1000]
            category = str(payload.get("category") or "Tư vấn chung").strip()[:60]
            if not title or not text:
                raise MetaValidationError("Cần nhập đầy đủ Tiêu đề và Nội dung câu mẫu.")
            entry = {"id": cid, "title": title, "category": category, "text": text, "updated_at": now_iso}
            items = [it for it in (doc.get("canned_replies") or []) if str(it.get("id") or "") != cid]
            items.insert(0, entry)
            doc["canned_replies"] = items[:40]
            _write_json_atomic(path, doc)
            return {"saved": entry, **list_messenger_scripts(scripts_path=path)}

        ad_id = str(payload.get("ad_id") or "").strip()
        if not ad_id:
            raise MetaValidationError("Thiếu ad_id để lưu kịch bản chào theo bài.")
        greeting_text = str(payload.get("greeting_text") or "").strip()[:1000]
        if not greeting_text:
            raise MetaValidationError("Cần nhập Lời chào mở đầu cho bài quảng cáo.")
        rule = {
            "ad_id": ad_id,
            "ad_name": str(payload.get("ad_name") or ad_id).strip()[:160],
            "project_id": str(payload.get("project_id") or "").strip(),
            "page_id": str(payload.get("page_id") or "").strip(),
            "auto_reply_enabled": bool(payload.get("auto_reply_enabled", False)),
            "greeting_text": greeting_text,
            "quick_replies": _normalize_quick_replies(payload.get("quick_replies")),
            "follow_up_canned": str(payload.get("follow_up_canned") or "").strip()[:800],
            "creative_source_summary": str(payload.get("creative_source_summary") or "").strip()[:240],
            "generated_by": str(payload.get("generated_by") or "manual").strip()[:60],
            "updated_at": now_iso,
        }
        rules = dict(doc.get("ad_rules") or {})
        rules[ad_id] = rule
        doc["ad_rules"] = rules
        _write_json_atomic(path, doc)

    record_ai_activity(
        "messenger_script_saved",
        actor="Danny / Operator",
        access="write",
        status="OK",
        summary=f"Lưu kịch bản tin nhắn bài '{rule['ad_name']}' (Auto-reply={'BẬT' if rule['auto_reply_enabled'] else 'TẮT'}).",
        metadata={"ad_id": ad_id, "auto_reply_enabled": rule["auto_reply_enabled"]},
        store_path=activity_store,
    )
    return {"saved": rule, **list_messenger_scripts(scripts_path=path)}


def delete_messenger_script(
    payload: dict[str, Any],
    *,
    scripts_path: Path | None = None,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise MetaValidationError("Dữ liệu xóa kịch bản không hợp lệ.")
    path = _resolve_scripts_path(scripts_path)
    kind = str(payload.get("kind") or "canned_reply").strip().lower()
    target_id = str(payload.get("id") or payload.get("ad_id") or "").strip()
    if not target_id:
        raise MetaValidationError("Thiếu ID cần xóa.")
    with _SCRIPTS_LOCK:
        doc = _read_scripts_store(path)
        if kind == "ad_rule":
            rules = dict(doc.get("ad_rules") or {})
            rules.pop(target_id, None)
            doc["ad_rules"] = rules
        else:
            doc["canned_replies"] = [it for it in (doc.get("canned_replies") or []) if str(it.get("id") or "") != target_id]
        _write_json_atomic(path, doc)
    return {"deleted": target_id, **list_messenger_scripts(scripts_path=path)}


def _build_page_client(config: MetaConfig, page_id: str, client: MetaClient | None = None) -> MetaClient:
    api = client or MetaClient(config)
    raw_pages = fetch_all_managed_pages(api, fields="id,name,access_token", limit_per_page=100, ttl_seconds=180.0)
    pg = next((p for p in raw_pages if str(p.get("id") or "") == str(page_id) and p.get("access_token")), None)
    if not pg:
        try:
            direct = api.get(str(page_id), fields="id,name,access_token")
            if isinstance(direct, dict) and str(direct.get("id") or "") == str(page_id) and direct.get("access_token"):
                pg = direct
        except MetaApiError:
            pg = None
    if not pg:
        raise MetaValidationError(f"Không tìm thấy Page Access Token (cần quyền pages_messaging) cho Page {page_id}.")
    p_tok = str(pg["access_token"])
    if client is not None and hasattr(client, "with_access_token"):
        return client.with_access_token(p_tok)
    if client is None or isinstance(client, MetaClient):
        p_cfg = MetaConfig(
            access_token=p_tok,
            api_version=config.api_version,
            ad_account_id=config.ad_account_id,
            page_id=str(page_id),
            adset_template_map={},
            default_adset_template_id="",
            allow_default_template=False,
            test_mode=config.test_mode,
        )
        return MetaClient(p_cfg)
    return client


def send_messenger_reply(
    conv_id: str,
    message_text: str,
    *,
    quick_replies: list[dict[str, str]] | None = None,
    config: MetaConfig,
    client: MetaClient | None = None,
    store_path: Path = DEFAULT_INBOX_STORE_PATH,
    activity_store: Path = DEFAULT_AI_ACTIVITY_PATH,
) -> dict[str, Any]:
    """Send a reply via Meta Page Send API (/{page_id}/messages) and update local conversation shard."""
    config.validate()
    cid = str(conv_id or "").strip()
    txt = str(message_text or "").strip()[:1900]
    if not cid:
        raise MetaValidationError("Thiếu conv_id.")
    if not txt:
        raise MetaValidationError("Nội dung tin nhắn trả lời không được để trống.")

    conv = read_single_conversation(store_path, cid)
    if not isinstance(conv, dict):
        raise MetaValidationError("Không tìm thấy hội thoại trong kho Inbox.")
    page_id = str(conv.get("page_id") or "").strip()
    psid = str(conv.get("psid") or "").strip()
    if not page_id or not psid:
        raise MetaValidationError("Hội thoại thiếu page_id hoặc PSID khách hàng.")

    p_api = _build_page_client(config, page_id, client=client)
    msg_body: dict[str, Any] = {"text": txt}
    qrs = _normalize_quick_replies(quick_replies or [])
    if qrs:
        msg_body["quick_replies"] = [
            {"content_type": "text", "title": q["title"], "payload": q["payload"]}
            for q in qrs
        ]
    reply_channel = "GRAPH_API"
    try:
        resp = p_api.post(
            f"{page_id}/messages",
            recipient={"id": psid},
            messaging_type="RESPONSE",
            message=msg_body,
        )
    except MetaApiError as exc:
        err_up = f"{exc.code} {exc}".upper()
        dom_fallback = str(os.environ.get("KH_DOM_REPLY_FALLBACK", "1")).strip() != "0"
        is_perm_block = (
            "META_PERMISSION_DENIED" in err_up
            or "PAGES_MESSAGING" in err_up
            or "ADMINS, DEVELOPERS OR TESTERS" in err_up
            or exc.code in {10, 200, 294, "10", "200", "294"}
        )
        if not (dom_fallback and is_perm_block):
            raise
        from ads_core.dom_browser_worker import DomWorkerError, get_dom_worker_status, send_messenger_reply_via_dom

        dom_st = get_dom_worker_status()
        if not (dom_st.get("playwright_installed") and dom_st.get("profile_initialized") and not dom_st.get("needs_login")):
            raise
        try:
            dom_res = send_messenger_reply_via_dom(
                txt,
                thread_url=str(conv.get("link") or ""),
                page_id=page_id,
                conv_id=cid,
                expected_customer_name=str(conv.get("customer_name") or ""),
            )
            resp = {"message_id": dom_res.get("message_id") or f"dom_{int(datetime.now(timezone.utc).timestamp())}"}
            reply_channel = str(dom_res.get("channel") or "DOM_BUSINESS_SUITE")
        except DomWorkerError as dom_exc:
            raise MetaApiError(
                f"{exc} | Fallback DOM Business Suite lỗi ({dom_exc.code}): {dom_exc}",
                code=dom_exc.code or exc.code,
            ) from dom_exc
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")

    def _append_reply(c_now: dict[str, Any]) -> dict[str, Any]:
        msgs = list(c_now.get("messages") or [])
        msgs.append({
            "id": str(resp.get("message_id") or f"sent_{int(datetime.now(timezone.utc).timestamp())}"),
            "sender_role": "page",
            "sender_name": c_now.get("page_name") or "Page",
            "text": txt,
            "created_time": now_iso,
            "channel": reply_channel,
        })
        c_now["messages"] = msgs
        c_now["page_turns"] = int(c_now.get("page_turns") or 0) + 1
        c_now["needs_reply"] = False
        c_now["needs_reply_sla_10m"] = False
        c_now["wait_minutes"] = 0
        c_now["updated_time"] = now_iso
        c_now["last_reply_channel"] = reply_channel
        return c_now

    c_now = update_single_conversation(store_path, cid, _append_reply) or conv

    act_name = "messenger_dom_reply_sent" if reply_channel.startswith("DOM") else "messenger_reply_sent"
    record_ai_activity(
        act_name,
        actor="DOM Worker 24/24" if reply_channel.startswith("DOM") else "Danny / Operator",
        access="write",
        status="OK",
        page_id=page_id,
        summary=f"[{reply_channel}] Trả lời khách '{c_now.get('customer_name') or psid}': {txt[:80]}",
        metadata={"conv_id": cid, "message_id": resp.get("message_id"), "channel": reply_channel},
        store_path=activity_store,
    )
    return {"message_id": str(resp.get("message_id") or ""), "channel": reply_channel, "conversation": c_now}


def sync_page_ice_breakers(
    page_id: str,
    ice_breakers: list[dict[str, str]],
    *,
    config: MetaConfig,
    client: MetaClient | None = None,
    scripts_path: Path | None = None,
    activity_store: Path = DEFAULT_AI_ACTIVITY_PATH,
) -> dict[str, Any]:
    """Save Ice Breakers locally and push them to Meta Messenger Profile (/{page_id}/messenger_profile)."""
    config.validate()
    pid = str(page_id or "").strip()
    if not pid:
        raise MetaValidationError("Cần chọn 1 Fanpage cụ thể để cập nhật Ice Breakers.")
    clean_ibs: list[dict[str, str]] = []
    for idx, item in enumerate((ice_breakers or [])[:4]):
        if not isinstance(item, dict):
            continue
        q = str(item.get("question") or "").strip()[:80]
        pl = str(item.get("payload") or "").strip()[:120]
        if q:
            clean_ibs.append({"question": q, "payload": pl or f"IB_{idx + 1}"})
    if not clean_ibs:
        raise MetaValidationError("Cần ít nhất 1 câu hỏi mở đầu (Ice Breaker).")

    p_api = _build_page_client(config, pid, client=client)
    p_api.post(f"{pid}/messenger_profile", ice_breakers=clean_ibs)

    path = _resolve_scripts_path(scripts_path)
    with _SCRIPTS_LOCK:
        doc = _read_scripts_store(path)
        ibs_map = dict(doc.get("ice_breakers") or {})
        ibs_map[pid] = clean_ibs
        doc["ice_breakers"] = ibs_map
        _write_json_atomic(path, doc)

    record_ai_activity(
        "messenger_ice_breakers_updated",
        actor="Danny / Operator",
        access="write",
        status="OK",
        page_id=pid,
        summary=f"Cập nhật {len(clean_ibs)} Ice Breakers cho Fanpage {pid}.",
        metadata={"page_id": pid, "ice_breakers": clean_ibs},
        store_path=activity_store,
    )
    return {"page_id": pid, "ice_breakers": clean_ibs, **list_messenger_scripts(scripts_path=path)}


def dispatch_webhook_auto_replies(
    payload: dict[str, Any],
    *,
    config: MetaConfig,
    client: MetaClient | None = None,
    scripts_path: Path | None = None,
    knowledge_dir: Path | None = None,
    knowledge_index_path: Path | None = None,
    projects_path: Path = DEFAULT_PROJECTS_PATH,
    activity_store: Path = DEFAULT_AI_ACTIVITY_PATH,
) -> dict[str, Any]:
    """Send opt-in per-ad greeting (1/24h) or Project-knowledge voice reply (1/12h per topic) on Webhook."""
    if not isinstance(payload, dict) or payload.get("object") != "page":
        return {"sent_count": 0, "sent": []}
    path = _resolve_scripts_path(scripts_path)
    scripts = list_messenger_scripts(scripts_path=path)
    ad_rules = scripts.get("ad_rules") or {}

    from ads_core.messenger_knowledge_service import answer_customer_message_from_knowledge

    now_dt = datetime.now(timezone.utc)
    sent: list[dict[str, Any]] = []
    for entry in payload.get("entry") or []:
        if not isinstance(entry, dict):
            continue
        page_id = str(entry.get("id") or "").strip()
        for ev in entry.get("messaging") or []:
            if not isinstance(ev, dict):
                continue
            sender_id = str((ev.get("sender") or {}).get("id") or "").strip()
            if not page_id or not sender_id or sender_id == page_id:
                continue
            if (ev.get("message") or {}).get("is_echo"):
                continue
            referral = (
                ev.get("referral")
                or (ev.get("postback") or {}).get("referral")
                or (ev.get("message") or {}).get("referral")
                or {}
            )
            ad_id = str(referral.get("ad_id") or "").strip() if isinstance(referral, dict) else ""
            rule = ad_rules.get(ad_id) if ad_id else (ad_rules.get("DEFAULT") if referral else None)

            # Phase 1: Ad referral / quick-reply script greeting (24h dedup)
            sent_phase1 = False
            if isinstance(rule, dict) and rule.get("auto_reply_enabled"):
                dedup_key = f"{page_id}:{sender_id}:{rule.get('ad_id') or ad_id or 'DEFAULT'}"
                already_sent = False
                with _SCRIPTS_LOCK:
                    doc = _read_scripts_store(path)
                    ledger = dict(doc.get("auto_reply_sent") or {})
                    prev_iso = str(ledger.get(dedup_key) or "")
                    if prev_iso:
                        try:
                            prev_dt = datetime.fromisoformat(prev_iso.replace("Z", "+00:00"))
                            if now_dt - prev_dt < timedelta(hours=24):
                                already_sent = True
                        except ValueError:
                            pass
                if not already_sent:
                    try:
                        p_api = _build_page_client(config, page_id, client=client)
                        msg_body: dict[str, Any] = {"text": str(rule.get("greeting_text") or "").strip()[:1000]}
                        qrs = _normalize_quick_replies(rule.get("quick_replies") or [])
                        if qrs:
                            msg_body["quick_replies"] = [
                                {"content_type": "text", "title": q["title"], "payload": q["payload"]}
                                for q in qrs
                            ]
                        p_api.post(
                            f"{page_id}/messages",
                            recipient={"id": sender_id},
                            messaging_type="RESPONSE",
                            message=msg_body,
                        )
                        with _SCRIPTS_LOCK:
                            doc = _read_scripts_store(path)
                            ledger = dict(doc.get("auto_reply_sent") or {})
                            ledger[dedup_key] = now_dt.isoformat(timespec="seconds")
                            doc["auto_reply_sent"] = ledger
                            _write_json_atomic(path, doc)
                        sent.append({"page_id": page_id, "psid": sender_id, "ad_id": rule.get("ad_id"), "mode": "ad_greeting"})
                        sent_phase1 = True
                    except (MetaApiError, MetaValidationError):
                        pass

            # Phase 2: Customer text or Quick Reply postback -> Project Knowledge (.md) brand-voice answer
            if not sent_phase1:
                msg_text = str((ev.get("message") or {}).get("text") or "").strip()
                pb_payload = str(((ev.get("postback") or {}).get("payload")) or (((ev.get("message") or {}).get("quick_reply") or {}).get("payload")) or "").strip()
                if msg_text or pb_payload:
                    kb_ans = answer_customer_message_from_knowledge(
                        msg_text,
                        page_id=page_id,
                        ad_id=ad_id,
                        postback_payload=pb_payload,
                        projects_path=projects_path,
                        knowledge_dir=knowledge_dir,
                        index_path=knowledge_index_path,
                        scripts_path=path,
                    )
                    if kb_ans and kb_ans.get("reply_text"):
                        stage_or_topic = kb_ans.get("closing_stage") or kb_ans.get("topic_key") or "general"
                        msg_mid = str((ev.get("message") or {}).get("mid") or (ev.get("timestamp") or ""))
                        kb_dedup = f"{page_id}:{sender_id}:kb:{stage_or_topic}:{msg_mid[:32]}"
                        kb_already = False
                        with _SCRIPTS_LOCK:
                            doc = _read_scripts_store(path)
                            ledger = dict(doc.get("auto_reply_sent") or {})
                            prev_iso = str(ledger.get(kb_dedup) or "")
                            if prev_iso:
                                try:
                                    prev_dt = datetime.fromisoformat(prev_iso.replace("Z", "+00:00"))
                                    if now_dt - prev_dt < timedelta(hours=12):
                                        kb_already = True
                                except ValueError:
                                    pass
                        if not kb_already:
                            try:
                                p_api = _build_page_client(config, page_id, client=client)
                                p_api.post(
                                    f"{page_id}/messages",
                                    recipient={"id": sender_id},
                                    messaging_type="RESPONSE",
                                    message={"text": kb_ans["reply_text"]},
                                )
                                with _SCRIPTS_LOCK:
                                    doc = _read_scripts_store(path)
                                    ledger = dict(doc.get("auto_reply_sent") or {})
                                    ledger[kb_dedup] = now_dt.isoformat(timespec="seconds")
                                    doc["auto_reply_sent"] = ledger
                                    _write_json_atomic(path, doc)
                                sent.append({
                                    "page_id": page_id,
                                    "psid": sender_id,
                                    "ad_id": ad_id,
                                    "mode": kb_ans.get("source") or "project_knowledge",
                                    "topic": kb_ans.get("topic_key") or "",
                                    "closing_stage": kb_ans.get("closing_stage") or "",
                                })
                            except (MetaApiError, MetaValidationError):
                                continue

    if sent:
        record_ai_activity(
            "messenger_webhook_auto_reply",
            actor="Messenger Auto-Reply & Knowledge",
            access="write",
            status="OK",
            page_id=sent[0]["page_id"],
            summary=f"Đã tự động trả lời {len(sent)} tin nhắn theo kịch bản Ads / Kiến thức Dự án.",
            metadata={"sent": sent},
            store_path=activity_store,
        )
    return {"sent_count": len(sent), "sent": sent}


_CLOSING_ACK_PHRASES = frozenset({
    "ok", "ok shop", "ok ạ", "ok a", "ok c", "ok chị", "ok e", "ok em", "ok ad", "ok b", "ok bạn",
    "đúng rồi", "dung roi", "cảm ơn", "cam on", "cám ơn", "mình cảm ơn ạ", "cảm ơn ạ", "cám ơn ạ",
    "cảm ơn shop", "cám ơn shop", "cảm ơn chị", "cám ơn chị", "cảm ơn ad", "dạ đỡ rồi", "dạ đỡ rồi c",
    "da cam on", "vâng ạ", "vâng", "dạ", "dạ vâng", "dạ ok", "dạ rồi", "da roi", "được rồi", "rồi ạ",
    "e kb r", "e kb r á", "em kết bạn rồi", "em kb rồi", "kb rồi ạ", "e ck r", "đã ck",
})

_SPECIALIST_ESCALATION_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("hủy đơn", "huỷ đơn", "đã hủy", "đã huỷ", "chưa nhận", "nhận đc hàng", "nhận được hàng", "đổi vận chuyển", "ship giao", "vận chuyển", "mua trên wep", "mua trên web", "hoàn tiền", "khiếu nại"), "Khiếu nại / Đơn hàng & Vận chuyển"),
    (("date dài", "hạn sử dụng", "hsd", "check date", "còn hàng", "tồn kho", "ship chưa", "giao chưa"), "Hỏi hạn sử dụng (Date) / Tồn kho thực tế"),
    (("thuốc", "uống", "viên", "tuýp này", "loại này", "sp này", "toa", "kê đơn", "elevit", "oratane", "mg", "tiểu đêm", "sử dụng thế nào", "dùng thế nào", "dùng như nào", "bôi thế nào", "bôi như nào"), "Hỏi thuốc / Tồn kho & Dược lý chuyên môn"),
    (("có thai", "mang bầu", "đang bầu", "cho con bú", "dị ứng nặng", "sưng viêm", "mưng mủ", "tác dụng phụ", "kích ứng"), "Tình trạng lâm sàng / Chống chỉ định"),
    (("gọi cho tôi", "ghé ngay", "đến liền"), "Khách gọi / Hẹn xử lý gấp"),
)


def _is_closing_ack_message(text: str) -> bool:
    norm = " ".join(str(text or "").strip().lower().split()).rstrip(".!~ ")
    if not norm:
        return False
    if norm in _CLOSING_ACK_PHRASES:
        return True
    if len(norm) <= 55 and "?" not in norm:
        if any(p in norm for p in ("cảm ơn", "cám ơn", "cam on", "thank", "đặt lịch sau", "dat lich sau", "hẹn sau", "có gì m đặt", "có gì em đặt", "kb r ", "kb rồi", "kết bạn rồi")):
            return True
    return False


def detect_specialist_escalation(text: str, *, has_attachment: bool = False) -> str:
    """Return specialist escalation reason if message needs Pharmacist/Staff review instead of AI auto-reply."""
    low = " ".join(str(text or "").strip().lower().split())
    if not low and has_attachment:
        return "Khách gửi ảnh/tệp cần nhân viên xem trực tiếp"
    for kws, reason in _SPECIALIST_ESCALATION_RULES:
        if any(kw in low for kw in kws):
            return reason
    if has_attachment and any(p in low for p in ("còn k", "còn ko", "bao nhiêu", "giá sao", "loại nào")):
        return "Khách hỏi sản phẩm/tồn kho kèm ảnh — cần nhân viên đối chiếu"
    if has_attachment and any(p in low for p in ("da vầy", "da zậy", "peel", "peed", "nặn đc", "nặn được", "bị sao", "như này")):
        return "Khách gửi ảnh tình trạng da cần chuyên viên xem trực tiếp"
    return ""


def _recent_human_reply_age_minutes(msgs: list[dict[str, Any]], now_dt: datetime) -> float | None:
    """Return age in minutes of the latest non-greeting human-typed Page reply (if any)."""
    for m in reversed(msgs or []):
        if not isinstance(m, dict) or str(m.get("sender_role") or "") != "page":
            continue
        txt = str(m.get("text") or "").strip()
        if not txt or _is_automated_meta_greeting(txt):
            continue
        if str(m.get("channel") or "").strip() or _is_silent_followup_text(txt):
            continue
        pdt = _parse_iso_dt(str(m.get("created_time") or ""))
        if pdt is None:
            return None
        if pdt.tzinfo is None:
            pdt = pdt.replace(tzinfo=timezone.utc)
        return max(0.0, (now_dt - pdt).total_seconds() / 60.0)
    return None


def auto_reply_pending_inbox(
    config: MetaConfig,
    *,
    max_age_minutes: int = 120,
    project_id: str = "",
    human_grace_minutes: int | None = None,
    dry_run: bool = False,
    client: MetaClient | None = None,
    store_path: Path = DEFAULT_INBOX_STORE_PATH,
    scripts_path: Path | None = None,
    knowledge_dir: Path | None = None,
    knowledge_index_path: Path | None = None,
    projects_path: Path = DEFAULT_PROJECTS_PATH,
    activity_store: Path = DEFAULT_AI_ACTIVITY_PATH,
) -> dict[str, Any]:
    """Safely auto-reply pending inbox threads concurrently per-Page shard with multi-flow routing."""
    from ads_core.messenger_flow_router import classify_conversation_flow
    from ads_core.messenger_knowledge_service import _resolve_knowledge_index_path, answer_customer_message_from_knowledge

    max_mins = max(1, min(1440, int(max_age_minutes or 120)))
    try:
        grace_mins = int(os.environ.get("KH_HUMAN_REPLY_GRACE_MINUTES") or 4) if human_grace_minutes is None else int(human_grace_minutes)
    except ValueError:
        grace_mins = 4
    grace_mins = max(0, min(15, grace_mins))
    s_path = _resolve_scripts_path(scripts_path)
    now_dt = datetime.now(timezone.utc)

    allowed_pages: set[str] | None = None
    if project_id and project_id != "ALL":
        table = build_routing_table(projects_path=projects_path)
        proj = table["by_id"].get(project_id)
        allowed_pages = set(proj.get("page_ids") or []) if proj else set()

    active_pages = get_active_page_ids_needing_reply(store_path, allowed_page_ids=allowed_pages)
    if not active_pages:
        return {
            "ok": True,
            "sent_count": 0,
            "escalated_count": 0,
            "drafts_ready_count": 0,
            "skipped_old_count": 0,
            "skipped_ack_or_junk_count": 0,
            "skipped_human_grace_count": 0,
            "sent": [],
            "escalated": [],
            "drafts_ready": [],
            "dry_run": dry_run,
        }
    inbox_doc = read_inbox_view(store_path, page_ids=set(active_pages))
    convs = dict(inbox_doc.get("conversations") or {})
    with _SCRIPTS_LOCK:
        scripts_snapshot = _read_scripts_store(s_path)
    kb_index_snapshot = _read_json_dict(_resolve_knowledge_index_path(knowledge_index_path))

    by_page: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for cid, conv in list(convs.items()):
        if not isinstance(conv, dict) or not conv.get("needs_reply"):
            continue
        pg_key = str(conv.get("page_id") or "_unknown").strip() or "_unknown"
        by_page.setdefault(pg_key, []).append((cid, conv))

    def _process_page_queue(pg_key: str, items: list[tuple[str, dict[str, Any]]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], int, int, int, dict[str, str]]:
        pg_sent: list[dict[str, Any]] = []
        pg_escalated: list[dict[str, Any]] = []
        pg_drafts: list[dict[str, Any]] = []
        pg_old = 0
        pg_ack = 0
        pg_grace = 0
        pg_dirty: dict[str, str] = {}

        if pg_key != "_unknown" and not resolve_page_route(pg_key, projects_path=projects_path).get("auto_reply_enabled", True):
            return pg_sent, pg_escalated, pg_drafts, pg_old, pg_ack, pg_grace, pg_dirty

        for cid, conv in items:
            if str(conv.get("quality_stage") or "").upper() == "JUNK":
                pg_ack += 1
                continue

            uts = str(conv.get("updated_time") or "")
            udt = _parse_iso_dt(uts) if uts else None
            if udt is None:
                pg_old += 1
                continue
            if udt.tzinfo is None:
                udt = udt.replace(tzinfo=timezone.utc)
            wait_mins = max(0, int((now_dt - udt).total_seconds() // 60))
            if wait_mins > max_mins:
                pg_old += 1
                continue

            msgs = conv.get("messages") or []
            last_msg = msgs[-1] if msgs else {}
            last_text = str(last_msg.get("text") or "").strip()
            if not last_text or _is_closing_ack_message(last_text):
                pg_ack += 1
                continue
            if grace_mins > 0 and wait_mins < grace_mins:
                human_age = _recent_human_reply_age_minutes(msgs, now_dt)
                if human_age is not None and human_age <= 20.0:
                    pg_grace += 1
                    continue

            page_id = str(conv.get("page_id") or "").strip()
            psid = str(conv.get("psid") or "").strip()
            flow_info = classify_conversation_flow(
                conv,
                scripts_doc=scripts_snapshot,
                knowledge_index=kb_index_snapshot,
                projects_path=projects_path,
            )
            has_att = any(not str(m.get("text") or "").strip() for m in msgs[-2:] if m.get("sender_role") == "customer")
            # Combine trailing customer burst messages so split questions (e.g. "E nhận thuốc rồi" + "Dùng sao vậy c") are escalated accurately
            burst_texts: list[str] = []
            for m in reversed(msgs[-6:]):
                m_role = str(m.get("sender_role") or "")
                m_txt = str(m.get("text") or "").strip()
                if m_role == "page" and _is_automated_meta_greeting(m_txt):
                    continue
                if m_role != "customer":
                    break
                if m_txt:
                    burst_texts.append(m_txt)
            prev_page_ctx = ""
            for m in reversed(msgs[:-1]):
                if isinstance(m, dict) and str(m.get("sender_role") or "") == "page":
                    ptxt = str(m.get("text") or "").strip()
                    if ptxt and not _is_automated_meta_greeting(ptxt):
                        prev_page_ctx = ptxt
                        break
            esc_probe = " ".join(reversed(burst_texts)) or last_text
            if prev_page_ctx and any(k in prev_page_ctx.lower() for k in ("thuốc", "uống", "viên", "toàn mặt", "bôi", "ship", "đơn")):
                esc_probe = f"{esc_probe} {prev_page_ctx}"
            esc_reason = detect_specialist_escalation(esc_probe, has_attachment=has_att)
            if not esc_reason and (
                str(conv.get("manual_outcome") or "").upper() in {"BOOKED", "BOOKED_OR_PHONE"}
                or str(conv.get("quality_stage") or "").upper() == "BOOKED_OR_PHONE"
            ):
                if any(k in esc_probe.lower() for k in ("hộp", "ship", "về đến", "phường", "quận", "tphcm", "lọ", "tuýp", "serum", "uống")):
                    esc_reason = "Khách đang trao đổi giao hàng / đơn đã chốt với nhân viên"
            if esc_reason:
                if conv.get("escalation_reason") != esc_reason:
                    pg_dirty[cid] = esc_reason
                esc_item = {
                    "conv_id": cid,
                    "customer_name": conv.get("customer_name") or psid,
                    "page_id": page_id,
                    "page_name": conv.get("page_name") or "",
                    "flow_id": flow_info["flow_id"],
                    "flow_label": flow_info["flow_label"],
                    "reason": esc_reason,
                    "text": last_text[:160],
                    "suggested_reply": flow_info.get("suggested_staff_reply") or "",
                    "wait_minutes": wait_mins,
                }
                pg_escalated.append(esc_item)
                if esc_item["suggested_reply"]:
                    pg_drafts.append(esc_item)
                continue

            ad_id = str(conv.get("referral_ad_id") or "").strip()
            cust_query = " | ".join(reversed(burst_texts)) if len(burst_texts) > 1 else last_text
            conv_ctx = {
                "notes": str(conv.get("notes") or "").strip(),
                "quality_label": str(conv.get("quality_label") or "").strip(),
                "manual_outcome": str(conv.get("manual_outcome") or "").strip(),
                "campaign_name": str((conv.get("attribution") or {}).get("campaign_name") or "").strip(),
                "customer_summary": str(conv.get("customer_summary_text") or "").strip(),
            }
            kb_ans = answer_customer_message_from_knowledge(
                cust_query,
                page_id=page_id,
                ad_id=ad_id,
                history_messages=msgs[-24:],
                customer_name=str(conv.get("customer_name") or ""),
                ad_name=str(conv.get("referral_ad_name") or ""),
                conv_context=conv_ctx,
                projects_path=projects_path,
                knowledge_dir=knowledge_dir,
                index_path=knowledge_index_path,
                scripts_path=s_path,
            )
            reply_txt = str((kb_ans or {}).get("reply_text") or "").strip()
            if not reply_txt:
                esc_fb = "AI nhường nhân viên / ngoài kịch bản chuẩn — xem nháp gợi ý"
                draft_txt = str(flow_info.get("suggested_staff_reply") or "").strip()
                if conv.get("escalation_reason") != esc_fb:
                    pg_dirty[cid] = esc_fb
                esc_item = {
                    "conv_id": cid,
                    "customer_name": conv.get("customer_name") or psid,
                    "page_id": page_id,
                    "page_name": conv.get("page_name") or "",
                    "flow_id": flow_info["flow_id"],
                    "flow_label": flow_info["flow_label"],
                    "reason": esc_fb,
                    "text": last_text[:160],
                    "suggested_reply": draft_txt,
                    "wait_minutes": wait_mins,
                }
                pg_escalated.append(esc_item)
                if draft_txt:
                    pg_drafts.append(esc_item)
                continue

            msg_fp = str(last_msg.get("mid") or last_msg.get("created_time") or len(msgs))
            stage_or_topic = (kb_ans or {}).get("closing_stage") or (kb_ans or {}).get("topic_key") or flow_info["flow_id"]
            dedup_key = f"{page_id}:{psid or cid}:kb:{stage_or_topic}:{msg_fp[:32]}"
            already_sent = False
            with _SCRIPTS_LOCK:
                s_doc = _read_scripts_store(s_path)
                ledger = dict(s_doc.get("auto_reply_sent") or {})
                prev_iso = str(ledger.get(dedup_key) or "")
                if prev_iso:
                    prev_dt = _parse_iso_dt(prev_iso)
                    if prev_dt is not None and now_dt - prev_dt < timedelta(hours=12):
                        already_sent = True
            if already_sent:
                continue

            if not dry_run:
                try:
                    send_messenger_reply(
                        cid,
                        reply_txt,
                        quick_replies=flow_info.get("flow_quick_replies") or None,
                        config=config,
                        client=client,
                        store_path=store_path,
                        activity_store=activity_store,
                    )
                except (MetaApiError, MetaValidationError) as exc:
                    err_reason = f"Lỗi gửi Meta API: {exc}"
                    pg_dirty[cid] = err_reason
                    err_item = {
                        "conv_id": cid,
                        "customer_name": conv.get("customer_name") or psid,
                        "page_id": page_id,
                        "page_name": conv.get("page_name") or "",
                        "flow_id": flow_info["flow_id"],
                        "flow_label": flow_info["flow_label"],
                        "reason": err_reason,
                        "is_send_error": True,
                        "text": last_text[:160],
                        "suggested_reply": reply_txt,
                        "wait_minutes": wait_mins,
                    }
                    pg_escalated.append(err_item)
                    pg_drafts.append(err_item)
                    continue
                with _SCRIPTS_LOCK:
                    s_doc = _read_scripts_store(s_path)
                    ledger = _prune_time_ledger(dict(s_doc.get("auto_reply_sent") or {}), now_dt, max_age_hours=72.0)
                    ledger[dedup_key] = now_dt.isoformat(timespec="seconds")
                    s_doc["auto_reply_sent"] = ledger
                    _write_json_atomic(s_path, s_doc)
            else:
                pg_drafts.append({
                    "conv_id": cid,
                    "customer_name": conv.get("customer_name") or psid,
                    "page_id": page_id,
                    "flow_id": flow_info["flow_id"],
                    "flow_label": flow_info["flow_label"],
                    "text": last_text[:160],
                    "suggested_reply": reply_txt,
                    "wait_minutes": wait_mins,
                })

            pg_sent.append({
                "conv_id": cid,
                "customer_name": conv.get("customer_name") or psid,
                "page_id": page_id,
                "flow_id": flow_info["flow_id"],
                "flow_label": flow_info["flow_label"],
                "source": (kb_ans or {}).get("source") or flow_info["flow_id"].lower(),
                "topic": (kb_ans or {}).get("topic_key") or "",
                "closing_stage": (kb_ans or {}).get("closing_stage") or "",
                "reply_preview": reply_txt[:120],
                "dry_run": dry_run,
            })

        return pg_sent, pg_escalated, pg_drafts, pg_old, pg_ack, pg_grace, pg_dirty

    sent: list[dict[str, Any]] = []
    escalated: list[dict[str, Any]] = []
    drafts_ready: list[dict[str, Any]] = []
    skipped_old = 0
    skipped_ack_or_junk = 0
    skipped_human_grace = 0
    dirty_escalations: dict[str, str] = {}

    if len(by_page) <= 1 or client is not None:
        # Preserve single-thread deterministic execution for tiny batches or non-threadsafe fake test clients
        results = [_process_page_queue(pg_k, pg_items) for pg_k, pg_items in by_page.items()]
    else:
        with ThreadPoolExecutor(max_workers=min(6, len(by_page))) as pool:
            futs = [pool.submit(_process_page_queue, pg_k, pg_items) for pg_k, pg_items in by_page.items()]
            results = [f.result() for f in futs]

    for pg_sent, pg_esc, pg_dr, pg_old, pg_ack, pg_grace, pg_dirty in results:
        sent.extend(pg_sent)
        escalated.extend(pg_esc)
        drafts_ready.extend(pg_dr)
        skipped_old += pg_old
        skipped_ack_or_junk += pg_ack
        skipped_human_grace += pg_grace
        dirty_escalations.update(pg_dirty)

    for cid_dirty, reason_txt in dirty_escalations.items():
        update_single_conversation(store_path, cid_dirty, lambda c_cur, r=reason_txt: {**c_cur, "escalation_reason": r})

    send_errors = [e for e in escalated if e.get("is_send_error")]
    specialist_escalations = [e for e in escalated if not e.get("is_send_error")]
    if send_errors:
        record_ai_activity(
            "inbox_auto_reply_send_error",
            actor="Messenger Auto-Reply & Knowledge",
            access="write",
            status="ERROR",
            page_id=send_errors[0]["page_id"],
            summary=f"Auto-reply chưa gửi được qua Meta API ({len(send_errors)} hội thoại): {send_errors[0]['reason'][:160]}",
            error_message=send_errors[0]["reason"][:350],
            metadata={"send_errors": send_errors[:15]},
            store_path=activity_store,
        )
    if specialist_escalations:
        record_ai_activity(
            "inbox_specialist_escalation",
            actor="Messenger Auto-Reply & Knowledge",
            access="read",
            status="WARN",
            page_id=specialist_escalations[0]["page_id"],
            summary=f"Phát hiện {len(specialist_escalations)} tin nhắn cần chuyên môn Nhân viên/Dược sĩ xử lý.",
            metadata={"escalated": specialist_escalations[:15]},
            store_path=activity_store,
        )

    return {
        "ok": True,
        "sent_count": len(sent),
        "escalated_count": len(escalated),
        "drafts_ready_count": len(drafts_ready),
        "skipped_old_count": skipped_old,
        "skipped_ack_or_junk_count": skipped_ack_or_junk,
        "skipped_human_grace_count": skipped_human_grace,
        "sent": sent,
        "escalated": escalated,
        "drafts_ready": drafts_ready,
        "dry_run": dry_run,
    }


def collect_capi_candidates(
    conversations: list[dict[str, Any]],
    *,
    projects: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Aggregate potential / booked / confirmed-order Messenger threads ready to push to Meta CAPI."""
    proj_pixels: dict[str, str] = {}
    page_pixels: dict[str, str] = {}
    for p in projects or []:
        if not isinstance(p, dict):
            continue
        pix = [str(x).strip() for x in (p.get("pixel_ids") or []) if str(x).strip().isdigit()]
        if not pix:
            continue
        pid = str(p.get("project_id") or "")
        if pid:
            proj_pixels[pid] = pix[0]
        for pg in p.get("page_ids") or []:
            page_pixels[str(pg)] = pix[0]

    out: list[dict[str, Any]] = []
    for c in conversations or []:
        if not isinstance(c, dict):
            continue
        st = str(c.get("quality_stage") or "")
        if st == "JUNK":
            continue
        psid = str(c.get("psid") or "").strip()
        page_id = str(c.get("page_id") or "").strip()
        if not psid or not page_id:
            continue
        rev = int(c.get("revenue_vnd") or 0)
        det_rev = int(c.get("detected_order_vnd") or 0)
        eff_rev = rev if rev > 0 else det_rev
        is_booked = st == "BOOKED_OR_PHONE" or bool(c.get("has_phone")) or bool(c.get("has_booking_signal"))
        is_warm_deep = st == "DEEP_ENGAGED" and (bool(c.get("asked_price")) or int(c.get("customer_turns") or 0) >= 2)
        if not (eff_rev > 0 or is_booked or is_warm_deep):
            continue

        rec_event = "Purchase" if eff_rev > 0 else "LeadSubmitted"
        tier = "HOT_PURCHASE" if eff_rev > 0 else ("HOT_BOOKED" if is_booked else "WARM_DEEP")
        tier_rank = 0 if tier == "HOT_PURCHASE" else (1 if tier == "HOT_BOOKED" else 2)
        events_hist = c.get("capi_events") or []
        already_sent = any(
            str(ev.get("event_name") or "") == rec_event
            and (rec_event != "Purchase" or int(ev.get("value_vnd") or 0) == eff_rev)
            for ev in events_hist
            if isinstance(ev, dict)
        )
        dataset_id = proj_pixels.get(str(c.get("project_id") or "")) or page_pixels.get(page_id) or ""
        out.append({
            "conv_id": str(c.get("conv_id") or ""),
            "customer_name": str(c.get("customer_name") or psid),
            "psid": psid,
            "page_id": page_id,
            "page_name": str(c.get("page_name") or ""),
            "project_id": str(c.get("project_id") or ""),
            "project_name": str(c.get("project_name") or ""),
            "campaign_name": str((c.get("attribution") or {}).get("campaign_name") or ""),
            "ad_name": str((c.get("attribution") or {}).get("ad_name") or ""),
            "quality_stage": st,
            "quality_label": str(c.get("quality_label") or ""),
            "phone_masked": str(c.get("phone_masked") or ""),
            "tier": tier,
            "tier_rank": tier_rank,
            "recommended_event": rec_event,
            "recommended_value_vnd": eff_rev,
            "dataset_id": dataset_id,
            "already_sent_capi": already_sent,
            "capi_events_count": len(events_hist),
            "reason": (
                f"Phát hiện đơn {eff_rev:,}đ từ chat"
                if det_rev > 0 and rev == 0
                else (c.get("potential_reason") or c.get("quality_label") or "")
            ),
            "updated_time": str(c.get("updated_time") or ""),
            "link": str(c.get("link") or ""),
        })

    out.sort(key=lambda x: (1 if x["already_sent_capi"] else 0, x["tier_rank"], x["updated_time"]))
    # Put newest inside each (unsent/sent, tier) group
    out.sort(key=lambda x: str(x.get("updated_time") or ""), reverse=True)
    out.sort(key=lambda x: (1 if x["already_sent_capi"] else 0, x["tier_rank"]))
    return out


def push_capi_candidates_batch(
    config: MetaConfig,
    *,
    conv_ids: list[str] | None = None,
    dataset_id: str = "",
    project_id: str = "",
    only_hot: bool = True,
    force: bool = False,
    test_event_code: str = "",
    client: MetaClient | None = None,
    store_path: Path = DEFAULT_INBOX_STORE_PATH,
    projects_path: Path = DEFAULT_PROJECTS_PATH,
    activity_store: Path = DEFAULT_AI_ACTIVITY_PATH,
) -> dict[str, Any]:
    """Batch-push unsent potential/booked Messenger leads into Meta Business Messaging CAPI."""
    config.validate()
    from ads_core.cockpit_service import list_meta_projects

    projects = list_meta_projects(projects_path=projects_path)
    page_to_proj = {}
    proj_pages: set[str] | None = None
    for p in projects:
        for pg in p.get("page_ids") or []:
            page_to_proj[str(pg)] = p
        if project_id and project_id != "ALL" and p.get("project_id") == project_id:
            proj_pages = {str(x) for x in (p.get("page_ids") or [])}

    inbox_doc = read_inbox_view(store_path, page_ids=proj_pages)
    raw_convs = list((inbox_doc.get("conversations") or {}).values())

    enriched: list[dict[str, Any]] = []
    for c in raw_convs:
        if not isinstance(c, dict):
            continue
        pid_str = str(c.get("page_id") or "")
        proj = page_to_proj.get(pid_str) or {}
        c_copy = dict(c)
        c_copy.update(_classify_conversation_quality(c_copy.get("messages") or [], page_id=pid_str, manual_outcome=str(c_copy.get("manual_outcome") or "")))
        c_copy.setdefault("project_id", proj.get("project_id") or "")
        c_copy.setdefault("project_name", proj.get("name") or "")
        if project_id and project_id != "ALL" and str(c_copy.get("project_id") or "") != project_id:
            continue
        enriched.append(c_copy)

    candidates = collect_capi_candidates(enriched, projects=projects)
    wanted_set = {str(x).strip() for x in (conv_ids or []) if str(x).strip()}
    sent: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []

    for cand in candidates:
        cid = cand["conv_id"]
        if wanted_set and cid not in wanted_set:
            continue
        if not wanted_set and only_hot and cand["tier"] not in {"HOT_PURCHASE", "HOT_BOOKED"}:
            continue
        if cand["already_sent_capi"] and not force:
            skipped.append({"conv_id": cid, "customer_name": cand["customer_name"], "reason": "Đã bắn CAPI sự kiện này trước đó"})
            continue
        target_ds = str(dataset_id or cand.get("dataset_id") or "").strip()
        if not target_ds.isdigit():
            failed.append({"conv_id": cid, "customer_name": cand["customer_name"], "error": "Dự án chưa gắn Dataset ID hợp lệ."})
            continue
        try:
            res = send_messenger_conversion_event(
                cid,
                {
                    "dataset_id": target_ds,
                    "event_name": cand["recommended_event"],
                    "value_vnd": cand["recommended_value_vnd"],
                    "test_event_code": test_event_code,
                },
                config=config,
                client=client,
                store_path=store_path,
                activity_store=activity_store,
            )
            sent.append({
                "conv_id": cid,
                "customer_name": cand["customer_name"],
                "event_name": cand["recommended_event"],
                "value_vnd": cand["recommended_value_vnd"],
                "dataset_id": target_ds,
                "events_received": (res.get("receipt") or {}).get("events_received", 0),
            })
        except (MetaApiError, MetaValidationError) as exc:
            failed.append({"conv_id": cid, "customer_name": cand["customer_name"], "error": str(exc)})

    return {
        "ok": True,
        "sent_count": len(sent),
        "skipped_count": len(skipped),
        "failed_count": len(failed),
        "sent": sent,
        "skipped": skipped,
        "failed": failed,
    }


_SILENT_NUDGE_MARKER_RE = re.compile(
    r"(?:"
    r"còn\s*băn\s*khoăn\s*chỗ\s*nào"
    r"|cần\s*(?:bên\s*(?:mình|em|shop)|[a-zà-ỹ]{2,8})\s*(?:check\s*thêm|tư\s*vấn\s*thêm|hỗ\s*trợ\s*thêm)"
    r"|tiện\s*khung\s*nào"
    r"|mình\s*(?:xem|cân\s*nhắc|thấy)\s*sao\s*rồi"
    r"|còn\s*quan\s*tâm.*không\s*ạ"
    r"|chưa\s*kịp\s*hỏi\s*kỹ"
    r"|rảnh\s*khung\s*trưa\s*hay\s*chiều"
    r"|check\s*chuẩn\s*size"
    r"|gửi\s*ship\s*tận\s*nơi\s*luôn\s*ạ"
    r"|nếu\s*tiện\s*(?:bạn|chị|mình)\s*ghé\s*bên\s*(?:mình|em)\s*soi\s*da\s*miễn\s*phí"
    r"|sắp\s*xếp\s*thời\s*gian\s*ghé\s*bên\s*(?:mình|em)\s*soi\s*da\s*miễn\s*phí"
    r")",
    re.IGNORECASE,
)


def _is_silent_followup_text(text: str) -> bool:
    return bool(_SILENT_NUDGE_MARKER_RE.search(str(text or "").strip()))


def _is_active_vn_followup_hours(now_dt: datetime | None = None, *, warm_closing: bool = False) -> bool:
    """Active VN hours: 08:00-21:30 for cold follow-ups, 07:00-22:00 for fresh 10m warm closing rescues."""
    cur = now_dt or datetime.now(timezone.utc)
    if cur.tzinfo is None:
        cur = cur.replace(tzinfo=timezone.utc)
    vn = cur.astimezone(timezone(timedelta(hours=7)))
    minutes = vn.hour * 60 + vn.minute
    if warm_closing:
        return (7 * 60) <= minutes <= (22 * 60)
    return (8 * 60) <= minutes <= (21 * 60 + 30)


def collect_silent_lead_candidates(
    conversations: list[dict[str, Any]],
    *,
    scripts_doc: dict[str, Any] | None = None,
    min_silence_hours: float = 2.0,
    min_missing_close_minutes: float | None = None,
    max_window_hours: float = 23.5,
    now_dt: datetime | None = None,
    projects_path: Path = DEFAULT_PROJECTS_PATH,
    knowledge_dir: Path | None = None,
    knowledge_index_path: Path | None = None,
    use_llm: bool = False,
) -> list[dict[str, Any]]:
    """Find silent leads OR 'thiếu chốt' threads ready for closing rescue inside Meta's 24h window."""
    from ads_core.messenger_knowledge_service import analyze_conversation_closing_gap, craft_silent_followup_message

    cur_dt = now_dt or datetime.now(timezone.utc)
    if min_missing_close_minutes is None:
        try:
            eff_missing_mins = float(os.environ.get("KH_MISSING_CLOSE_MINUTES") or 10.0)
        except ValueError:
            eff_missing_mins = 10.0
    else:
        eff_missing_mins = max(0.0, float(min_missing_close_minutes))
    nudged_ledger = dict((scripts_doc or {}).get("silent_followup_sent") or {})
    candidates: list[dict[str, Any]] = []

    for c in conversations or []:
        if not isinstance(c, dict):
            continue
        st = str(c.get("quality_stage") or "")
        ov = str(c.get("manual_outcome") or "").upper()
        if st not in {"DEEP_ENGAGED", "PRICE_ONLY_OR_DROP"}:
            continue
        if ov in {"BOOKED", "CONVERTED", "BOOKED_OR_PHONE", "JUNK"}:
            continue
        if int(c.get("revenue_vnd") or 0) > 0 or int(c.get("detected_order_vnd") or 0) > 0:
            continue
        if c.get("needs_reply") or c.get("escalation_reason"):
            continue

        msgs = sorted(c.get("messages") or [], key=lambda m: str(m.get("created_time") or ""))
        if not msgs:
            continue
        last_msg = msgs[-1]
        if str(last_msg.get("sender_role") or "") != "page":
            continue
        if any(_ORDER_CANCELLED_RE.search(str(m.get("text") or "")) for m in msgs if str(m.get("sender_role") or "") == "page"):
            continue
        cust_msgs = [m for m in msgs if str(m.get("sender_role") or "") == "customer"]
        if not cust_msgs:
            continue
        last_cust = cust_msgs[-1]
        last_cust_idx = max(i for i, m in enumerate(msgs) if m is last_cust)
        trailing_page_msgs = [
            m for m in msgs[last_cust_idx + 1 :]
            if str(m.get("sender_role") or "") == "page" and str(m.get("text") or "").strip()
        ]
        real_page_replies = [
            m for m in trailing_page_msgs
            if not _is_automated_meta_greeting(str(m.get("text") or ""))
        ]
        if not real_page_replies:
            continue
        has_nudge_reply = any(_is_silent_followup_text(str(m.get("text") or "")) for m in real_page_replies)
        last_real_page = real_page_replies[-1]
        last_cust_text = str(last_cust.get("text") or "").strip()
        if _is_closing_ack_message(last_cust_text) or detect_specialist_escalation(last_cust_text):
            continue

        page_dt = _parse_iso_dt(str(last_real_page.get("created_time") or ""))
        cust_dt = _parse_iso_dt(str(last_cust.get("created_time") or ""))
        if page_dt is None or cust_dt is None:
            continue
        if page_dt.tzinfo is None:
            page_dt = page_dt.replace(tzinfo=timezone.utc)
        if cust_dt.tzinfo is None:
            cust_dt = cust_dt.replace(tzinfo=timezone.utc)

        silence_secs = max(0.0, (cur_dt - page_dt).total_seconds())
        silence_hours = silence_secs / 3600.0
        silence_minutes = silence_secs / 60.0
        cust_age_hours = max(0.0, (cur_dt - cust_dt).total_seconds() / 3600.0)
        if cust_age_hours > float(max_window_hours):
            continue

        closing_gap = analyze_conversation_closing_gap(c, projects_path=projects_path)
        if closing_gap.get("suppress_followup"):
            continue
        needs_closing = bool(closing_gap.get("needs_closing"))
        effective_min_mins = min(float(min_silence_hours) * 60.0, eff_missing_mins) if needs_closing else float(min_silence_hours) * 60.0
        if silence_minutes < effective_min_mins:
            continue

        page_id = str(c.get("page_id") or "")
        psid = str(c.get("psid") or "")
        cid = str(c.get("conv_id") or "")
        if not page_id or not psid:
            continue
        nudge_key = f"{page_id}:{psid}:{str(last_cust.get('created_time') or '')[:25]}"
        already_nudged = (nudge_key in nudged_ledger) or has_nudge_reply

        crafted = craft_silent_followup_message(
            c,
            projects_path=projects_path,
            knowledge_dir=knowledge_dir,
            index_path=knowledge_index_path,
            use_llm=use_llm,
            now_dt=cur_dt,
            closing_gap=closing_gap,
        )
        candidates.append({
            "conv_id": cid,
            "customer_name": str(c.get("customer_name") or psid),
            "psid": psid,
            "page_id": page_id,
            "page_name": str(c.get("page_name") or ""),
            "project_id": str(c.get("project_id") or ""),
            "project_name": str(c.get("project_name") or ""),
            "campaign_name": str((c.get("attribution") or {}).get("campaign_name") or ""),
            "ad_name": str((c.get("attribution") or {}).get("ad_name") or ""),
            "quality_stage": st,
            "quality_label": str(c.get("quality_label") or ""),
            "asked_price": bool(c.get("asked_price")),
            "silence_hours": round(silence_hours, 1),
            "silence_minutes": int(round(silence_minutes)),
            "window_remaining_hours": round(max(0.0, 24.0 - cust_age_hours), 1),
            "cust_age_minutes": int(round(cust_age_hours * 60.0)),
            "last_cust_time": str(last_cust.get("created_time") or ""),
            "last_page_text": str(last_real_page.get("text") or "")[:120],
            "last_cust_text": last_cust_text[:120],
            "closing_gap": closing_gap,
            "is_warm": bool(closing_gap.get("is_warm")),
            "rescue_mode": "closing_rescue" if needs_closing else "silent_followup",
            "suggested_nudge": crafted.get("nudge_text") or "",
            "closing_analysis": str(crafted.get("analysis") or ""),
            "nudge_source": crafted.get("source") or "",
            "already_nudged": already_nudged,
            "nudge_key": nudge_key,
            "link": str(c.get("link") or ""),
        })

    candidates.sort(key=lambda x: (1 if x["already_nudged"] else 0, 0 if (x.get("closing_gap") or {}).get("needs_closing") else 1, x["window_remaining_hours"], -x["silence_hours"]))
    return candidates


def dispatch_silent_lead_followups(
    config: MetaConfig,
    *,
    conv_ids: list[str] | None = None,
    custom_messages: dict[str, str] | None = None,
    project_id: str = "",
    min_silence_hours: float = 2.0,
    min_missing_close_minutes: float | None = None,
    max_window_hours: float = 23.5,
    respect_active_hours: bool = False,
    max_per_cycle: int = 0,
    now_dt: datetime | None = None,
    dry_run: bool = False,
    use_llm: bool = True,
    client: MetaClient | None = None,
    store_path: Path = DEFAULT_INBOX_STORE_PATH,
    scripts_path: Path | None = None,
    projects_path: Path = DEFAULT_PROJECTS_PATH,
    knowledge_dir: Path | None = None,
    knowledge_index_path: Path | None = None,
    activity_store: Path = DEFAULT_AI_ACTIVITY_PATH,
) -> dict[str, Any]:
    """Send 1 gentle contextual follow-up within Meta 24h window to silent non-booked leads."""
    config.validate()
    cur_dt = now_dt or datetime.now(timezone.utc)
    if respect_active_hours and not _is_active_vn_followup_hours(cur_dt, warm_closing=True):
        return {
            "ok": True,
            "sent_count": 0,
            "skipped_count": 0,
            "failed_count": 0,
            "sent": [],
            "skipped": [],
            "failed": [],
            "dry_run": dry_run,
            "quiet_hours_skipped": True,
        }
    from ads_core.cockpit_service import list_meta_projects

    s_path = _resolve_scripts_path(scripts_path)
    scripts_doc = _read_scripts_store(s_path)
    projects = list_meta_projects(projects_path=projects_path)
    page_to_proj = {str(pg): p for p in projects for pg in (p.get("page_ids") or [])}
    proj_pages: set[str] | None = None
    if project_id and project_id != "ALL":
        p_match = next((p for p in projects if p.get("project_id") == project_id), None)
        proj_pages = {str(x) for x in ((p_match or {}).get("page_ids") or [])}

    inbox_doc = read_inbox_view(store_path, page_ids=proj_pages)
    raw_convs = list((inbox_doc.get("conversations") or {}).values())

    enriched: list[dict[str, Any]] = []
    for c in raw_convs:
        if not isinstance(c, dict):
            continue
        pid_str = str(c.get("page_id") or "")
        proj = page_to_proj.get(pid_str) or {}
        c_copy = dict(c)
        c_copy.update(_classify_conversation_quality(c_copy.get("messages") or [], page_id=pid_str, manual_outcome=str(c_copy.get("manual_outcome") or "")))
        c_copy.setdefault("project_id", proj.get("project_id") or "")
        c_copy.setdefault("project_name", proj.get("name") or "")
        if project_id and project_id != "ALL" and str(c_copy.get("project_id") or "") != project_id:
            continue
        enriched.append(c_copy)

    candidates = collect_silent_lead_candidates(
        enriched,
        scripts_doc=scripts_doc,
        min_silence_hours=min_silence_hours,
        min_missing_close_minutes=min_missing_close_minutes,
        max_window_hours=max_window_hours,
        now_dt=cur_dt,
        projects_path=projects_path,
        knowledge_dir=knowledge_dir,
        knowledge_index_path=knowledge_index_path,
        use_llm=use_llm,
    )
    wanted = {str(x).strip() for x in (conv_ids or []) if str(x).strip()}
    overrides = custom_messages or {}
    now_iso = cur_dt.isoformat(timespec="seconds")

    sent: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []

    for cand in candidates:
        if max_per_cycle > 0 and len(sent) >= int(max_per_cycle):
            break
        cid = cand["conv_id"]
        if wanted and cid not in wanted:
            continue
        if not resolve_page_route(cand["page_id"], projects_path=projects_path).get("silent_followup_enabled", True):
            skipped.append({"conv_id": cid, "customer_name": cand["customer_name"], "reason": "Page này đang tắt nhắc khách im lặng"})
            continue
        if cand["already_nudged"]:
            skipped.append({"conv_id": cid, "customer_name": cand["customer_name"], "reason": "Đã gửi tin nhắc cho lượt im lặng này rồi"})
            continue
        if respect_active_hours and not _is_active_vn_followup_hours(cur_dt, warm_closing=False):
            is_fresh_warm_rescue = (
                cand.get("rescue_mode") == "closing_rescue"
                and int(cand.get("cust_age_minutes") or 9999) <= 240
            )
            if not is_fresh_warm_rescue:
                skipped.append({"conv_id": cid, "customer_name": cand["customer_name"], "reason": "Ngoài khung giờ 08:00-21:30 cho nhắc nguội"})
                continue
        msg_txt = str(overrides.get(cid) or cand["suggested_nudge"] or "").strip()
        if not msg_txt:
            continue
        if not dry_run:
            try:
                send_messenger_reply(
                    cid,
                    msg_txt,
                    config=config,
                    client=client,
                    store_path=store_path,
                    activity_store=activity_store,
                )
            except (MetaApiError, MetaValidationError) as exc:
                failed.append({"conv_id": cid, "customer_name": cand["customer_name"], "error": str(exc)})
                continue
            with _SCRIPTS_LOCK:
                s_doc = _read_scripts_store(s_path)
                ledger = _prune_time_ledger(dict(s_doc.get("silent_followup_sent") or {}), datetime.now(timezone.utc), max_age_hours=72.0)
                ledger[cand["nudge_key"]] = now_iso
                s_doc["silent_followup_sent"] = ledger
                _write_json_atomic(s_path, s_doc)
        sent.append({
            "conv_id": cid,
            "customer_name": cand["customer_name"],
            "page_id": cand["page_id"],
            "silence_hours": cand["silence_hours"],
            "window_remaining_hours": cand["window_remaining_hours"],
            "rescue_mode": cand.get("rescue_mode") or "silent_followup",
            "is_warm": bool(cand.get("is_warm")),
            "closing_gap": cand.get("closing_gap") or {},
            "closing_analysis": cand.get("closing_analysis") or "",
            "nudge_text": msg_txt,
            "dry_run": dry_run,
        })

    if sent and not dry_run:
        record_ai_activity(
            "inbox_silent_followup",
            actor="Messenger Sales Follow-Up",
            access="write",
            status="OK",
            page_id=sent[0]["page_id"],
            summary=f"Đã gửi tin nhắc lại nhẹ nhàng (trong 24h) cho {len(sent)} khách im lặng.",
            metadata={"sent": sent[:15]},
            store_path=activity_store,
        )

    return {
        "ok": True,
        "sent_count": len(sent),
        "skipped_count": len(skipped),
        "failed_count": len(failed),
        "sent": sent,
        "skipped": skipped,
        "failed": failed,
        "dry_run": dry_run,
    }


def compute_inbox_distillation(
    conversations: list[dict[str, Any]],
    ad_funnel_rows: list[dict[str, Any]],
    *,
    campaign_rows: list[dict[str, Any]] | None = None,
    scripts_doc: dict[str, Any] | None = None,
    projects: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Distill actionable Inbox conversion funnels, potential vs spam screening & per-campaign verdicts."""
    convs = conversations or []
    total = len(convs)
    deep = sum(1 for c in convs if c.get("quality_stage") == "DEEP_ENGAGED")
    booked = sum(1 for c in convs if c.get("quality_stage") == "BOOKED_OR_PHONE")
    potential = deep + booked
    drops = sum(1 for c in convs if c.get("quality_stage") == "PRICE_ONLY_OR_DROP")
    junk = sum(1 for c in convs if c.get("quality_stage") == "JUNK")
    needs_rep = sum(1 for c in convs if c.get("needs_reply"))
    sla_convs = [c for c in convs if c.get("needs_reply_sla_10m")]
    sla_convs.sort(key=lambda c: -int(c.get("wait_minutes") or 0))
    wait_vals = [int(c.get("wait_minutes") or 0) for c in convs if c.get("needs_reply")]

    topic_defs = [
        ("price", "Hỏi giá / Chi phí / Khuyến mãi", ("giá", "bao nhiêu", "bn", "chi phí", "nhiêu tiền", "bảng giá"), "Báo khoảng giá thật theo dự án + 1 điểm chạm niềm tin và dẫn sang chốt lịch/lên đơn."),
        ("peel", "Sợ Peel da bong tróc / Nghỉ làm", ("peel", "bong tróc", "không bong", "nghỉ làm", "đi làm"), "Trấn an không bong mảng lớn, đi làm bình thường + mời kiểm tra trực tiếp."),
        ("acne", "Mụn ẩn / Bít tắc / Lấy nhân mụn", ("mụn ẩn", "bít tắc", "nặn mụn", "nhân mụn", "đẩy mụn", "bảo hành"), "Tư vấn gói phù hợp tình trạng + cam kết lấy kỹ/bảo hành rõ ràng."),
        ("meso", "Meso 0 kim / Tinh chất / Số buổi", ("meso", "0 kim", "không kim", "tinh chất", "căng bóng"), "Cam kết nguyên seal/an toàn + báo rõ liệu trình và mời đặt lịch."),
        ("booking", "Hỏi địa chỉ / Đặt lịch / Giao nhận", ("đặt lịch", "hẹn", "địa chỉ", "ở đâu", "mấy giờ", "qua tiệm", "ship"), "Chốt ngay khung giờ hoặc địa chỉ + xin SĐT xác nhận."),
        ("ecom_size", "Size / Mẫu mã / Đổi trả / Ship", ("size", "mẫu", "màu", "vừa không", "đổi trả", "freeship"), "Canh chuẩn size/mẫu theo thông số + cam kết đổi trả & xin thông tin giao hàng."),
    ]
    topic_stats: list[dict[str, Any]] = []
    for key, label, kws, rec in topic_defs:
        matched = []
        for c in convs:
            cust_text = " ".join(
                str(m.get("text") or "").lower()
                for m in (c.get("messages") or [])
                if m.get("sender_role") == "customer"
            )
            if not cust_text:
                cust_text = str(c.get("snippet") or "").lower()
            if any(kw in cust_text for kw in kws):
                matched.append(c)
        if not matched:
            continue
        m_cnt = len(matched)
        m_drop = sum(1 for c in matched if c.get("quality_stage") == "PRICE_ONLY_OR_DROP")
        m_book = sum(1 for c in matched if c.get("quality_stage") == "BOOKED_OR_PHONE")
        topic_stats.append({
            "key": key,
            "label": label,
            "count": m_cnt,
            "drop_count": m_drop,
            "booked_count": m_book,
            "drop_rate_pct": round((m_drop / m_cnt) * 100, 1),
            "recommended_reply": rec,
        })
    topic_stats.sort(key=lambda x: (-x["count"], -x["drop_count"]))

    ad_rules = (scripts_doc or {}).get("ad_rules") or {}
    ad_verdicts: list[dict[str, Any]] = []
    for row in (ad_funnel_rows or [])[:15]:
        aid = str(row.get("ad_id") or "")
        started = int(row.get("started") or 0)
        rep = int(row.get("replied_7d") or 0)
        d2 = int(row.get("depth_2") or 0)
        ib_book = int(row.get("inbox_booked_or_phone") or 0)
        ib_drop = int(row.get("inbox_price_drop") or 0)
        rule = ad_rules.get(aid) or {}
        if ib_book > 0 or (d2 >= 3 and float(row.get("depth2_rate_pct") or 0) >= 50):
            note = "Kéo tin chất lượng & chat sâu tốt -> Giữ script, chuẩn hóa thành mẫu chào tự động."
        elif ib_drop >= 2 and ib_book == 0:
            note = "Nhiều ca hỏi giá rồi im -> Gắn Quick Reply 3 nút chọn nhu cầu ngay giây đầu."
        elif started > 0 and rep == 0:
            note = "Khách mở chat nhưng chưa rep lại -> Cần bật lời chào tự động + câu hỏi mở ngắn."
        elif float(row.get("spend") or 0) >= 3.0 and started == 0:
            note = "Chi tiêu cao nhưng chưa ra tin -> Kiểm tra lại Creative / CTA."
        else:
            note = "Đang theo dõi thêm dữ liệu hội thoại."
        ad_verdicts.append({
            "ad_id": aid,
            "ad_name": row.get("ad_name") or aid,
            "campaign_name": row.get("campaign_name") or "",
            "funnel_tag": row.get("funnel_tag") or "",
            "spend_vnd": int(row.get("spend_vnd") or 0),
            "started": started,
            "replied_7d": rep,
            "depth_2": d2,
            "depth2_rate_pct": float(row.get("depth2_rate_pct") or 0),
            "inbox_booked_or_phone": ib_book,
            "inbox_price_drop": ib_drop,
            "has_script": bool(rule.get("greeting_text")),
            "auto_reply_enabled": bool(rule.get("auto_reply_enabled")),
            "distilled_note": note,
        })

    potential_leads = [
        {
            "conv_id": c.get("conv_id"),
            "customer_name": c.get("customer_name"),
            "psid": c.get("psid") or "",
            "page_id": c.get("page_id") or "",
            "page_name": c.get("page_name") or "",
            "project_id": c.get("project_id") or "unassigned",
            "project_name": c.get("project_name") or "Chưa gắn Dự án",
            "campaign_id": (c.get("attribution") or {}).get("campaign_id") or "",
            "campaign_name": (c.get("attribution") or {}).get("campaign_name") or "",
            "ad_id": (c.get("attribution") or {}).get("ad_id") or "",
            "ad_name": (c.get("attribution") or {}).get("ad_name") or "",
            "quality_stage": c.get("quality_stage"),
            "quality_label": c.get("quality_label"),
            "phone_masked": c.get("phone_masked") or "",
            "potential_reason": c.get("potential_reason") or c.get("quality_label") or "",
            "snippet": c.get("snippet") or c.get("opening_text") or "",
            "updated_time": c.get("updated_time") or "",
            "link": c.get("link") or "",
        }
        for c in convs
        if c.get("quality_stage") in {"BOOKED_OR_PHONE", "DEEP_ENGAGED"}
    ]
    potential_leads.sort(key=lambda x: (0 if x["quality_stage"] == "BOOKED_OR_PHONE" else 1, str(x.get("updated_time") or "")), reverse=False)
    # Keep newest inside each tier
    potential_leads.sort(key=lambda x: str(x.get("updated_time") or ""), reverse=True)
    potential_leads.sort(key=lambda x: 0 if x["quality_stage"] == "BOOKED_OR_PHONE" else 1)

    spam_users_to_block = [
        {
            "conv_id": c.get("conv_id"),
            "customer_name": c.get("customer_name"),
            "psid": c.get("psid") or "",
            "page_id": c.get("page_id") or "",
            "page_name": c.get("page_name") or "",
            "project_id": c.get("project_id") or "unassigned",
            "project_name": c.get("project_name") or "Chưa gắn Dự án",
            "campaign_id": (c.get("attribution") or {}).get("campaign_id") or "",
            "campaign_name": (c.get("attribution") or {}).get("campaign_name") or "",
            "ad_id": (c.get("attribution") or {}).get("ad_id") or "",
            "ad_name": (c.get("attribution") or {}).get("ad_name") or "",
            "spam_reason": c.get("spam_reason") or "Tin rác / Không nhu cầu",
            "snippet": c.get("snippet") or c.get("opening_text") or "",
            "updated_time": c.get("updated_time") or "",
            "link": c.get("link") or "",
        }
        for c in convs
        if c.get("quality_stage") == "JUNK"
    ]

    from ads_core.messenger_flow_router import summarize_flow_breakdown

    capi_candidates = collect_capi_candidates(convs, projects=projects)
    silent_leads = collect_silent_lead_candidates(convs, scripts_doc=scripts_doc, use_llm=False)
    flow_breakdown = summarize_flow_breakdown(convs)

    return {
        "funnel": {
            "inbox_total": total,
            "deep_engaged": deep,
            "booked_or_phone": booked,
            "potential_total": potential,
            "price_drop": drops,
            "junk_total": junk,
            "needs_reply": needs_rep,
            "sla_10m": len(sla_convs),
            "capi_pending_count": sum(1 for x in capi_candidates if not x.get("already_sent_capi")),
            "silent_pending_count": sum(1 for x in silent_leads if not x.get("already_nudged")),
            "missing_close_count": sum(1 for x in silent_leads if not x.get("already_nudged") and (x.get("closing_gap") or {}).get("needs_closing")),
            "potential_rate_pct": round((potential / total) * 100, 1) if total > 0 else 0.0,
            "deep_rate_pct": round((deep / total) * 100, 1) if total > 0 else 0.0,
            "booked_rate_pct": round((booked / total) * 100, 1) if total > 0 else 0.0,
            "drop_rate_pct": round((drops / total) * 100, 1) if total > 0 else 0.0,
            "junk_rate_pct": round((junk / total) * 100, 1) if total > 0 else 0.0,
            "avg_wait_minutes": round(sum(wait_vals) / len(wait_vals), 1) if wait_vals else 0.0,
        },
        "flow_breakdown": flow_breakdown,
        "urgent_sla": [
            {
                "conv_id": c.get("conv_id"),
                "customer_name": c.get("customer_name"),
                "page_name": c.get("page_name"),
                "flow_id": c.get("flow_id") or "",
                "flow_label": c.get("flow_label") or "",
                "wait_minutes": int(c.get("wait_minutes") or 0),
                "snippet": c.get("snippet") or "",
                "ad_name": (c.get("attribution") or {}).get("ad_name") or "",
            }
            for c in sla_convs[:8]
        ],
        "campaign_verdicts": list(campaign_rows or []),
        "potential_leads": potential_leads[:40],
        "capi_candidates": capi_candidates[:40],
        "silent_leads": silent_leads[:30],
        "spam_users_to_block": spam_users_to_block[:40],
        "top_topics": topic_stats,
        "ad_verdicts": ad_verdicts,
    }


def auto_push_booked_capi_events(
    config: MetaConfig,
    *,
    store_path: Path = DEFAULT_INBOX_STORE_PATH,
    projects_path: Path = DEFAULT_PROJECTS_PATH,
    activity_store: Path = DEFAULT_AI_ACTIVITY_PATH,
    client: MetaClient | None = None,
) -> dict[str, Any]:
    """Automatically push unsent HOT_BOOKED/HOT_PURCHASE CAPI events for projects with auto_capi_enabled=True."""
    from ads_core.project_module_service import list_project_modules

    mods = list_project_modules(meta_projects_path=projects_path).get("modules") or []
    total_sent = 0
    results: list[dict[str, Any]] = []
    for mod in mods:
        man = mod.get("manifest") or {}
        if not bool(man.get("auto_capi_enabled", False)):
            continue
        ds_id = str(man.get("dataset_id") or (man.get("pixel_ids") or [""])[0] or "").strip()
        if not ds_id.isdigit():
            continue
        res = push_capi_candidates_batch(
            config,
            dataset_id=ds_id,
            project_id=mod["project_id"],
            only_hot=True,
            force=False,
            client=client,
            store_path=store_path,
            projects_path=projects_path,
            activity_store=activity_store,
        )
        cnt = int(res.get("sent_count") or 0)
        total_sent += cnt
        if cnt or res.get("failed_count"):
            results.append({"project_id": mod["project_id"], "dataset_id": ds_id, "sent_count": cnt, "failed_count": int(res.get("failed_count") or 0)})
    return {"ok": True, "sent_count": total_sent, "projects": results}
