"""Project Voice Knowledge Synthesizer & Creative/Video-Aware Messenger Auto-Script Builder.

Connects three core flows:
1. Learn real Page staff tone, xưng hô, and winning Q&A patterns from synced Inbox threads
   into one clean Markdown knowledge file per Project (`project_knowledge/<project_id>.md`).
2. When launching or analyzing a Messaging campaign/ad, inspect the Ad's real post caption,
   image OCR, and Video/Reel storyboard + Faster-Whisper transcript, combine with the Project's
   knowledge file, and auto-generate per-ad greeting + 3 Quick Replies + follow-up canned reply.
3. Power Webhook auto-replies grounded directly in the Project's learned voice & knowledge file.
"""

from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

from ads_core.ai_activity_service import DEFAULT_AI_ACTIVITY_PATH, record_ai_activity
from ads_core.cockpit_service import DEFAULT_PROJECTS_PATH, list_meta_projects
from ads_core.meta_service import MetaApiError, MetaClient, MetaConfig, MetaValidationError, get_page_client
from ads_core.page_audit_service import DEFAULT_PAGE_AUDITS_PATH, _gemini_ocr_images, _resolve_gemini_model

DEFAULT_KNOWLEDGE_DIR = Path(__file__).resolve().parent.parent / "project_knowledge"
DEFAULT_KNOWLEDGE_INDEX_PATH = Path(__file__).resolve().parent.parent / ".web_state" / "project_reply_knowledge.json"
_KNOWLEDGE_LOCK = threading.RLock()

_PHONE_MASK_RE = re.compile(r"(?<!\d)(?:\+?84|0)(?:3|5|7|8|9)(?:[\s.\-]*\d){8}(?!\d)")
_PRICE_AMOUNT_RE = re.compile(r"\b(\d{2,4})\s?(?:k|K|nghìn|ngàn|000đ|000d|đ)\b")
_AUTOMATED_PAGE_NOISE_PATTERNS = (
    "hãy gọi ngay để được phục vụ nhanh hơn",
    "bạn có thắc mắc nào cần trao đổi thêm với chúng tôi không",
    "chúng tôi có thể giúp gì cho bạn",
    "auto-label added",
    "lead stage set to",
    "order status marked as",
    "replied to your automated welcome message",
    "visit messaging settings",
    "bên chúng tôi",
    "của chúng tôi",
    "nhắn cho shop để biết về peel 0 bong nhé ạ",
    "bạn lo peel da sẽ bong tróc",
    "bên kia page cũ ko có báo tin nhắn",
    "giờ c mới thấy nhảy tn",
    "đã gửi một tệp đính kèm",
    "túi mù tặng quà",
)
_ONE_OFF_SCHEDULE_RE = re.compile(
    r"^(?:uh\s+)?(?:ok\s+)?(?:c|chị|e|em|mình|bên mình)\s+hẹn\s+(?:e|em|bạn|chị)\s+ghé",
    re.IGNORECASE,
)
_ONE_OFF_ORDER_OR_RECEIPT_RE = re.compile(
    r"(?:^|\b)(?:đơn\s+của\s+(?:e|em|b|bạn|c|chị|a|anh)|cảm\s+ơn\s+(?:e|em|bạn|chị|anh)\s+đã\s+mua|"
    r"freeship|free\s*ship|mã\s+vận\s+đơn|để\s+(?:m|mình|c|chị|e|em)\s+dặn\s+ship|"
    r"stk\s*[:\d]|số\s+tài\s+khoản|đã\s+nhận\s+ck|bên\s+(?:c|chị|e|em)\s+đã\s+gửi\s+hàng|còn\s+hàng\s+(?:chị|anh|e|em|bạn)\s+nha)(?:\b|$)",
    re.IGNORECASE,
)
_PERSONAL_VOCATIVE_RE = re.compile(
    r"(?:^|\s)(?:nha\s+)?([A-ZÀ-Ỹ][a-zà-ỹ]{1,12}\s+[A-ZÀ-Ỹ][a-zà-ỹ]{1,12})\s+ơi\b",
)


def _is_automated_page_noise(text: str) -> bool:
    norm = " ".join(str(text or "").strip().lower().split())
    if not norm or len(norm) < 8:
        return True
    if norm.startswith(("http://", "https://")) and " " not in norm:
        return True
    if any(pat in norm for pat in _AUTOMATED_PAGE_NOISE_PATTERNS):
        return True
    return False


def _is_thread_specific_schedule(text: str, *, customer_name: str = "") -> bool:
    raw = " ".join(str(text or "").strip().split())
    norm = raw.lower()
    if _ONE_OFF_SCHEDULE_RE.search(norm) or _ONE_OFF_ORDER_OR_RECEIPT_RE.search(norm):
        return True
    if _PERSONAL_VOCATIVE_RE.search(raw):
        return True
    if customer_name:
        for part in str(customer_name).strip().split():
            tok = part.strip().lower()
            if len(tok) >= 3 and re.search(rf"\b{re.escape(tok)}\s+ơi\b", norm):
                return True
    return False


def _resolve_knowledge_dir(knowledge_dir: Path | None = None) -> Path:
    if knowledge_dir is not None:
        return Path(knowledge_dir)
    env_dir = str(os.environ.get("PROJECT_KNOWLEDGE_DIR") or "").strip()
    return Path(env_dir) if env_dir else DEFAULT_KNOWLEDGE_DIR


def _resolve_knowledge_index_path(index_path: Path | None = None) -> Path:
    if index_path is not None:
        return Path(index_path)
    env_path = str(os.environ.get("PROJECT_KNOWLEDGE_INDEX_PATH") or "").strip()
    return Path(env_path) if env_path else DEFAULT_KNOWLEDGE_INDEX_PATH


def _read_json_safe(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}


def _write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _write_text_atomic(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    tmp.replace(path)


def _mask_pii(text: str) -> str:
    return _PHONE_MASK_RE.sub("[SĐT_KHÁCH]", str(text or "")).strip()


def _detect_topic_labels(text: str, *, model_kind: str = "") -> list[str]:
    from ads_core.messenger_attribution_service import _TOPIC_RULES

    low = str(text or "").lower()
    mk = str(model_kind or "").strip().upper()
    scored: list[tuple[int, int, str]] = []
    for idx, (tag, kws) in enumerate(_TOPIC_RULES):
        if tag == "fashion_lyia" and mk in {"SPA_MESSAGING", "HYBRID"}:
            continue
        hits = sum(low.count(kw) for kw in kws)
        if hits > 0:
            scored.append((-hits, idx, tag))
    scored.sort()
    tags = [t for _, _, t in scored]
    if any(k in low for k in ("giá", "gia ", "gia s", "bao nhiêu", "bao nhieu", "bnhiu", "bn ", "bn?", "bảng giá", "bang gia", "ưu đãi", "combo")):
        tags.append("pricing")
    if any(k in low for k in ("địa chỉ", "dia chi", "ở đâu", "o dau", "phan thiết", "đặt lịch", "dat lich", "mấy giờ", "hẹn")):
        tags.append("booking_address")
    return tags or ["general"]


def _topic_display_name(topic: str) -> str:
    return {
        "peel_no_peel": "Peel da sinh học / Không bong tróc",
        "detox_co2": "Detox CO2 / Làm sạch sâu",
        "hidden_acne": "Mụn ẩn / Bít tắc / Lấy nhân mụn",
        "meso_needle_free": "Meso 0 kim / Cấy tinh chất",
        "hair_removal": "Triệt lông công nghệ cao",
        "recovery_clinic": "Phục hồi da / Chăm sóc chuẩn y khoa",
        "fashion_lyia": "Thời trang / Size / Mẫu đồ LYIA",
        "pricing": "Báo giá & Gói ưu đãi",
        "booking_address": "Đặt lịch & Địa chỉ tiệm",
        "general": "Chăm sóc & Tư vấn chung",
    }.get(topic, topic)


def _call_deepseek_text(prompt: str, *, json_mode: bool = False) -> str:
    ds_key = str(os.environ.get("DEEPSEEK_API_KEY") or "").strip()
    if not ds_key:
        return ""
    base = str(os.environ.get("DEEPSEEK_BASE_URL") or "https://api.deepseek.com").strip().rstrip("/")
    model = str(os.environ.get("DEEPSEEK_MODEL") or "deepseek-chat").strip() or "deepseek-chat"
    payload: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.25,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    try:
        req = Request(
            f"{base}/v1/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {ds_key}"},
            method="POST",
        )
        with urlopen(req, timeout=14) as resp:
            raw = json.loads(resp.read().decode("utf-8", errors="replace"))
        txt = str((((raw.get("choices") or [{}])[0]).get("message") or {}).get("content") or "").strip()
        return re.sub(r"^```(?:json|markdown|md)?\s*|\s*```$", "", txt, flags=re.IGNORECASE).strip()
    except Exception:
        return ""


