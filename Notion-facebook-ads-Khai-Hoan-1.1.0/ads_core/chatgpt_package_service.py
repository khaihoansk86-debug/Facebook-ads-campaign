from __future__ import annotations

import hashlib
import io
import json
import re
import secrets
import time
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from ads_core.creative_preview_service import get_creative_previews
from ads_core.meta_service import MetaApiError, MetaClient, MetaConfig, get_page_client
from ads_core.planner_service import PlannerValidationError, preview_plan, public_catalog


SCHEMA_VERSION = "1.0"
MAX_PACKAGE_POSTS = 30
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_VIDEO_BYTES = 50 * 1024 * 1024
MAX_PACKAGE_MEDIA_BYTES = 80 * 1024 * 1024
DEFAULT_PACKAGE_STORE = Path(__file__).resolve().parent.parent / ".web_state" / "chatgpt_packages"
PACKAGE_ID_PATTERN = re.compile(r"KH-[0-9]{8}T[0-9]{6}Z-[a-f0-9]{8}")


class ChatGptPackageValidationError(ValueError):
    pass


@dataclass(frozen=True)
class ChatGptPackageArtifact:
    package_id: str
    filename: str
    content: bytes
    manifest: dict[str, Any]

    @property
    def posts_count(self) -> int:
        return int(self.manifest.get("posts_count") or 0)

    @property
    def media_warning_count(self) -> int:
        return sum(
            post.get("media_status") != "complete"
            for post in self.manifest.get("posts", [])
            if isinstance(post, dict)
        )


def _json_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8")


def _allowed_meta_media_url(value: str) -> bool:
    try:
        parsed = urlparse(value)
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    return parsed.scheme == "https" and (
        host == "facebook.com"
        or host.endswith(".facebook.com")
        or host == "fbcdn.net"
        or host.endswith(".fbcdn.net")
    )


def _detected_media_type(content: bytes, supplied_type: str) -> tuple[str, str] | None:
    supplied = supplied_type.split(";", 1)[0].strip().lower()
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", ".jpg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", ".png"
    if len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp", ".webp"
    if content.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif", ".gif"
    if len(content) >= 12 and content[4:8] == b"ftyp":
        return "video/mp4", ".mp4"
    if supplied in {"image/jpeg", "image/png", "image/webp", "image/gif", "video/mp4"}:
        extension = {
            "image/jpeg": ".jpg",
            "image/png": ".png",
            "image/webp": ".webp",
            "image/gif": ".gif",
            "video/mp4": ".mp4",
        }[supplied]
        return supplied, extension
    return None


def _fetch_media(url: str, max_bytes: int) -> tuple[bytes, str]:
    if not _allowed_meta_media_url(url):
        raise ChatGptPackageValidationError("Media không thuộc máy chủ Facebook/Meta được phép.")
    request = Request(url, headers={"User-Agent": "KhaiHoanAdsPackage/1.0", "Accept": "image/*,video/mp4"})
    with urlopen(request, timeout=20) as response:
        declared = response.headers.get("Content-Length")
        if declared and int(declared) > max_bytes:
            raise ChatGptPackageValidationError("Media vượt quá dung lượng đóng gói cho phép.")
        content = response.read(max_bytes + 1)
        if len(content) > max_bytes:
            raise ChatGptPackageValidationError("Media vượt quá dung lượng đóng gói cho phép.")
        return content, response.headers.get("Content-Type", "")


def _package_id(now: datetime | None = None) -> str:
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return f"KH-{current.strftime('%Y%m%dT%H%M%SZ')}-{secrets.token_hex(4)}"


def _post_id(preview: dict[str, Any], position: int) -> str:
    story_id = re.sub(r"[^A-Za-z0-9_-]", "_", str(preview.get("object_story_id") or "")).strip("_")
    return story_id[:100] or f"POST_{position:03d}"


