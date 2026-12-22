from __future__ import annotations

import json
import threading
import time
from datetime import date, datetime, time as datetime_time, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ads_core.meta_service import (
    MetaApiError,
    MetaClient,
    MetaConfig,
    MetaValidationError,
    get_page_client,
    resolve_existing_posts,
    story_id_from_link,
)


DEFAULT_CREATIVE_PREVIEW_CACHE_PATH = (
    Path(__file__).resolve().parent.parent / ".web_state" / "creative_preview_cache.json"
)
CREATIVE_PREVIEW_CACHE_SECONDS = 6 * 60 * 60
MAX_PREVIEW_LINKS = 100
GRAPH_BATCH_SIZE = 50
MAX_PAGE_POST_RANGE_DAYS = 90
MAX_PAGE_POSTS = 500
_CACHE_LOCK = threading.Lock()
_PREVIEW_FIELDS = (
    "id,message,permalink_url,created_time,from{id,name},"
    "attachments.limit(1){media_type,type,url,target,media,"
    "subattachments.limit(10){media_type,type,url,target,media}}"
)
_PAGE_POST_FIELDS = f"{_PREVIEW_FIELDS},call_to_action"


def _is_facebook_link(value: str) -> bool:
    try:
        parsed = urlparse(value)
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    return parsed.scheme in {"http", "https"} and (
        host == "facebook.com"
        or host.endswith(".facebook.com")
        or host == "fb.watch"
        or host.endswith(".fb.watch")
    )


def _validate_links(payload: Any) -> list[str]:
    if not isinstance(payload, list) or not payload:
        raise MetaValidationError("Hãy gửi ít nhất một link bài viết để xem creative.")
    if len(payload) > MAX_PREVIEW_LINKS:
        raise MetaValidationError(f"Mỗi lần chỉ xem tối đa {MAX_PREVIEW_LINKS} bài viết.")
    links: list[str] = []
    seen: set[str] = set()
    for raw in payload:
        link = str(raw or "").strip()
        if not link or len(link) > 2048 or not _is_facebook_link(link):
            raise MetaValidationError("Danh sách có link Facebook không hợp lệ.")
        if link not in seen:
            seen.add(link)
            links.append(link)
    return links


