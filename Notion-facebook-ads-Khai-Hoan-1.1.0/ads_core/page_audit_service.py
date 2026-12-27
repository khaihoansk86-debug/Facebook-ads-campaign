from __future__ import annotations

import base64
import json
import os
import re
import threading
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.request import Request, urlopen

from ads_core.ai_activity_service import (
    DEFAULT_AI_ACTIVITY_PATH,
    record_ai_decision,
)


DEFAULT_PAGE_AUDITS_PATH = (
    Path(__file__).resolve().parent.parent / ".web_state" / "page_audits.json"
)
_LOCK = threading.RLock()
_MAX_AUDITS = 50

_OFFER_KEYWORDS = (
    "ưu đãi", "giảm", "sale", "khuyến mãi", "voucher", "tặng", "miễn phí",
    "giá", "combo", "inbox", "nhắn tin", "đặt lịch", "tư vấn", "đăng ký",
    "liên hệ", "hotline", "chỉ còn", "trọn gói",
)
_TRUST_KEYWORDS = (
    "feedback", "khách hàng", "trước sau", "before", "after", "kết quả",
    "review", "chứng nhận", "bác sĩ", "chuyên gia", "ca thực tế", "hiệu quả",
    "chuẩn y khoa", "cam kết",
)
_EDU_KEYWORDS = (
    "cách", "bí quyết", "sai lầm", "tại sao", "lưu ý", "hướng dẫn",
    "top ", "3 bước", "5 bước", "kiến thức", "phân biệt", "nguyên nhân",
)


class PageAuditValidationError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _empty_store() -> dict[str, Any]:
    return {"version": 1, "audits": []}


def _read_store(path: Path) -> dict[str, Any]:
    if not path.exists():
        return _empty_store()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _empty_store()
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("audits"), list):
        return _empty_store()
    return data