def _catalog_digest(catalog: dict[str, Any]) -> str:
    compact = json.dumps(catalog, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(compact.encode("utf-8")).hexdigest()


def _video_source(preview: dict[str, Any], client: MetaClient) -> str:
    media_type = str(preview.get("media_type") or "").lower()
    target_id = str(preview.get("media_target_id") or "").strip()
    if "video" not in media_type or not target_id:
        return ""
    try:
        video = client.get(target_id, fields="source")
    except (MetaApiError, ValueError):
        return ""
    source = str(video.get("source") or "").strip()
    return source if _allowed_meta_media_url(source) else ""


def _chatgpt_instructions(package_id: str) -> str:
    return f"""# Hướng dẫn phân tích creative Khải Hoàn Ads

Gói dữ liệu: `{package_id}`.

1. Đọc `manifest.json`, `planner_catalog.json` và toàn bộ media trong từng thư mục bài viết.
2. Một thư mục `posts/<post_id>` luôn là một bài Facebook. Nhiều ảnh/frame không phải nhiều quảng cáo.
3. Phân tích từng bài, dẫn chứng bằng đúng `media_id`; không tự tạo mã campaign/ad set/audience.
4. Gom các bài có cùng mục tiêu, đối tượng, placement và cách tối ưu vào cùng một flow.
5. Trả lại **một file JSON thuần** tên `KHAI_HOAN_RESULT.json`, không bọc Markdown.
6. Giữ nguyên `package_id` và dùng mã trong `planner_catalog.json`.

Kết quả phải theo mẫu `result_template.json`. `post_ids` tham chiếu bài, không tham chiếu từng ảnh.
"""


def _business_context() -> str:
    return """# Ngữ cảnh nghiệp vụ Khải Hoàn

- Tầng lạnh: Phan Thiết, chủ yếu nữ; video ưu tiên ThruPlay, ảnh ưu tiên tương tác/nhận biết.
- Tầng ấm: người đã tương tác Page/bài viết; chủ yếu chiến dịch tin nhắn.
- Tầng cân nhắc: người đã nhắn nhưng còn phân vân; tin nhắn/chốt tư vấn.
- Khách cũ: remarketing/chăm sóc/upsell; không mặc định trộn với khách mới nhắn.
- Mọi kết quả nhập lại chỉ là bản nháp để con người kiểm tra, không tự publish Meta.
"""


def _result_template(package_id: str) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "package_id": package_id,
        "plan_note": "Tóm tắt chiến lược và điểm cần người duyệt kiểm tra.",
        "creative_analysis": [
            {
                "post_id": "POST_ID_FROM_MANIFEST",
                "creative_type": "image|multi_image|video|mixed|unknown",
                "evidence_media_ids": ["MEDIA_ID_FROM_MANIFEST"],
                "funnel_stages": ["COLD"],
                "strengths": [],
                "warnings": [],
                "confidence": 0.0,
            }
        ],
        "flows": [
            {
                "name": "Tên flow dễ hiểu",
                "campaign_code": "CODE_FROM_CATALOG",
                "adset_code": "CODE_FROM_CATALOG",
                "audience_codes": ["CODE_FROM_CATALOG"],
                "dataset_code": "DATASET_NONE",
                "budget_code": "CODE_FROM_CATALOG",
                "placement_code": "CODE_FROM_CATALOG",
                "post_ids": ["POST_ID_FROM_MANIFEST"],
                "content_note": "",
                "ai_note": "Lý do đề xuất",
                "operator_note": "Điểm Ads thủ cần kiểm tra",
            }
        ],
    }