def _read_cache(path: Path) -> dict[str, dict[str, Any]]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_cache(path: Path, cache: dict[str, dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)


def _safe_http_url(value: Any) -> str:
    text = str(value or "").strip()
    try:
        parsed = urlparse(text)
    except ValueError:
        return ""
    return text if parsed.scheme in {"http", "https"} and parsed.netloc else ""


def _first_attachment(post: dict[str, Any]) -> dict[str, Any]:
    attachments = ((post.get("attachments") or {}).get("data") or [])
    if not attachments:
        return {}
    attachment = attachments[0] if isinstance(attachments[0], dict) else {}
    subattachments = ((attachment.get("subattachments") or {}).get("data") or [])
    if subattachments and isinstance(subattachments[0], dict):
        return subattachments[0]
    return attachment


def _all_media_urls(post: dict[str, Any]) -> list[str]:
    attachments = ((post.get("attachments") or {}).get("data") or [])
    if not attachments:
        return []
    attachment = attachments[0] if isinstance(attachments[0], dict) else {}
    subattachments = ((attachment.get("subattachments") or {}).get("data") or [])
    urls = []
    if subattachments:
        for sub in subattachments:
            if isinstance(sub, dict):
                media = sub.get("media") if isinstance(sub.get("media"), dict) else {}
                image = media.get("image") if isinstance(media.get("image"), dict) else {}
                src = _safe_http_url(image.get("src"))
                if src:
                    urls.append(src)
    else:
        media = attachment.get("media") if isinstance(attachment.get("media"), dict) else {}
        image = media.get("image") if isinstance(media.get("image"), dict) else {}
        src = _safe_http_url(image.get("src"))
        if src:
            urls.append(src)
    return urls


def _ready_preview(link: str, story_id: str, post: dict[str, Any]) -> dict[str, Any]:
    attachment = _first_attachment(post)
    media = attachment.get("media") if isinstance(attachment.get("media"), dict) else {}
    image = media.get("image") if isinstance(media.get("image"), dict) else {}
    target = attachment.get("target") if isinstance(attachment.get("target"), dict) else {}
    author = post.get("from") if isinstance(post.get("from"), dict) else {}
    message = str(post.get("message") or "").strip()
    cta = post.get("call_to_action") if isinstance(post.get("call_to_action"), dict) else {}
    cta_type = str(cta.get("type") or "").strip()
    return {
        "link": link,
        "status": "ready",
        "object_story_id": str(post.get("id") or story_id),
        "page_id": str(author.get("id") or ""),
        "page_name": str(author.get("name") or ""),
        "message": message[:700],
        "media_type": str(attachment.get("media_type") or attachment.get("type") or "post"),
        "thumbnail_url": _safe_http_url(image.get("src")),
        "media_items": _all_media_urls(post),
        "media_target_id": str(target.get("id") or ""),
        "permalink_url": _safe_http_url(post.get("permalink_url")) or link,
        "created_time": str(post.get("created_time") or ""),
        "cta_type": cta_type,
        "cta_ready": cta_type == "MESSAGE_PAGE",
    }


def _unavailable_preview(
    link: str,
    reason: str = "",
    *,
    page_id: str = "",
    page_name: str = "",
) -> dict[str, Any]:
    return {
        "link": link,
        "status": "unavailable",
        "message": "",
        "page_id": page_id,
        "page_name": page_name,
        "media_type": "",
        "thumbnail_url": "",
        "media_items": [],
        "permalink_url": link,
        "error": reason or "Không đọc được bài viết bằng quyền Meta hiện tại.",
    }


def _page_post_range(since: Any, until: Any) -> tuple[date, date, int, int]:
    try:
        if len(str(since or "")) != 10 or len(str(until or "")) != 10:
            raise ValueError
        since_date = date.fromisoformat(str(since))
        until_date = date.fromisoformat(str(until))
    except ValueError as exc:
        raise MetaValidationError("Ngày bắt đầu và kết thúc phải theo định dạng YYYY-MM-DD.") from exc
    if until_date < since_date:
        raise MetaValidationError("Ngày kết thúc phải bằng hoặc sau ngày bắt đầu.")
    days = (until_date - since_date).days + 1
    if days > MAX_PAGE_POST_RANGE_DAYS:
        raise MetaValidationError(
            f"Mỗi lần chỉ lấy bài trong tối đa {MAX_PAGE_POST_RANGE_DAYS} ngày."
        )
    vietnam_timezone = timezone(timedelta(hours=7))
    since_timestamp = int(
        datetime.combine(since_date, datetime_time.min, vietnam_timezone).timestamp()
    )
    until_timestamp = int(
        datetime.combine(until_date + timedelta(days=1), datetime_time.min, vietnam_timezone).timestamp()
    )
    return since_date, until_date, since_timestamp, until_timestamp


def _cached_page_posts(
    cache_path: Path,
    since_date: date,
    until_date: date,
    page_id: str,
) -> list[dict[str, Any]]:
    """Return previously validated previews when live Page access is unavailable."""
    with _CACHE_LOCK:
        cache = _read_cache(cache_path)
    vietnam_timezone = timezone(timedelta(hours=7))
    posts: list[dict[str, Any]] = []
    for cached in cache.values():
        if not isinstance(cached, dict) or cached.get("status") != "ready":
            continue
        cached_page_id = str(cached.get("page_id") or "").strip()
        story_id = str(cached.get("object_story_id") or "").strip()
        if not cached_page_id and "_" in story_id:
            cached_page_id = story_id.split("_", 1)[0]
        if page_id and cached_page_id and cached_page_id != page_id:
            continue
        created_time = str(cached.get("created_time") or "").strip()
        try:
            created = datetime.fromisoformat(created_time.replace("Z", "+00:00"))
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            created_date = created.astimezone(vietnam_timezone).date()
        except ValueError:
            continue
        if not since_date <= created_date <= until_date:
            continue
        permalink = _safe_http_url(cached.get("permalink_url") or cached.get("link"))
        if not permalink:
            continue
        posts.append(
            {
                key: value
                for key, value in {**cached, "permalink_url": permalink}.items()
                if key != "cached_at"
            }
        )
    posts.sort(key=lambda item: item.get("created_time") or "", reverse=True)
    return posts[:MAX_PAGE_POSTS]


def get_page_posts_by_date(
    since: Any,
    until: Any,
    config: MetaConfig,
    client: MetaClient | None = None,
    page_id: str | None = None,
    *,
    cache_path: Path = DEFAULT_CREATIVE_PREVIEW_CACHE_PATH,
) -> dict[str, Any]:
    """Read published Page posts in an inclusive Vietnam-local date range."""
    since_date, until_date, since_timestamp, until_timestamp = _page_post_range(since, until)
    api = client or MetaClient(config)

    target_page_id = str(page_id or "").strip()
    if not target_page_id or target_page_id.upper() == "DEFAULT":
        target_page_id = config.page_id

    if target_page_id.upper() == "ALL":
        from ads_core.meta_service import get_meta_pages
        try:
            meta_pages = get_meta_pages(config, api).get("pages", [])
            page_ids = [p["id"] for p in meta_pages if p.get("has_token")]
        except Exception:
            page_ids = []
        if not page_ids and config.page_id:
            page_ids = [config.page_id]
    else:
        if not target_page_id:
            config.validate(require_page=True)
            target_page_id = config.page_id
        page_ids = [target_page_id]

    posts: list[dict[str, Any]] = []
    seen_links: set[str] = set()
    truncated = False
    page_client_errors: list[Exception] = []
    readable_pages = 0

    for current_pid in page_ids:
        try:
            page_api = get_page_client(config, api, page_id=current_pid)
        except (MetaValidationError, MetaApiError) as exc:
            page_client_errors.append(exc)
            continue
        readable_pages += 1
        after = ""
        while len(posts) < MAX_PAGE_POSTS:
            response = page_api.get(
                f"{current_pid}/published_posts",
                fields=_PAGE_POST_FIELDS,
                since=since_timestamp,
                until=until_timestamp,
                limit=min(100, MAX_PAGE_POSTS - len(posts)),
                after=after or None,
            )
            data = response.get("data") or []
            if not isinstance(data, list):
                break
            for raw_post in data:
                if not isinstance(raw_post, dict):
                    continue
                permalink = _safe_http_url(raw_post.get("permalink_url"))
                story_id = str(raw_post.get("id") or "")
                if not permalink or not story_id or permalink in seen_links:
                    continue
                seen_links.add(permalink)
                posts.append(_ready_preview(permalink, story_id, raw_post))
                if len(posts) >= MAX_PAGE_POSTS:
                    break
            paging = response.get("paging") if isinstance(response.get("paging"), dict) else {}
            cursors = paging.get("cursors") if isinstance(paging.get("cursors"), dict) else {}
            next_after = str(cursors.get("after") or "")
            has_next = bool(paging.get("next") and next_after and next_after != after)
            if len(posts) >= MAX_PAGE_POSTS:
                truncated = truncated or has_next
                break
            if not has_next:
                break
            after = next_after

    source = "meta"
    warning = ""
    if page_ids and not readable_pages and page_client_errors:
        # Giữ nguyên văn lỗi đầu tiên: nếu chỉ in gợi ý chung chung thì nguyên nhân
        # thật (mất mạng, sai token, thiếu quyền) bị che mất và rất khó chẩn đoán.
        root_cause = str(page_client_errors[0]).strip()
        posts = _cached_page_posts(cache_path, since_date, until_date, config.page_id)
        if posts:
            source = "cache"
            warning = (
                "Không đọc được Page trực tiếp do quyền đọc Page hoặc kết nối token. "
                f"Nguyên nhân: {root_cause} "
                "Đang hiển thị dữ liệu đã lưu trước đây; hãy xử lý nguyên nhân trên "
                "để lấy bài mới và làm mới media."
            )
        else:
            raise MetaValidationError(
                f"Không thể đọc Page {config.page_id or target_page_id}. "
                f"Nguyên nhân: {root_cause} "
                "Nếu là lỗi quyền, hãy cấu hình META_PAGE_ACCESS_TOKEN của Page "
                "hoặc cấp quyền Page cho System User."
            )

    posts.sort(key=lambda item: item.get("created_time") or "", reverse=True)
    result = {
        "page_id": target_page_id,
        "page_name": "Tất cả Fanpage" if target_page_id.upper() == "ALL" else next((post["page_name"] for post in posts if post["page_name"]), ""),
        "since": since_date.isoformat(),
        "until": until_date.isoformat(),
        "posts": posts,
        "summary": {
            "total": len(posts),
            "truncated": truncated,
            "max_posts": MAX_PAGE_POSTS,
            "source": source,
            "stale": source == "cache",
        },
    }
    if warning:
        result["warning"] = warning
    return result


def _fetch_story_batch(
    api: MetaClient,
    story_ids: list[str],
    links_by_story: dict[str, list[str]],
    previews: dict[str, dict[str, Any]],
) -> None:
    try:
        response = api.get("", ids=",".join(story_ids), fields=_PREVIEW_FIELDS)
    except MetaApiError:
        if len(story_ids) > 1:
            midpoint = len(story_ids) // 2
            _fetch_story_batch(api, story_ids[:midpoint], links_by_story, previews)
            _fetch_story_batch(api, story_ids[midpoint:], links_by_story, previews)
            return
        for link in links_by_story[story_ids[0]]:
            previews[link] = _unavailable_preview(link)
        return
    for story_id in story_ids:
        post = response.get(story_id)
        if not isinstance(post, dict) or post.get("error"):
            for link in links_by_story[story_id]:
                previews[link] = _unavailable_preview(link)
            continue
        for link in links_by_story[story_id]:
            previews[link] = _ready_preview(link, story_id, post)


def get_creative_previews(
    raw_links: Any,
    config: MetaConfig,
    client: MetaClient | None = None,
    *,
    cache_path: Path = DEFAULT_CREATIVE_PREVIEW_CACHE_PATH,
    now: float | None = None,
    refresh: bool = False,
    allow_stale_cache: bool = False,
    page_hints: dict[str, str] | None = None,
) -> dict[str, Any]:
    links = _validate_links(raw_links)
    if not config.access_token:
        raise MetaValidationError("Backend chưa cấu hình META_ACCESS_TOKEN.")
    api = client or MetaClient(config)
    current_time = time.time() if now is None else now
    raw_page_hints = page_hints if isinstance(page_hints, dict) else {}
    expected_pages = {
        link: str(raw_page_hints.get(link) or config.page_id or "").strip()
        for link in links
    }

    with _CACHE_LOCK:
        cache = _read_cache(cache_path)
    previews: dict[str, dict[str, Any]] = {}
    pending: list[str] = []
    for link in links:
        cached = cache.get(link)
        cached_at = cached.get("cached_at") if isinstance(cached, dict) else None
        cached_page_id = str((cached or {}).get("page_id") or "") if isinstance(cached, dict) else ""
        cached_story_id = str((cached or {}).get("object_story_id") or "") if isinstance(cached, dict) else ""
        if not cached_page_id and "_" in cached_story_id:
            cached_page_id = cached_story_id.split("_", 1)[0]
        cache_matches_page = not expected_pages[link] or cached_page_id == expected_pages[link]
        if (
            not refresh
            and cache_matches_page
            and isinstance(cached_at, (int, float))
            and (
                allow_stale_cache
                or current_time - cached_at < CREATIVE_PREVIEW_CACHE_SECONDS
            )
        ):
            previews[link] = {key: value for key, value in cached.items() if key != "cached_at"}
        else:
            pending.append(link)

    story_by_link: dict[str, str | None] = {}
    resolution_errors: dict[str, str] = {}
    for link in pending:
        expected_page = expected_pages[link]
        story_id = story_id_from_link(link, expected_page)
        if story_id and "_" in story_id and story_id.split("_", 1)[0] != expected_page:
            resolution_errors[link] = (
                f"Bài viết được ghi nhận thuộc Page {expected_page} nhưng link trỏ tới Page "
                f"{story_id.split('_', 1)[0]}."
            )
            story_id = None
        story_by_link[link] = story_id
    unresolved = [
        link
        for link, story_id in story_by_link.items()
        if link not in resolution_errors and (not story_id or story_id.startswith("pfbid"))
    ]
    if unresolved:
        try:
            story_by_link.update(
                resolve_existing_posts(
                    unresolved,
                    config,
                    api,
                    page_hints={link: expected_pages[link] for link in unresolved},
                    strict=False,
                )
            )
        except (MetaValidationError, MetaApiError) as exc:
            for link in unresolved:
                resolution_errors[link] = str(exc)

    links_by_page_story: dict[str, dict[str, list[str]]] = {}
    for link in pending:
        story_id = story_by_link.get(link)
        if story_id:
            page_id = expected_pages[link]
            links_by_page_story.setdefault(page_id, {}).setdefault(story_id, []).append(link)
        else:
            previews[link] = _unavailable_preview(
                link,
                resolution_errors.get(link, ""),
                page_id=expected_pages[link],
            )

    for page_id, links_by_story in links_by_page_story.items():
        try:
            content_api = get_page_client(config, api, page_id=page_id)
        except (MetaValidationError, MetaApiError) as exc:
            for story_links in links_by_story.values():
                for link in story_links:
                    previews[link] = _unavailable_preview(link, str(exc), page_id=page_id)
            continue
        story_ids = list(links_by_story)
        for offset in range(0, len(story_ids), GRAPH_BATCH_SIZE):
            batch_ids = story_ids[offset : offset + GRAPH_BATCH_SIZE]
            _fetch_story_batch(content_api, batch_ids, links_by_story, previews)

    for link in pending:
        preview = previews.get(link)
        if isinstance(preview, dict) and not preview.get("page_id"):
            preview["page_id"] = expected_pages[link]

    with _CACHE_LOCK:
        latest_cache = _read_cache(cache_path)
        for link, preview in previews.items():
            if preview.get("status") == "ready":
                latest_cache[link] = {**preview, "cached_at": current_time}
        if latest_cache != cache:
            _write_cache(cache_path, latest_cache)

    ordered = [
        previews.get(link)
        or _unavailable_preview(link, page_id=expected_pages[link])
        for link in links
    ]
    ready_count = sum(item["status"] == "ready" for item in ordered)
    return {
        "previews": ordered,
        "summary": {
            "total": len(ordered),
            "ready": ready_count,
            "unavailable": len(ordered) - ready_count,
        },
    }
