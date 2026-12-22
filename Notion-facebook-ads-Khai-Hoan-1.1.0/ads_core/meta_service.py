from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import ssl
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, urlopen

from ads_core.meta_asset_registry import MetaAssetRegistryError, resolve_template_map
from ads_core.meta_runtime_credential_service import (
    MetaRuntimeCredentialError,
    load_runtime_meta_access_token,
)
from ads_core.meta_compiler import (
    MetaCompilerError,
    bind_meta_templates,
    compile_tool_plan,
)
from ads_core.planner_service import preview_plan


DEFAULT_META_LEDGER_PATH = Path(__file__).resolve().parent.parent / ".web_state" / "meta_publish_ledger.json"
_META_LEDGER_LOCK = threading.Lock()

ZERO_DECIMAL_CURRENCIES = {
    "BIF",
    "CLP",
    "DJF",
    "GNF",
    "JPY",
    "KMF",
    "KRW",
    "MGA",
    "PYG",
    "RWF",
    "UGX",
    "VND",
    "VUV",
    "XAF",
    "XOF",
    "XPF",
}
ADSET_TEMPLATE_FIELDS = (
    "id,name,account_id,effective_status,billing_event,optimization_goal,"
    "bid_strategy,bid_amount,targeting,promoted_object,destination_type,"
    "attribution_spec,optimization_sub_event,is_dynamic_creative,pacing_type"
)
ADSET_CREATE_FIELDS = (
    "billing_event",
    "optimization_goal",
    "bid_strategy",
    "bid_amount",
    "targeting",
    "promoted_object",
    "destination_type",
    "is_dynamic_creative",
    "pacing_type",
)
CUSTOM_AUDIENCE_FIELDS = (
    "id,name,subtype,description,approximate_count_lower_bound,"
    "approximate_count_upper_bound,delivery_status,operation_status,lookalike_spec"
)
AD_PIXEL_FIELDS = "id,name,last_fired_time,is_unavailable"
PAGE_ENGAGEMENT_EVENTS = {
    "page_engaged": "Đã tương tác với Trang",
    "page_messaged": "Đã nhắn tin cho Trang",
}
WEBSITE_AUDIENCE_EVENTS = {
    "PageView": "Tất cả khách truy cập website",
    "ViewContent": "Đã xem nội dung",
    "Lead": "Đã gửi thông tin khách hàng tiềm năng",
    "Purchase": "Đã mua hàng",
}


class MetaValidationError(ValueError):
    pass


class MetaApiError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        code: int | None = None,
        subcode: int | None = None,
        category: str = "META_API_ERROR",
        user_action: str = "Kiểm tra chi tiết lỗi Meta rồi bấm Kiểm tra lại.",
        retryable: bool = False,
    ):
        super().__init__(message)
        self.code = code
        self.subcode = subcode
        self.category = category
        self.user_action = user_action
        self.retryable = retryable


def _meta_http_error_guidance(code: int | None) -> tuple[str, str, bool]:
    if code == 190:
        return (
            "META_TOKEN_INVALID",
            "Mở Kết nối Meta, dán lại Access Token còn hạn rồi bấm Kiểm tra lại.",
            False,
        )
    if code in {10, 200, 299}:
        return (
            "META_PERMISSION_DENIED",
            "Cấp lại quyền tài khoản quảng cáo/Page cho System User rồi kiểm tra lại.",
            False,
        )
    if code in {4, 17, 32, 613}:
        return (
            "META_RATE_LIMITED",
            "Meta đang giới hạn lượt gọi. Chờ ít phút rồi bấm Kiểm tra lại; không gửi duyệt lặp liên tục.",
            True,
        )
    if code == 100:
        return (
            "META_REQUEST_INVALID",
            "Đọc thông báo Meta bên dưới và sửa đúng trường Campaign/nhóm quảng cáo được nêu.",
            False,
        )
    return (
        "META_API_REJECTED",
        "Đọc mã lỗi Meta và thông báo bên dưới, sửa tài sản hoặc cấu hình tương ứng rồi kiểm tra lại.",
        False,
    )


def _meta_network_error(exc: URLError | TimeoutError, timeout: int) -> MetaApiError:
    reason = exc.reason if isinstance(exc, URLError) else exc
    winerror = getattr(reason, "winerror", None)
    errno = getattr(reason, "errno", None)
    if isinstance(reason, PermissionError) or winerror == 10013 or errno == 10013:
        category = "META_SOCKET_BLOCKED"
        message = (
            "[META_SOCKET_BLOCKED] Python bị Windows Firewall hoặc phần mềm bảo mật chặn kết nối "
            "HTTPS tới graph.facebook.com."
        )
        action = "Cho phép Python truy cập graph.facebook.com qua TCP 443 rồi bấm Kiểm tra lại."
    elif isinstance(reason, (TimeoutError, socket.timeout)):
        category = "META_NETWORK_TIMEOUT"
        message = f"[META_NETWORK_TIMEOUT] Meta không phản hồi sau {timeout} giây."
        action = "Kiểm tra Internet/proxy, sau đó bấm Kiểm tra lại."
    elif isinstance(reason, socket.gaierror):
        category = "META_DNS_ERROR"
        message = "[META_DNS_ERROR] Máy này không phân giải được tên miền graph.facebook.com."
        action = "Kiểm tra DNS, Internet hoặc proxy của Windows rồi bấm Kiểm tra lại."
    elif isinstance(reason, ssl.SSLError):
        category = "META_TLS_ERROR"
        message = "[META_TLS_ERROR] Kết nối HTTPS tới Meta bị lỗi chứng chỉ hoặc bị phần mềm mạng chặn."
        action = "Kiểm tra ngày giờ Windows, proxy/antivirus có chặn HTTPS hay không rồi thử lại."
    elif isinstance(reason, ConnectionResetError):
        category = "META_CONNECTION_RESET"
        message = "[META_CONNECTION_RESET] Kết nối tới Meta bị ngắt giữa chừng."
        action = "Kiểm tra mạng/proxy rồi bấm Kiểm tra lại."
    else:
        category = "META_NETWORK_ERROR"
        message = (
            "[META_NETWORK_ERROR] Không thể kết nối Meta API. Nếu vừa sửa .env, hãy khởi động lại server; "
            "nếu không, kiểm tra mạng/proxy."
        )
        action = "Đảm bảo chỉ một backend chạy cổng 8000 và Python được phép truy cập TCP 443."
    return MetaApiError(
        message,
        category=category,
        user_action=action,
        retryable=True,
    )


@dataclass(frozen=True)
class MetaConfig:
    access_token: str = field(repr=False)
    api_version: str
    ad_account_id: str
    page_id: str
    adset_template_map: dict[str, str]
    default_adset_template_id: str
    allow_default_template: bool
    test_mode: bool
    page_access_token: str = field(default="", repr=False)

    @classmethod
    def from_env(cls, *, use_runtime_token: bool = True) -> "MetaConfig":
        token = os.environ.get("META_ACCESS_TOKEN", "").strip()
        if use_runtime_token:
            try:
                token = load_runtime_meta_access_token() or token
            except MetaRuntimeCredentialError as exc:
                raise MetaValidationError(
                    "Access Token lưu trong tool không đọc được. Hãy mở Kết nối Meta và lưu lại token."
                ) from exc
        account = os.environ.get("META_AD_ACCOUNT_ID", "").strip()
        if account and not account.startswith("act_"):
            account = f"act_{account}"
        raw_map = os.environ.get("META_ADSET_TEMPLATE_MAP", "").strip()
        try:
            template_map = json.loads(raw_map) if raw_map else {}
        except json.JSONDecodeError as exc:
            raise MetaValidationError("META_ADSET_TEMPLATE_MAP phải là JSON hợp lệ.") from exc
        if not isinstance(template_map, dict):
            raise MetaValidationError("META_ADSET_TEMPLATE_MAP phải là một JSON object.")
        try:
            template_map = resolve_template_map(
                account,
                {str(key): str(value) for key, value in template_map.items() if value},
            )
        except MetaAssetRegistryError as exc:
            raise MetaValidationError(str(exc)) from exc
        return cls(
            access_token=token,
            api_version=os.environ.get("META_API_VERSION", "v25.0").strip() or "v25.0",
            ad_account_id=account,
            page_id=os.environ.get("META_PAGE_ID", "").strip(),
            adset_template_map=template_map,
            default_adset_template_id=os.environ.get("META_TEMPLATE_ADSET_ID", "").strip(),
            allow_default_template=os.environ.get("META_ALLOW_DEFAULT_TEMPLATE", "").lower() in {"1", "true", "yes"},
            test_mode=os.environ.get("META_TEST_MODE", "true").lower() not in {"0", "false", "no"},
            page_access_token=os.environ.get("META_PAGE_ACCESS_TOKEN", "").strip(),
        )

    def validate(self, *, require_page: bool = False) -> None:
        missing = []
        if not self.access_token:
            missing.append("META_ACCESS_TOKEN")
        if not self.ad_account_id:
            missing.append("META_AD_ACCOUNT_ID")
        if require_page and not self.page_id:
            missing.append("META_PAGE_ID")
        if missing:
            raise MetaValidationError(f"Thiếu cấu hình Meta backend: {', '.join(missing)}.")