def _call_gemini_text(prompt: str, *, json_mode: bool = False) -> str:
    from urllib.error import HTTPError

    api_key = str(os.environ.get("AI_API_KEY") or os.environ.get("GEMINI_API_KEY") or "").strip()
    if api_key and api_key != "your_openai_or_gemini_key_here":
        candidates = list(dict.fromkeys([
            _resolve_gemini_model(),
            "gemini-3-flash-preview",
            "gemini-3.1-flash-lite",
        ]))
        gen_cfg: dict[str, Any] = {"temperature": 0.25}
        if json_mode:
            gen_cfg["responseMimeType"] = "application/json"
        body = json.dumps(
            {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": gen_cfg},
            ensure_ascii=False,
        ).encode("utf-8")
        for model in candidates:
            endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
            try:
                req = Request(endpoint, data=body, headers={"Content-Type": "application/json"}, method="POST")
                with urlopen(req, timeout=8) as resp:
                    raw = json.loads(resp.read().decode("utf-8", errors="replace"))
                parts = (raw.get("candidates", [{}])[0].get("content", {}) or {}).get("parts") or []
                txt = "".join(str(p.get("text") or "") for p in parts if isinstance(p, dict)).strip()
                cleaned = re.sub(r"^```(?:json|markdown|md)?\s*|\s*```$", "", txt, flags=re.IGNORECASE).strip()
                if cleaned:
                    return cleaned
            except HTTPError as he:
                # If quota exceeded (429), immediately fail over to DeepSeek instead of stalling on sibling models
                if getattr(he, "code", None) == 429 and str(os.environ.get("DEEPSEEK_API_KEY") or "").strip():
                    break
                continue
            except Exception:
                continue
    return _call_deepseek_text(prompt, json_mode=json_mode)


def extract_project_tone_and_qa(
    project_obj: dict[str, Any],
    conversations: list[dict[str, Any]],
) -> dict[str, Any]:
    """Extract genuine brand xưng hô, tone cues, prices, and Q&A pairs from Page replies in a Project."""
    page_ids = {str(x) for x in (project_obj.get("page_ids") or [])}
    model_kind = str(project_obj.get("model") or "SPA_MESSAGING").upper()
    proj_name = str(project_obj.get("name") or project_obj.get("project_id") or "Dự án")

    proj_convs = [
        c
        for c in (conversations or [])
        if isinstance(c, dict)
        and (not page_ids or str(c.get("page_id") or "") in page_ids)
        and str(c.get("quality_stage") or "") != "JUNK"
    ]
    # Rank converted/deep threads first so winning staff phrasing leads
    stage_rank = {"BOOKED_OR_PHONE": 0, "DEEP_ENGAGED": 1, "PRICE_ONLY_OR_DROP": 2}
    proj_convs.sort(
        key=lambda c: (
            stage_rank.get(str(c.get("quality_stage") or ""), 3),
            -int(c.get("page_turns") or 0),
            str(c.get("updated_time") or ""),
        )
    )

    page_texts: list[str] = []
    qa_by_topic: dict[str, list[dict[str, str]]] = {}
    price_mentions: dict[str, int] = {}
    winning_dialogues: list[dict[str, Any]] = []

    for conv in proj_convs:
        msgs = sorted(conv.get("messages") or [], key=lambda m: str(m.get("created_time") or ""))
        if not msgs:
            continue
        last_cust = ""
        clean_turns: list[str] = []
        for m in msgs:
            role = str(m.get("sender_role") or "")
            txt = _mask_pii(str(m.get("text") or ""))
            if not txt:
                continue
            if role == "customer":
                if txt.strip().lower() != "bắt đầu":
                    clean_turns.append(f"Khách: {txt[:180]}")
                last_cust = f"{last_cust} {txt}".strip() if last_cust else txt
            elif role == "page":
                if _is_automated_page_noise(txt) or _ONE_OFF_ORDER_OR_RECEIPT_RE.search(txt) or _PERSONAL_VOCATIVE_RE.search(txt):
                    continue
                clean_turns.append(f"Page: {txt[:240]}")
                page_texts.append(txt)
                for pm in _PRICE_AMOUNT_RE.findall(txt):
                    token = f"{pm}K" if int(pm) >= 50 else pm
                    price_mentions[token] = price_mentions.get(token, 0) + 1
                clean_cust = last_cust.strip()
                cust_full_name = str(conv.get("customer_name") or "").strip()
                if (
                    len(clean_cust) >= 6
                    and clean_cust.lower() not in {"dạ ạ", "dạ vâng", "ok ạ", "ok shop", "cảm ơn", "cam on"}
                    and len(txt) >= 12
                    and not _is_thread_specific_schedule(txt, customer_name=cust_full_name)
                ):
                    topics = _detect_topic_labels(f"{last_cust} {txt}", model_kind=model_kind)
                    primary_topic = topics[0]
                    if primary_topic != "general":
                        bucket = qa_by_topic.setdefault(primary_topic, [])
                        if len(bucket) < 3:
                            bucket.append(
                                {
                                    "customer": last_cust[:180],
                                    "page_reply": txt[:280],
                                    "stage": str(conv.get("quality_stage") or ""),
                                }
                            )
                    last_cust = ""
                elif last_cust:
                    last_cust = ""
        if (
            len(winning_dialogues) < 6
            and str(conv.get("quality_stage") or "") in {"BOOKED_OR_PHONE", "DEEP_ENGAGED"}
            and sum(1 for t in clean_turns if t.startswith("Page:")) >= 2
            and sum(1 for t in clean_turns if t.startswith("Khách:")) >= 2
        ):
            winning_dialogues.append(
                {
                    "stage": str(conv.get("quality_stage") or ""),
                    "turns": clean_turns[-8:],
                }
            )

    joined_page = " ".join(page_texts).lower()
    self_counts = {
        "bên mình": joined_page.count("bên mình") + joined_page.count("ben minh"),
        "bên em": joined_page.count("bên em") + joined_page.count("ben em") + joined_page.count("bên e"),
        "bên chị": joined_page.count("bên chị") + joined_page.count("bên c"),
        "em": len(re.findall(r"\bem\b|\be\b", joined_page)),
        "shop": joined_page.count("shop"),
        "nhà thuốc": joined_page.count("nhà thuốc") + joined_page.count("nha thuoc"),
    }
    cust_counts = {
        "chị": len(re.findall(r"\bchị\b|\bchi\b", joined_page)),
        "bạn": len(re.findall(r"\bbạn\b|\bban\b", joined_page)),
        "anh/chị": joined_page.count("anh/chị") + joined_page.count("anh chị"),
    }
    da_count = len(re.findall(r"\bdạ\b|\bạ\b", joined_page))

    spa_score = self_counts["bên mình"] + self_counts["bên em"] + self_counts["bên chị"] + self_counts["nhà thuốc"]
    if model_kind == "PIXEL_ECOM" and self_counts["shop"] >= spa_score:
        brand_self = "shop"
    elif self_counts["bên mình"] > max(self_counts["bên em"], self_counts["shop"]):
        brand_self = "bên mình"
    elif self_counts["nhà thuốc"] >= 3 and self_counts["nhà thuốc"] >= self_counts["bên em"]:
        brand_self = "bên em (Nhà thuốc)"
    elif spa_score > 0 or model_kind != "PIXEL_ECOM":
        brand_self = "bên em"
    else:
        brand_self = "shop"

    if cust_counts["chị"] >= cust_counts["bạn"]:
        cust_addr = "chị"
    else:
        cust_addr = "bạn"

    polite = "Lễ phép, có 'Dạ / ạ' nhẹ nhàng" if (da_count >= 2 or not page_texts) else "Thân thiện, tự nhiên, đi thẳng vấn đề"
    avg_len = round(sum(len(t) for t in page_texts) / len(page_texts)) if page_texts else 110
    top_prices = [k for k, _ in sorted(price_mentions.items(), key=lambda kv: -kv[1])[:5]]

    # Build canonical auto-reply snippets per topic from real Page replies (fallback cleanly if none)
    topic_faq: dict[str, dict[str, str]] = {}
    for tkey, pairs in qa_by_topic.items():
        if tkey == "general" or not pairs:
            continue
        best = pairs[0]
        topic_faq[tkey] = {
            "label": _topic_display_name(tkey),
            "sample_question": best["customer"],
            "winning_reply": best["page_reply"],
        }

    # Ensure core defaults exist matching brand voice even before rich chat history accumulates
    if model_kind == "PIXEL_ECOM":
        default_greeting = f"Dạ chào {cust_addr}, {brand_self} gửi thông tin mẫu sản phẩm & size để {cust_addr} chọn nha:"
    else:
        default_greeting = f"Dạ chào {cust_addr}, {brand_self} gửi thông tin tư vấn chi tiết tình trạng da & ưu đãi cho {cust_addr} ạ:"

    return {
        "project_id": str(project_obj.get("project_id") or ""),
        "project_name": proj_name,
        "model": model_kind,
        "page_ids": list(page_ids),
        "learned_conversations_count": len([c for c in proj_convs if int(c.get("page_turns") or 0) > 0]),
        "total_project_conversations": len(proj_convs),
        "tone_profile": {
            "brand_self_ref": brand_self,
            "customer_address": cust_addr,
            "politeness_style": polite,
            "avg_reply_chars": avg_len,
            "default_greeting": default_greeting,
            "top_price_anchors": top_prices,
            "xung_ho_rules": (
                "Khách xưng 'em' -> xưng 'chị'/'bên mình' gọi 'em'; Khách xưng 'chị' hoặc chung chung -> xưng 'em'/'bên em' gọi 'chị'/'bạn'; đuôi câu nhẹ nhàng 'ạ'/'nha'."
                if model_kind != "PIXEL_ECOM"
                else "Khách xưng 'em/chị/bạn' -> linh hoạt theo khách, tự xưng 'shop/bên em', gọn gàng thân thiện với 'ạ/nha'."
            ),
        },
        "qa_by_topic": qa_by_topic,
        "winning_dialogues": winning_dialogues,
        "topic_faq": topic_faq,
    }


_DEFAULT_MODEL_SALES_PROFILES: dict[str, dict[str, str]] = {
    "SPA_MESSAGING": {
        "discovery_focus": "nhu cầu hoặc tình trạng hiện tại của khách",
        "closing_cta": "ghé kiểm tra & tư vấn trực tiếp trước khi làm",
        "trust_anchor": "làm kỹ, tư vấn đúng nhu cầu và bảo hành chu đáo",
        "booking_noun": "giữ lịch hẹn",
        "address": "",
    },
    "HYBRID": {
        "discovery_focus": "sản phẩm/tình trạng và khách muốn giao tận nơi hay ghé trực tiếp",
        "closing_cta": "tư vấn đúng loại phù hợp rồi giao tận nơi hoặc giữ sẵn tại quầy",
        "trust_anchor": "hàng chính hãng rõ nguồn gốc, hướng dẫn dùng chi tiết",
        "booking_noun": "lên đơn / giữ hàng",
        "address": "",
    },
    "PIXEL_ECOM": {
        "discovery_focus": "mẫu, màu sắc, size hoặc nhu cầu sử dụng",
        "closing_cta": "chọn đúng mẫu/size và giữ hàng trước khi hết",
        "trust_anchor": "chuẩn form chất liệu, hỗ trợ đổi size linh hoạt",
        "booking_noun": "lên đơn giữ mẫu",
        "address": "",
    },
}

_PROJECT_SALES_OVERRIDES: dict[str, dict[str, str]] = {
    "khai-hoan-skincare": {
        "discovery_focus": "tình trạng da (mụn ẩn, thâm, sần hay muốn peel/chăm sóc)",
        "closing_cta": "ghé soi da miễn phí tại tiệm",
        "trust_anchor": "100% dược mỹ phẩm Hàn/Đức/Pháp/Mỹ và bảo hành 3 ngày",
        "booking_noun": "giữ lịch soi da",
        "address": "số 1 Vạn Thủy Tú, P. Lạc Đạo, Phan Thiết",
    },
}


def resolve_project_sales_profile(
    project_obj: dict[str, Any] | None = None,
    *,
    project_id: str = "",
    page_id: str = "",
    model_kind: str = "",
    knowledge: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Resolve isolated closing rules & CTA per Project + Model + optional Branch Page override."""
    p = project_obj or {}
    pid = str(project_id or p.get("project_id") or (knowledge or {}).get("project_id") or "").strip().lower()
    mk = str(model_kind or p.get("model") or (knowledge or {}).get("model") or "SPA_MESSAGING").strip().upper()
    if mk not in _DEFAULT_MODEL_SALES_PROFILES:
        mk = "HYBRID"
    prof = dict(_DEFAULT_MODEL_SALES_PROFILES[mk])
    if pid in _PROJECT_SALES_OVERRIDES:
        prof.update(_PROJECT_SALES_OVERRIDES[pid])
    custom_sp = p.get("sales_profile") if isinstance(p.get("sales_profile"), dict) else (knowledge or {}).get("sales_profile")
    if isinstance(custom_sp, dict):
        for k in ("discovery_focus", "closing_cta", "trust_anchor", "booking_noun", "address"):
            v = str(custom_sp.get(k) or "").strip()
            if v:
                prof[k] = v
    pg = str(page_id or "").strip()
    if pg and isinstance(p.get("page_overrides"), dict) and isinstance(p["page_overrides"].get(pg), dict):
        pg_ov = p["page_overrides"][pg]
        for k in ("discovery_focus", "closing_cta", "trust_anchor", "booking_noun", "address", "branch_name", "hotline"):
            v = str(pg_ov.get(k) or "").strip()
            if v:
                prof[k] = v
    prof["model"] = mk
    prof["project_id"] = pid
    if pg:
        prof["page_id"] = pg
    return prof


def build_sales_closing_playbook(
    model_kind: str,
    tone_profile: dict[str, Any] | None = None,
    *,
    project_id: str = "",
    project_obj: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    """Return a practical 5-scenario closing script isolated to this project's Model, Pricing & Rules."""
    tp = tone_profile or {}
    brand_self = str(tp.get("brand_self_ref") or "bên em")
    cust_addr = str(tp.get("customer_address") or "chị")
    sp = resolve_project_sales_profile(project_obj, project_id=project_id, model_kind=model_kind)
    mk = sp["model"]
    anchors = tp.get("top_price_anchors") or []
    price_sample = " / ".join(anchors[:3]) if anchors else "theo bảng giá dự án"
    addr_line = f" tại {sp['address']}" if sp.get("address") else ""

    if mk == "PIXEL_ECOM":
        return [
            {
                "id": "open_need",
                "title": "1. Khách mới nhắn / Hỏi mẫu chung",
                "trigger": "Khách thả icon, 'Bắt đầu', hỏi 'Mẫu này còn ko'",
                "script": f"Dạ còn nha {cust_addr}, không biết mình đang tìm mẫu mặc đi làm hay đi tiệc để {brand_self} lọc dáng hợp nhất cho ạ?",
            },
            {
                "id": "price_anchor",
                "title": "2. Khách hỏi giá -> Báo giá kẹp Chất liệu & Form",
                "trigger": "Khách hỏi 'Giá sao', 'Bao nhiêu'",
                "script": f"Dạ mẫu này bên em giá {price_sample}, {sp['trust_anchor']} nha {cust_addr}. {cust_addr.capitalize()} hay mặc size S hay M để em check màu còn sẵn ạ?",
            },
            {
                "id": "objection_price",
                "title": "3. Khách ngại giá / Chần chừ xem thêm",
                "trigger": "'Hơi cao', 'Để mình xem thêm'",
                "script": f"Dạ chất vải bên em mặc thoáng mát giữ form kỹ lắm nha {cust_addr}, mình cần em tư vấn thêm mẫu cùng tầm giá dễ phối hơn không ạ?",
            },
            {
                "id": "size_fear",
                "title": "4. Khách sợ không vừa / Hỏi đổi trả",
                "trigger": "'Sợ chật', 'Không vừa đổi đc ko'",
                "script": f"Dạ {cust_addr} cho em xin chiều cao với cân nặng để {brand_self} canh đúng size ạ, nhận hàng mặc chưa vừa {brand_self} hỗ trợ đổi size linh hoạt nha.",
            },
            {
                "id": "close_order",
                "title": "5. Chốt đơn -> Xin SĐT & Địa chỉ giao",
                "trigger": "'Chốt mình 1 cái', 'Gửi cho chị'",
                "script": f"Dạ em giữ mẫu đó cho {cust_addr} luôn nha. Cho {brand_self} xin tên, SĐT và địa chỉ để bên em đóng gói giao sớm cho mình ạ!",
            },
        ]

    if mk == "HYBRID":
        return [
            {
                "id": "open_need",
                "title": "1. Khách mới nhắn / Phân loại Mua hàng hay Tư vấn trực tiếp",
                "trigger": "Khách hỏi sản phẩm, thuốc/dược mỹ phẩm hoặc tình trạng cần xử lý",
                "script": f"Dạ chào {cust_addr}, mình nhắn giúp {brand_self} sản phẩm hoặc {sp['discovery_focus']} để {brand_self} báo đúng loại & giá ạ.",
            },
            {
                "id": "price_trust",
                "title": "2. Khách hỏi giá -> Báo giá thật kẹp Chính hãng & Cách dùng",
                "trigger": "'Giá bao nhiêu', 'Còn loại này ko', 'Bao nhiêu 1 hộp'",
                "script": f"Dạ mẫu này giá {price_sample}, {sp['trust_anchor']} ạ. Không biết {cust_addr} muốn giao tận nơi hay tiện ghé quầy lấy trực tiếp nha?",
            },
            {
                "id": "objection_hesitate",
                "title": "3. Khách còn cân nhắc / Chưa rõ hợp không",
                "trigger": "'Để xem thêm', 'Có hợp với mình ko'",
                "script": f"Dạ nếu cần kiểm tra kỹ hơn, {cust_addr} nhắn tình trạng cụ thể hoặc gửi ảnh để chuyên viên bên em tư vấn đúng nhu cầu trước rồi mới chốt nha.",
            },
            {
                "id": "ship_delivery",
                "title": "4. Xác nhận phí ship / Hạn dùng / Đổi trả",
                "trigger": "'Ship sao', 'Date xa ko', 'Bao lâu nhận'",
                "script": f"Dạ hàng luôn sẵn lô mới date xa và có hỗ trợ kiểm tra khi nhận nha {cust_addr}, khu vực gần giao nhanh trong ngày ạ.",
            },
            {
                "id": "close_cod_or_pickup",
                "title": "5. Chốt đơn Giao COD hoặc Hẹn ghé Quầy",
                "trigger": "'Ship cho mình', 'Chiều ghé lấy', 'Chuyển khoản'",
                "script": f"Dạ ok {cust_addr}, {brand_self} {sp['booking_noun']} cho mình ngay nha{addr_line}. Cho {brand_self} xin SĐT (kèm địa chỉ nếu giao tận nơi) để xác nhận cho mình ạ!",
            },
        ]

    # SPA_MESSAGING (generic walk-in service playbook; uses khai-hoan-skincare overrides ONLY for khai-hoan-skincare)
    return [
        {
            "id": "open_need",
            "title": "1. Khách mới mở chat / Hỏi chung chung",
            "trigger": "'Bắt đầu', 'Tư vấn giúp mình', 'Ib giá'",
            "script": f"Dạ chào {cust_addr}, mình đang quan tâm {sp['discovery_focus']} để {brand_self} tư vấn đúng gói phù hợp & nhẹ chi phí nhất ạ?",
        },
        {
            "id": "price_trust",
            "title": "2. Khách hỏi giá -> Báo giá kẹp Cam kết Niềm tin",
            "trigger": "'Giá bao nhiêu', 'Gói giá sao'",
            "script": f"Dạ bên mình có các gói rõ ràng ({price_sample}), {sp['trust_anchor']} nha {cust_addr}. Khi nào {cust_addr} tiện {sp['closing_cta']} cho yên tâm ạ?",
        },
        {
            "id": "objection_price",
            "title": "3. Khách ngại giá / Để suy nghĩ thêm",
            "trigger": "'Hơi cao', 'Để suy nghĩ', im lặng sau khi báo giá",
            "script": f"Dạ {cust_addr} cứ {sp['closing_cta']} trước nha, bên em xem đúng tình trạng rồi chọn gói cơ bản phù hợp nhất, thấy hợp mới làm ạ.",
        },
        {
            "id": "fear_experience",
            "title": "4. Giải tỏa lo lắng về trải nghiệm / thời gian hồi phục",
            "trigger": "'Có sưng/đau/bong ko', 'Mất thời gian ko'",
            "script": f"Dạ quy trình bên em làm nhẹ êm nha {cust_addr}, không ảnh hưởng sinh hoạt hay công việc đâu ạ. Mình tiện ghé khung sáng hay chiều để {brand_self} {sp['booking_noun']} ạ?",
        },
        {
            "id": "close_booking",
            "title": "5. Chốt giờ hẹn & Xin SĐT giữ lịch",
            "trigger": "'Địa chỉ đâu', 'Chiều nay ghé', 'Mai qua'",
            "script": f"Dạ ok {cust_addr}, {brand_self} {sp['booking_noun']} cho mình ghé{addr_line} nha. Cho {brand_self} xin SĐT để lưu lịch đón {cust_addr} cho chu đáo ạ!",
        },
    ]


def _render_knowledge_markdown(extracted: dict[str, Any], *, llm_voice_notes: str = "") -> str:
    tp = extracted.get("tone_profile") or {}
    pid = str(extracted.get("project_id") or "")
    model_kind = str(extracted.get("model") or "SPA_MESSAGING")
    closing_playbook = extracted.get("sales_closing_playbook") or build_sales_closing_playbook(model_kind, tp, project_id=pid)
    lines = [
        f"# Kiến thức Văn phong & Quy trình Chốt khách — {extracted.get('project_name')}",
        "",
        f"- **Project ID:** `{pid}`",
        f"- **Mô hình:** `{model_kind}`",
        f"- **Cập nhật lần cuối:** `{datetime.now(timezone.utc).isoformat(timespec='seconds')}`",
        f"- **Số hội thoại thực tế đã học:** `{extracted.get('learned_conversations_count', 0)}` / `{extracted.get('total_project_conversations', 0)}` hội thoại",
        "",
        "## 1. Văn phong & Xưng hô chuẩn của Dự án",
        f"- **Tự xưng chính:** `{tp.get('brand_self_ref', 'bên em')}`",
        f"- **Gọi khách hàng mặc định:** `{tp.get('customer_address', 'chị')}`",
        f"- **Quy tắc linh hoạt theo khách:** {tp.get('xung_ho_rules', '')}",
        f"- **Nhịp điệu & thái độ:** {tp.get('politeness_style', 'Nhẹ nhàng, đi thẳng vào giải pháp')}",
        f"- **Độ dài trả lời trung bình:** ~{tp.get('avg_reply_chars', 110)} ký tự/tin",
        f"- **Mốc giá hay chốt:** {', '.join(tp.get('top_price_anchors') or ['Theo bảng giá niêm yết'])}",
    ]
    if llm_voice_notes:
        lines.extend(["", "## 2. Đúc kết Văn phong thật & Quy trình Chốt khách 4 Bước (AI)", llm_voice_notes.strip()])
    winning_dialogues = extracted.get("winning_dialogues") or []
    if winning_dialogues:
        lines.extend(["", "## 3. Mạch hội thoại thực tế đã Chốt lịch / Tư vấn sâu"])
        for idx, dlg in enumerate(winning_dialogues[:5], start=1):
            lines.append(f"### Ca mẫu {idx} [`{dlg.get('stage')}`]")
            for turn in dlg.get("turns") or []:
                lines.append(f"- {turn}")
    lines.extend(["", "## 4. Mẫu Hỏi -> Đáp Thực tế theo Chủ đề"])
    qa_by_topic = extracted.get("qa_by_topic") or {}
    if not qa_by_topic:
        lines.append("- *Chưa có đủ đoạn Page trả lời trực tiếp trong lịch sử — đang dùng khung văn phong chuẩn của Dự án.*")
    else:
        for tkey, pairs in qa_by_topic.items():
            lines.append(f"### {_topic_display_name(tkey)} (`{tkey}`)")
            for idx, p in enumerate(pairs[:3], start=1):
                lines.append(f"- **Mẫu {idx} [{p.get('stage') or 'CHAT'}]**")
                lines.append(f"  - *Khách hỏi:* {p.get('customer')}")
                lines.append(f"  - *Page đáp:* {p.get('page_reply')}")
    lines.extend(["", "## 5. Kịch bản Chốt Sale & Xử lý Từ chối 5 Tình huống"])
    for play in closing_playbook:
        lines.append(f"- **{play['title']}** (*Khi khách:* {play['trigger']})")
        lines.append(f"  - *Mẫu chốt:* \"{play['script']}\"")
    lines.append("")
    return "\n".join(lines)


def synthesize_project_reply_knowledge(
    project_id: str,
    *,
    store_path: Path | None = None,
    projects_path: Path = DEFAULT_PROJECTS_PATH,
    knowledge_dir: Path | None = None,
    index_path: Path | None = None,
    activity_store: Path = DEFAULT_AI_ACTIVITY_PATH,
    use_llm: bool = True,
) -> dict[str, Any]:
    """Learn tone & winning Q&A for one project from its synced conversations and save `<project_id>.md`."""
    from ads_core.inbox_shard_store import read_inbox_view
    from ads_core.messenger_attribution_service import DEFAULT_INBOX_STORE_PATH

    pid = str(project_id or "").strip()
    if not pid or pid == "ALL":
        raise MetaValidationError("Cần chỉ định project_id cụ thể để tạo file kiến thức Dự án.")

    projects = list_meta_projects(projects_path=projects_path)
    proj_obj = next((p for p in projects if p["project_id"] == pid), None)
    if not proj_obj:
        raise MetaValidationError(f"Không tìm thấy Dự án '{pid}'.")

    s_path = Path(store_path) if store_path is not None else DEFAULT_INBOX_STORE_PATH
    inbox_doc = read_inbox_view(s_path, page_ids=proj_obj.get("page_ids") or None)
    convs = list((inbox_doc.get("conversations") or {}).values())

    extracted = extract_project_tone_and_qa(proj_obj, convs)
    sales_profile = resolve_project_sales_profile(proj_obj, project_id=pid, model_kind=extracted.get("model") or "")
    extracted["sales_profile"] = sales_profile
    extracted["sales_closing_playbook"] = build_sales_closing_playbook(
        extracted.get("model") or "SPA_MESSAGING",
        extracted.get("tone_profile"),
        project_id=pid,
        project_obj=proj_obj,
    )

    llm_notes = ""
    if use_llm and (extracted["qa_by_topic"] or extracted.get("winning_dialogues")):
        dialogue_blob = json.dumps(extracted.get("winning_dialogues") or [], ensure_ascii=False)[:3200]
        qa_blob = json.dumps(extracted["qa_by_topic"], ensure_ascii=False)[:2400]
        prompt = (
            f"Bạn là chuyên gia CSKH cho dự án '{extracted['project_name']}' (mô hình: {extracted['model']}). "
            "Hãy phân tích kỹ các đoạn chat THẬT (cả hội thoại chốt nhiều lượt lẫn hỏi-đáp) của RIÊNG DỰ ÁN NÀY dưới đây — bỏ qua mọi câu máy móc cũ nếu còn sót — và viết 4 mục ngắn bằng tiếng Việt:\n"
            "1) **Xưng hô & nhịp văn thật:** Nhân viên thực tế xưng gì, gọi khách thế nào theo ngữ cảnh, độ dài bao nhiêu chữ, hay dùng từ nối nào (`dạ`, `ạ`, `nha`, ...) để nghe như người thật đang nhắn tin?\n"
            "2) **Bảng giá & điểm chạm niềm tin thật:** Chỉ liệt kê các mốc giá, sản phẩm/dịch vụ và cam kết có thật trong data (KHÔNG tự bịa hay lấy của ngành khác).\n"
            f"3) **Quy trình chốt khách 4 bước cho riêng mô hình {extracted['model']}:** Bước 1 đón & hỏi {sales_profile['discovery_focus']} -> Bước 2 báo giá gọn + giải tỏa nỗi lo -> Bước 3 {sales_profile['closing_cta']} hoặc hỏi chốt thông tin -> Bước 4 {sales_profile['booking_noun']} & xác nhận SĐT/địa chỉ.\n"
            "4) **Điều tuyệt đối cấm khi Auto-Reply:** Những kiểu văn AI sáo rỗng nào phải tránh, và ca nào phải đẩy cho nhân viên?\n\n"
            f"=== HỘI THOẠI THỰC TẾ ĐÃ CHỐT / TƯ VẤN SÂU ===\n{dialogue_blob}\n\n"
            f"=== MẪU HỎI ĐÁP THEO CHỦ ĐỀ ===\n{qa_blob}"
        )
        llm_notes = _call_gemini_text(prompt, json_mode=False)

    md_text = _render_knowledge_markdown(extracted, llm_voice_notes=llm_notes)
    k_dir = _resolve_knowledge_dir(knowledge_dir)
    md_path = k_dir / f"{pid}.md"
    _write_text_atomic(md_path, md_text)
    if knowledge_dir is None:
        try:
            from ads_core.project_module_service import sync_learned_files_to_module
            sync_learned_files_to_module(pid)
        except Exception:
            pass

    idx_file = _resolve_knowledge_index_path(index_path)
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    record = {
        **extracted,
        "markdown_path": str(md_path),
        "markdown": md_text,
        "llm_voice_notes": llm_notes,
        "auto_knowledge_reply_enabled": True,
        "updated_at": now_iso,
    }
    with _KNOWLEDGE_LOCK:
        idx_doc = _read_json_safe(idx_file)
        projects_map = dict(idx_doc.get("projects") or {})
        projects_map[pid] = record
        idx_doc["projects"] = projects_map
        idx_doc["updated_at"] = now_iso
        _write_json_atomic(idx_file, idx_doc)

    record_ai_activity(
        "messenger_project_knowledge_built",
        actor="AI Tone Learner",
        access="write",
        status="OK",
        summary=f"Đã học văn phong từ {extracted['learned_conversations_count']} hội thoại -> {md_path.name}.",
        metadata={"project_id": pid, "markdown_path": str(md_path), "topics": list(extracted["qa_by_topic"].keys())},
        store_path=activity_store,
    )
    return record


def get_project_knowledge_overview(
    *,
    project_id: str = "ALL",
    projects_path: Path = DEFAULT_PROJECTS_PATH,
    knowledge_dir: Path | None = None,
    index_path: Path | None = None,
) -> dict[str, Any]:
    """Return read-only summary of all project knowledge files & cached voice profiles."""
    projects = list_meta_projects(projects_path=projects_path)
    idx_file = _resolve_knowledge_index_path(index_path)
    idx_doc = _read_json_safe(idx_file)
    stored = dict(idx_doc.get("projects") or {})
    k_dir = _resolve_knowledge_dir(knowledge_dir)

    items: list[dict[str, Any]] = []
    for p in projects:
        pid = p["project_id"]
        if project_id and project_id != "ALL" and pid != project_id:
            continue
        rec = stored.get(pid) or {}
        md_file = Path(rec.get("markdown_path") or (k_dir / f"{pid}.md"))
        md_exists = md_file.is_file()
        md_preview = ""
        if rec.get("markdown"):
            md_preview = str(rec["markdown"])
        elif md_exists:
            try:
                md_preview = md_file.read_text(encoding="utf-8")
            except OSError:
                md_preview = ""
        items.append(
            {
                "project_id": pid,
                "project_name": p.get("name") or pid,
                "model": p.get("model") or "SPA_MESSAGING",
                "file_exists": md_exists,
                "markdown_path": str(md_file),
                "filename": md_file.name,
                "learned_conversations_count": int(rec.get("learned_conversations_count") or 0),
                "topics_covered": list((rec.get("qa_by_topic") or {}).keys()),
                "tone_profile": rec.get("tone_profile") or {},
                "sales_closing_playbook": rec.get("sales_closing_playbook")
                or build_sales_closing_playbook(
                    p.get("model") or "SPA_MESSAGING",
                    rec.get("tone_profile"),
                    project_id=pid,
                    project_obj=p,
                ),
                "auto_knowledge_reply_enabled": bool(rec.get("auto_knowledge_reply_enabled", md_exists)),
                "updated_at": rec.get("updated_at") or "",
                "markdown": md_preview[:4000],
            }
        )
    return {"knowledge_dir": str(k_dir), "items": items}


def _find_cached_audit_by_post_or_video(
    post_id: str = "",
    video_id: str = "",
    audits_path: Path = DEFAULT_PAGE_AUDITS_PATH,
) -> dict[str, Any]:
    doc = _read_json_safe(audits_path)
    for audit in reversed(doc.get("audits") or []):
        for p in audit.get("posts") or []:
            if (post_id and str(p.get("post_id") or "") == post_id) or (
                video_id and str(p.get("video_id") or "") == video_id
            ):
                return dict(p)
    return {}


def read_ad_creative_context(
    *,
    ad_id: str = "",
    ad_name: str = "",
    post_id: str = "",
    post_url: str = "",
    page_id: str = "",
    campaign_name: str = "",
    config: MetaConfig | None = None,
    client: MetaClient | None = None,
    analyze_video: bool = True,
    audits_path: Path = DEFAULT_PAGE_AUDITS_PATH,
) -> dict[str, Any]:
    """Read real post caption, image OCR, and Video/Reel storyboard + Whisper speech transcript for an Ad."""
    api = client or (MetaClient(config) if config is not None else None)
    resolved_post_id = str(post_id or "").strip()
    resolved_page_id = str(page_id or "").strip()
    resolved_name = str(ad_name or "").strip()
    creative_id = ""
    video_id = ""
    caption = ""
    image_urls: list[str] = []
    video_source_url = ""
    video_thumbnails: list[str] = []

    if api is not None and ad_id:
        try:
            ad_data = api.get(
                str(ad_id),
                fields="id,name,creative{id,title,body,object_story_id,effective_object_story_id,video_id,image_url,thumbnail_url}",
            )
            if isinstance(ad_data, dict):
                resolved_name = resolved_name or str(ad_data.get("name") or "")
                cr = ad_data.get("creative") if isinstance(ad_data.get("creative"), dict) else {}
                creative_id = str(cr.get("id") or "")
                resolved_post_id = resolved_post_id or str(cr.get("effective_object_story_id") or cr.get("object_story_id") or "")
                video_id = str(cr.get("video_id") or "")
                caption = "\n".join(x for x in [str(cr.get("title") or "").strip(), str(cr.get("body") or "").strip()] if x).strip()
                for img_k in ("image_url", "thumbnail_url"):
                    u = str(cr.get(img_k) or "").strip()
                    if u.startswith(("http://", "https://")) and u not in image_urls:
                        image_urls.append(u)
        except MetaApiError:
            pass

    if not resolved_page_id and "_" in resolved_post_id:
        resolved_page_id = resolved_post_id.split("_", 1)[0]

    # Fetch Post details (using Page Token when possible) for full caption & media attachments
    if api is not None and resolved_post_id:
        try:
            p_api = get_page_client(config, api, resolved_page_id or None) if (config and resolved_page_id) else api
            post_data = p_api.get(
                resolved_post_id,
                fields="id,message,permalink_url,attachments.limit(1){media_type,type,url,target,media,subattachments.limit(8){media_type,type,url,target,media}}",
            )
            if isinstance(post_data, dict):
                if post_data.get("message"):
                    caption = str(post_data.get("message") or "").strip()
                atts = (post_data.get("attachments") or {}).get("data") or []
                if atts and isinstance(atts[0], dict):
                    att0 = atts[0]
                    target_id = str((att0.get("target") or {}).get("id") or "")
                    if str(att0.get("media_type") or "").lower() in {"video", "reel"} or "video" in str(att0.get("type") or "").lower():
                        video_id = video_id or target_id
                    media_img = str(((att0.get("media") or {}).get("image") or {}).get("src") or "").strip()
                    if media_img.startswith(("http://", "https://")) and media_img not in image_urls:
                        image_urls.append(media_img)
                    for sub in (att0.get("subattachments") or {}).get("data") or []:
                        if isinstance(sub, dict):
                            s_img = str(((sub.get("media") or {}).get("image") or {}).get("src") or "").strip()
                            if s_img.startswith(("http://", "https://")) and s_img not in image_urls:
                                image_urls.append(s_img)
        except MetaApiError:
            pass

    cached = _find_cached_audit_by_post_or_video(resolved_post_id, video_id, audits_path=audits_path)
    video_transcript = str(cached.get("video_transcript") or "").strip()
    ocr_text = str(cached.get("ocr_text") or "").strip()
    storyboard_url = str(cached.get("storyboard_url") or "").strip()
    caption = caption or str(cached.get("caption") or "").strip()

    extra_sb_bytes: list[bytes] = []
    if analyze_video and api is not None and video_id and (not video_transcript or not storyboard_url):
        try:
            p_api = get_page_client(config, api, resolved_page_id or None) if (config and resolved_page_id) else api
            v_data = p_api.get(video_id, fields="id,title,description,source,thumbnails.limit(8){uri}")
            if isinstance(v_data, dict):
                if not caption and (v_data.get("description") or v_data.get("title")):
                    caption = "\n".join(x for x in [str(v_data.get("title") or "").strip(), str(v_data.get("description") or "").strip()] if x)
                video_source_url = str(v_data.get("source") or "").strip()
                video_thumbnails = [
                    str(t.get("uri") or "").strip()
                    for t in ((v_data.get("thumbnails") or {}).get("data") or [])
                    if isinstance(t, dict) and str(t.get("uri") or "").startswith(("http://", "https://"))
                ]
        except MetaApiError:
            pass

        if video_source_url or video_thumbnails:
            from ads_core.video_storyboard_service import build_video_storyboard

            sb_res = build_video_storyboard(
                video_source_url or "",
                video_id=video_id,
                thumbnail_urls=video_thumbnails,
                transcribe=True,
            )
            if isinstance(sb_res, dict) and sb_res.get("ok"):
                storyboard_url = str(sb_res.get("storyboard_url") or storyboard_url)
                if sb_res.get("transcript"):
                    video_transcript = str(sb_res["transcript"])[:1500]
                if sb_res.get("storyboard_bytes"):
                    extra_sb_bytes.append(sb_res["storyboard_bytes"])

    if not ocr_text and (image_urls or extra_sb_bytes):
        ocr_res = _gemini_ocr_images(
            image_urls,
            caption,
            extra_images=extra_sb_bytes,
            video_transcript=video_transcript,
        )
        if isinstance(ocr_res, dict) and ocr_res.get("ocr_text"):
            ocr_text = str(ocr_res["ocr_text"])[:1800]

    combined_blob = " ".join(x for x in [resolved_name, campaign_name, caption, video_transcript, ocr_text] if x)
    topics = _detect_topic_labels(combined_blob)
    prices = [f"{m}K" if int(m) >= 50 else m for m in _PRICE_AMOUNT_RE.findall(combined_blob)]
    media_type = "video" if (video_id or video_transcript or storyboard_url) else ("photo" if image_urls else "text")

    return {
        "ad_id": str(ad_id or ""),
        "ad_name": resolved_name,
        "campaign_name": str(campaign_name or ""),
        "page_id": resolved_page_id,
        "post_id": resolved_post_id,
        "post_url": str(post_url or ""),
        "creative_id": creative_id,
        "video_id": video_id,
        "media_type": media_type,
        "caption": caption[:2000],
        "video_transcript": video_transcript[:1500],
        "ocr_text": ocr_text[:1500],
        "storyboard_url": storyboard_url,
        "detected_topics": topics,
        "price_mentions": list(dict.fromkeys(prices))[:5],
    }


def _fallback_script_from_context(
    ctx: dict[str, Any],
    knowledge: dict[str, Any],
    *,
    sales_profile: dict[str, Any] | None = None,
) -> dict[str, Any]:
    tp = knowledge.get("tone_profile") or {}
    sp = sales_profile or resolve_project_sales_profile(
        project_id=str(knowledge.get("project_id") or ""),
        model_kind=str(knowledge.get("model") or ""),
        page_id=str(ctx.get("page_id") or ""),
    )
    brand_self = tp.get("brand_self_ref") or "bên em"
    cust_addr = tp.get("customer_address") or "chị"
    topics = ctx.get("detected_topics") or ["general"]
    primary = topics[0]
    prices = ctx.get("price_mentions") or tp.get("top_price_anchors") or []
    price_tag = prices[0] if prices else ""

    if primary == "peel_no_peel":
        price_bit = f" ({price_tag})" if price_tag else " (từ 550k–700k)"
        greeting = f"Dạ chào {cust_addr}, bên mình có Peel sinh học không bong tróc{price_bit}, làm xong đi làm đi tiệc bình thường nha. Da {cust_addr} đang gặp mụn ẩn hay thâm ạ?"
        qrs = ["Peel có bong ko?", f"Giá {price_tag or 'gói Peel'}?", "Đặt lịch soi da"]
        follow_up = f"Peel ko bong giúp thông thoáng lỗ chân lông & sáng da ạ. {cust_addr.capitalize()} tiện ghé soi da trực tiếp khung sáng hay chiều để {brand_self} giữ lịch cho mình nha?"
    elif primary == "detox_co2":
        greeting = f"Dạ chào {cust_addr}, Detox CO2 bên mình làm sạch sâu bít tắc không sưng đỏ (gói cơ bản 400k, chuyên sâu 600k). Da {cust_addr} đang nhiều mụn ẩn hay dầu nhờn ạ?"
        qrs = ["Chi phí Detox CO2?", "Da nhạy cảm làm đc?", "Đặt lịch qua tiệm"]
        follow_up = f"Làm Detox CO2 xong da nhẹ thoáng liền nha {cust_addr}. Hôm nay hoặc mai {cust_addr} rảnh mấy giờ để {brand_self} đặt lịch soi da miễn phí trước cho ạ?"
    elif primary == "hidden_acne":
        price_bit = f" ({price_tag})" if price_tag else " (gói từ 300k–550k)"
        greeting = f"Dạ chào {cust_addr}, bên mình lấy nhân mụn kỹ & êm nhẹ{price_bit}, có bảo hành 3 ngày nha. Mụn ẩn của {cust_addr} bị lâu chưa ạ?"
        qrs = ["Giá lấy nhân mụn?", "Có sưng đỏ ko?", "Đặt lịch xử lý mụn"]
        follow_up = f"Bên mình lấy kỹ từng nhân và kiểm tra da miễn phí trước khi làm ạ. {cust_addr.capitalize()} tiện ghé sáng hay chiều để {brand_self} giữ suất nha?"
    elif primary == "meso_needle_free":
        greeting = f"Dạ chào {cust_addr}, bên em có Meso 0 kim cấy tinh chất căng bóng mở ống nguyên seal trước mặt ạ. {cust_addr.capitalize()} đang muốn cải thiện thâm nám hay da khô sạm ạ?"
        qrs = ["Giá Meso 0 kim?", "Bao nhiêu buổi đẹp?", "Đặt lịch soi da"]
        follow_up = f"Tùy nền da bên em mới mix đúng thuốc và báo chi phí chuẩn ạ. Khi nào {cust_addr} tiện ghé em soi da trực tiếp miễn phí nha?"
    elif primary == "fashion_lyia":
        greeting = f"Dạ chào {cust_addr}, bên em gửi mẫu & bảng size chuẩn của LYIA House ạ. {cust_addr.capitalize()} thường mặc size S hay M để em check màu còn sẵn nha?"
        qrs = ["Tư vấn size theo số đo", "Giá & màu còn sẵn?", "Chốt giao hàng"]
        follow_up = f"{cust_addr.capitalize()} cho {brand_self} xin chiều cao, cân nặng để chọn size mặc lên form chuẩn nhất nha!"
    else:
        ad_title = str(ctx.get("ad_name") or "").strip()
        short_focus = f" về bài '{ad_title[:36]}'" if ad_title else ""
        greeting = f"Dạ chào {cust_addr}, {brand_self} nhận được tin nhắn của {cust_addr}{short_focus} rồi ạ — mình đang muốn tư vấn gói nào để {brand_self} báo kỹ nha?"
        qrs = ["Xem bảng giá ưu đãi", "Tư vấn tình trạng", "Đặt lịch hẹn"]
        closing_cta = str(sp.get("closing_cta") or "tư vấn kỹ & chọn gói phù hợp").strip()
        follow_up = f"{cust_addr.capitalize()} nhắn giúp {brand_self} nhu cầu/tình trạng cụ thể để {brand_self} {closing_cta} cho mình nha!"

    faq = (knowledge.get("topic_faq") or {}).get(primary)
    if faq and faq.get("winning_reply"):
        cand = str(faq["winning_reply"]).strip()
        if len(cand) <= 190 and not _is_automated_page_noise(cand) and not _is_thread_specific_schedule(cand):
            follow_up = cand

    return {
        "greeting_text": greeting[:280],
        "quick_replies": [{"title": q[:20], "payload": f"QR_{primary.upper()}_{i + 1}"} for i, q in enumerate(qrs[:3])],
        "follow_up_canned": follow_up[:280],
    }


def generate_ad_welcome_script_from_creative(
    *,
    ad_id: str,
    ad_name: str = "",
    post_id: str = "",
    post_url: str = "",
    page_id: str = "",
    campaign_name: str = "",
    project_id: str = "",
    auto_enable: bool = True,
    save_to_scripts: bool = True,
    analyze_video: bool = True,
    config: MetaConfig | None = None,
    client: MetaClient | None = None,
    store_path: Path | None = None,
    projects_path: Path = DEFAULT_PROJECTS_PATH,
    knowledge_dir: Path | None = None,
    index_path: Path | None = None,
    scripts_path: Path | None = None,
    audits_path: Path = DEFAULT_PAGE_AUDITS_PATH,
    activity_store: Path = DEFAULT_AI_ACTIVITY_PATH,
) -> dict[str, Any]:
    """Read an Ad's post caption / image / video clip + Project voice knowledge file, then build & save auto-reply script."""
    from ads_core.messenger_attribution_service import DEFAULT_INBOX_STORE_PATH, save_messenger_script

    aid = str(ad_id or "").strip()
    if not aid:
        raise MetaValidationError("Thiếu ad_id để đọc nội dung quảng cáo và tạo câu tự động.")

    ctx = read_ad_creative_context(
        ad_id=aid,
        ad_name=ad_name,
        post_id=post_id,
        post_url=post_url,
        page_id=page_id,
        campaign_name=campaign_name,
        config=config,
        client=client,
        analyze_video=analyze_video,
        audits_path=audits_path,
    )

    # Resolve matching project
    projects = list_meta_projects(projects_path=projects_path)
    resolved_pid = str(project_id or "").strip()
    if (not resolved_pid or resolved_pid == "ALL") and ctx.get("page_id"):
        pg = str(ctx["page_id"])
        for p in projects:
            if pg in {str(x) for x in (p.get("page_ids") or [])}:
                resolved_pid = p["project_id"]
                break
    if not resolved_pid or resolved_pid == "ALL":
        resolved_pid = projects[0]["project_id"] if projects else ""

    knowledge: dict[str, Any] = {}
    if resolved_pid:
        idx_doc = _read_json_safe(_resolve_knowledge_index_path(index_path))
        knowledge = dict((idx_doc.get("projects") or {}).get(resolved_pid) or {})
        if not knowledge or not knowledge.get("markdown"):
            knowledge = synthesize_project_reply_knowledge(
                resolved_pid,
                store_path=store_path or DEFAULT_INBOX_STORE_PATH,
                projects_path=projects_path,
                knowledge_dir=knowledge_dir,
                index_path=index_path,
                activity_store=activity_store,
                use_llm=False,
            )

    # Try Gemini grounded in [Creative + Video Transcript + Project Knowledge .md]
    script_data: dict[str, Any] | None = None
    creative_blob = "\n".join(
        [
            f"Tên bài Ads: {ctx.get('ad_name')}",
            f"Caption bài viết: {ctx.get('caption') or '(Không có caption)'}",
            f"Lời thoại trong clip (Whisper): {ctx.get('video_transcript') or '(Không có thoại / ảnh tĩnh)'}",
            f"Chữ/hình ảnh trên creative (OCR): {ctx.get('ocr_text') or '(Chưa có OCR)'}",
        ]
    )
    proj_obj = next((p for p in projects if p.get("project_id") == resolved_pid), None)
    sp = resolve_project_sales_profile(
        proj_obj,
        project_id=resolved_pid,
        page_id=str(ctx.get("page_id") or page_id or ""),
    )
    if ctx.get("caption") or ctx.get("video_transcript") or ctx.get("ocr_text"):
        llm_prompt = (
            "Bạn là trưởng nhóm tư vấn Messenger đang viết tin nhắn chào tự động cho bài quảng cáo Meta Ads.\n"
            "Hãy đọc NỘI DUNG QUẢNG CÁO / CLIP dưới đây VÀ bám sát VĂN PHONG THẬT + QUY TRÌNH CHỐT KHÁCH 4 BƯỚC trong File Kiến thức Dự án.\n"
            "Yêu cầu bắt buộc:\n"
            "- Viết như người thật đang nhắn tin Messenger (tự nhiên, gần gũi, dùng 'dạ / ạ / nha', KHÔNG sáo rỗng, KHÔNG lẫn dịch vụ dự án khác).\n"
            "- Nhất quán đúng 1 cặp xưng hô từ đầu tới cuối câu (tuyệt đối KHÔNG nửa đầu gọi 'bạn' nửa cuối gọi 'em/e').\n"
            "- Greeting ngắn <= 200 ký tự, đi thẳng vào vấn đề của bài Ads và hỏi 1 câu phân loại nhu cầu (Bước 1).\n"
            f"- Follow-up canned ngắn <= 200 ký tự để trả lời nhịp 2: báo giá đúng data + {sp['closing_cta']} ({sp['booking_noun']}).\n"
            'Trả về đúng JSON: {"greeting_text": "...", '
            '"quick_replies": ["Nút 1 <=20 ký tự", "Nút 2 <=20 ký tự", "Nút 3 <=20 ký tự"], '
            '"follow_up_canned": "..."}.\n\n'
            f"=== FILE KIẾN THỨC DỰ ÁN ===\n{str(knowledge.get('markdown') or '')[:3200]}\n\n"
            f"=== NỘI DUNG BÀI / CLIP QUẢNG CÁO ===\n{creative_blob[:2000]}"
        )
        raw_llm = _call_gemini_text(llm_prompt, json_mode=True)
        if raw_llm:
            try:
                parsed = json.loads(raw_llm)
                greet = str(parsed.get("greeting_text") or "").strip()
                raw_qrs = parsed.get("quick_replies") or []
                qrs = [
                    {"title": str(q).strip()[:20], "payload": f"AD_{aid}_QR{i + 1}"}
                    for i, q in enumerate(raw_qrs[:3])
                    if str(q).strip()
                ]
                fu = str(parsed.get("follow_up_canned") or "").strip()
                if greet:
                    script_data = {
                        "greeting_text": greet[:280],
                        "quick_replies": qrs,
                        "follow_up_canned": fu[:280],
                        "generator": "gemini_creative_knowledge",
                    }
            except (json.JSONDecodeError, TypeError):
                script_data = None

    if script_data is None:
        fb = _fallback_script_from_context(ctx, knowledge, sales_profile=sp)
        script_data = {**fb, "generator": "creative_knowledge_rules"}

    welcome_json = {
        "type": "VISUAL_EDITOR",
        "version": 2,
        "landing_screen_type": "welcome_message",
        "media_type": "text",
        "text_format": {
            "message": {
                "text": script_data["greeting_text"],
                "quick_replies": [
                    {"content_type": "text", "title": q["title"], "payload": q["payload"]}
                    for q in script_data.get("quick_replies") or []
                ],
            }
        },
    }

    source_bits = [ctx.get("media_type") or "post"]
    if ctx.get("video_transcript"):
        source_bits.append("đọc thoại clip")
    if ctx.get("ocr_text"):
        source_bits.append("OCR hình")
    if ctx.get("caption"):
        source_bits.append("caption")
    if resolved_pid:
        source_bits.append(f"tone {resolved_pid}.md")
    source_summary = " + ".join(source_bits)

    saved_resp = None
    if save_to_scripts:
        saved_resp = save_messenger_script(
            {
                "kind": "ad_rule",
                "ad_id": aid,
                "ad_name": ctx.get("ad_name") or aid,
                "project_id": resolved_pid,
                "page_id": ctx.get("page_id") or "",
                "auto_reply_enabled": bool(auto_enable),
                "greeting_text": script_data["greeting_text"],
                "quick_replies": script_data["quick_replies"],
                "follow_up_canned": script_data["follow_up_canned"],
                "creative_source_summary": source_summary,
                "generated_by": script_data["generator"],
            },
            scripts_path=scripts_path,
            activity_store=activity_store,
        )

    return {
        "ok": True,
        "ad_id": aid,
        "project_id": resolved_pid,
        "knowledge_file": knowledge.get("markdown_path") or "",
        "creative_context": ctx,
        "source_summary": source_summary,
        "script": {
            **script_data,
            "page_welcome_message": welcome_json,
        },
        "saved": saved_resp,
    }


def _infer_customer_pronouns(
    history_messages: list[dict[str, Any]] | None,
    current_text: str,
    tone_profile: dict[str, Any] | None = None,
) -> tuple[str, str]:
    """Mirror customer's self-reference naturally (`em` <-> `chị`, `chị` <-> `em`, fallback project tone)."""
    tp = tone_profile or {}
    default_self = str(tp.get("brand_self_ref") or "bên em")
    default_cust = str(tp.get("customer_address") or "chị")

    cust_chunks = [str(current_text or "")]
    for m in history_messages or []:
        if isinstance(m, dict) and str(m.get("sender_role") or "") == "customer":
            t = str(m.get("text") or "").strip()
            if t:
                cust_chunks.append(t)
    blob = f" {' '.join(cust_chunks).lower()} "
    if re.search(r"\b(?:em|e)\b", blob):
        return ("chị" if "nhà thuốc" not in default_self else default_self), "em"
    if re.search(r"\b(?:chị|c)\b", blob):
        return "bên em", "chị"
    if re.search(r"\banh\b", blob):
        return "bên em", "anh"
    # Keep ongoing thread pronoun if Page already addressed customer as em/chị/anh in recent non-noise replies
    page_recent = " ".join(
        str(m.get("text") or "").lower()
        for m in (history_messages or [])[-8:]
        if isinstance(m, dict)
        and str(m.get("sender_role") or "") == "page"
        and not _is_automated_page_noise(str(m.get("text") or ""))
    )
    if re.search(r"\b(?:e|em)\b", f" {page_recent} ") and not re.search(r"\b(?:bên e|bên em)\b", page_recent.replace("bên em", " ").replace("bên e", " ")) or re.search(r"(?:gọi|cho|uống|bôi|ghé|của|nha)\s+(?:e|em)\b", page_recent):
        return ("chị" if "nhà thuốc" not in default_self else default_self), "em"
    return default_self, default_cust


def _detect_closing_stage(
    history_messages: list[dict[str, Any]] | None,
    current_text: str,
    postback_payload: str = "",
    *,
    sales_profile: dict[str, str] | None = None,
) -> tuple[str, str]:
    """Classify where the thread sits in the 4-step closing funnel using the active project's sales profile."""
    sp = sales_profile or resolve_project_sales_profile()
    mk = sp.get("model") or "SPA_MESSAGING"
    low = f" {current_text} {postback_payload} ".lower()
    hist = history_messages or []
    page_turns = [
        str(m.get("text") or "")
        for m in hist
        if isinstance(m, dict) and str(m.get("sender_role") or "") == "page" and not _is_automated_page_noise(str(m.get("text") or ""))
    ]

    if _PHONE_MASK_RE.search(current_text) or any(
        kw in low
        for kw in ("đặt lịch", "dat lich", "hẹn", "ghé", "mấy giờ", "may gio", "chiều nay", "sáng mai", "chiều mai", "ngày mai", "tầm ", "lúc ", "h qua", "qua tiệm", "chốt đơn", "ship cho", "giao cho", "lấy 1", "lấy 2")
    ):
        if any(ch.isdigit() for ch in low) or any(kw in low for kw in ("chiều nay", "sáng mai", "chiều mai", "ngày mai", "đặt lịch", "dat lich", "mấy giờ", "qua tiệm", "chốt đơn", "ship cho", "giao cho")):
            addr_hint = f" (địa chỉ: {sp['address']})" if sp.get("address") else ""
            if mk == "PIXEL_ECOM":
                goal = "Xác nhận mẫu/size khách chọn và xin tên, SĐT + địa chỉ giao hàng để lên đơn."
            elif mk == "HYBRID":
                goal = f"Xác nhận sản phẩm/giờ ghé hoặc xin SĐT + địa chỉ giao COD / giữ hàng{addr_hint}."
            else:
                goal = f"Xác nhận giờ/khung hẹn của khách{addr_hint}, nhắc quyền lợi trong FILE KIẾN THỨC DỰ ÁN và xin SĐT để {sp['booking_noun']}."
            return ("STAGE_4_CONFIRM_BOOKING", goal)

    if page_turns and any(
        kw in low
        for kw in ("sưng", "đau", "bong", "bao lâu", "nhạy cảm", "ở đâu", "địa chỉ", "dia chi", "lcl", "nám", "thâm", "được không", "đc ko", "dc ko", "hiệu quả", "size", "vừa", "đổi", "ship")
    ):
        return (
            "STAGE_3_BOOKING_PUSH",
            f"Trả lời thẳng điểm khách còn băn khoăn trong 1 câu, rồi mời khách {sp['closing_cta']} hoặc hỏi thông tin để {sp['booking_noun']}.",
        )

    if any(
        kw in low
        for kw in ("giá", "bao nhiêu", "bảng giá", "gói", "combo", "peel", "detox", "meso", "triệt", "mụn", "nám", "oxy", "size", "mẫu", "còn ko", "bao nhieu")
    ):
        return (
            "STAGE_2_PRICE_TRUST",
            f"Báo thẳng khoảng giá thật theo FILE KIẾN THỨC DỰ ÁN + 1 điểm chạm niềm tin ({sp['trust_anchor']}), rồi hỏi ngắn để {sp['closing_cta']}.",
        )

    if page_turns:
        return (
            "STAGE_3_BOOKING_PUSH",
            f"Nối tiếp mạch đã tư vấn trước đó, không lặp lại ý cũ, kéo tự nhiên về {sp['closing_cta']} hoặc xin SĐT để {sp['booking_noun']}.",
        )

    return (
        "STAGE_1_DISCOVER",
        f"Chào tự nhiên ngắn gọn theo đúng câu hỏi/bài Ads, hỏi đúng 1 câu xác định {sp['discovery_focus']}.",
    )


def _format_history_snippet(history_messages: list[dict[str, Any]] | None, *, limit: int = 20, max_chars: int = 2800) -> str:
    lines: list[str] = []
    for m in (history_messages or [])[-limit:]:
        if not isinstance(m, dict):
            continue
        role = str(m.get("sender_role") or "")
        raw_txt = str(m.get("text") or "")
        txt = _mask_pii(raw_txt)
        if not txt:
            label = "Page" if role == "page" else "Khách"
            lines.append(f"- {label}: [Gửi ảnh / tệp đính kèm]")
            continue
        if txt.lower() == "bắt đầu":
            continue
        if role == "page" and _is_automated_page_noise(txt):
            continue
        label = "Page" if role == "page" else "Khách"
        lines.append(f"- {label}: {txt[:260]}")
    joined = "\n".join(lines)
    if len(joined) > max_chars:
        joined = "...\n" + joined[-max_chars:]
    return joined


def _sanitize_brand_voice_reply(text: str, *, brand_self: str, cust_addr: str) -> str:
    """Replace stiff third-person / template phrasing with genuine project xưng hô."""
    out = str(text or "").strip()
    if not out:
        return ""
    out = re.sub(r"\bchúng tôi\b", brand_self, out, flags=re.IGNORECASE)
    out = re.sub(r"\bquý khách\b", cust_addr, out, flags=re.IGNORECASE)
    out = re.sub(r"\bbên\s+bên\b", "bên", out, flags=re.IGNORECASE)
    return out.strip()[:600]


def _lookup_hub_products_context(
    query_blob: str,
    *,
    sqlite_path: str | Path = "",
    channels: list[str] | None = None,
    limit: int = 4,
) -> str:
    """Safely look up matching real catalog products from a linked Content Hub SQLite DB (`ops_products`)."""
    import sqlite3

    raw_path = str(sqlite_path or "").strip()
    if not raw_path:
        return ""
    db_file = Path(raw_path)
    if not db_file.is_file():
        return ""
    stop = {"dạ", "cho", "hỏi", "bên", "mình", "shop", "chị", "nhà", "thuốc", "giá", "bao", "nhiêu", "nào", "còn", "không", "nha", "ạ", "với", "mua", "lấy", "ship", "gửi", "hàng", "loại", "này", "sản", "phẩm", "dùng", "được"}
    tokens = [
        t
        for t in dict.fromkeys(re.findall(r"[0-9a-zA-ZÀ-ỹ]{3,}", str(query_blob or "").lower()))
        if t not in stop
    ]
    if not tokens:
        return ""
    try:
        conn = sqlite3.connect(db_file.resolve().as_uri() + "?mode=ro", uri=True, timeout=1.0)
        try:
            cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(ops_products)").fetchall()}
            if "name" not in cols:
                return ""
            where_clauses = " OR ".join("LOWER(name) LIKE ? OR LOWER(COALESCE(category,'')) LIKE ?" for _ in tokens[:6])
            params: list[Any] = []
            for tok in tokens[:6]:
                like = f"%{tok}%"
                params.extend([like, like])
            ch_filter = ""
            clean_ch = [str(c).strip() for c in (channels or []) if str(c).strip()]
            if clean_ch and "channel" in cols:
                placeholders = ",".join("?" for _ in clean_ch)
                ch_filter = f" AND channel IN ({placeholders})"
                params.extend(clean_ch)
            sql = (
                "SELECT COALESCE(ref_code,''), name, COALESCE(category,''), COALESCE(price_vnd,0), COALESCE(in_stock,1), COALESCE(short_desc,'') "
                f"FROM ops_products WHERE ({where_clauses}){ch_filter} LIMIT 40"
            )
            rows = conn.execute(sql, params).fetchall()
        finally:
            conn.close()
    except Exception:
        return ""
    if not rows:
        return ""
    generic_forms = {"kem", "serum", "gel", "thuốc", "viên", "sữa", "nước", "bôi", "dưỡng", "chống", "nắng", "làm", "sạch", "trị", "mụn", "tẩy", "trang", "tế", "bào"}
    scored_rows: list[tuple[int, int, tuple[Any, ...]]] = []
    for ref_code, pname, pcat, price_vnd, in_stock, sdesc in rows:
        hay_name = f"{pname} {pcat}".lower()
        score = 0
        for tok in tokens[:8]:
            if tok in hay_name:
                score += 2 if tok in generic_forms else 12
        if int(in_stock or 0) > 0:
            score += 3
        if score > 0:
            scored_rows.append((-score, -int(price_vnd or 0), (ref_code, pname, price_vnd, in_stock, sdesc)))
    scored_rows.sort(key=lambda x: (x[0], x[1]))
    rows = [item[2] for item in scored_rows[:max(1, min(6, int(limit)))]]
    out_lines: list[str] = []
    for ref_code, pname, price_vnd, in_stock, sdesc in rows:
        p_num = int(price_vnd or 0)
        p_str = f"{p_num:,}đ" if p_num > 0 else "liên hệ báo giá"
        stock_str = "còn hàng" if int(in_stock or 0) > 0 else "tạm hết"
        code_tag = f"[{ref_code}] " if ref_code else ""
        desc_bit = f" — {str(sdesc).strip()[:100]}" if str(sdesc or "").strip() else ""
        out_lines.append(f"- {code_tag}{pname}: {p_str} ({stock_str}){desc_bit}")
    return "\n".join(out_lines)


def _compact_voice_examples_block(md_text: str, knowledge: dict[str, Any], *, max_chars: int = 2000) -> str:
    """Summarize tone profile + top winning dialogues cleanly instead of slicing arbitrary prefix bytes."""
    tp = knowledge.get("tone_profile") or {}
    dlgs = knowledge.get("winning_dialogues") or []
    parts: list[str] = []
    if tp:
        parts.append(
            f"- Tự xưng: {tp.get('brand_self_ref', 'bên em')} | Gọi khách: {tp.get('customer_address', 'chị')} | "
            f"Xưng hô: {tp.get('xung_ho_rules', '')}"
        )
    if dlgs:
        for idx, d in enumerate(dlgs[:2], 1):
            turns = " / ".join(str(t)[:120] for t in (d.get("turns") or [])[-5:])
            if turns:
                parts.append(f"- Ca mẫu {idx} ({d.get('stage', '')}): {turns}")
    summary_txt = "\n".join(parts).strip()
    if not summary_txt and md_text:
        return str(md_text).strip()[:max_chars]
    return summary_txt[:max_chars]


def _analyze_thread_context(
    history_messages: list[dict[str, Any]] | None,
    current_text: str,
    *,
    sales_profile: dict[str, str] | None = None,
) -> dict[str, bool]:
    """Detect already-sent clinic CTAs, quoted prices, and retail-product intent so replies never sound robotic."""
    page_blob = " ".join(
        str(m.get("text") or "").lower()
        for m in (history_messages or [])
        if isinstance(m, dict) and str(m.get("sender_role") or "") == "page" and not _is_automated_page_noise(str(m.get("text") or ""))
    )
    cust_blob = " ".join(
        [str(current_text or "").lower()]
        + [
            str(m.get("text") or "").lower()
            for m in (history_messages or [])
            if isinstance(m, dict) and str(m.get("sender_role") or "") == "customer"
        ]
    )
    is_product = bool(
        re.search(r"\b(?:tuýp|tuyp|lọ|lo|chai|hộp|hop|thuốc|thuoc|kem|serum|srm|sữa rửa mặt|kcn|chống nắng|bôi|viên|ship|ck)\b", f"{cust_blob} {page_blob}")
    ) and not any(k in cust_blob for k in ("nặn mụn", "lấy nhân mụn", "peel", "soi da", "detox", "triệt", "ghé tiệm", "spa"))
    return {
        "already_invited_skin_check": any(k in page_blob for k in ("soi da miễn phí", "soi da", "ghé tiệm", "ghé bên")),
        "already_quoted_price": bool(_PRICE_AMOUNT_RE.search(page_blob)),
        "already_gave_address": any(
            k in page_blob
            for k in tuple(
                [tok for tok in (str((sales_profile or {}).get("address") or "").lower().split(",")) if len(tok.strip()) >= 4]
                + ["địa chỉ", "số nhà", "tại tiệm", "tại quầy", "tại shop", "hotline"]
            )
        ),
        "is_product_inquiry": is_product,
    }


def answer_customer_message_from_knowledge(
    customer_text: str,
    *,
    page_id: str = "",
    ad_id: str = "",
    postback_payload: str = "",
    history_messages: list[dict[str, Any]] | None = None,
    customer_name: str = "",
    ad_name: str = "",
    conv_context: dict[str, Any] | None = None,
    projects_path: Path = DEFAULT_PROJECTS_PATH,
    knowledge_dir: Path | None = None,
    index_path: Path | None = None,
    scripts_path: Path | None = None,
) -> dict[str, Any] | None:
    """Match incoming customer message + thread history against Project Knowledge (.md) using 4-step closing flow."""
    from ads_core.messenger_attribution_service import _classify_conversation_quality, list_messenger_scripts

    text = str(customer_text or "").strip()
    payload_str = str(postback_payload or "").strip()
    if not text and not payload_str:
        return None

    # Never auto-reply to spam/junk
    qual = _classify_conversation_quality(
        [{"sender_role": "customer", "text": text or payload_str, "created_time": ""}],
        page_id=page_id or "page",
    )
    if qual.get("quality_stage") == "JUNK":
        return None

    scripts = list_messenger_scripts(scripts_path=scripts_path)
    ad_rules = scripts.get("ad_rules") or {}
    ad_rule = ad_rules.get(ad_id) if ad_id else None

    from ads_core.project_router import resolve_page_route

    # Resolve project & branch page override in O(1)
    ad_proj_id = str((ad_rule or {}).get("project_id") or "").strip()
    route = resolve_page_route(page_id, project_id=ad_proj_id, projects_path=projects_path)
    pid = route["project_id"]
    proj_obj = route["project"]
    if page_id and not route.get("auto_reply_enabled", True):
        return None

    from ads_core.project_module_service import get_project_manual_knowledge, get_project_module

    idx_doc = _read_json_safe(_resolve_knowledge_index_path(index_path))
    knowledge = dict((idx_doc.get("projects") or {}).get(pid) or {}) if pid else {}
    mod_data = get_project_module(pid, meta_projects_path=projects_path) if (pid and knowledge_dir is None) else {}
    manual_md = str(mod_data.get("knowledge_manual_md") or "").strip() if mod_data else ""
    if not manual_md and pid and knowledge_dir is None:
        manual_md = get_project_manual_knowledge(pid)
    ads_skill_md = str(mod_data.get("ads_playbook_md") or "").strip() if mod_data else ""
    proj_manifest = mod_data.get("manifest") if isinstance(mod_data.get("manifest"), dict) else (proj_obj or {})
    md_text = str(knowledge.get("markdown") or "")
    if not md_text and pid:
        md_file = _resolve_knowledge_dir(knowledge_dir) / f"{pid}.md"
        if md_file.is_file():
            try:
                md_text = md_file.read_text(encoding="utf-8")
            except OSError:
                md_text = ""

    if not knowledge and not manual_md and not ad_rule:
        return None
    if pid and knowledge and not knowledge.get("auto_knowledge_reply_enabled", True):
        return None

    model_kind = str((proj_obj or {}).get("model") or knowledge.get("model") or "").upper()
    sales_profile = resolve_project_sales_profile(proj_obj, project_id=pid, page_id=page_id, knowledge=knowledge)
    history_snippet = _format_history_snippet(history_messages, limit=20, max_chars=2800)
    topics = _detect_topic_labels(f"{text} {payload_str}", model_kind=model_kind)
    if primary_topic := topics[0]:
        pass
    if primary_topic == "general" and history_messages:
        hist_topics = _detect_topic_labels(f"{history_snippet} {ad_name} {(ad_rule or {}).get('ad_name') or ''}", model_kind=model_kind)
        if hist_topics and hist_topics[0] != "general":
            topics = hist_topics
            primary_topic = topics[0]
    topic_faq = knowledge.get("topic_faq") or {}
    brand_self, cust_addr = _infer_customer_pronouns(history_messages, text, knowledge.get("tone_profile"))
    closing_stage, stage_goal = _detect_closing_stage(history_messages, text, payload_str, sales_profile=sales_profile)
    ctx_flags = _analyze_thread_context(history_messages, text, sales_profile=sales_profile)

    if (manual_md or md_text or ads_skill_md) and text:
        resolved_ad_name = str(ad_name or (ad_rule or {}).get("ad_name") or "").strip()
        extra_guardrails: list[str] = []
        if ctx_flags["already_invited_skin_check"]:
            extra_guardrails.append("Page ở trên ĐÃ mời khách ghé soi da miễn phí rồi -> KHÔNG lặp lại câu 'soi da miễn phí' lần nữa.")
        if ctx_flags["is_product_inquiry"]:
            extra_guardrails.append("Khách đang hỏi mua SẢN PHẨM/TUÝP THUỐC LẺ -> trả lời đúng về sản phẩm/giá/giao hàng, KHÔNG mời ghé spa soi da miễn phí.")
        if any(k in text.lower() for k in ("giá", "gia", "bao nhiêu", "bao nhieu", "bn", "sao ạ", "sao a")):
            extra_guardrails.append("Khách đang hỏi GIÁ -> PHẢI báo thẳng khoảng giá thật trong FILE KIẾN THỨC ngay ở câu đầu, KHÔNG né câu hỏi giá.")
        guardrail_block = ("\n" + "\n".join(f"- Lưu ý bối cảnh: {g}" for g in extra_guardrails)) if extra_guardrails else ""

        # Build compact Skill Data context: Ad creative promise, matching FAQ + Closing Script, Ads Skill summary, & Hub Products (if applicable)
        skill_sections: list[str] = []
        if ad_rule:
            ar_offer = " | ".join(
                bit for bit in (
                    f"Chào Ads: {ad_rule.get('greeting_text', '')[:140]}" if ad_rule.get("greeting_text") else "",
                    f"Nhịp 2 Ads: {ad_rule.get('follow_up_canned', '')[:160]}" if ad_rule.get("follow_up_canned") else "",
                ) if bit
            )
            if ar_offer:
                skill_sections.append(f"- Ưu đãi bài Ads khách bấm: {ar_offer}")
        matched_faq = topic_faq.get(primary_topic) or {}
        if matched_faq.get("winning_reply"):
            skill_sections.append(f"- Mẫu FAQ chuẩn chủ đề `{primary_topic}`: {str(matched_faq['winning_reply'])[:220]}")
        closing_scripts = build_sales_closing_playbook(model_kind or "SPA_MESSAGING", knowledge.get("tone_profile"), project_id=pid, project_obj=proj_obj)
        stage_script_map = {
            "STAGE_1_DISCOVER": closing_scripts[0] if len(closing_scripts) > 0 else None,
            "STAGE_2_PRICE_TRUST": closing_scripts[1] if len(closing_scripts) > 1 else None,
            "STAGE_3_BOOKING_PUSH": closing_scripts[2] if len(closing_scripts) > 2 else None,
            "STAGE_4_CONFIRM_BOOKING": closing_scripts[-1] if closing_scripts else None,
        }
        st_sc = stage_script_map.get(closing_stage)
        if st_sc and st_sc.get("script"):
            skill_sections.append(f"- Kịch bản chốt `{st_sc.get('title', closing_stage)}`: {st_sc['script'][:220]}")
        if ads_skill_md:
            clean_ads_skill = ads_skill_md.replace("<!-- AUTO-LEARNED:START -->", "").replace("<!-- AUTO-LEARNED:END -->", "").strip()
            skill_sections.append(f"- Skill Ads Dự án: {clean_ads_skill[:850]}")
        if isinstance(conv_context, dict):
            ctx_notes = [
                f"Chiến dịch: {conv_context.get('campaign_name')}" if conv_context.get("campaign_name") else "",
                f"Trạng thái hiện tại: {conv_context.get('quality_label')}" if conv_context.get("quality_label") else "",
                f"Ghi chú nhân viên: {conv_context.get('notes')}" if conv_context.get('notes') else "",
                f"Tóm tắt khách: {conv_context.get('customer_summary')}" if conv_context.get('customer_summary') else "",
            ]
            ctx_line = " · ".join(x for x in ctx_notes if x)
            if ctx_line:
                skill_sections.append(f"- Ngữ cảnh hội thoại đã lưu: {ctx_line[:350]}")

        hub_db_cfg = (proj_manifest.get("hub_database") or {}) if isinstance(proj_manifest, dict) else {}
        hub_prods = ""
        if hub_db_cfg.get("sqlite_path") and (ctx_flags["is_product_inquiry"] or model_kind == "HYBRID"):
            hub_prods = _lookup_hub_products_context(
                f"{text} {history_snippet}",
                sqlite_path=hub_db_cfg.get("sqlite_path", ""),
                channels=hub_db_cfg.get("channels") or [],
            )

        voice_examples = _compact_voice_examples_block(md_text, knowledge, max_chars=2000)
        skill_block = "\n".join(skill_sections)

        llm_prompt = (
            "Bạn là nhân viên tư vấn kỳ cựu đang nhắn trực tiếp với khách trên Fanpage Messenger.\n"
            f"- Xưng hô BẮT BUỘC cho lượt này: tự xưng `{brand_self}`, gọi khách `{cust_addr}`.\n"
            + (f"- Khách đến từ bài Ads: {resolved_ad_name}\n" if resolved_ad_name else "")
            + f"- Giai đoạn chốt hiện tại: `{closing_stage}` -> Mục tiêu lượt này: {stage_goal}\n"
            "Quy tắc viết như NGƯỜI THẬT:\n"
            "1) ĐỌC TOÀN BỘ LỊCH SỬ HỘI THOẠI từ trên xuống dưới trước khi trả lời; nối đúng mạch vấn đề khách đang hỏi, KHÔNG lặp lại thông tin/giá/lời mời soi da mà Page ĐÃ nhắn trước đó.\n"
            "2) Chỉ viết 1–2 câu ngắn gọn tự nhiên (~50–180 ký tự), có 'dạ / ạ / nha' đúng chất nói chuyện miền Nam, KHÔNG viết văn AI hoa mỹ, KHÔNG dùng 'quý khách / chúng tôi / gửi thông tin liệu trình... để bạn xem nhanh'.\n"
            f"3) TUYỆT ĐỐI KHÔNG gắn tên Facebook đầy đủ của khách vào câu (cấm viết kiểu 'nha Phạm Thi ơi', 'nghen Thanh Thúy'); chỉ xưng `{brand_self}` và gọi `{cust_addr}` nhất quán đúng 1 cặp.\n"
            "4) Chỉ dùng đúng giá, dịch vụ & sản phẩm có trong KIẾN THỨC CỨNG + SKILL DATA + KHO SẢN PHẨM bên dưới. Nếu tin mới chỉ là khách xác nhận xong/kết bạn Zalo/hẹn để sau/cảm ơn (ví dụ 'e kb r á', 'ok shop', 'có gì đặt sau') thì trả về skip_reply=true, confident=false. Nếu khách hỏi thuốc uống kê toa/hạn sử dụng/ảnh tình trạng da chưa rõ/đơn hàng đang xử lý thì trả confident=false để nhường nhân viên.\n"
            "5) Tuyệt đối KHÔNG dừng ở câu trả lời cụt hoặc thụ động ('tuỳ tình trạng sẽ được tư vấn', 'dạ 1 lần ạ'). Sau khi trả lời thẳng trọng tâm, BẮT BUỘC kết bằng 1 câu hỏi mở nhẹ, tự nhiên (dấu ?) để dẫn bước tiếp theo (hỏi tình trạng da, 2 khung giờ tiện ghé, hoặc mẫu/size/địa chỉ)."
            + guardrail_block
            + '\nTrả về đúng JSON: {"reply": "...", "confident": true/false, "skip_reply": false, "stage": "'
            + closing_stage
            + '"}.\n\n'
            + (f"=== KIẾN THỨC CỨNG DỰ ÁN (ƯU TIÊN SỐ 1 — KHÔNG SAI LỆCH) ===\n{manual_md[:3200]}\n\n" if manual_md else "")
            + (f"=== SKILL DATA & KỊCH BẢN CHỐT CỦA DỰ ÁN ===\n{skill_block}\n\n" if skill_block else "")
            + (f"=== SẢN PHẨM LIÊN QUAN TRONG KHO HUB ===\n{hub_prods}\n\n" if hub_prods else "")
            + (f"=== VĂN PHONG & CA MẪU TỰ HỌC ===\n{voice_examples}\n\n" if voice_examples else "")
            + (f"=== TOÀN BỘ MẠCH HỘI THOẠI GẦN NHẤT ===\n{history_snippet}\n\n" if history_snippet else "")
            + f"=== TIN NHẮN MỚI NHẤT CỦA KHÁCH ===\n{text[:700]}"
        )
        llm_reply = _call_gemini_text(llm_prompt, json_mode=True)
        if llm_reply:
            try:
                parsed = json.loads(llm_reply)
                if parsed.get("skip_reply") or parsed.get("confident") is False:
                    return None
                if parsed.get("confident") and str(parsed.get("reply") or "").strip():
                    return {
                        "reply_text": _sanitize_brand_voice_reply(parsed["reply"], brand_self=brand_self, cust_addr=cust_addr),
                        "topic_key": primary_topic,
                        "closing_stage": str(parsed.get("stage") or closing_stage),
                        "project_id": pid,
                        "source": "gemini_project_knowledge",
                    }
            except (json.JSONDecodeError, TypeError):
                pass

    # Deterministic fallback when Gemini is unavailable: peel prep, clean FAQ, or stage-aware closing fallback
    low_txt = " ".join(str(text or "").strip().lower().split())
    if "peel" in low_txt and any(k in low_txt for k in ("chuẩn bị", "chuan bi", "kiêng", "kieng", "trước khi", "truoc khi")):
        return {
            "reply_text": f"Dạ trước khi peel {cust_addr} chỉ cần ngưng treatment mạnh (retinol, AHA/BHA, tẩy tế bào chết) 3–5 ngày cho da dịu nha. {cust_addr.capitalize()} định khi nào ghé để {brand_self} {sales_profile['closing_cta']} cho mình ạ?",
            "topic_key": "peel_no_peel",
            "closing_stage": closing_stage,
            "project_id": pid,
            "source": "peel_prep_knowledge",
        }
    prior_page_turns = sum(
        1
        for m in (history_messages or [])[:-1]
        if isinstance(m, dict)
        and str(m.get("sender_role") or "") == "page"
        and not _is_automated_page_noise(str(m.get("text") or ""))
    )
    allow_static_faq = (
        not ctx_flags["is_product_inquiry"]
        and prior_page_turns < 2
        and (primary_topic != "general" or "pricing" in topics)
    )
    faq_hit = None
    if allow_static_faq:
        faq_hit = topic_faq.get(primary_topic) if primary_topic != "general" else None
        if not faq_hit and "pricing" in topics:
            faq_hit = topic_faq.get("pricing")
    if faq_hit and faq_hit.get("winning_reply"):
        cand = _sanitize_brand_voice_reply(str(faq_hit["winning_reply"]), brand_self=brand_self, cust_addr=cust_addr)
        if cand and not _is_automated_page_noise(cand) and not _is_thread_specific_schedule(cand, customer_name=customer_name):
            return {
                "reply_text": cand[:600],
                "topic_key": primary_topic,
                "closing_stage": closing_stage,
                "project_id": pid,
                "source": "project_knowledge_faq",
            }
    if payload_str and ad_rule and ad_rule.get("follow_up_canned"):
        fu = _sanitize_brand_voice_reply(str(ad_rule["follow_up_canned"]), brand_self=brand_self, cust_addr=cust_addr)
        if fu and not _is_automated_page_noise(fu):
            return {
                "reply_text": fu[:600],
                "topic_key": "postback_followup",
                "closing_stage": closing_stage,
                "project_id": pid,
                "source": "ad_rule_followup",
            }
    if closing_stage == "STAGE_4_CONFIRM_BOOKING":
        addr_note = f" ghé {sales_profile['address']}" if sales_profile.get("address") else ""
        return {
            "reply_text": f"Dạ được nha {cust_addr}, để {brand_self} {sales_profile['booking_noun']} cho {cust_addr}{addr_note} ạ. {cust_addr.capitalize()} cho {brand_self} xin SĐT để xác nhận giữ suất nha!",
            "topic_key": primary_topic,
            "closing_stage": closing_stage,
            "project_id": pid,
            "source": "closing_stage_fallback",
        }
    return None


def _silent_recency_phrases(msgs: list[dict[str, Any]], now_dt: datetime | None = None) -> tuple[str, str]:
    """Return natural Vietnamese time hints ('vừa rồi' vs 'hôm qua') based on real silence duration."""
    vn_tz = timezone(timedelta(hours=7))
    cur = (now_dt or datetime.now(timezone.utc))
    if cur.tzinfo is None:
        cur = cur.replace(tzinfo=timezone.utc)
    cur_vn = cur.astimezone(vn_tz)

    cust_ts = ""
    for m in reversed(msgs or []):
        if m.get("sender_role") == "customer" and str(m.get("created_time") or "").strip():
            cust_ts = str(m.get("created_time") or "").strip()
            break
    if not cust_ts:
        return "vừa rồi", "cùng ngày / vừa mới tư vấn (không dùng từ 'hôm qua')"
    try:
        dt = datetime.fromisoformat(cust_ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        dt_vn = dt.astimezone(vn_tz)
        age_hours = max(0.0, (cur - dt).total_seconds() / 3600.0)
        if dt_vn.date() == cur_vn.date() or age_hours < 10.0:
            return "vừa rồi", "cùng ngày / mới tư vấn cách đây vài giờ (không dùng từ 'hôm qua')"
    except ValueError:
        return "vừa rồi", "vừa mới tư vấn"
    return "hôm qua", "từ hôm qua (cách đây >10 giờ)"


_CLOSING_HOOK_RE = re.compile(
    r"(?:"
    r"mấy\s*giờ|khung\s*(?:giờ\s*)?nào|khi\s*nào|hôm\s*nay|ngày\s*mai|cuối\s*tuần|tuần\s*này"
    r"|thứ\s*[2-7]|chủ\s*nhật|nay\s*hay\s*mai|trưa\s*hay\s*chiều|sáng\s*hay\s*chiều"
    r"|cho\s*(?:bên\s*)?(?:em|mình|shop)\s*xin\s*(?:sđt|số|tên|địa\s*chỉ|thời\s*gian|khung|size)"
    r"|xin\s*(?:sđt|số\s*điện\s*thoại|tên|địa\s*chỉ)"
    r"|(?:chị|bạn|mình|anh|em)\s*(?:ghé|qua|đặt|lấy|chọn)\s*(?:vào|lúc|khung|khi\s*nào|ngày|địa\s*chỉ|mẫu|size)"
    r"|chiều\s*cao\s*cân\s*nặng|mặc\s*size\s*nào|chọn\s*(?:size|màu)\s*(?:nào|gì)"
    r"|giao\s*(?:tận\s*nơi|cod)|đặt\s*giao|đặt\s*lịch|giữ\s*(?:lịch|suất|mẫu|size)"
    r"|tiện\s*(?:ghé\s*)?khung\s*nào|xem\s*sao\s*rồi|còn\s*băn\s*khoăn\s*chỗ\s*nào"
    r")",
    re.IGNORECASE,
)
_PASSIVE_CTA_RE = re.compile(
    r"(?:"
    r"tuỳ\s*(?:theo\s*)?tình\s*trạng|tùy\s*(?:theo\s*)?tình\s*trạng"
    r"|sẽ\s*được\s*tư\s*vấn"
    r"|khi\s*nào\s*(?:rảnh|tiện)\s*(?:thì\s*)?(?:ghé|nhắn|qua)"
    r"|nếu\s*tiện\s*(?:bạn|chị|mình)\s*(?:cứ\s*)?ghé"
    r")",
    re.IGNORECASE,
)
_STAFF_PENDING_PROMISE_RE = re.compile(
    r"(?:"
    r"(?:cty|công\s*ty|hãng|kho|bác\s*sĩ|dược\s*sĩ)\s*(?:chưa|đang)\s*(?:trả\s*lời|phản\s*hồi|check|kiểm\s*tra|báo)"
    r"|(?:sẽ|em|mình|shop|bên\s*(?:em|mình))\s*(?:báo\s*lại|nhắn\s*lại|liên\s*hệ\s*lại|check\s*lại\s*kho|kiểm\s*tra\s*lại\s*kho)"
    r"|(?:chờ|đợi)\s*(?:bên\s*)?(?:em|cty|công\s*ty|kho|một\s*chút|xíu)?\s*(?:trả\s*lời|check|kiểm\s*tra|báo)"
    r"|để\s*(?:em|mình|shop)\s*(?:hỏi\s*lại|check\s*lại|kiểm\s*tra\s*lại)"
    r")",
    re.IGNORECASE,
)


def analyze_conversation_closing_gap(
    conv_or_messages: dict[str, Any] | list[dict[str, Any]],
    *,
    sales_profile: dict[str, str] | None = None,
    project_id: str = "",
    page_id: str = "",
    projects_path: Path = DEFAULT_PROJECTS_PATH,
) -> dict[str, Any]:
    """Evaluate whether Page's trailing reply closed cleanly or ended 'thiếu chốt / chưa ổn'."""
    if isinstance(conv_or_messages, list):
        conv: dict[str, Any] = {"messages": conv_or_messages, "page_id": page_id, "project_id": project_id}
    else:
        conv = dict(conv_or_messages or {})

    msgs = sorted(conv.get("messages") or [], key=lambda m: str(m.get("created_time") or ""))
    cust_indices = [i for i, m in enumerate(msgs) if isinstance(m, dict) and str(m.get("sender_role") or "") == "customer"]
    if not cust_indices:
        return {
            "needs_closing": False,
            "gap_code": "NO_CUSTOMER_TURN",
            "gap_label": "Chưa có tin nhắn khách",
            "last_reply_by": "none",
            "recommended_action": "",
        }
    last_cust_idx = cust_indices[-1]
    if last_cust_idx == len(msgs) - 1:
        return {
            "needs_closing": False,
            "gap_code": "AWAITING_REPLY",
            "gap_label": "Khách nhắn cuối, đang chờ Page trả lời",
            "last_reply_by": "customer",
            "recommended_action": "",
        }

    trailing_page = [
        m
        for m in msgs[last_cust_idx + 1 :]
        if isinstance(m, dict) and str(m.get("sender_role") or "") == "page" and str(m.get("text") or "").strip()
    ]
    real_trailing = [m for m in trailing_page if not _is_automated_page_noise(str(m.get("text") or ""))]
    if not real_trailing:
        return {
            "needs_closing": False,
            "gap_code": "ONLY_AUTO_GREETING",
            "gap_label": "Mới có tin chào tự động của Meta",
            "last_reply_by": "meta_greeting",
            "recommended_action": "",
        }

    has_ai_channel = any(bool(str(m.get("channel") or "").strip()) for m in real_trailing)
    last_reply_by = "ai" if has_ai_channel else "human"
    trailing_texts = [str(m.get("text") or "").strip() for m in real_trailing if str(m.get("text") or "").strip()]
    trailing_blob = " ".join(trailing_texts)
    last_text = trailing_texts[-1] if trailing_texts else ""

    is_warm = (
        len(cust_indices) >= 2
        or len(msgs) >= 4
        or str(conv.get("quality_stage") or "") == "DEEP_ENGAGED"
        or bool(conv.get("asked_price"))
    )

    if str(conv.get("quality_stage") or "") == "BOOKED_OR_PHONE" or conv.get("has_booking_signal") or conv.get("has_phone"):
        return {
            "needs_closing": False,
            "is_warm": is_warm,
            "gap_code": "ALREADY_BOOKED",
            "gap_label": "Khách đã có SĐT/tín hiệu đặt lịch",
            "last_reply_by": last_reply_by,
            "recommended_action": "",
        }
    if _STAFF_PENDING_PROMISE_RE.search(trailing_blob):
        return {
            "needs_closing": False,
            "is_warm": is_warm,
            "suppress_followup": True,
            "gap_code": "STAFF_PENDING_PROMISE",
            "gap_label": "Nhân viên đã hẹn chờ kiểm tra / sẽ báo lại — AI không chen ngang",
            "last_reply_by": last_reply_by,
            "recommended_action": "",
        }

    has_q_mark = "?" in trailing_blob
    has_explicit_hook = bool(_CLOSING_HOOK_RE.search(trailing_blob))
    is_passive = bool(_PASSIVE_CTA_RE.search(trailing_blob))
    has_hook = has_explicit_hook or ((not is_warm) and has_q_mark and len(last_text) >= 16)

    if has_hook and not is_passive:
        return {
            "needs_closing": False,
            "is_warm": is_warm,
            "has_explicit_closing": has_explicit_hook,
            "gap_code": "HAS_CLOSING_HOOK",
            "gap_label": "Đã có câu hỏi/CTA dẫn chốt rõ ràng",
            "last_reply_by": last_reply_by,
            "recommended_action": "",
        }

    compact_len = len(re.sub(r"\s+", " ", trailing_blob).strip())
    if is_passive:
        return {
            "needs_closing": True,
            "is_warm": is_warm,
            "gap_code": "PASSIVE_WEAK_CTA",
            "gap_label": "Chốt thụ động ('tùy tình trạng/nếu tiện'), thiếu câu hỏi chốt lịch",
            "last_reply_by": last_reply_by,
            "recommended_action": "Nối tiếp nhẹ với 1 câu hỏi chọn 2 phương án cụ thể thay vì nói chung chung.",
        }
    if compact_len <= 36 and not has_q_mark:
        return {
            "needs_closing": True,
            "is_warm": is_warm,
            "gap_code": "BARE_SHORT_REPLY",
            "gap_label": "Trả lời quá ngắn/cụt ('" + last_text[:30] + "'), chưa dẫn bước tiếp theo",
            "last_reply_by": last_reply_by,
            "recommended_action": "Không lặp lại câu vừa trả lời, hỏi thẳng tình trạng hoặc gợi 2 khung giờ giữ lịch.",
        }
    if is_warm and has_q_mark and not has_explicit_hook:
        return {
            "needs_closing": True,
            "is_warm": True,
            "gap_code": "WARM_NO_CLOSING_CTA",
            "gap_label": "Đoạn chat đã làm ấm nhưng lượt trả lời cuối chỉ hỏi/giải thích chung, chưa có câu chốt",
            "last_reply_by": last_reply_by,
            "recommended_action": "Phân tích toàn bộ đoạn chat để chọn đúng 1 câu chốt dứt điểm (giữ lịch 2 khung giờ / xin SĐT & địa chỉ ship).",
        }
    return {
        "needs_closing": True,
        "is_warm": is_warm,
        "gap_code": "MISSING_CLOSING_HOOK",
        "gap_label": "Đã báo thông tin/giá nhưng dừng ngang, thiếu câu hỏi chốt",
        "last_reply_by": last_reply_by,
        "recommended_action": "Bỏ qua phần giá/thông tin đã báo, thêm 1 câu hỏi ngắn dẫn về đặt lịch/chốt đơn.",
    }


def craft_silent_followup_message(
    conv: dict[str, Any],
    *,
    projects_path: Path = DEFAULT_PROJECTS_PATH,
    knowledge_dir: Path | None = None,
    index_path: Path | None = None,
    use_llm: bool = True,
    now_dt: datetime | None = None,
    closing_gap: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Craft a gentle, context-aware 24h follow-up or missing-close nudge isolated to Project & Model."""
    from ads_core.project_module_service import get_project_manual_knowledge
    from ads_core.project_router import resolve_page_route

    page_id = str(conv.get("page_id") or "").strip()
    route = resolve_page_route(page_id, project_id=str(conv.get("project_id") or "").strip(), projects_path=projects_path)
    pid = route["project_id"]
    proj_obj = route["project"]

    idx_doc = _read_json_safe(_resolve_knowledge_index_path(index_path))
    knowledge = dict((idx_doc.get("projects") or {}).get(pid) or {}) if pid else {}
    sales_profile = resolve_project_sales_profile(proj_obj, project_id=pid, page_id=page_id, knowledge=knowledge)
    model_kind = sales_profile["model"]
    tp = knowledge.get("tone_profile") or {}
    msgs = conv.get("messages") or []
    cust_msgs = [m for m in msgs if m.get("sender_role") == "customer" and str(m.get("text") or "").strip()]
    last_cust_txt = str(cust_msgs[-1].get("text") or "").strip() if cust_msgs else ""
    brand_self, cust_addr = _infer_customer_pronouns(msgs, last_cust_txt, tp)
    history_snippet = _format_history_snippet(msgs, limit=18)
    recency_word, recency_hint = _silent_recency_phrases(msgs, now_dt=now_dt)
    ctx_flags = _analyze_thread_context(msgs, last_cust_txt, sales_profile=sales_profile)
    gap_info = closing_gap or analyze_conversation_closing_gap(
        conv,
        sales_profile=sales_profile,
        project_id=pid,
        page_id=page_id,
        projects_path=projects_path,
    )
    needs_closing = bool(gap_info.get("needs_closing"))

    manual_md = get_project_manual_knowledge(pid) if (pid and knowledge_dir is None) else ""
    md_text = str(knowledge.get("markdown") or "")
    if not md_text and pid:
        md_file = _resolve_knowledge_dir(knowledge_dir) / f"{pid}.md"
        if md_file.is_file():
            try:
                md_text = md_file.read_text(encoding="utf-8")
            except OSError:
                md_text = ""
    combined_kb = "\n\n".join(x for x in (manual_md[:2000], md_text[:1600]) if x).strip()

    if use_llm and history_snippet:
        product_rule = (
            "Khách đang hỏi MUA SẢN PHẨM/TUÝP THUỐC -> hỏi nhẹ xem có cần đặt giao tận nơi hoặc tư vấn thêm cách dùng không, TUYỆT ĐỐI KHÔNG mời ghé spa soi da."
            if ctx_flags["is_product_inquiry"]
            else (
                "Page đã mời soi da trước đó rồi -> KHÔNG lặp lại cụm 'soi da miễn phí', chỉ hỏi nhẹ khách còn lăn tăn gì về gói vừa báo hoặc rảnh khung trưa/chiều để giữ lịch."
                if ctx_flags["already_invited_skin_check"]
                else f"Dẫn nhẹ bằng 1 câu hỏi chọn lựa cụ thể hướng tới: {sales_profile['closing_cta']}."
            )
        )
        closing_rescue_block = (
            f"\n- TÌNH HUỐNG ĐẶC BIỆT (CHAT ĐÃ LÀM ẤM / THIẾU CÂU CHỐT - {gap_info.get('gap_code')}): Đoạn chat đã có nhịp trao đổi làm ấm nhưng lượt trả lời cuối của Page vẫn chưa có câu chốt dứt điểm ({gap_info.get('gap_label')}). "
            "Hãy phân tích kỹ toàn bộ lịch sử chat (khách đang hỏi dịch vụ/sản phẩm gì, đã chốt mức giá hay băn khoăn gì, định ghé tiệm hay ship COD), sau đó nối tiếp MƯỢT NHƯ NGƯỜI THẬT từ ý Page vừa nói ở trên (KHÔNG lặp lại giá/thông tin đã báo), đưa ra ĐÚNG 1 CÂU CHỐT DỨT ĐIỂM dễ trả lời (chọn 2 khung giờ giữ lịch / xin SĐT + địa chỉ giao hàng / giữ size) kết thúc bằng dấu `?`. "
            "CẤM viết câu rập khuôn thụ động kiểu 'nếu tiện bạn ghé bên mình soi da miễn phí để kiểm tra tình trạng da...' không có câu hỏi chốt."
            if needs_closing
            else ""
        )
        llm_prompt = (
            f"Bạn là trưởng nhóm tư vấn chốt đơn của dự án ({model_kind}) đang đọc lại toàn bộ hội thoại ({recency_hint}) để chốt dứt điểm.\n"
            f"- Xưng hô BẮT BUỘC: tự xưng `{brand_self}`, gọi khách `{cust_addr}`.\n"
            "Yêu cầu:\n"
            "1) Phân tích nhanh nhu cầu thật của khách trong `analysis`, rồi viết `nudge` đúng 1–2 câu ngắn tự nhiên (~50–170 ký tự), giọng miền Nam gần gũi ('dạ / nha / ạ'), KHÔNG bịa khuyến mãi ngoài FILE KIẾN THỨC, KHÔNG gọi tên Facebook đầy đủ của khách.\n"
            f"2) {product_rule}\n"
            "3) BẮT BUỘC kết bằng 1 câu hỏi chốt cụ thể có dấu `?` để khách chốt ngay (chọn khung giờ / xin SĐT + địa chỉ ship / chọn size).\n"
            "4) Nếu khách đã cho SĐT, đã chốt lịch, đã kết bạn Zalo, hoặc cảm ơn kết thúc -> đặt should_send=false để không làm phiền."
            f"{closing_rescue_block}\n"
            'Trả về đúng JSON: {"analysis": "tóm tắt 1 câu nhu cầu & điểm chốt", "nudge": "...", "should_send": true/false}.\n\n'
            f"=== FILE KIẾN THỨC DỰ ÁN ===\n{combined_kb[:2800]}\n\n"
            f"=== TOÀN BỘ LỊCH SỬ CHAT ===\n{history_snippet}"
        )
        raw = _call_gemini_text(llm_prompt, json_mode=True)
        if raw:
            try:
                parsed = json.loads(raw)
                analysis_txt = str(parsed.get("analysis") or "").strip()[:240]
                if parsed.get("should_send") is False:
                    return {"nudge_text": "", "analysis": analysis_txt, "source": "gemini_silent_skip", "project_id": pid, "closing_gap": gap_info}
                nudge = str(parsed.get("nudge") or "").strip()
                if nudge:
                    return {
                        "nudge_text": _sanitize_brand_voice_reply(nudge, brand_self=brand_self, cust_addr=cust_addr)[:320],
                        "analysis": analysis_txt,
                        "source": "gemini_closing_rescue" if needs_closing else "gemini_silent_followup",
                        "project_id": pid,
                        "closing_gap": gap_info,
                    }
            except (json.JSONDecodeError, TypeError):
                pass

    topics = _detect_topic_labels(f"{history_snippet} {last_cust_txt}")
    primary = topics[0]
    topic_label = _topic_display_name(primary).split("/")[0].strip().lower()
    if model_kind == "PIXEL_ECOM":
        nudge = (
            f"Dạ {cust_addr} ơi, mẫu {recency_word} {brand_self} vừa báo mình cao nặng tầm bao nhiêu để {brand_self} check chuẩn size + giữ mẫu giao COD cho mình ạ?"
            if needs_closing
            else f"Dạ {cust_addr} ơi, không biết mẫu mình hỏi {recency_word} {cust_addr} còn cần {brand_self} check thêm size hay màu nào không ạ? Nhắn {brand_self} giữ mẫu trước kẻo hết size nha!"
        )
    elif model_kind == "HYBRID" or ctx_flags["is_product_inquiry"]:
        nudge = (
            f"Dạ {cust_addr} ơi, sản phẩm mình hỏi {recency_word} không biết {cust_addr} muốn ghé trực tiếp hay {brand_self} gửi ship tận nơi luôn ạ?"
            if needs_closing
            else f"Dạ {cust_addr} ơi, sản phẩm mình quan tâm {recency_word} không biết {cust_addr} còn cần {brand_self} hỗ trợ thêm cách dùng hay đặt giao tận nơi không ạ?"
        )
    elif needs_closing:
        if ctx_flags["already_invited_skin_check"]:
            nudge = f"Dạ {cust_addr} ơi, phần {brand_self} mới trao đổi {recency_word}, không biết nay hay cuối tuần {cust_addr} tiện khung trưa hay chiều để {brand_self} giữ sẵn lịch đỡ đợi ạ?"
        else:
            nudge = (
                f"Dạ {cust_addr} ơi, phần {brand_self} vừa báo {recency_word} chưa kịp hỏi kỹ: da mình hiện đang băn khoăn điểm nào nhất, "
                f"hay hôm nay/mai {cust_addr} tiện ghé {sales_profile['closing_cta']} em xem trực tiếp rồi chốt đúng nhu cầu nha?"
            )
    elif conv.get("asked_price") or str(conv.get("quality_stage") or "") == "PRICE_ONLY_OR_DROP":
        focus = f" gói {topic_label}" if primary not in {"general", "pricing"} else ""
        if ctx_flags["already_invited_skin_check"]:
            nudge = f"Dạ {cust_addr} ơi, không biết{focus} {brand_self} báo {recency_word} mình còn lăn tăn chỗ nào cần tư vấn thêm không ạ?"
        else:
            nudge = (
                f"Dạ {cust_addr} ơi, không biết{focus} {brand_self} báo {recency_word} mình còn băn khoăn chỗ nào không ạ? "
                f"Nay hoặc mai {cust_addr} tiện ghé {sales_profile['closing_cta']} để {brand_self} kiểm tra trực tiếp cho yên tâm nha?"
            )
    else:
        nudge = (
            f"Dạ {cust_addr} ơi, không biết tuần này {cust_addr} tiện khung nào để {brand_self} {sales_profile['booking_noun']} cho mình ạ?"
            if ctx_flags["already_invited_skin_check"]
            else f"Dạ {cust_addr} ơi, {brand_self} vẫn hỗ trợ {sales_profile['closing_cta']} ({sales_profile['trust_anchor']}) đó ạ. Tuần này {cust_addr} tiện khung nào để {brand_self} {sales_profile['booking_noun']} cho mình ạ?"
        )
    return {
        "nudge_text": nudge[:320],
        "source": "rule_closing_rescue" if needs_closing else "rule_silent_followup",
        "project_id": pid,
        "closing_gap": gap_info,
    }