def build_chatgpt_package(
    links: list[str],
    config: MetaConfig,
    client: MetaClient | None = None,
    *,
    media_fetcher: Callable[[str, int], tuple[bytes, str]] | None = None,
    package_store: Path = DEFAULT_PACKAGE_STORE,
    now: datetime | None = None,
    page_hints: dict[str, str] | None = None,
) -> ChatGptPackageArtifact:
    if not isinstance(links, list) or not links:
        raise ChatGptPackageValidationError("Hãy chọn ít nhất một bài để xuất cho ChatGPT.")
    if len(links) > MAX_PACKAGE_POSTS:
        raise ChatGptPackageValidationError(f"Mỗi gói chỉ hỗ trợ tối đa {MAX_PACKAGE_POSTS} bài.")
    config.validate(require_page=False)
    api = client or MetaClient(config)
    previews = get_creative_previews(
        links,
        config,
        api,
        refresh=True,
        page_hints=page_hints,
    ).get("previews", [])
    if any(preview.get("status") != "ready" for preview in previews):
        stale_previews = get_creative_previews(
            links,
            config,
            api,
            allow_stale_cache=True,
            page_hints=page_hints,
        ).get("previews", [])
        stale_by_link = {
            str(preview.get("link")): preview
            for preview in stale_previews
            if isinstance(preview, dict) and preview.get("status") == "ready"
        }
        previews = [
            {
                **stale_by_link.get(str(preview.get("link")), preview),
                "package_preview_warning": "Meta không đọc được dữ liệu mới; media được thử từ cache cũ và kiểm tra lại khi tải.",
            }
            if preview.get("status") != "ready" and str(preview.get("link")) in stale_by_link
            else preview
            for preview in previews
        ]
    catalog = public_catalog()
    package_id = _package_id(now)
    fetcher = media_fetcher or _fetch_media
    manifest_posts: list[dict[str, Any]] = []
    archive = io.BytesIO()
    total_media_bytes = 0
    used_post_ids: set[str] = set()
    page_clients: dict[str, MetaClient | None] = {}

    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as output:
        for position, preview in enumerate(previews, start=1):
            post_id = _post_id(preview, position)
            if post_id in used_post_ids:
                post_id = f"{post_id}_{position:03d}"
            used_post_ids.add(post_id)
            media_type = str(preview.get("media_type") or "unknown")
            image_urls = list(dict.fromkeys(str(url) for url in preview.get("media_items") or [] if url))
            thumbnail = str(preview.get("thumbnail_url") or "")
            if thumbnail and thumbnail not in image_urls:
                image_urls.insert(0, thumbnail)
            candidates = [(url, "image") for url in image_urls]
            page_id = str(
                preview.get("page_id")
                or (page_hints or {}).get(str(preview.get("link") or ""))
                or config.page_id
                or ""
            ).strip()
            if page_id not in page_clients:
                try:
                    page_clients[page_id] = get_page_client(config, api, page_id=page_id)
                except (MetaApiError, ValueError):
                    page_clients[page_id] = None
            page_api = page_clients[page_id]
            video_url = _video_source(preview, page_api) if page_api is not None else ""
            if video_url:
                candidates.append((video_url, "video"))
            media_entries: list[dict[str, Any]] = []
            failures: list[str] = []
            if preview.get("package_preview_warning"):
                failures.append(str(preview["package_preview_warning"]))
            if "video" in media_type.lower() and not video_url:
                failures.append("Không lấy được file video gốc; gói chỉ có ảnh đại diện nếu Meta cung cấp.")

            for media_position, (media_url, expected_kind) in enumerate(candidates, start=1):
                max_bytes = MAX_VIDEO_BYTES if expected_kind == "video" else MAX_IMAGE_BYTES
                try:
                    content, supplied_type = fetcher(media_url, max_bytes)
                    detected = _detected_media_type(content, supplied_type)
                    if not detected:
                        raise ChatGptPackageValidationError("Định dạng media không được hỗ trợ.")
                    mime_type, extension = detected
                    actual_kind = "video" if mime_type.startswith("video/") else "image"
                    if actual_kind != expected_kind:
                        raise ChatGptPackageValidationError("Loại media trả về không khớp dữ liệu Meta.")
                    if total_media_bytes + len(content) > MAX_PACKAGE_MEDIA_BYTES:
                        raise ChatGptPackageValidationError("Tổng media của gói vượt quá 80 MB.")
                    total_media_bytes += len(content)
                    media_id = f"{post_id}_M{media_position:02d}"
                    label = "video" if actual_kind == "video" else "image"
                    relative_path = f"posts/{post_id}/{label}_{media_position:02d}{extension}"
                    output.writestr(relative_path, content)
                    media_entries.append(
                        {
                            "media_id": media_id,
                            "order": media_position,
                            "type": actual_kind,
                            "file": relative_path,
                            "mime_type": mime_type,
                            "bytes": len(content),
                            "sha256": hashlib.sha256(content).hexdigest(),
                        }
                    )
                except (OSError, ValueError, ChatGptPackageValidationError) as exc:
                    failures.append(f"Media {media_position}: {exc}")

            image_count = sum(item["type"] == "image" for item in media_entries)
            video_count = sum(item["type"] == "video" for item in media_entries)
            normalized_media_type = (
                "mixed"
                if image_count and video_count and "video" not in media_type.lower()
                else "video"
                if video_count or "video" in media_type.lower()
                else "multi_image"
                if image_count > 1
                else "image"
                if image_count == 1
                else "unknown"
            )
            post_record = {
                "post_id": post_id,
                "facebook_story_id": str(preview.get("object_story_id") or ""),
                "facebook_url": str(preview.get("permalink_url") or preview.get("link") or ""),
                "page_name": str(preview.get("page_name") or ""),
                "created_time": str(preview.get("created_time") or ""),
                "message": str(preview.get("message") or ""),
                "media_type": normalized_media_type,
                "meta_media_type": media_type,
                "media_count": len(media_entries),
                "media": media_entries,
                "media_status": "complete" if media_entries and not failures else "partial" if media_entries else "unavailable",
                "media_warnings": failures,
            }
            manifest_posts.append(post_record)
            output.writestr(f"posts/{post_id}/post.json", _json_bytes(post_record))

        if not any(post["media_count"] for post in manifest_posts):
            raise ChatGptPackageValidationError(
                "Không lấy được media nào để đóng gói. Hãy kiểm tra quyền đọc Page/token Meta; "
                "tool không xuất ZIP chỉ có nội dung vì ảnh/video sẽ không chính xác."
            )
        manifest = {
            "schema_version": SCHEMA_VERSION,
            "package_id": package_id,
            "created_at": (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(),
            "posts_count": len(manifest_posts),
            "media_bytes": total_media_bytes,
            "catalog_digest": _catalog_digest(catalog),
            "posts": manifest_posts,
        }
        output.writestr("README_FOR_CHATGPT.md", _chatgpt_instructions(package_id).encode("utf-8"))
        output.writestr("business_context.md", _business_context().encode("utf-8"))
        output.writestr("planner_catalog.json", _json_bytes(catalog))
        output.writestr("result_template.json", _json_bytes(_result_template(package_id)))
        output.writestr("manifest.json", _json_bytes(manifest))

    package_store.mkdir(parents=True, exist_ok=True)
    manifest_path = package_store / f"{package_id}.json"
    temporary = manifest_path.with_suffix(".json.tmp")
    temporary.write_bytes(_json_bytes(manifest))
    temporary.replace(manifest_path)
    filename = f"KHAI_HOAN_CHATGPT_{package_id}.zip"
    return ChatGptPackageArtifact(package_id, filename, archive.getvalue(), manifest)


def import_chatgpt_result(
    result: dict[str, Any],
    *,
    package_store: Path = DEFAULT_PACKAGE_STORE,
) -> dict[str, Any]:
    if not isinstance(result, dict):
        raise ChatGptPackageValidationError("File kết quả phải là một JSON object.")
    if str(result.get("schema_version") or "") != SCHEMA_VERSION:
        raise ChatGptPackageValidationError("Phiên bản file kết quả không được hỗ trợ.")
    package_id = str(result.get("package_id") or "").strip()
    if not PACKAGE_ID_PATTERN.fullmatch(package_id):
        raise ChatGptPackageValidationError("package_id không hợp lệ.")
    manifest_path = package_store / f"{package_id}.json"
    if not manifest_path.is_file():
        raise ChatGptPackageValidationError("Không tìm thấy gói xuất tương ứng trên máy chủ này.")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ChatGptPackageValidationError("Manifest của gói xuất bị hỏng.") from exc
    posts = manifest.get("posts") if isinstance(manifest.get("posts"), list) else []
    post_links = {
        str(post.get("post_id")): str(post.get("facebook_url"))
        for post in posts
        if isinstance(post, dict) and post.get("post_id") and post.get("facebook_url")
    }
    raw_flows = result.get("flows")
    if not isinstance(raw_flows, list) or not raw_flows or len(raw_flows) > 100:
        raise ChatGptPackageValidationError("Kết quả phải có từ 1 đến 100 flow.")
    flows: list[dict[str, Any]] = []
    for position, raw_flow in enumerate(raw_flows, start=1):
        if not isinstance(raw_flow, dict):
            raise ChatGptPackageValidationError(f"Flow {position} không hợp lệ.")
        post_ids = raw_flow.get("post_ids")
        if not isinstance(post_ids, list) or not post_ids:
            raise ChatGptPackageValidationError(f"Flow {position} chưa có post_ids.")
        unknown = [str(item) for item in post_ids if str(item) not in post_links]
        if unknown:
            raise ChatGptPackageValidationError(f"Flow {position} tham chiếu bài không có trong gói.")
        flow = {
            "campaign_code": raw_flow.get("campaign_code"),
            "adset_code": raw_flow.get("adset_code"),
            "audience_codes": raw_flow.get("audience_codes") or [],
            "dataset_code": raw_flow.get("dataset_code") or "DATASET_NONE",
            "budget_code": raw_flow.get("budget_code"),
            "placement_code": raw_flow.get("placement_code"),
            "custom_budget_values": raw_flow.get("custom_budget_values") or {},
            "start_time": raw_flow.get("start_time"),
            "end_time": raw_flow.get("end_time"),
            "link_urls": [post_links[str(item)] for item in post_ids],
            "creative_mode": "existing_post",
            "campaign_mode": "new",
            "meta_campaign_id": None,
            "content_note": raw_flow.get("content_note") or "",
            "ai_note": raw_flow.get("ai_note") or raw_flow.get("reason") or "",
            "operator_note": raw_flow.get("operator_note") or "",
            "handoff_status": "DRAFT",
        }
        flows.append(flow)
    payload = {
        "links": list(post_links.values()),
        "flows": flows,
        "plan_note": str(result.get("plan_note") or "")[:4000],
    }
    try:
        validated = preview_plan(payload)
    except PlannerValidationError as exc:
        raise ChatGptPackageValidationError(f"Chỉ đạo ChatGPT không khớp Planner: {exc}") from exc
    return {
        "package_id": package_id,
        "payload": payload,
        "summary": validated.get("summary", {}),
        "creative_analysis": result.get("creative_analysis") if isinstance(result.get("creative_analysis"), list) else [],
        "imported_at": time.time(),
    }