def _write_store(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _safe_int(value: Any) -> int:
    try:
        return max(0, int(float(value or 0)))
    except (TypeError, ValueError):
        return 0


def _normalize_post(item: dict[str, Any], index: int) -> dict[str, Any]:
    media_type = str(item.get("media_type") or "text").strip().lower()
    if media_type not in {"reel", "video", "photo", "carousel", "text"}:
        media_type = "text"
    image_urls = []
    raw_imgs = item.get("image_urls")
    if isinstance(raw_imgs, list):
        for u in raw_imgs[:12]:
            s = str(u or "").strip()
            if s.startswith("http://") or s.startswith("https://"):
                image_urls.append(s)
    return {
        "index": index,
        "post_url": str(item.get("post_url") or item.get("url") or "").strip()[:500],
        "post_id": str(item.get("post_id") or "").strip()[:120],
        "video_id": str(item.get("video_id") or "").strip()[:120],
        "video_source_url": str(item.get("video_source_url") or "").strip()[:800],
        "video_length_sec": float(item.get("video_length_sec") or 0) if item.get("video_length_sec") else 0.0,
        "video_thumbnails": [str(u).strip() for u in (item.get("video_thumbnails") or [])[:12] if str(u).strip().startswith("http")],
        "storyboard_url": str(item.get("storyboard_url") or "").strip()[:300],
        "video_timestamps": list(item.get("video_timestamps") or [])[:24],
        "video_transcript": str(item.get("video_transcript") or "").strip()[:1500],
        "media_type": media_type,
        "image_count": len(image_urls),
        "created_time": str(item.get("created_time") or "").strip()[:40],
        "caption": str(item.get("caption") or item.get("text") or "").strip()[:2000],
        "image_urls": image_urls,
        "ocr_text": str(item.get("ocr_text") or "").strip()[:2000],
        "ocr_mode": str(item.get("ocr_mode") or ("pre_supplied" if item.get("ocr_text") else "pending")),
        "ocr_error": "",
        "creative_angle": str(item.get("creative_angle") or "").strip()[:60],
        "visual_score": None,
        "reactions": _safe_int(item.get("reactions") or item.get("likes")),
        "comments": _safe_int(item.get("comments")),
        "shares": _safe_int(item.get("shares")),
        "views": _safe_int(item.get("views")),
    }


def ingest_page_scan(
    payload: dict[str, Any],
    *,
    requested_by: str = "AI / Chrome",
    store_path: Path = DEFAULT_PAGE_AUDITS_PATH,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise PageAuditValidationError("Payload quét Page phải là JSON object.")
    raw_posts = payload.get("posts")
    if not isinstance(raw_posts, list) or not raw_posts:
        raise PageAuditValidationError("Cần ít nhất 1 bài viết trong danh sách posts để lưu phiên quét Page.")

    posts = [_normalize_post(p, idx + 1) for idx, p in enumerate(raw_posts[:60]) if isinstance(p, dict)]
    if not posts:
        raise PageAuditValidationError("Không có bài viết hợp lệ nào trong posts.")

    page_name = str(payload.get("page_name") or "").strip()[:160]
    page_url = str(payload.get("page_url") or "").strip()[:400]
    page_id = str(payload.get("page_id") or "").strip()[:64]
    if not page_name and not page_url and not page_id:
        raise PageAuditValidationError("Cần ít nhất page_name, page_url hoặc page_id.")

    now = _now()
    scan = {
        "id": uuid.uuid4().hex[:16],
        "created_at": now,
        "updated_at": now,
        "status": "SCANNED",
        "source": str(payload.get("source") or "chrome_extension").strip()[:60],
        "page_id": page_id,
        "page_name": page_name or page_id or page_url,
        "page_url": page_url,
        "followers": _safe_int(payload.get("followers")),
        "likes": _safe_int(payload.get("likes")),
        "requested_by": str(requested_by or "AI / Chrome").strip()[:80],
        "post_count": len(posts),
        "ocr_completed": False,
        "posts": posts,
        "analysis": None,
    }
    with _LOCK:
        store = _read_store(store_path)
        store["audits"].insert(0, scan)
        store["audits"] = store["audits"][:_MAX_AUDITS]
        _write_store(store_path, store)
    return deepcopy(scan)


def _resolve_gemini_model() -> str:
    configured = str(os.environ.get("GEMINI_MODEL") or os.environ.get("AI_MODEL") or "").strip()
    if configured in {"", "gemini-flash-latest", "gemini-2.0-flash", "gemini-3-flash-preview", "gemini-3.6-flash"}:
        return "gemini-3.1-flash-lite"
    return configured


def _gemini_ocr_images(
    image_urls: list[str],
    caption: str = "",
    *,
    extra_images: list[bytes] | None = None,
    video_transcript: str = "",
) -> dict[str, Any]:
    api_key = str(os.environ.get("AI_API_KEY") or os.environ.get("GEMINI_API_KEY") or "").strip()
    model = _resolve_gemini_model()
    if not api_key or api_key == "your_openai_or_gemini_key_here":
        return {"ocr_mode": "heuristic_fallback", "ocr_text": "", "creative_angle": "", "visual_score": None}

    is_storyboard = bool(extra_images)
    prompt_intro = (
        "Bạn là chuyên gia OCR & phân tích Video Ads (Storyboard nhảy 5s/10s). "
        "Ảnh gửi kèm là BẢNG KHUNG HÌNH THEO MỐC THỜI GIAN (#1 00:01, #2 00:03, #3 00:05...) cắt từ video gốc. "
        "Hãy xem từ đầu tới cuối clip: đọc TOÀN BỘ chữ đè trên các khung hình, nhận xét Hook 3 giây đầu, diễn biến giữa/cuối clip và khả năng chạy trên điện thoại. "
        if is_storyboard
        else "Bạn là chuyên gia OCR & kiểm toán creative Facebook Ads. "
        "Đọc TOÀN BỘ chữ xuất hiện trên TẤT CẢ các ảnh sau (ảnh 1..N: banner, chữ đè video, bảng giá, thông số sản phẩm, CTA) "
        "và đánh giá góc bán hàng + khả năng hiển thị trên màn hình điện thoại. "
    )
    parts: list[dict[str, Any]] = [
        {
            "text": (
                prompt_intro
                + 'Trả về đúng JSON: {"ocr_text": "Tóm tắt toàn bộ chữ đọc được + diễn biến video/ảnh", '
                '"creative_angle": "before_after|review_feedback|promo_offer|education_tip|procedure_demo|brand_story|other", '
                '"visual_score": 1-10, "has_price_or_offer": true|false, '
                '"mobile_note": "Nhận xét ngắn về hook 3s / bố cục khi xem trên điện thoại"}. '
                f"Caption: {caption[:300]}"
                + (f" | Lời thoại Whisper: {video_transcript[:350]}" if video_transcript else "")
            )
        }
    ]
    loaded_images = 0
    for img_bytes in (extra_images or [])[:2]:
        if img_bytes:
            parts.append({"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(img_bytes).decode("ascii")}})
            loaded_images += 1
    for url in image_urls[:6]:
        try:
            req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urlopen(req, timeout=6) as resp:
                raw = resp.read()
                if not raw or len(raw) > 4_000_000:
                    continue
                ctype = str(resp.headers.get("Content-Type") or "image/jpeg").split(";")[0].strip()
                parts.append(
                    {
                        "inlineData": {
                            "mimeType": ctype if ctype.startswith("image/") else "image/jpeg",
                            "data": base64.b64encode(raw).decode("ascii"),
                        }
                    }
                )
                loaded_images += 1
        except Exception:
            continue

    if loaded_images == 0:
        return {"ocr_mode": "no_image_fetched", "ocr_text": "", "creative_angle": "", "visual_score": None}

    endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    body = json.dumps(
        {
            "contents": [{"parts": parts}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
        },
        ensure_ascii=False,
    ).encode("utf-8")
    try:
        req = Request(endpoint, data=body, headers={"Content-Type": "application/json"}, method="POST")
        with urlopen(req, timeout=25) as resp:
            raw_resp = json.loads(resp.read().decode("utf-8", errors="replace"))
        text = (
            raw_resp.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "")
            .strip()
        )
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE)
        parsed = json.loads(text)
        return {
            "ocr_mode": f"gemini_vision:{model}",
            "ocr_text": str(parsed.get("ocr_text") or "").strip()[:2000],
            "creative_angle": str(parsed.get("creative_angle") or "other").strip()[:60],
            "visual_score": int(parsed["visual_score"]) if isinstance(parsed.get("visual_score"), (int, float)) else None,
            "has_price_or_offer": bool(parsed.get("has_price_or_offer")),
            "mobile_note": str(parsed.get("mobile_note") or "").strip()[:300],
        }
    except Exception as exc:
        safe_err = re.sub(r"key=[^&\s]+", "key=[hidden]", str(exc))[:220]
        return {
            "ocr_mode": "ocr_error_fallback",
            "ocr_error": safe_err,
            "ocr_text": "",
            "creative_angle": "",
            "visual_score": None,
        }


def _score_post(post: dict[str, Any]) -> dict[str, Any]:
    combined = f"{post.get('caption', '')}\n{post.get('ocr_text', '')}".casefold()
    media_type = post.get("media_type", "text")
    reactions = _safe_int(post.get("reactions"))
    comments = _safe_int(post.get("comments"))
    shares = _safe_int(post.get("shares"))
    views = _safe_int(post.get("views"))
    visual_score = post.get("visual_score")

    has_offer = any(k in combined for k in _OFFER_KEYWORDS)
    has_trust = any(k in combined for k in _TRUST_KEYWORDS)
    has_edu = any(k in combined for k in _EDU_KEYWORDS)

    score = 35
    reasons: list[str] = []

    if media_type in {"reel", "video"}:
        score += 18
        reasons.append("Định dạng Video/Reel thuận lợi kéo ThruPlay & giữ chân 3 giây đầu.")
    elif media_type in {"photo", "carousel"}:
        score += 10
        reasons.append("Có hình ảnh trực quan.")
    else:
        score -= 10
        reasons.append("Chỉ có chữ thuần, thiếu visual dễ bị CPM cao.")

    organic_points = min(25, reactions // 5 + comments * 2 + shares * 3 + views // 500)
    if organic_points > 0:
        score += organic_points
        reasons.append(f"Tín hiệu organic tốt (+{organic_points}đ: {reactions} react, {comments} cmt, {shares} share, {views} view).")

    if post.get("ocr_text"):
        score += 6
        reasons.append("Đã đọc được chữ OCR trên creative để khớp thông điệp.")

    if isinstance(visual_score, (int, float)):
        delta = int((visual_score - 5) * 3)
        score += delta
        reasons.append(f"Điểm hình ảnh Vision AI: {visual_score}/10.")

    if has_trust:
        score += 8
        reasons.append("Có yếu tố bằng chứng thực tế / feedback / chuyên môn.")
    if has_offer:
        score += 7
        reasons.append("Có lời mời hành động / ưu đãi / chốt tin nhắn rõ.")
    if has_edu:
        score += 5
        reasons.append("Nội dung chia sẻ kiến thức dễ mở tệp khách lạnh.")

    if not post.get("post_url") and not post.get("post_id") and not post.get("video_id"):
        score -= 15
        reasons.append("Thiếu link/ID bài viết — cần lấy URL chuẩn trước khi lên Meta.")

    score = max(0, min(100, score))

    # Classify funnel stage
    angle = str(post.get("creative_angle") or "").lower()
    if has_offer and (has_trust or angle in {"promo_offer", "before_after", "review_feedback"}):
        funnel = "T3_CONVERSION_REMARKETING"
        objective = "Tin nhắn / Chốt tư vấn (Tệp ấm & đã nhắn tin)"
    elif has_trust or angle in {"before_after", "review_feedback", "procedure_demo"}:
        funnel = "T2_WARM_MESSENGER"
        objective = "Tin nhắn (Tệp đã tương tác Page / xem Video)"
    elif media_type in {"reel", "video"}:
        funnel = "T1_COLD_VIDEO"
        objective = "Lượt xem Video / ThruPlay (Khách lạnh)"
    else:
        funnel = "T1_COLD_ENGAGEMENT"
        objective = "Tương tác bài viết (Khách lạnh)"

    recommendation = "RUN_NOW" if score >= 65 else ("TEST_SMALL" if score >= 48 else "SKIP")

    img_count = len(post.get("image_urls") or [])
    if funnel == "T3_CONVERSION_REMARKETING":
        tactical_plan = {
            "objective": "CONVERSATIONS",
            "audience": "Tệp nóng: Đã nhắn tin Page 365 ngày / Khách quan tâm dịch vụ",
            "exclusions": "Loại khách đã mua/chốt gần đây (nếu có tệp CRM)",
            "placements_mobile": "Facebook Mobile Feed + Messenger Story",
            "cta": "MESSAGE_PAGE",
            "suggested_daily_budget": "150.000đ – 300.000đ/ngày",
        }
    elif funnel == "T2_WARM_MESSENGER":
        tactical_plan = {
            "objective": "CONVERSATIONS",
            "audience": "Tệp ấm: Đã tương tác Page 365 ngày hoặc xem Video >= 50%",
            "exclusions": "Loại tệp đã nhắn tin T3 để tránh chồng lấn",
            "placements_mobile": "Facebook Mobile Feed + Facebook Reels + Messenger Story",
            "cta": "MESSAGE_PAGE",
            "suggested_daily_budget": "150.000đ – 250.000đ/ngày",
        }
    elif funnel == "T1_COLD_VIDEO":
        tactical_plan = {
            "objective": "THRUPLAY",
            "audience": "Khách lạnh khu vực mục tiêu (Nữ 18–45, Tiếng Việt)",
            "exclusions": "Loại tệp đã tương tác Page & đã nhắn tin (T2/T3)",
            "placements_mobile": "Facebook Reels + Mobile Feed + Story + In-stream",
            "cta": "MESSAGE_PAGE" if has_offer else "LEARN_MORE",
            "suggested_daily_budget": "100.000đ – 200.000đ/ngày",
        }
    else:
        tactical_plan = {
            "objective": "POST_ENGAGEMENT",
            "audience": "Khách lạnh khu vực mục tiêu (Nữ 18–45, Tiếng Việt)",
            "exclusions": "Loại tệp đã tương tác Page & đã nhắn tin (T2/T3)",
            "placements_mobile": "Facebook Mobile Feed + Story",
            "cta": "MESSAGE_PAGE" if has_offer else "NO_BUTTON",
            "suggested_daily_budget": "80.000đ – 150.000đ/ngày",
        }

    mobile_tip = str(post.get("mobile_note") or "").strip()
    if not mobile_tip:
        if media_type in {"reel", "video"}:
            mobile_tip = "Kiểm tra 3 giây đầu khung dọc 9:16, chữ không bị che bởi caption/nút CTA góc dưới."
        elif img_count >= 5:
            mobile_tip = f"Bài có {img_count} ảnh: Mobile Feed chỉ hiện lưới 4 ảnh đầu (+{img_count - 4}), ưu tiên ảnh có thông điệp chính nằm ở 4 tấm đầu."
        elif img_count >= 2:
            mobile_tip = f"Bài {img_count} ảnh: kiểm tra tỷ lệ crop ảnh bìa trên Mobile Feed để không cắt chữ/mặt."
        else:
            mobile_tip = "Kiểm tra 3 dòng đầu caption trên mobile để hook rõ trước nút 'Xem thêm'."
    tactical_plan["mobile_layout_tip"] = mobile_tip

    return {
        **post,
        "ads_score": score,
        "recommended_funnel": funnel,
        "recommended_objective": objective,
        "recommendation": recommendation,
        "tactical_plan": tactical_plan,
        "reasons": reasons,
    }


def run_page_ocr_and_audit(
    scan_id: str,
    *,
    max_ocr_posts: int = 15,
    run_vision_ocr: bool = True,
    interval_seconds: int = 5,
    requested_by: str = "AI / MCP",
    store_path: Path = DEFAULT_PAGE_AUDITS_PATH,
    activity_store_path: Path = DEFAULT_AI_ACTIVITY_PATH,
    ocr_fn: Callable[..., dict[str, Any]] | None = None,
    storyboard_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    target_id = str(scan_id or "").strip()
    with _LOCK:
        store = _read_store(store_path)
        target_idx = next(
            (idx for idx, item in enumerate(store["audits"]) if item.get("id") == target_id),
            None,
        )
        if target_idx is None:
            raise PageAuditValidationError(f"Không tìm thấy phiên quét Page '{target_id}'.")
        scan = deepcopy(store["audits"][target_idx])

    if storyboard_fn is None:
        from ads_core.video_storyboard_service import build_video_storyboard

        sb_runner = build_video_storyboard
    else:
        sb_runner = storyboard_fn

    ocr_runner = ocr_fn or _gemini_ocr_images
    capped_ocr = max(0, min(int(max_ocr_posts or 15), 30))
    ocr_used_count = 0
    storyboard_count = 0
    scored_posts: list[dict[str, Any]] = []

    for idx, post in enumerate(scan["posts"]):
        updated = dict(post)
        extra_sb_bytes: list[bytes] = []
        if (
            run_vision_ocr
            and idx < capped_ocr
            and updated.get("media_type") in {"reel", "video"}
            and (updated.get("video_source_url") or updated.get("video_thumbnails"))
            and not updated.get("storyboard_url")
        ):
            sb_res = sb_runner(
                updated.get("video_source_url") or "",
                video_id=updated.get("video_id") or updated.get("post_id") or f"vid_{idx}",
                interval_seconds=interval_seconds,
                thumbnail_urls=updated.get("video_thumbnails") or [],
            )
            if isinstance(sb_res, dict) and sb_res.get("ok"):
                updated["storyboard_url"] = str(sb_res.get("storyboard_url") or "")
                updated["video_timestamps"] = list(sb_res.get("timestamps") or [])
                if sb_res.get("transcript"):
                    updated["video_transcript"] = str(sb_res["transcript"])[:1500]
                if sb_res.get("storyboard_bytes"):
                    extra_sb_bytes.append(sb_res["storyboard_bytes"])
                storyboard_count += 1

        if run_vision_ocr and idx < capped_ocr and not updated.get("ocr_text") and (updated.get("image_urls") or extra_sb_bytes):
            if ocr_fn is None:
                ocr_res = _gemini_ocr_images(
                    updated.get("image_urls") or [],
                    updated.get("caption", ""),
                    extra_images=extra_sb_bytes,
                    video_transcript=updated.get("video_transcript", ""),
                )
            else:
                ocr_res = ocr_runner(updated.get("image_urls") or [], updated.get("caption", ""))
            if isinstance(ocr_res, dict):
                updated["ocr_mode"] = str(ocr_res.get("ocr_mode") or "heuristic_fallback")
                if ocr_res.get("ocr_text"):
                    updated["ocr_text"] = str(ocr_res["ocr_text"])[:2000]
                    ocr_used_count += 1
                if ocr_res.get("creative_angle"):
                    updated["creative_angle"] = str(ocr_res["creative_angle"])[:60]
                if ocr_res.get("visual_score") is not None:
                    updated["visual_score"] = ocr_res["visual_score"]
                if ocr_res.get("mobile_note"):
                    updated["mobile_note"] = str(ocr_res["mobile_note"])[:300]
                if ocr_res.get("ocr_error"):
                    updated["ocr_error"] = str(ocr_res["ocr_error"])[:220]
        elif updated.get("ocr_text"):
            ocr_used_count += 1
        elif updated.get("ocr_mode") == "pending":
            updated["ocr_mode"] = "no_image"
        scored_posts.append(_score_post(updated))

    scored_posts.sort(key=lambda p: p["ads_score"], reverse=True)
    run_now = [p for p in scored_posts if p["recommendation"] == "RUN_NOW"]
    test_small = [p for p in scored_posts if p["recommendation"] == "TEST_SMALL"]

    funnel_counts: dict[str, int] = {}
    video_count = 0
    for p in scored_posts:
        fn = p["recommended_funnel"]
        funnel_counts[fn] = funnel_counts.get(fn, 0) + 1
        if p["media_type"] in {"reel", "video"}:
            video_count += 1

    # Build strategic direction & content gaps
    gaps: list[str] = []
    if funnel_counts.get("T1_COLD_VIDEO", 0) < 2:
        gaps.append("Thiếu Video/Reel mở phễu T1 (nên giao Content Hub sản xuất thêm 3–5 Reel hook 3 giây đầu).")
    if funnel_counts.get("T2_WARM_MESSENGER", 0) < 2:
        gaps.append("Thiếu bài bằng chứng thực tế / feedback / quy trình cho Tầng 2 kéo tin nhắn.")
    if funnel_counts.get("T3_CONVERSION_REMARKETING", 0) < 1:
        gaps.append("Thiếu bài ưu đãi / CTA chốt đơn rõ ràng cho Tầng 3 Remarketing.")

    if video_count >= max(2, len(scored_posts) // 3):
        direction = (
            "Page có nền Video/Reel tốt — ưu tiên chạy phễu 2–3 tầng: "
            "đổ T1 Video/ThruPlay khách lạnh từ các Reel điểm cao, sau đó bắn T2 Tin nhắn vào tệp xem video/tương tác Page."
        )
    else:
        direction = (
            "Page đang thiên về bài ảnh/chữ — ưu tiên chạy T1 Tương tác từ top bài ảnh mạnh nhất, "
            "kết hợp bổ sung thêm Video/Reel ngắn từ Content Hub để giảm chi phí mở tệp."
        )

    top_picks = [
        {
            "post_url": p["post_url"],
            "post_id": p["post_id"],
            "video_id": p["video_id"],
            "media_type": p["media_type"],
            "image_count": p.get("image_count", 0),
            "ads_score": p["ads_score"],
            "recommended_funnel": p["recommended_funnel"],
            "recommended_objective": p["recommended_objective"],
            "creative_angle": p.get("creative_angle", ""),
            "storyboard_url": p.get("storyboard_url", ""),
            "video_timestamps": p.get("video_timestamps") or [],
            "video_transcript": p.get("video_transcript", ""),
            "tactical_plan": p.get("tactical_plan") or {},
            "caption_preview": p["caption"][:140],
            "ocr_preview": p["ocr_text"][:180],
            "reasons": p["reasons"],
        }
        for p in (run_now or test_small)[:8]
    ]

    analysis = {
        "analyzed_at": _now(),
        "total_posts": len(scored_posts),
        "ocr_extracted_count": ocr_used_count,
        "storyboard_count": storyboard_count,
        "run_now_count": len(run_now),
        "test_small_count": len(test_small),
        "funnel_distribution": funnel_counts,
        "page_direction": direction,
        "top_posts_to_run": top_picks,
        "content_gaps": gaps,
    }

    scan["posts"] = scored_posts
    scan["ocr_completed"] = True
    scan["status"] = "ANALYZED"
    scan["updated_at"] = _now()
    scan["analysis"] = analysis

    with _LOCK:
        store = _read_store(store_path)
        for idx, item in enumerate(store["audits"]):
            if item.get("id") == target_id:
                store["audits"][idx] = scan
                break
        _write_store(store_path, store)

    # Publish directly to AI Console Decisions feed
    actions = [
        f"[{p['recommended_funnel']}] ({p['ads_score']}đ) {p['caption_preview'] or p['post_url']}"
        for p in top_picks[:5]
    ]
    actions.extend(gaps)
    try:
        record_ai_decision(
            title=f"Phân tích Page {scan['page_name']} ({len(run_now)} bài nên chạy ngay)",
            summary=direction,
            decision_type="SELECT_POSTS",
            confidence="HIGH" if ocr_used_count > 0 or len(run_now) >= 2 else "MEDIUM",
            rationale=f"Đã quét {len(scored_posts)} bài (OCR {ocr_used_count} bài). Phân bổ phễu: {funnel_counts}.",
            recommended_actions=actions[:10],
            metrics_snapshot={
                "scan_id": scan["id"],
                "total_posts": len(scored_posts),
                "ocr_extracted": ocr_used_count,
                "run_now": len(run_now),
                "followers": scan["followers"],
            },
            page_id=scan["page_id"],
            requested_by=requested_by,
            store_path=activity_store_path,
        )
    except Exception:
        pass

    return deepcopy(scan)


def list_page_audits(
    *,
    page_id: str = "",
    limit: int = 15,
    store_path: Path = DEFAULT_PAGE_AUDITS_PATH,
) -> dict[str, Any]:
    capped = max(1, min(int(limit or 15), 50))
    pid = str(page_id or "").strip()
    with _LOCK:
        audits = list(_read_store(store_path)["audits"])
    if pid:
        audits = [a for a in audits if str(a.get("page_id") or "") == pid]
    summaries = []
    for a in audits[:capped]:
        item = deepcopy(a)
        # Keep payload concise in list view while retaining top_posts & analysis
        item["posts"] = item.get("posts", [])[:15]
        summaries.append(item)
    return {"count": len(summaries), "total": len(audits), "audits": summaries}


def get_page_audit(scan_id: str, *, store_path: Path = DEFAULT_PAGE_AUDITS_PATH) -> dict[str, Any]:
    target_id = str(scan_id or "").strip()
    with _LOCK:
        for item in _read_store(store_path)["audits"]:
            if item.get("id") == target_id:
                return deepcopy(item)
    raise PageAuditValidationError(f"Không tìm thấy phiên quét Page '{target_id}'.")


def _extract_images_and_video_from_attachments(attachments: dict[str, Any] | None) -> tuple[list[str], str, str]:
    images: list[str] = []
    video_id = ""
    media_type = "text"
    if not isinstance(attachments, dict):
        return images, video_id, media_type
    for att in attachments.get("data") or []:
        if not isinstance(att, dict):
            continue
        att_type = str(att.get("media_type") or att.get("type") or "").lower()
        target = att.get("target") if isinstance(att.get("target"), dict) else {}
        media = att.get("media") if isinstance(att.get("media"), dict) else {}
        img = media.get("image") if isinstance(media.get("image"), dict) else {}
        src = str(img.get("src") or "").strip()
        if src.startswith("http") and src not in images:
            images.append(src)
        if "video" in att_type or "reel" in att_type:
            media_type = "reel" if "reel" in att_type else "video"
            if target.get("id") and not video_id:
                video_id = str(target["id"]).strip()
        elif att_type in {"photo", "album"} and media_type == "text":
            media_type = "photo"

        sub = att.get("subattachments") if isinstance(att.get("subattachments"), dict) else {}
        sub_list = sub.get("data") or []
        if len(sub_list) > 1 and media_type == "photo":
            media_type = "carousel"
        for sub_att in sub_list:
            if not isinstance(sub_att, dict):
                continue
            s_media = sub_att.get("media") if isinstance(sub_att.get("media"), dict) else {}
            s_img = s_media.get("image") if isinstance(s_media.get("image"), dict) else {}
            s_src = str(s_img.get("src") or "").strip()
            if s_src.startswith("http") and s_src not in images:
                images.append(s_src)
            if len(images) >= 12:
                break
    if media_type == "text" and images:
        media_type = "carousel" if len(images) > 1 else "photo"
    return images[:12], video_id, media_type


def scan_page_via_meta_api(
    *,
    page_id: str = "",
    limit: int = 20,
    auto_analyze: bool = True,
    max_ocr_posts: int = 10,
    run_vision_ocr: bool = True,
    requested_by: str = "AI / Meta Graph API",
    store_path: Path = DEFAULT_PAGE_AUDITS_PATH,
    activity_store_path: Path = DEFAULT_AI_ACTIVITY_PATH,
    config: Any = None,
    client: Any = None,
    ocr_fn: Callable[[list[str], str], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Pull full Page posts (including ALL subattachment images) + Videos (source/views) via Meta Graph API."""
    from ads_core.meta_service import MetaClient, MetaConfig, get_page_client

    meta_cfg = config or MetaConfig.from_env()
    target_page_id = str(page_id or meta_cfg.page_id or "").strip()
    if not target_page_id:
        raise PageAuditValidationError("Thiếu page_id hoặc META_PAGE_ID trong .env để quét Page qua Meta API.")

    base_client = client or MetaClient(meta_cfg)
    page_client = get_page_client(meta_cfg, base_client, page_id=target_page_id)

    capped = max(1, min(int(limit or 20), 50))
    page_meta: dict[str, Any] = {}
    try:
        page_meta = page_client.get(target_page_id, fields="id,name,fan_count,followers_count,link")
    except Exception:
        page_meta = {"id": target_page_id, "name": target_page_id}

    base_post_fields = (
        "id,message,created_time,permalink_url,shares,"
        "attachments.limit(1){media_type,type,url,target,media,"
        "subattachments.limit(10){media_type,type,url,target,media}}"
    )
    full_post_fields = (
        base_post_fields
        + ",reactions.summary(total_count).limit(0),comments.summary(total_count).limit(0)"
    )
    posts_resp: Any = None
    for endpoint_path, fields_str in (
        (f"{target_page_id}/published_posts", full_post_fields),
        (f"{target_page_id}/published_posts", base_post_fields),
        (f"{target_page_id}/posts", base_post_fields),
    ):
        try:
            posts_resp = page_client.get(endpoint_path, fields=fields_str, limit=capped)
            break
        except Exception:
            continue
    if posts_resp is None:
        posts_resp = page_client.get(f"{target_page_id}/published_posts", fields=base_post_fields, limit=capped)
    raw_posts = posts_resp.get("data") if isinstance(posts_resp, dict) else []

    # Best-effort fetch Page videos to enrich source (.mp4), length, views, picture, thumbnails
    videos_by_id: dict[str, dict[str, Any]] = {}
    try:
        vids_resp = page_client.get(
            f"{target_page_id}/videos",
            fields="id,title,description,source,picture,thumbnails,length,created_time,permalink_url,views",
            limit=capped,
        )
        for v in (vids_resp.get("data") or []) if isinstance(vids_resp, dict) else []:
            if isinstance(v, dict) and v.get("id"):
                videos_by_id[str(v["id"])] = v
    except Exception:
        videos_by_id = {}

    normalized_posts: list[dict[str, Any]] = []
    seen_video_ids: set[str] = set()
    for p in raw_posts or []:
        if not isinstance(p, dict):
            continue
        images, video_id, media_type = _extract_images_and_video_from_attachments(p.get("attachments"))
        permalink = str(p.get("permalink_url") or "").strip()
        if "/reel/" in permalink:
            media_type = "reel"
            reel_m = re.search(r"/reel/(\d+)", permalink)
            if reel_m and not video_id:
                video_id = reel_m.group(1)

        vid_meta = videos_by_id.get(video_id, {}) if video_id else {}
        if video_id:
            seen_video_ids.add(video_id)
        if vid_meta.get("picture") and str(vid_meta["picture"]) not in images:
            images.insert(0, str(vid_meta["picture"]))
        vid_thumbs = [
            str(t.get("uri")).strip()
            for t in ((vid_meta.get("thumbnails") or {}).get("data") or [])
            if isinstance(t, dict) and t.get("uri")
        ]

        reactions = _safe_int(((p.get("reactions") or {}).get("summary") or {}).get("total_count"))
        comments = _safe_int(((p.get("comments") or {}).get("summary") or {}).get("total_count"))
        shares = _safe_int((p.get("shares") or {}).get("count"))
        views = _safe_int(vid_meta.get("views"))

        normalized_posts.append(
            {
                "post_url": permalink,
                "post_id": str(p.get("id") or "").strip(),
                "video_id": video_id,
                "video_source_url": str(vid_meta.get("source") or "").strip(),
                "video_length_sec": float(vid_meta.get("length") or 0) if vid_meta.get("length") else 0.0,
                "video_thumbnails": vid_thumbs,
                "media_type": media_type,
                "created_time": str(p.get("created_time") or "").strip(),
                "caption": str(p.get("message") or vid_meta.get("description") or vid_meta.get("title") or "").strip(),
                "image_urls": images,
                "reactions": reactions,
                "comments": comments,
                "shares": shares,
                "views": views,
            }
        )

    # Also include recent standalone videos/reels not present in /posts
    for vid_id, v in videos_by_id.items():
        if vid_id in seen_video_ids or len(normalized_posts) >= capped:
            continue
        plink = str(v.get("permalink_url") or "").strip()
        if plink and not plink.startswith("http"):
            plink = f"https://www.facebook.com{plink}"
        normalized_posts.append(
            {
                "post_url": plink or f"https://www.facebook.com/reel/{vid_id}/",
                "post_id": vid_id,
                "video_id": vid_id,
                "video_source_url": str(v.get("source") or "").strip(),
                "video_length_sec": float(v.get("length") or 0) if v.get("length") else 0.0,
                "video_thumbnails": [
                    str(t.get("uri")).strip()
                    for t in ((v.get("thumbnails") or {}).get("data") or [])
                    if isinstance(t, dict) and t.get("uri")
                ],
                "media_type": "reel" if "/reel/" in plink else "video",
                "created_time": str(v.get("created_time") or "").strip(),
                "caption": str(v.get("description") or v.get("title") or "").strip(),
                "image_urls": [str(v["picture"])] if v.get("picture") else [],
                "reactions": 0,
                "comments": 0,
                "shares": 0,
                "views": _safe_int(v.get("views")),
            }
        )

    if not normalized_posts:
        raise PageAuditValidationError(f"Meta Graph API không trả về bài viết nào cho Page {target_page_id}.")

    scan = ingest_page_scan(
        {
            "source": "meta_graph_api",
            "page_id": str(page_meta.get("id") or target_page_id),
            "page_name": str(page_meta.get("name") or target_page_id),
            "page_url": str(page_meta.get("link") or f"https://www.facebook.com/{target_page_id}"),
            "followers": _safe_int(page_meta.get("followers_count") or page_meta.get("fan_count")),
            "likes": _safe_int(page_meta.get("fan_count")),
            "posts": normalized_posts,
        },
        requested_by=requested_by,
        store_path=store_path,
    )
    if auto_analyze:
        scan = run_page_ocr_and_audit(
            scan["id"],
            max_ocr_posts=max_ocr_posts,
            run_vision_ocr=run_vision_ocr,
            requested_by=requested_by,
            store_path=store_path,
            activity_store_path=activity_store_path,
            ocr_fn=ocr_fn,
        )
    return scan