class MetaClient:
    def __init__(
        self,
        config: MetaConfig,
        timeout: int = 30,
        access_token: str | None = None,
        write_timeout: int = 90,
    ):
        self.config = config
        self.timeout = timeout
        self.write_timeout = max(timeout, write_timeout)
        self._access_token = access_token or config.access_token

    def request(self, method: str, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        safe_path = path.lstrip("/")
        url = f"https://graph.facebook.com/{self.config.api_version}/{safe_path}"
        encoded: dict[str, str] = {}
        for key, value in (params or {}).items():
            if value is None:
                continue
            encoded[key] = json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list, bool)) else str(value)
        body = None
        if method.upper() == "GET" and encoded:
            url = f"{url}?{urlencode(encoded)}"
        elif encoded:
            body = urlencode(encoded).encode("utf-8")
        request = Request(
            url,
            data=body,
            method=method.upper(),
            headers={
                "Authorization": f"Bearer {self._access_token}",
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
            },
        )
        request_timeout = self.timeout if method.upper() == "GET" else self.write_timeout
        try:
            with urlopen(request, timeout=request_timeout) as response:
                result = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            try:
                response_data = json.loads(exc.read().decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                response_data = {}
            error = response_data.get("error") or {}
            message = error.get("error_user_msg") or error.get("message") or f"Meta API trả về HTTP {exc.code}."
            category, user_action, retryable = _meta_http_error_guidance(error.get("code"))
            raise MetaApiError(
                f"[{category}] {message}",
                code=error.get("code"),
                subcode=error.get("error_subcode"),
                category=category,
                user_action=user_action,
                retryable=retryable,
            ) from exc
        except (URLError, TimeoutError) as exc:
            raise _meta_network_error(exc, request_timeout) from exc
        if not isinstance(result, dict):
            raise MetaApiError("Meta API trả về dữ liệu không hợp lệ.")
        return result

    def get(self, path: str, **params: Any) -> dict[str, Any]:
        return self.request("GET", path, params)

    def post(self, path: str, **params: Any) -> dict[str, Any]:
        return self.request("POST", path, params)

    def delete(self, path: str, **params: Any) -> dict[str, Any]:
        return self.request("DELETE", path, params)

    def with_access_token(self, access_token: str) -> "MetaClient":
        if not access_token:
            raise MetaValidationError("Meta không cấp Page Access Token cho Page đã chọn.")
        return MetaClient(
            self.config,
            timeout=self.timeout,
            access_token=access_token,
            write_timeout=self.write_timeout,
        )


def _safe_account(account: dict[str, Any], config: MetaConfig) -> dict[str, Any]:
    return {
        "id": account.get("id") or config.ad_account_id,
        "name": account.get("name", ""),
        "currency": account.get("currency", ""),
        "timezone_name": account.get("timezone_name", ""),
        "account_status": account.get("account_status"),
    }


def get_meta_status(config: MetaConfig, client: MetaClient | None = None, *, verify: bool = False) -> dict[str, Any]:
    configured = bool(config.access_token and config.ad_account_id)
    result: dict[str, Any] = {
        "configured": configured,
        "api_version": config.api_version,
        "test_mode": config.test_mode,
        "account_id": config.ad_account_id,
        "page_configured": bool(config.page_id),
        "page_read_token_configured": bool(config.page_access_token),
        "template_codes": sorted(config.adset_template_map),
        "default_template_enabled": bool(config.allow_default_template and config.default_adset_template_id),
    }
    if verify:
        config.validate()
        api = client or MetaClient(config)
        account = api.get(
            config.ad_account_id,
            fields="id,name,account_status,currency,timezone_name",
        )
        result["account"] = _safe_account(account, config)
        result["connected"] = True
    return result


def _normalize_permalink(value: str) -> str:
    parsed = urlparse(value.strip())
    host = parsed.netloc.lower().removeprefix("www.").removeprefix("m.")
    path = parsed.path.rstrip("/")
    return f"{host}{path}".lower()


def story_id_from_link(link: str, page_id: str) -> str | None:
    parsed = urlparse(link)
    path_parts = [part for part in parsed.path.split("/") if part]
    query = parse_qs(parsed.query)
    story_fbid = (query.get("story_fbid") or query.get("fbid") or [""])[-1]
    query_page_id = (query.get("id") or [""])[-1]
    if story_fbid.isdigit() and query_page_id.isdigit():
        return f"{query_page_id}_{story_fbid}"
    for part in reversed(path_parts):
        if "_" in part:
            left, _, right = part.partition("_")
            if left.isdigit() and right.isdigit():
                return f"{left}_{right}"
    if page_id:
        for marker in ("posts", "photos"):
            if marker in path_parts:
                index = path_parts.index(marker)
                if index + 1 < len(path_parts):
                    post_reference = path_parts[index + 1]
                    if post_reference.isdigit():
                        return f"{page_id}_{post_reference}"
                    if (
                        post_reference.startswith("pfbid")
                        and post_reference.isalnum()
                        and len(post_reference) <= 200
                    ):
                        return post_reference
    return None


_direct_story_id = story_id_from_link


class _EmbedPostLinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "a":
            return
        href = next((value for key, value in attrs if key.lower() == "href"), None)
        if href:
            self.links.append(href)


class _FacebookCanonicalLinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {key.lower(): value for key, value in attrs if value is not None}
        if tag.lower() == "link" and "canonical" in str(values.get("rel") or "").lower().split():
            self.links.append(str(values.get("href") or ""))
        if tag.lower() == "meta" and str(values.get("property") or "").lower() == "og:url":
            self.links.append(str(values.get("content") or ""))


def _is_facebook_host(host: str) -> bool:
    normalized = host.lower().rstrip(".")
    return normalized == "facebook.com" or normalized.endswith(".facebook.com")


def _is_facebook_share_reel_link(link: str) -> bool:
    parsed = urlparse(link)
    return (
        parsed.scheme.lower() == "https"
        and _is_facebook_host(parsed.hostname or "")
        and re.fullmatch(r"/share/r/[A-Za-z0-9_-]+/?", parsed.path) is not None
    )


@lru_cache(maxsize=512)
def _resolve_facebook_share_link(link: str) -> str | None:
    if not _is_facebook_share_reel_link(link):
        return None
    request = Request(
        link,
        headers={
            "Accept": "text/html",
            "User-Agent": (
                "Mozilla/5.0 (Windows NT; Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 Chrome/128.0 Safari/537.36"
            ),
        },
    )
    try:
        with urlopen(request, timeout=8) as response:
            final_url = str(response.geturl() or "").strip()
            raw_html = response.read(1_000_001)
    except (HTTPError, URLError, TimeoutError, OSError):
        return None
    if len(raw_html) > 1_000_000:
        return None

    candidates = [final_url]
    try:
        parser = _FacebookCanonicalLinkParser()
        parser.feed(raw_html.decode("utf-8"))
        candidates.extend(parser.links)
    except (UnicodeDecodeError, ValueError):
        pass
    source = _normalize_permalink(link)
    for candidate in candidates:
        parsed = urlparse(candidate)
        if (
            parsed.scheme.lower() == "https"
            and _is_facebook_host(parsed.hostname or "")
            and _normalize_permalink(candidate) != source
            and re.fullmatch(r"/reel/[A-Za-z0-9._-]+/?", parsed.path, re.IGNORECASE) is not None
        ):
            return parsed._replace(query="", fragment="").geturl()
    return None


def _story_id_from_embed_html(html: str, page_id: str) -> str | None:
    parser = _EmbedPostLinkParser()
    parser.feed(html)
    for href in parser.links:
        parsed = urlparse(href)
        if not _is_facebook_host(parsed.hostname or ""):
            continue
        match = re.search(r"/posts/(\d+)(?:/|$)", parsed.path)
        if match:
            return f"{page_id}_{match.group(1)}"
    return None


@lru_cache(maxsize=512)
def _resolve_pfbid_via_embed(link: str, page_id: str) -> str | None:
    parsed = urlparse(link)
    opaque_reference = story_id_from_link(link, page_id)
    if (
        parsed.scheme.lower() != "https"
        or not _is_facebook_host(parsed.hostname or "")
        or not page_id
        or not opaque_reference
        or not opaque_reference.startswith("pfbid")
    ):
        return None
    canonical_link = parsed._replace(query="", fragment="").geturl()
    embed_url = "https://www.facebook.com/plugins/post.php?" + urlencode(
        {"href": canonical_link, "show_text": "true", "width": "500"}
    )
    request = Request(
        embed_url,
        headers={
            "Accept": "text/html",
            "User-Agent": (
                "Mozilla/5.0 (Windows NT; Windows NT 10.0; en-US) "
                "WindowsPowerShell/5.1.26100.7019"
            ),
        },
    )
    try:
        with urlopen(request, timeout=8) as response:
            final_host = urlparse(response.geturl()).hostname or ""
            if not _is_facebook_host(final_host):
                return None
            raw_html = response.read(1_000_001)
    except (HTTPError, URLError, TimeoutError, OSError):
        return None
    if len(raw_html) > 1_000_000:
        return None
    try:
        html = raw_html.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return _story_id_from_embed_html(html, page_id)


def _read_objects_by_ids(
    client: MetaClient,
    object_ids: list[str],
    *,
    fields: str,
) -> dict[str, dict[str, Any]]:
    if not object_ids:
        return {}
    try:
        response = client.get("", ids=",".join(object_ids), fields=fields)
    except MetaApiError:
        if len(object_ids) == 1:
            return {}
        midpoint = len(object_ids) // 2
        return {
            **_read_objects_by_ids(client, object_ids[:midpoint], fields=fields),
            **_read_objects_by_ids(client, object_ids[midpoint:], fields=fields),
        }
    return {
        object_id: item
        for object_id, item in response.items()
        if object_id in object_ids and isinstance(item, dict) and not item.get("error")
    }


def _clean_page_hints(
    links: list[str],
    page_hints: dict[str, str] | None,
    default_page_id: str,
) -> dict[str, str]:
    raw_hints = page_hints if isinstance(page_hints, dict) else {}
    cleaned: dict[str, str] = {}
    for link in links:
        page_id = str(raw_hints.get(link) or default_page_id or "").strip()
        if not page_id:
            raise MetaValidationError(f"Chưa xác định được Page cho bài viết: {link}")
        if len(page_id) > 128 or not re.fullmatch(r"[A-Za-z0-9._-]+", page_id):
            raise MetaValidationError(f"Page ID không hợp lệ cho bài viết {link}.")
        cleaned[link] = page_id
    return cleaned


def page_hints_from_link_metadata(
    raw_metadata: Any,
    links: list[str] | None = None,
) -> dict[str, str]:
    if not isinstance(raw_metadata, dict):
        return {}
    allowed = set(links or raw_metadata.keys())
    return {
        str(link): str(entry.get("page_id") or "").strip()
        for link, entry in raw_metadata.items()
        if link in allowed
        and isinstance(entry, dict)
        and str(entry.get("page_id") or "").strip()
    }


def _page_names_from_link_metadata(
    raw_metadata: Any,
    links: list[str],
) -> dict[str, str]:
    if not isinstance(raw_metadata, dict):
        return {}
    return {
        link: str((raw_metadata.get(link) or {}).get("page_name") or "").strip()[:200]
        for link in links
        if isinstance(raw_metadata.get(link), dict)
        and str((raw_metadata.get(link) or {}).get("page_name") or "").strip()
    }


def _validate_story_page(link: str, story_id: str, expected_page_id: str) -> str:
    clean_story_id = str(story_id or "").strip()
    if "_" not in clean_story_id:
        return clean_story_id
    actual_page_id = clean_story_id.split("_", 1)[0]
    if actual_page_id != expected_page_id:
        raise MetaValidationError(
            f"Bài viết {link} được ghi nhận thuộc Page {expected_page_id} nhưng Meta trả về story ID "
            f"của Page {actual_page_id}. Hãy chọn lại đúng bài/Page trước khi gửi duyệt."
        )
    return clean_story_id


def _resolve_posts_for_page(
    links: list[str],
    page_id: str,
    config: MetaConfig,
    client: MetaClient,
) -> dict[str, str]:
    resolved: dict[str, str] = {}
    opaque_references: dict[str, str] = {}
    unresolved: list[str] = []
    lookup_links = {link: link for link in links}
    share_links = [link for link in links if _is_facebook_share_reel_link(link)]
    if share_links:
        with ThreadPoolExecutor(max_workers=min(8, len(share_links))) as executor:
            expanded_links = executor.map(_resolve_facebook_share_link, share_links)
            for link, expanded in zip(share_links, expanded_links):
                if expanded:
                    lookup_links[link] = expanded

    for link in links:
        lookup_link = lookup_links[link]
        direct = _direct_story_id(lookup_link, page_id)
        if direct and direct.startswith("pfbid"):
            opaque_references[link] = direct
        elif direct:
            resolved[link] = _validate_story_page(link, direct, page_id)
        else:
            unresolved.append(link)
    if not unresolved and not opaque_references:
        return resolved

    page_client = get_page_client(config, client, page_id=page_id)
    if opaque_references:
        opaque_objects = _read_objects_by_ids(
            page_client,
            list(dict.fromkeys(opaque_references.values())),
            fields="id,permalink_url",
        )
        embed_links: list[str] = []
        for link, reference in opaque_references.items():
            story_id = str((opaque_objects.get(reference) or {}).get("id") or "")
            if story_id:
                resolved[link] = _validate_story_page(link, story_id, page_id)
            else:
                embed_links.append(link)
        if embed_links:
            with ThreadPoolExecutor(max_workers=min(8, len(embed_links))) as executor:
                embed_results = executor.map(
                    lambda item: _resolve_pfbid_via_embed(lookup_links[item], page_id),
                    embed_links,
                )
                for link, story_id in zip(embed_links, embed_results):
                    if story_id:
                        resolved[link] = _validate_story_page(link, story_id, page_id)
                    else:
                        unresolved.append(link)
    if not unresolved:
        return resolved

    target_links = {_normalize_permalink(lookup_links[link]): link for link in unresolved}
    path = f"{page_id}/published_posts"
    params: dict[str, Any] = {"fields": "id,permalink_url", "limit": 100}
    for _ in range(20):
        page = page_client.get(path, **params)
        for post in page.get("data", []):
            permalink = post.get("permalink_url")
            story_id = post.get("id")
            if permalink and story_id:
                original = target_links.get(_normalize_permalink(permalink))
                if original:
                    resolved[original] = _validate_story_page(original, str(story_id), page_id)
        if all(link in resolved for link in links):
            break
        next_url = (page.get("paging") or {}).get("next")
        if not next_url:
            break
        parsed = urlparse(next_url)
        path = parsed.path.split(f"/{config.api_version}/", 1)[-1]
        params = {key: values[-1] for key, values in parse_qs(parsed.query).items() if values}

    unresolved_video_links = [
        link
        for link in unresolved
        if link not in resolved
        and re.search(r"/(?:reel|videos?)/", urlparse(lookup_links[link]).path, re.IGNORECASE)
    ]
    if unresolved_video_links:
        video_targets = {
            _normalize_permalink(lookup_links[link]): link
            for link in unresolved_video_links
        }
        path = f"{page_id}/videos"
        params = {"fields": "id,post_id,permalink_url", "limit": 100}
        try:
            for _ in range(20):
                page = page_client.get(path, **params)
                for video in page.get("data", []):
                    permalink = str(video.get("permalink_url") or "").strip()
                    original = video_targets.get(_normalize_permalink(permalink)) if permalink else None
                    if not original:
                        continue
                    story_id = str(video.get("post_id") or "").strip()
                    if story_id.isdigit():
                        story_id = f"{page_id}_{story_id}"
                    if not story_id:
                        raw_id = str(video.get("id") or "").strip()
                        story_id = raw_id if "_" in raw_id else ""
                    if story_id:
                        resolved[original] = _validate_story_page(original, story_id, page_id)
                if all(link in resolved for link in unresolved_video_links):
                    break
                next_url = (page.get("paging") or {}).get("next")
                if not next_url:
                    break
                parsed = urlparse(next_url)
                path = parsed.path.split(f"/{config.api_version}/", 1)[-1]
                params = {key: values[-1] for key, values in parse_qs(parsed.query).items() if values}
        except MetaApiError:
            pass
    return resolved


def resolve_existing_posts(
    links: list[str],
    config: MetaConfig,
    client: MetaClient,
    *,
    page_hints: dict[str, str] | None = None,
    strict: bool = True,
) -> dict[str, str]:
    page_for_link = _clean_page_hints(links, page_hints, config.page_id)
    grouped_links: dict[str, list[str]] = {}
    for link in links:
        grouped_links.setdefault(page_for_link[link], []).append(link)

    resolved: dict[str, str] = {}
    for page_id, page_links in grouped_links.items():
        resolved.update(_resolve_posts_for_page(page_links, page_id, config, client))

    missing = [link for link in links if link not in resolved]
    if missing and strict:
        share_guidance = ""
        if any(_is_facebook_share_reel_link(link) for link in missing):
            share_guidance = (
                " Link /share/r là link chia sẻ Reel và Facebook chưa trả permalink chuẩn. "
                "Hãy mở Reel rồi sao chép URL dạng facebook.com/reel/<ID>."
            )
        raise MetaValidationError(
            "Không tìm thấy bài viết qua Meta API: "
            + ", ".join(missing[:3])
            + (f" (và {len(missing) - 3} link khác)" if len(missing) > 3 else "")
            + share_guidance
        )
    return resolved


def get_meta_connection_assets(config: MetaConfig, client: MetaClient | None = None) -> dict[str, Any]:
    """Read-only inventory. Page access does not imply an account/Page pairing."""
    if not config.access_token:
        raise MetaValidationError("Chưa có token. Hãy mở Kết nối Meta để nhập token System User.")
    api = client or MetaClient(config)
    result = {"account_id": config.ad_account_id, "default_page_id": config.page_id,
              "accounts": [], "pages": [], "warnings": []}
    def _fetch_edge(key: str, path: str, fields: str) -> None:
        cursor = None
        seen = set()
        for _ in range(100):
            params = {"fields": fields, "limit": 100}
            if cursor:
                params["after"] = cursor
            response = api.get(path, **params)
            for item in response.get("data", []):
                asset_id = str(item.get("id") or "")
                if not asset_id or any(row["id"] == asset_id for row in result[key]):
                    continue
                if key == "accounts":
                    biz = item.get("business") if isinstance(item.get("business"), dict) else {}
                    row = _safe_account(item, config)
                    row["is_current"] = asset_id == config.ad_account_id
                    row["business_id"] = str(biz.get("id") or "")
                    row["business_name"] = str(biz.get("name") or "")
                    px_rows = (item.get("adspixels") or {}).get("data") if isinstance(item.get("adspixels"), dict) else []
                    row["pixels"] = [
                        {
                            "id": str(px.get("id") or ""),
                            "name": str(px.get("name") or px.get("id") or ""),
                            "account_id": asset_id,
                            "account_name": row.get("name") or asset_id,
                        }
                        for px in (px_rows or [])
                        if isinstance(px, dict) and str(px.get("id") or "").strip()
                    ]
                else:
                    biz = item.get("business") if isinstance(item.get("business"), dict) else {}
                    row = {
                        "id": asset_id,
                        "name": str(item.get("name") or ""),
                        "has_token": bool(item.get("access_token")),
                        "tasks": [str(task) for task in item.get("tasks", [])],
                        "is_default": asset_id == config.page_id,
                        "business_id": str(biz.get("id") or ""),
                        "business_name": str(biz.get("name") or ""),
                        "followers_count": int(item.get("followers_count") or 0),
                    }
                result[key].append(row)
            paging = response.get("paging") or {}
            if not paging.get("next"):
                break
            cursor = (paging.get("cursors") or {}).get("after")
            if not cursor or cursor in seen:
                result["warnings"].append(f"Danh sách {key} chưa đầy đủ: Meta không trả cursor tiếp hợp lệ.")
                break
            seen.add(cursor)
        else:
            result["warnings"].append(f"Danh sách {key} chưa đầy đủ: đã đạt giới hạn 100 trang.")

    account_fields = "id,name,account_status,currency,timezone_name,business{id,name},adspixels{id,name}"
    for key, path, fields in (
        ("accounts", "me/adaccounts", account_fields),
        ("pages", "me/accounts", "id,name,tasks,access_token,business{id,name},followers_count"),
    ):
        try:
            _fetch_edge(key, path, fields)
        except MetaApiError as exc:
            # Tokens without `business_management` fail `me/adaccounts` (#100) even when
            # System User ad accounts are directly assigned or configured.
            if key == "accounts":
                try:
                    _fetch_edge("accounts", "me/assigned_ad_accounts", account_fields)
                except MetaApiError:
                    pass
                if config.ad_account_id and not any(r["id"] == config.ad_account_id for r in result["accounts"]):
                    try:
                        direct = api.get(config.ad_account_id, fields=account_fields)
                        if str(direct.get("id") or ""):
                            row = _safe_account(direct, config)
                            row["is_current"] = True
                            result["accounts"].append(row)
                    except MetaApiError:
                        pass
                if result["accounts"]:
                    continue
            result["warnings"].append(f"Không đọc đầy đủ {key}: {exc}")
    return result


def get_meta_pages(
    config: MetaConfig,
    client: MetaClient | None = None,
) -> dict[str, Any]:
    """Return all Facebook Pages managed by the System User token."""
    from ads_core.project_router import fetch_all_managed_pages

    config.validate()
    api = client or MetaClient(config)
    page_items = fetch_all_managed_pages(
        api,
        fields="id,name,tasks,access_token,picture{url}",
        limit_per_page=100,
    )
    pages = []
    for item in page_items:
        page_id = str(item.get("id") or "").strip()
        name = str(item.get("name") or "").strip()
        access_token = str(item.get("access_token") or "").strip()
        if not page_id or not name:
            continue
        picture = ((item.get("picture") or {}).get("data") or {}).get("url") or ""
        pages.append({
            "id": page_id,
            "name": name,
            "has_token": bool(access_token),
            "picture_url": picture,
            "is_default": page_id == config.page_id,
        })
    pages.sort(key=lambda item: (not item["is_default"], item["name"].casefold()))
    return {"account_id": config.ad_account_id, "default_page_id": config.page_id, "pages": pages}


def validate_runtime_meta_token_for_profile(
    config: MetaConfig,
    access_token: str,
    client: MetaClient | None = None,
) -> dict[str, Any]:
    """Validate a candidate token for any BM, auto-discovering its own Pages, Ad Accounts & owning BM."""
    token = str(access_token or "").strip()
    if not token:
        raise MetaValidationError("Hãy dán Access Token trước khi lưu.")
    candidate = replace(config, access_token=token, page_access_token="", ad_account_id="", page_id="")
    api = client or MetaClient(candidate)
    identity = api.get("me", fields="id,name")
    assets = get_meta_connection_assets(candidate, client=api)
    accounts = list(assets.get("accounts") or [])
    pages = list(assets.get("pages") or [])
    if not accounts and not pages:
        raise MetaValidationError("Token hợp lệ nhưng chưa thấy Page hoặc TKQC nào được cấp quyền.")

    active_acc = next((a for a in accounts if a.get("account_status") == 1), accounts[0] if accounts else {})
    active_page = next((p for p in pages if "MANAGE" in (p.get("tasks") or [])), pages[0] if pages else {})
    bm_id = str(active_page.get("business_id") or active_acc.get("business_id") or "")
    bm_name = str(active_page.get("business_name") or active_acc.get("business_name") or "")
    return {
        "identity": {"id": str(identity.get("id") or ""), "name": str(identity.get("name") or "")},
        "bm_id": bm_id,
        "bm_name": bm_name,
        "account": active_acc,
        "accounts": accounts,
        "account_count": len(accounts),
        "default_page_id": str(active_page.get("id") or ""),
        "pages": pages,
    }


def validate_runtime_meta_access_token(
    config: MetaConfig,
    access_token: str,
    client: MetaClient | None = None,
) -> dict[str, Any]:
    """Validate a candidate System User token using GET calls and return only safe fields."""
    candidate = replace(config, access_token=str(access_token or "").strip(), page_access_token="")
    candidate.validate()
    api = client or MetaClient(candidate)
    identity = api.get("me", fields="id,name")
    account = api.get(
        candidate.ad_account_id,
        fields="id,name,account_status,currency,timezone_name",
    )
    page_result = get_meta_pages(candidate, client=api)
    readable_pages = [page for page in page_result["pages"] if page.get("has_token")]
    if not readable_pages:
        raise MetaValidationError(
            "Token hợp lệ nhưng chưa nhìn thấy Page nào có Page Access Token. Hãy cấp quyền Page cho System User."
        )
    if candidate.page_id and not any(page["id"] == candidate.page_id for page in readable_pages):
        raise MetaValidationError(
            f"Token chưa đọc được Page mặc định {candidate.page_id}. Hãy cấp quyền Page rồi thử lại."
        )
    return {
        "identity": {"id": str(identity.get("id") or ""), "name": str(identity.get("name") or "")},
        "account": _safe_account(account, candidate),
        "default_page_id": candidate.page_id,
        "pages": readable_pages,
    }


def get_page_client(config: MetaConfig, client: MetaClient, page_id: str | None = None) -> MetaClient:
    from ads_core.project_router import fetch_all_managed_pages

    target_page_id = str(page_id or config.page_id or "").strip()
    if not target_page_id:
        config.validate(require_page=True)
    if config.page_access_token and target_page_id == config.page_id:
        return client.with_access_token(config.page_access_token)
    page_items = fetch_all_managed_pages(
        client,
        fields="id,name,tasks,access_token",
        limit_per_page=100,
        ttl_seconds=180.0,
    )
    page_asset = next(
        (item for item in page_items if str(item.get("id") or "") == target_page_id),
        None,
    )
    if not page_asset:
        raise MetaValidationError(
            f"System User chưa được gán quyền cho Page {target_page_id}."
        )
    page_token = str(page_asset.get("access_token") or "")
    if not page_token:
        raise MetaValidationError(
            f"Meta không cấp Page Access Token cho Page {target_page_id}."
        )
    return client.with_access_token(page_token)


def get_meta_audiences(
    config: MetaConfig,
    client: MetaClient | None = None,
) -> dict[str, Any]:
    """Return safe, selectable Custom/Lookalike Audience assets for the UI."""
    config.validate()
    api = client or MetaClient(config)
    result = api.get(
        f"{config.ad_account_id}/customaudiences",
        fields=CUSTOM_AUDIENCE_FIELDS,
        limit=200,
    )
    audiences = []
    for item in result.get("data", []):
        audience_id = str(item.get("id") or "").strip()
        name = str(item.get("name") or "").strip()
        if not audience_id or not name:
            continue
        subtype = str(item.get("subtype") or "").upper()
        kind = "lookalike" if subtype == "LOOKALIKE" or item.get("lookalike_spec") else "custom"
        audiences.append(
            {
                "id": audience_id,
                "name": name,
                "kind": kind,
                "subtype": subtype,
                "description": str(item.get("description") or ""),
                "approximate_count_lower_bound": item.get("approximate_count_lower_bound"),
                "approximate_count_upper_bound": item.get("approximate_count_upper_bound"),
                "delivery_status": item.get("delivery_status"),
                "operation_status": item.get("operation_status"),
            }
        )
    audiences.sort(key=lambda item: (item["kind"], item["name"].casefold()))
    return {
        "account_id": config.ad_account_id,
        "audiences": audiences,
    }


def get_meta_pixels(
    config: MetaConfig,
    client: MetaClient | None = None,
) -> dict[str, Any]:
    """Return safe Pixel/Dataset assets connected to the selected ad account."""
    config.validate()
    api = client or MetaClient(config)
    result = api.get(
        f"{config.ad_account_id}/adspixels",
        fields=AD_PIXEL_FIELDS,
        limit=200,
    )
    pixels = []
    for item in result.get("data", []):
        pixel_id = str(item.get("id") or "").strip()
        name = str(item.get("name") or "").strip()
        if not pixel_id.isdigit() or not name:
            continue
        pixels.append(
            {
                "id": pixel_id,
                "name": name,
                "last_fired_time": item.get("last_fired_time"),
                "is_unavailable": item.get("is_unavailable") is True,
            }
        )
    pixels.sort(key=lambda item: (item["is_unavailable"], item["name"].casefold()))
    return {"account_id": config.ad_account_id, "pixels": pixels}


def get_meta_campaigns(
    config: MetaConfig,
    client: MetaClient | None = None,
) -> dict[str, Any]:
    """Return campaigns that can receive new ad sets in the selected ad account."""
    config.validate()
    api = client or MetaClient(config)
    result = api.get(
        f"{config.ad_account_id}/campaigns",
        fields="id,name,status,effective_status,objective,buying_type,updated_time",
        limit=200,
    )
    campaigns = []
    for item in result.get("data", []):
        campaign_id = str(item.get("id") or "").strip()
        name = str(item.get("name") or "").strip()
        effective_status = str(item.get("effective_status") or item.get("status") or "").upper()
        if not campaign_id or not name or effective_status not in {"ACTIVE", "PAUSED"}:
            continue
        campaigns.append(
            {
                "id": campaign_id,
                "name": name,
                "status": str(item.get("status") or ""),
                "effective_status": effective_status,
                "objective": str(item.get("objective") or ""),
                "buying_type": str(item.get("buying_type") or ""),
                "updated_time": item.get("updated_time"),
            }
        )
    campaigns.sort(key=lambda item: (item["effective_status"] != "ACTIVE", item["name"].casefold()))
    return {"account_id": config.ad_account_id, "campaigns": campaigns}


def create_page_engagement_audience(
    payload: dict[str, Any],
    config: MetaConfig,
    client: MetaClient | None = None,
) -> dict[str, Any]:
    """Create one narrowly-scoped Page engagement Custom Audience.

    The Page source is intentionally read from backend configuration rather
    than accepted from the browser. This prevents an authenticated operator
    from writing a rule for an unrelated Page or an arbitrary event rule.
    """
    config.validate(require_page=True)
    if not isinstance(payload, dict):
        raise MetaValidationError("Dữ liệu tạo tệp đối tượng không hợp lệ.")

    name = str(payload.get("name") or "").strip()
    description = str(payload.get("description") or "").strip()
    event = str(payload.get("event") or "").strip()
    try:
        retention_days = int(payload.get("retention_days", 365))
    except (TypeError, ValueError) as exc:
        raise MetaValidationError("Số ngày lưu tệp đối tượng không hợp lệ.") from exc

    if not name or len(name) > 120:
        raise MetaValidationError("Tên tệp Meta phải có từ 1 đến 120 ký tự.")
    if len(description) > 1000:
        raise MetaValidationError("Mô tả tệp Meta không được dài quá 1000 ký tự.")
    if event not in PAGE_ENGAGEMENT_EVENTS:
        raise MetaValidationError("Loại tương tác Page chưa được tool hỗ trợ.")
    if retention_days < 1 or retention_days > 365:
        raise MetaValidationError("Thời gian lưu tệp Page phải từ 1 đến 365 ngày.")
    if payload.get("terms_accepted") is not True:
        raise MetaValidationError(
            "Cần xác nhận quyền sử dụng dữ liệu và Điều khoản Custom Audience của Meta."
        )

    rule = {
        "inclusions": {
            "operator": "or",
            "rules": [
                {
                    "event_sources": [{"id": config.page_id, "type": "page"}],
                    "retention_seconds": retention_days * 24 * 60 * 60,
                    "filter": {
                        "operator": "and",
                        "filters": [{"field": "event", "operator": "eq", "value": event}],
                    },
                }
            ],
        }
    }
    result = (client or MetaClient(config)).post(
        f"{config.ad_account_id}/customaudiences",
        name=name,
        description=description,
        subtype="ENGAGEMENT",
        rule=rule,
        prefilling=True,
    )
    audience_id = str(result.get("id") or "").strip()
    if not audience_id.isdigit():
        raise MetaApiError("Meta không trả về ID hợp lệ cho tệp đối tượng vừa tạo.")
    return {
        "id": audience_id,
        "name": name,
        "kind": "custom",
        "subtype": "ENGAGEMENT",
        "description": description,
        "source": "page",
        "event": event,
        "event_name": PAGE_ENGAGEMENT_EVENTS[event],
        "retention_days": retention_days,
    }


def create_website_custom_audience(
    payload: dict[str, Any],
    config: MetaConfig,
    client: MetaClient | None = None,
) -> dict[str, Any]:
    """Create a Pixel-backed Website Custom Audience from explicit UI fields."""
    config.validate()
    if not isinstance(payload, dict):
        raise MetaValidationError("Dữ liệu tạo tệp đối tượng không hợp lệ.")
    name = str(payload.get("name") or "").strip()
    description = str(payload.get("description") or "").strip()
    pixel_id = str(payload.get("pixel_id") or "").strip()
    event = str(payload.get("event") or "PageView").strip()
    try:
        retention_days = int(payload.get("retention_days", 180))
    except (TypeError, ValueError) as exc:
        raise MetaValidationError("Số ngày lưu tệp đối tượng không hợp lệ.") from exc
    if not name or len(name) > 120:
        raise MetaValidationError("Tên tệp Meta phải có từ 1 đến 120 ký tự.")
    if len(description) > 1000:
        raise MetaValidationError("Mô tả tệp Meta không được dài quá 1000 ký tự.")
    if not pixel_id.isdigit():
        raise MetaValidationError("Hãy chọn Pixel/Dataset hợp lệ từ Meta.")
    if event not in WEBSITE_AUDIENCE_EVENTS:
        raise MetaValidationError("Sự kiện website chưa được tool hỗ trợ.")
    if retention_days < 1 or retention_days > 180:
        raise MetaValidationError("Thời gian lưu tệp website phải từ 1 đến 180 ngày.")
    if payload.get("terms_accepted") is not True:
        raise MetaValidationError(
            "Cần xác nhận quyền sử dụng dữ liệu và Điều khoản Custom Audience của Meta."
        )

    api = client or MetaClient(config)
    connected_pixels = get_meta_pixels(config, api)["pixels"]
    pixel = next(
        (item for item in connected_pixels if item["id"] == pixel_id and not item["is_unavailable"]),
        None,
    )
    if not pixel:
        raise MetaValidationError(
            "Pixel/Dataset đã chọn không còn khả dụng trong tài khoản quảng cáo này."
        )
    rule = {
        "inclusions": {
            "operator": "or",
            "rules": [
                {
                    "event_sources": [{"id": pixel_id, "type": "pixel"}],
                    "retention_seconds": retention_days * 24 * 60 * 60,
                    "filter": {
                        "operator": "and",
                        "filters": [{"field": "event", "operator": "eq", "value": event}],
                    },
                }
            ],
        }
    }
    result = api.post(
        f"{config.ad_account_id}/customaudiences",
        name=name,
        description=description,
        subtype="WEBSITE",
        rule=rule,
        prefilling=True,
    )
    audience_id = str(result.get("id") or "").strip()
    if not audience_id.isdigit():
        raise MetaApiError("Meta không trả về ID hợp lệ cho tệp đối tượng vừa tạo.")
    return {
        "id": audience_id,
        "name": name,
        "kind": "custom",
        "subtype": "WEBSITE",
        "description": description,
        "source": "website",
        "pixel_id": pixel_id,
        "pixel_name": pixel["name"],
        "event": event,
        "event_name": WEBSITE_AUDIENCE_EVENTS[event],
        "retention_days": retention_days,
    }


def _minor_amount(value: Any, currency: str) -> int:
    try:
        amount = Decimal(str(value).replace(",", "."))
    except InvalidOperation as exc:
        raise MetaValidationError("Ngân sách phải là một số hợp lệ.") from exc
    multiplier = Decimal(1 if currency.upper() in ZERO_DECIMAL_CURRENCIES else 100)
    minor = int((amount * multiplier).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if minor <= 0:
        raise MetaValidationError("Ngân sách phải lớn hơn 0.")
    return minor


def _placement_targeting(notion_values: dict[str, Any]) -> dict[str, list[str]]:
    platform_names = {
        "facebook": "facebook",
        "instagram": "instagram",
        "messenger": "messenger",
        "audience network": "audience_network",
    }
    raw_platforms = str(notion_values.get("Nền tảng quảng cáo") or "").casefold()
    selected_platforms = [
        api_name
        for label, api_name in platform_names.items()
        if label in raw_platforms
    ]
    targeting: dict[str, list[str]] = {}
    if selected_platforms:
        targeting["publisher_platforms"] = selected_platforms

    facebook_positions = [
        value.strip()
        for value in str(notion_values.get("Vị trí Facebook") or "").split(",")
        if value.strip()
    ]
    if facebook_positions:
        targeting["facebook_positions"] = facebook_positions

    instagram_positions = [
        value.strip()
        for value in str(notion_values.get("Vị trí Instagram") or "").split(",")
        if value.strip()
    ]
    if instagram_positions:
        targeting["instagram_positions"] = instagram_positions

    messenger_positions = [
        value.strip()
        for value in str(notion_values.get("Vị trí Messenger") or "").split(",")
        if value.strip()
    ]
    if messenger_positions:
        targeting["messenger_positions"] = messenger_positions

    audience_network_positions = [
        value.strip()
        for value in str(notion_values.get("Vị trí Audience Network") or "").split(",")
        if value.strip()
    ]
    if audience_network_positions:
        targeting["audience_network_positions"] = audience_network_positions

    device = str(notion_values.get("Thiết bị") or "").casefold()
    if "di động" in device:
        targeting["device_platforms"] = ["mobile"]
    elif "máy tính" in device:
        targeting["device_platforms"] = ["desktop"]
    elif "tất cả" in device:
        targeting["device_platforms"] = ["mobile", "desktop"]
    return targeting


def _audience_id(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    candidate = raw.split(":", 1)[0].strip()
    if candidate.isdigit():
        return candidate
    match = re.search(r"\b(\d{10,20})\b", raw)
    if match:
        return match.group(1)
    return ""


def _audience_ids(value: Any) -> list[str]:
    result: list[str] = []
    for item in re.split(r"[,;\n]+", str(value or "")):
        match = re.match(r"^\s*(\d{10,20})\s*(?::|$)", item)
        audience_id = match.group(1) if match else ""
        if audience_id and audience_id not in result:
            result.append(audience_id)
    return result


def _audience_targeting(notion_values: dict[str, Any]) -> dict[str, Any]:
    audience_type = str(notion_values.get("Loại tệp đối tượng") or "").casefold()
    if "tương tự" in audience_type:
        included_id = _audience_id(notion_values.get("Đối tượng tương tự"))
    else:
        included_id = _audience_id(notion_values.get("Đối tượng tuỳ chỉnh"))

    targeting: dict[str, Any] = {}
    if included_id:
        targeting["custom_audiences"] = [{"id": included_id}]
    excluded_ids = _audience_ids(notion_values.get("Loại trừ đối tượng"))
    if excluded_ids:
        targeting["excluded_custom_audiences"] = [{"id": audience_id} for audience_id in excluded_ids]
    return targeting


def _merge_placement_targeting(
    source_targeting: dict[str, Any],
    overrides: dict[str, list[str]],
) -> dict[str, Any]:
    targeting = dict(source_targeting)
    selected_platforms = set(overrides.get("publisher_platforms") or [])
    if selected_platforms:
        position_fields = {
            "facebook": "facebook_positions",
            "instagram": "instagram_positions",
            "messenger": "messenger_positions",
            "audience_network": "audience_network_positions",
        }
        for platform, field in position_fields.items():
            if platform not in selected_platforms:
                targeting.pop(field, None)
    targeting.update(overrides)
    return targeting


def _requested_publish_status(payload: dict[str, Any], config: MetaConfig) -> str:
    publish_status = str(payload.get("publish_status") or "PAUSED").strip().upper()
    if publish_status != "PAUSED":
        raise MetaValidationError(
            "Tool chỉ được tạo tài sản Meta ở trạng thái PAUSED để người duyệt kiểm tra trong Ads Manager."
        )
    return "PAUSED"


def _require_messaging_capability(
    flows: list[dict[str, Any]],
    config: MetaConfig,
    api: MetaClient,
) -> None:
    requires_messaging = any(
        str(((flow.get("source_adset") or {}).get("create_spec") or {}).get("destination_type") or "").upper()
        == "MESSENGER"
        for flow in flows
    )
    if not requires_messaging:
        return
    debug = api.get("debug_token", input_token=config.access_token)
    scopes = {
        str(scope or "").strip()
        for scope in ((debug.get("data") or {}).get("scopes") or [])
        if scope
    }
    if "pages_messaging" not in scopes:
        raise MetaValidationError(
            "Token Meta hiện tại thiếu quyền pages_messaging nên App không thể tạo quảng cáo "
            "nhắn tin. Hãy tạo lại System User Access Token có pages_messaging rồi kiểm tra lại; "
            "tool sẽ tiếp tục lô META_PARTIAL mà không tạo trùng các ads đã thành công."
        )


def preview_meta_plan(
    payload: dict[str, Any],
    config: MetaConfig,
    client: MetaClient | None = None,
) -> dict[str, Any]:
    if payload.get("content_refs"):
        raise MetaValidationError(
            "Nguồn Notion là link bàn giao để Ads thủ tự chọn nội dung; không thể gửi qua trình biên dịch Meta."
        )
    config.validate()
    publish_status = _requested_publish_status(payload, config)
    plan = preview_plan(payload)
    destination = plan.get("plan_destination") or {}
    if destination.get("account_id") and destination["account_id"] != config.ad_account_id:
        raise MetaValidationError("TKQC trong phiếu khác TKQC cấu hình backend. Ads thủ triển khai đúng tài khoản ghi trên phiếu; không publish bằng cấu hình khác.")
    if destination.get("page_id"):
        config = replace(config, page_id=destination["page_id"], page_access_token=config.page_access_token if destination["page_id"] == config.page_id else "")
    api = client or MetaClient(config)
    account = api.get(
        config.ad_account_id,
        fields="id,name,account_status,currency,timezone_name",
    )
    if account.get("account_status") not in (None, 1):
        raise MetaValidationError(f"Tài khoản quảng cáo chưa hoạt động (status {account.get('account_status')}).")
    currency = str(account.get("currency") or "").upper()
    if not currency:
        raise MetaValidationError("Không đọc được đơn vị tiền tệ của tài khoản quảng cáo.")
    page_hints = page_hints_from_link_metadata(payload.get("link_metadata"), plan["links"])
    page_for_link = _clean_page_hints(plan["links"], page_hints, config.page_id)
    page_names = _page_names_from_link_metadata(payload.get("link_metadata"), plan["links"])
    stories = resolve_existing_posts(
        plan["links"],
        config,
        api,
        page_hints=page_hints,
    )
    try:
        compiled = compile_tool_plan(
            plan,
            currency=currency,
            template_map=config.adset_template_map,
            minor_amount=_minor_amount,
            targeting_translator=lambda values: {
                **_placement_targeting(values),
                **_audience_targeting(values),
            },
            allow_partial=True,
        )
    except MetaCompilerError as exc:
        raise MetaValidationError(str(exc)) from exc
    flows = compiled["flows"]
    planned_by_position = {flow["position"]: flow for flow in plan["flows"]}
    for flow in [*flows, *(compiled.get("blocked_flows") or [])]:
        planned_flow = planned_by_position[flow["position"]]
        flow["links"] = [
            {
                "url": link,
                "object_story_id": stories[link],
                "page_id": page_for_link[link],
                "page_name": page_names.get(link, ""),
            }
            for link in planned_flow["links"]
        ]
    existing_campaigns: dict[str, dict[str, Any]] = {}
    for campaign_id in {
        str(flow["meta_campaign_id"])
        for flow in [*flows, *(compiled.get("blocked_flows") or [])]
        if flow["campaign_mode"] == "existing" and flow.get("meta_campaign_id")
    }:
        campaign = api.get(
            campaign_id,
            fields="id,name,account_id,status,effective_status,objective,buying_type",
        )
        if str(campaign.get("id") or "") != campaign_id:
            raise MetaValidationError(f"Không đọc được chiến dịch Meta {campaign_id}.")
        account_id = str(campaign.get("account_id") or "")
        if account_id and not account_id.startswith("act_"):
            account_id = f"act_{account_id}"
        if not account_id or account_id != config.ad_account_id:
            raise MetaValidationError(f"Chiến dịch Meta {campaign_id} không thuộc tài khoản đang chọn.")
        effective_status = str(campaign.get("effective_status") or campaign.get("status") or "").upper()
        if effective_status not in {"ACTIVE", "PAUSED"}:
            raise MetaValidationError(f"Chiến dịch Meta {campaign_id} không còn sử dụng được.")
        existing_campaigns[campaign_id] = campaign
    for flow in [*flows, *(compiled.get("blocked_flows") or [])]:
        if flow["campaign_mode"] != "existing":
            continue
        campaign = existing_campaigns[str(flow["meta_campaign_id"])]
        if campaign.get("objective") and campaign["objective"] != flow["objective"]:
            raise MetaValidationError(
                f"Chiến dịch Meta {campaign.get('name') or flow['meta_campaign_id']} không cùng mục tiêu "
                f"{flow['objective']}."
            )
        campaign_effective_status = str(
            campaign.get("effective_status") or campaign.get("status") or ""
        ).upper()
        if publish_status == "ACTIVE" and campaign_effective_status != "ACTIVE":
            raise MetaValidationError(
                f"Chiến dịch Meta {campaign.get('name') or flow['meta_campaign_id']} đang tạm dừng. "
                "Để Đăng và chạy, hãy chọn chiến dịch đang ACTIVE hoặc tạo chiến dịch mới."
            )
        flow["existing_campaign"] = {
            "id": str(campaign.get("id") or flow["meta_campaign_id"]),
            "name": str(campaign.get("name") or ""),
            "status": str(campaign.get("status") or ""),
            "effective_status": str(campaign.get("effective_status") or ""),
            "objective": str(campaign.get("objective") or ""),
        }
    templates: dict[str, dict[str, Any]] = {}
    for template_id in {flow["source_adset_id"] for flow in flows}:
        try:
            template = api.get(template_id, fields=ADSET_TEMPLATE_FIELDS)
        except Exception:
            template = {}
        if not template.get("id"):
            templates[template_id] = {}
            continue
        template_account = template.get("account_id")
        if isinstance(template_account, dict):
            template_account = template_account.get("id")
        if template_account:
            normalized_template_account = str(template_account)
            if not normalized_template_account.startswith("act_"):
                normalized_template_account = f"act_{normalized_template_account}"
            if normalized_template_account != config.ad_account_id:
                raise MetaValidationError(f"Ad set mẫu {template_id} không thuộc tài khoản đang chọn.")
        if template.get("effective_status") in {"ARCHIVED", "DELETED"}:
            raise MetaValidationError(f"Ad set mẫu {template_id} không còn sử dụng được.")
        templates[template_id] = {
            "id": str(template["id"]),
            "name": template.get("name", ""),
            "effective_status": template.get("effective_status"),
            "create_spec": {
                key: template[key]
                for key in ADSET_CREATE_FIELDS
                if key in template and template[key] not in (None, "", [])
            },
        }
    try:
        compiled = bind_meta_templates(compiled, templates, allow_partial=True)
    except MetaCompilerError as exc:
        raise MetaValidationError(str(exc)) from exc
    flows = compiled["flows"]
    try:
        _require_messaging_capability(flows, config, api)
    except MetaValidationError as exc:
        capability_message = str(exc)
        capability_issue = {
            "code": "PAGES_MESSAGING_MISSING",
            "message": capability_message,
            "flow_position": None,
            "field": "pages_messaging",
        }
        compiled.setdefault("issues", []).append(capability_issue)
        compiled["status"] = "READY_WITH_HANDOFF"
        for flow in flows:
            source_spec = ((flow.get("source_adset") or {}).get("create_spec") or {})
            if str(source_spec.get("destination_type") or "").upper() != "MESSENGER":
                continue
            issue = {**capability_issue, "flow_position": flow.get("position")}
            flow["ads_publishable"] = False
            flow["handoff_issues"] = [issue]
    for flow in flows:
        flow["status"] = publish_status
        flow.setdefault("ads_publishable", True)
    blocked_flows = compiled.get("blocked_flows") or []
    for flow in blocked_flows:
        flow["status"] = publish_status
    return {
        "valid": True,
        "write_mode": "ACTIVE" if publish_status == "ACTIVE" else "PAUSED_ONLY",
        "publish_status": publish_status,
        "compiler": {
            "version": compiled["compiler_version"],
            "knowledge_version": compiled["knowledge_version"],
            "status": compiled["status"],
            "checks": compiled.get("checks") or [],
            "warnings": compiled.get("warnings") or [],
            "issues": compiled.get("issues") or [],
        },
        "account": _safe_account(account, config),
        "summary": {
            **plan["summary"],
            "campaigns_count": len({
                ("existing", flow["meta_campaign_id"])
                if flow["campaign_mode"] == "existing"
                else ("new", flow["campaign_code"])
                for flow in flows
            }),
            "adsets_count": len(flows),
            "ads_count": len(plan["items"]),
        },
        "links": [
            {
                "url": link,
                "object_story_id": stories[link],
                "page_id": page_for_link[link],
                "page_name": page_names.get(link, ""),
            }
            for link in plan["links"]
        ],
        "flows": flows,
        "blocked_flows": blocked_flows,
    }


def _ledger_key(payload: dict[str, Any], account_id: str) -> str:
    non_technical_flow_fields = {
        "id",
        "content_note",
        "ai_note",
        "operator_note",
        "handoff_status",
    }
    clean_payload = {
        **{key: value for key, value in payload.items() if key != "plan_note"},
        "flows": [
            {key: value for key, value in flow.items() if key not in non_technical_flow_fields}
            for flow in payload.get("flows", [])
        ],
    }
    source = json.dumps(
        {"account_id": account_id, "payload": clean_payload},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def _read_ledger(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"version": 1, "operations": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"version": 1, "operations": {}}
    if data.get("version") != 1 or not isinstance(data.get("operations"), dict):
        return {"version": 1, "operations": {}}
    return data


def _write_ledger(path: Path, ledger: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(ledger, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def _today_name(name: str) -> str:
    return f"{name} · {datetime.now().strftime('%Y-%m-%d')}"


def _page_prefixed_ad_name(base_name: str, link: dict[str, Any]) -> str:
    page_label = str(link.get("page_name") or link.get("page_id") or "Page chưa rõ").strip()
    page_label = " ".join(page_label.split()).replace("[", "(").replace("]", ")")
    return f"[{page_label}] {base_name}"[:255]


def _sanitize_adset_create_params(params: dict[str, Any]) -> dict[str, Any]:
    """Final safety pass before creating an ad set on Meta.

    Some proven Meta templates can carry delivery/bidding fields that are valid
    for the source ad set but invalid once Planner switches the new ad set to
    automatic highest-volume bidding. Keep this close to the POST call so old
    review snapshots or cached template specs cannot leak an invalid setting.
    """
    if str(params.get("bid_strategy") or "").upper() == "LOWEST_COST_WITHOUT_CAP":
        params.pop("bid_amount", None)
        params.pop("pacing_type", None)
    return params


def _translate_meta_error(message: str) -> str:
    normalized = str(message or "").strip()
    if not normalized:
        return "Meta không trả về chi tiết lỗi."
    lowered = normalized.casefold()
    translations = (
        (
            "the ad's creative is incompatible with the objective of the campaign that the ad belongs to",
            "Creative của quảng cáo không tương thích với mục tiêu chiến dịch. "
            "Tool sẽ tạo lại creative riêng cho flow này ở lần thử tiếp theo.",
        ),
        (
            "application does not have the capability to make this api call",
            "App Meta gắn với token chưa có khả năng tạo quảng cáo nhắn tin. "
            "Hãy cấp pages_messaging cho System User Access Token rồi thử lại lô META_PARTIAL.",
        ),
        (
            "accelerated delivery is not available with automatic bidding",
            "Meta không cho dùng phân phối tăng tốc khi chiến lược giá thầu là tự động. "
            "Tool sẽ bỏ cấu hình phân phối tăng tốc từ nhóm quảng cáo mẫu; hãy bấm Đưa ads lỗi về Planner rồi đăng lại.",
        ),
        (
            "please change to manual bidding before selecting accelerated delivery",
            "Muốn dùng phân phối tăng tốc thì phải chuyển sang giá thầu thủ công, nhưng Planner hiện ưu tiên giá thầu tự động mức cao nhất.",
        ),
    )
    translated = [
        vietnamese
        for english, vietnamese in translations
        if english in lowered
    ]
    if translated:
        return " ".join(translated)
    return normalized


def _creative_failure_requires_refresh(error: Any) -> bool:
    if not isinstance(error, dict):
        return False
    try:
        subcode = int(error.get("subcode") or 0)
    except (TypeError, ValueError):
        subcode = 0
    message = str(error.get("message") or "").casefold()
    return subcode == 1487891 or "creative is incompatible" in message


def _creative_create_params(flow: dict[str, Any], story_id: str, flow_key: str) -> dict[str, Any]:
    params: dict[str, Any] = {
        "name": f"Planner existing post · {story_id} · flow {flow_key}",
        "object_story_id": story_id,
    }
    source_spec = (flow.get("source_adset") or {}).get("create_spec") or {}
    if (
        str(source_spec.get("destination_type") or "").upper() == "MESSENGER"
        or str(flow.get("adset_code") or "").startswith("ENG_MESSAGE_")
    ):
        params["call_to_action_type"] = "MESSAGE_PAGE"
    return params


def _safe_meta_failure(
    exc: Exception,
    *,
    stage: str,
    flow: dict[str, Any],
    link: dict[str, Any] | None = None,
) -> dict[str, Any]:
    message = str(exc or "Meta không trả về chi tiết lỗi.").strip()[:1000]
    message = re.sub(r"(?i)(access[_ -]?token|bearer)\s*[=:]?\s*\S+", r"\1=[đã ẩn]", message)
    message = _translate_meta_error(message)
    failure = {
        "stage": stage,
        "message": message or "Meta không trả về chi tiết lỗi.",
        "flow_position": flow.get("position"),
        "campaign_name": flow.get("campaign_name"),
        "adset_name": flow.get("adset_name"),
        "link": (link or {}).get("url"),
        "object_story_id": (link or {}).get("object_story_id"),
    }
    if isinstance(exc, MetaApiError):
        failure["code"] = exc.category or "META_API_ERROR"
        failure["meta_code"] = exc.code
        failure["subcode"] = exc.subcode
        failure["retryable"] = bool(exc.retryable)
        failure["user_action"] = str(exc.user_action or "").strip()
    return failure


def _published_object_counts(objects: dict[str, Any]) -> dict[str, int]:
    campaigns: set[str] = set()
    adsets: set[str] = set()
    creatives: set[str] = set()
    ads: set[str] = set()
    for flow in objects.values():
        campaign_id = str(flow.get("campaign_id") or "")
        adset_id = str(flow.get("adset_id") or "")
        if campaign_id:
            campaigns.add(campaign_id)
        if adset_id:
            adsets.add(adset_id)
        for ad_state in (flow.get("ads") or {}).values():
            creative_id = str(ad_state.get("creative_id") or "")
            ad_id = str(ad_state.get("ad_id") or "")
            if creative_id:
                creatives.add(creative_id)
            if ad_id:
                ads.add(ad_id)
    return {
        "campaigns": len(campaigns),
        "adsets": len(adsets),
        "creatives": len(creatives),
        "ads": len(ads),
    }


def create_paused_meta_drafts(
    payload: dict[str, Any],
    config: MetaConfig,
    client: MetaClient | None = None,
    ledger_path: Path = DEFAULT_META_LEDGER_PATH,
    *,
    auto_generate_msg_scripts: bool | None = None,
) -> dict[str, Any]:
    publish_status = _requested_publish_status(payload, config)
    api = client or MetaClient(config)
    should_auto_script = (client is None) if auto_generate_msg_scripts is None else bool(auto_generate_msg_scripts)
    if bool(payload.get("auto_generate_msg_scripts")):
        should_auto_script = True
    operation_key = _ledger_key(payload, config.ad_account_id)
    ad_name = str(payload.get("ad_name") or "").strip()
    with _META_LEDGER_LOCK:
        ledger = _read_ledger(Path(ledger_path))
        existing_operation = ledger["operations"].get(operation_key)
        if existing_operation and existing_operation.get("status") == "completed":
            existing_flows = existing_operation.get("flows", {})
            existing_ads = sum(
                1
                for flow in existing_flows.values()
                for ad_state in flow.get("ads", {}).values()
                if ad_state.get("ad_id")
            )
            return {
                "operation_key": operation_key,
                "status": "skipped",
                "reason": "Kế hoạch này đã được tạo trên Meta trước đó.",
                "created": 0,
                "skipped": existing_ads,
                "failed": 0,
                "write_mode": "ACTIVE" if publish_status == "ACTIVE" else "PAUSED_ONLY",
                "object_counts": _published_object_counts(existing_flows),
                "objects": existing_flows,
            }
        preview = preview_meta_plan(payload, config, api)
        operation = ledger["operations"].setdefault(
            operation_key,
            {
                "created_at": datetime.now().isoformat(timespec="seconds"),
                "account_id": config.ad_account_id,
                "status": "in_progress",
                "campaigns": {},
                "flows": {},
            },
        )
        failures: list[dict[str, Any]] = []
        created_ads = 0
        skipped_ads = 0
        publish_flows = [*preview.get("flows", []), *preview.get("blocked_flows", [])]
        for flow in publish_flows:
            flow_key = str(flow["position"])
            state = operation["flows"].setdefault(flow_key, {"ads": {}})
            state.update(
                {
                    "campaign_name": flow["campaign_name"],
                    "adset_name": flow["adset_name"],
                }
            )
            campaigns = operation.setdefault("campaigns", {})
            campaign_key = (
                f"existing:{flow['meta_campaign_id']}"
                if flow["campaign_mode"] == "existing"
                else f"new:{flow['campaign_code']}"
            )
            campaign_state = campaigns.setdefault(campaign_key, {})
            flow_issues = list(flow.get("issues") or flow.get("handoff_issues") or [])
            publish_level = str(flow.get("publish_level") or "full")
            if not flow.get("objective"):
                for link in flow.get("links") or []:
                    issue = flow_issues[0] if flow_issues else {}
                    failure = {
                        "stage": "compiler",
                        "message": issue.get("message") or "Không xác định được objective Meta để tạo campaign.",
                        "code": issue.get("code") or "CAMPAIGN_OBJECTIVE_MISSING",
                        "flow_position": flow.get("position"),
                        "campaign_name": flow.get("campaign_name"),
                        "adset_name": flow.get("adset_name"),
                        "link": link.get("url"),
                        "object_story_id": link.get("object_story_id"),
                    }
                    failures.append(failure)
                state["handoff_required"] = True
                state["handoff_issues"] = flow_issues
                _write_ledger(Path(ledger_path), ledger)
                continue
            try:
                if not campaign_state.get("campaign_id"):
                    if flow["campaign_mode"] == "existing":
                        campaign_state["campaign_id"] = str(flow["meta_campaign_id"])
                        campaign_state["reused"] = True
                    else:
                        campaign_params = {
                            "name": _today_name(flow["campaign_name"]),
                            "objective": flow["objective"],
                            "status": flow["status"],
                            "special_ad_categories": [],
                            "is_adset_budget_sharing_enabled": False,
                        }
                        if flow.get("budget_level") == "Campaign":
                            campaign_params[flow["budget_field"]] = flow["budget_minor"]
                        campaign = api.post(
                            f"{config.ad_account_id}/campaigns",
                            **campaign_params,
                        )
                        campaign_state["campaign_id"] = str(campaign["id"])
                        campaign_state["reused"] = False
                    _write_ledger(Path(ledger_path), ledger)
                state["campaign_id"] = campaign_state["campaign_id"]
                if publish_level == "campaign":
                    state["handoff_required"] = True
                    state["handoff_issues"] = flow_issues
                    for link in flow.get("links") or []:
                        issue = flow_issues[0] if flow_issues else {}
                        failures.append(
                            {
                                "stage": "compiler",
                                "message": issue.get("message") or "Ads thủ cần hoàn thiện nhóm quảng cáo trong Ads Manager.",
                                "code": issue.get("code") or "FLOW_REQUIRES_HANDOFF",
                                "flow_position": flow.get("position"),
                                "campaign_name": flow.get("campaign_name"),
                                "adset_name": flow.get("adset_name"),
                                "link": link.get("url"),
                                "object_story_id": link.get("object_story_id"),
                            }
                        )
                    _write_ledger(Path(ledger_path), ledger)
                    continue
                if not state.get("adset_id"):
                    adset_params = {
                        "campaign_id": state["campaign_id"],
                        "name": _today_name(flow["adset_name"]),
                        "status": flow["status"],
                        "start_time": flow["start_time"],
                    }
                    if flow.get("budget_level") != "Campaign":
                        adset_params[flow["budget_field"]] = flow["budget_minor"]
                    if flow.get("end_time"):
                        adset_params["end_time"] = flow["end_time"]
                    adset_params.update(flow["source_adset"]["create_spec"])
                    if flow.get("targeting_overrides"):
                        adset_params["targeting"] = _merge_placement_targeting(
                            adset_params.get("targeting") or {},
                            flow["targeting_overrides"],
                        )
                    adset_params = _sanitize_adset_create_params(adset_params)
                    created_adset = api.post(f"{config.ad_account_id}/adsets", **adset_params)
                    state["adset_id"] = str(created_adset["id"])
                    state["adset_configured"] = True
                    _write_ledger(Path(ledger_path), ledger)
                elif not state.get("adset_configured"):
                    # Compatibility for a partially completed operation created by the
                    # former copy-based implementation. Meta does not allow changing
                    # start_time after a copied ad set has already started.
                    update = {
                        "name": _today_name(flow["adset_name"]),
                        "status": flow["status"],
                    }
                    if flow.get("budget_level") != "Campaign":
                        update[flow["budget_field"]] = flow["budget_minor"]
                    if flow.get("end_time"):
                        update["end_time"] = flow["end_time"]
                    api.post(state["adset_id"], **update)
                    state["adset_configured"] = True
                    state["schedule_warning"] = "Meta giữ start_time do ad set này được tạo dở bằng cơ chế copy cũ."
                    _write_ledger(Path(ledger_path), ledger)
                state.pop("error", None)
            except Exception as exc:
                stage = "campaign" if not state.get("campaign_id") else "adset"
                for link in flow["links"]:
                    failure = _safe_meta_failure(exc, stage=stage, flow=flow, link=link)
                    failures.append(failure)
                state["error"] = failures[-1] if failures else _safe_meta_failure(exc, stage=stage, flow=flow)
                _write_ledger(Path(ledger_path), ledger)
                continue

            if not flow.get("ads_publishable", True):
                state["handoff_required"] = True
                state["handoff_issues"] = flow_issues
                for link in flow.get("links") or []:
                    issue = flow_issues[0] if flow_issues else {}
                    failure = {
                        "stage": "ad",
                        "message": issue.get("message") or "Ads thủ cần hoàn thiện quảng cáo trong Ads Manager.",
                        "code": issue.get("code") or "ADS_REQUIRE_HANDOFF",
                        "flow_position": flow.get("position"),
                        "campaign_name": flow.get("campaign_name"),
                        "adset_name": flow.get("adset_name"),
                        "link": link.get("url"),
                        "object_story_id": link.get("object_story_id"),
                    }
                    failures.append(failure)
                _write_ledger(Path(ledger_path), ledger)
                continue

            for link_index, link in enumerate(flow["links"], start=1):
                story_id = link["object_story_id"]
                ad_state = state["ads"].setdefault(story_id, {"link": link["url"]})
                ad_state.update(
                    {
                        "page_id": str(link.get("page_id") or ""),
                        "page_name": str(link.get("page_name") or ""),
                    }
                )
                if ad_state.get("ad_id"):
                    skipped_ads += 1
                    ad_state.pop("error", None)
                    continue
                if _creative_failure_requires_refresh(ad_state.get("error")):
                    ad_state.pop("creative_id", None)
                stage = "creative"
                try:
                    if not ad_state.get("creative_id"):
                        creative = api.post(
                            f"{config.ad_account_id}/adcreatives",
                            **_creative_create_params(flow, story_id, flow_key),
                        )
                        creative_id = str(creative["id"])
                        ad_state["creative_id"] = creative_id
                        _write_ledger(Path(ledger_path), ledger)
                    stage = "ad"
                    if len(preview["links"]) == 1 and ad_name:
                        chosen_name = (
                            ad_name
                            if len(preview["flows"]) == 1
                            else f"{ad_name} · {flow['adset_name']}"
                        )
                    else:
                        chosen_name = f"Bài quảng cáo {link_index} · {flow['adset_name']}"
                    chosen_name = _page_prefixed_ad_name(chosen_name, link)
                    ad = api.post(
                        f"{config.ad_account_id}/ads",
                        name=chosen_name,
                        adset_id=state["adset_id"],
                        creative={"creative_id": ad_state["creative_id"]},
                        status=flow["status"],
                    )
                    ad_state["ad_id"] = str(ad["id"])
                    ad_state.pop("error", None)
                    created_ads += 1
                    is_msg_flow = (
                        str(((flow.get("source_adset") or {}).get("create_spec") or {}).get("destination_type") or "").upper()
                        == "MESSENGER"
                        or str(flow.get("adset_code") or "").startswith("ENG_MESSAGE_")
                    )
                    if should_auto_script and is_msg_flow:
                        try:
                            from ads_core.messenger_knowledge_service import generate_ad_welcome_script_from_creative

                            gen_res = generate_ad_welcome_script_from_creative(
                                ad_id=ad_state["ad_id"],
                                ad_name=chosen_name,
                                post_id=story_id,
                                post_url=str(link.get("url") or ""),
                                page_id=str(link.get("page_id") or ""),
                                campaign_name=str(flow.get("campaign_name") or ""),
                                project_id=str(payload.get("project_id") or ""),
                                config=config,
                                client=api,
                            )
                            ad_state["auto_script"] = {
                                "generated": True,
                                "source_summary": gen_res.get("source_summary") or "",
                                "project_id": gen_res.get("project_id") or "",
                            }
                        except Exception:
                            pass
                    _write_ledger(Path(ledger_path), ledger)
                except Exception as exc:
                    failure = _safe_meta_failure(exc, stage=stage, flow=flow, link=link)
                    ad_state["error"] = failure
                    failures.append(failure)
                    _write_ledger(Path(ledger_path), ledger)

        operation["failures"] = failures
        operation["updated_at"] = datetime.now().isoformat(timespec="seconds")
        if failures:
            operation["status"] = "partial"
        else:
            operation["status"] = "completed"
            operation["completed_at"] = datetime.now().isoformat(timespec="seconds")
        _write_ledger(Path(ledger_path), ledger)

    return {
        "operation_key": operation_key,
        "status": "partial" if failures else "created",
        "created": created_ads,
        "skipped": skipped_ads,
        "failed": len(failures),
        "failures": failures,
        "write_mode": "ACTIVE" if publish_status == "ACTIVE" else "PAUSED_ONLY",
        "account": preview["account"],
        "object_counts": _published_object_counts(operation["flows"]),
        "objects": operation["flows"],
    }
