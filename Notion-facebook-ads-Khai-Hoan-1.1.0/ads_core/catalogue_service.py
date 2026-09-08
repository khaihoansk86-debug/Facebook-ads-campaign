from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from socket import gaierror
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen
from uuid import uuid4

from ads_core.meta_service import MetaClient, MetaConfig


DEFAULT_CATALOGUE_STORE_PATH = (
    Path(__file__).resolve().parent.parent / ".web_state" / "catalogue_store.json"
)
CATALOGUE_MEDIA_BUCKET = "catalog-media"
CATALOGUE_STORE_VERSION = 1
ALLOWED_VERTICALS = {"commerce", "health", "beauty"}
ALLOWED_AVAILABILITY = {
    "in stock",
    "out of stock",
    "preorder",
    "available for order",
    "discontinued",
}
ALLOWED_CONDITIONS = {"new", "used", "refurbished"}
IMAGE_TYPES = {"image/jpeg": ".jpg", "image/png": ".png"}
MAX_IMAGE_BYTES = 10 * 1024 * 1024
_STORE_LOCK = threading.RLock()


class CatalogueValidationError(ValueError):
    pass


class CatalogueStorageError(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _store_path(path: str | Path | None = None) -> Path:
    configured = os.environ.get("CATALOGUE_STORE_PATH", "").strip()
    return Path(path or configured or DEFAULT_CATALOGUE_STORE_PATH)


def _empty_store() -> dict[str, Any]:
    return {"version": CATALOGUE_STORE_VERSION, "catalogues": []}


def _load_store(path: str | Path | None = None) -> dict[str, Any]:
    target = _store_path(path)
    if not target.exists():
        return _empty_store()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CatalogueStorageError("Kho Catalogue của tool không đọc được.") from exc
    if data.get("version") != CATALOGUE_STORE_VERSION or not isinstance(data.get("catalogues"), list):
        raise CatalogueStorageError("Kho Catalogue của tool không đúng định dạng.")
    return data


def _save_store(store: dict[str, Any], path: str | Path | None = None) -> None:
    target = _store_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(f"{target.suffix}.tmp")
    temporary.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(target)


def _find_catalogue(store: dict[str, Any], catalogue_id: str) -> dict[str, Any]:
    clean_id = str(catalogue_id or "").strip()
    catalogue = next((item for item in store["catalogues"] if item.get("id") == clean_id), None)
    if not catalogue:
        raise CatalogueValidationError("Không tìm thấy Catalogue trong tool.")
    return catalogue


def _summary(catalogue: dict[str, Any]) -> dict[str, Any]:
    products = catalogue.get("products") or []
    media = catalogue.get("media_assets") or []
    return {
        "id": catalogue["id"],
        "name": catalogue.get("name") or "Catalogue chưa đặt tên",
        "source": catalogue.get("source") or "tool",
        "status": catalogue.get("status") or "DRAFT",
        "business_id": catalogue.get("business_id") or "",
        "ad_account_id": catalogue.get("ad_account_id") or "",
        "meta_catalogue_id": catalogue.get("meta_catalogue_id"),
        "vertical": catalogue.get("vertical") or "commerce",
        "currency": catalogue.get("currency") or "VND",
        "products_count": len(products),
        "media_count": len(media),
        "pending_changes": catalogue_diff(catalogue)["total"],
        "updated_at": catalogue.get("updated_at"),
        "last_synced_at": catalogue.get("last_synced_at"),
    }


def list_tool_catalogues(path: str | Path | None = None) -> list[dict[str, Any]]:
    with _STORE_LOCK:
        items = [_summary(item) for item in _load_store(path)["catalogues"]]
    return sorted(items, key=lambda item: str(item.get("updated_at") or ""), reverse=True)


def get_catalogue(catalogue_id: str, path: str | Path | None = None) -> dict[str, Any]:
    with _STORE_LOCK:
        return deepcopy(_find_catalogue(_load_store(path), catalogue_id))


def catalogue_detail_view(
    catalogue_id: str,
    path: str | Path | None = None,
) -> dict[str, Any]:
    catalogue = get_catalogue(catalogue_id, path)
    for asset in catalogue.get("media_assets") or []:
        used_by = _asset_usage(catalogue, asset["id"])
        asset["used_by"] = used_by
        asset["usage_count"] = len(used_by)
        asset["deletion_locked"] = bool(used_by)
    diff = catalogue_diff(catalogue)
    readiness_issues = _validate_ready(catalogue)
    catalogue["diff"] = diff
    catalogue["readiness"] = {
        "ready": not readiness_issues,
        "issues": readiness_issues,
    }
    catalogue["actions"] = {
        "can_submit": catalogue.get("status") in {"DRAFT", "CHANGES_PENDING"}
        and diff["total"] > 0,
        "can_approve": catalogue.get("status") == "PENDING_REVIEW",
        "can_sync": catalogue.get("status") in {"APPROVED", "META_PARTIAL"}
        and catalogue.get("approved_revision") == catalogue.get("revision"),
    }
    return catalogue


def _clean_catalogue_payload(payload: dict[str, Any]) -> dict[str, str]:
    if not isinstance(payload, dict):
        raise CatalogueValidationError("Thông tin Catalogue không hợp lệ.")
    name = str(payload.get("name") or "").strip()
    business_id = str(payload.get("business_id") or "").strip()
    ad_account_id = str(payload.get("ad_account_id") or "").strip()
    vertical = str(payload.get("vertical") or "commerce").strip().lower()
    currency = str(payload.get("currency") or "VND").strip().upper()
    note = str(payload.get("note") or "").strip()
    if not name or len(name) > 120:
        raise CatalogueValidationError("Tên Catalogue phải có từ 1 đến 120 ký tự.")
    if not business_id.isdigit():
        raise CatalogueValidationError("Business ID của Catalogue không hợp lệ.")
    if not re.fullmatch(r"act_\d+", ad_account_id):
        raise CatalogueValidationError("Tài khoản quảng cáo của Catalogue không hợp lệ.")
    if vertical not in ALLOWED_VERTICALS:
        raise CatalogueValidationError("Ngành hàng Catalogue chưa được tool hỗ trợ.")
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise CatalogueValidationError("Tiền tệ Catalogue phải là mã ISO gồm 3 chữ cái.")
    if len(note) > 2000:
        raise CatalogueValidationError("Ghi chú Catalogue không được quá 2000 ký tự.")
    return {
        "name": name,
        "business_id": business_id,
        "ad_account_id": ad_account_id,
        "vertical": vertical,
        "currency": currency,
        "note": note,
    }


def create_catalogue_draft(payload: dict[str, Any], *, path: str | Path | None = None) -> dict[str, Any]:
    clean = _clean_catalogue_payload(payload)
    timestamp = _now()
    catalogue = {
        "id": uuid4().hex,
        **clean,
        "source": "tool",
        "status": "DRAFT",
        "revision": 1,
        "approved_revision": None,
        "meta_catalogue_id": None,
        "products": [],
        "media_assets": [],
        "last_synced_snapshot": None,
        "last_sync_result": None,
        "submitted_at": None,
        "submitted_by": None,
        "approved_at": None,
        "approved_by": None,
        "created_at": timestamp,
        "updated_at": timestamp,
        "last_synced_at": None,
    }
    with _STORE_LOCK:
        store = _load_store(path)
        store["catalogues"].append(catalogue)
        _save_store(store, path)
    return deepcopy(catalogue)


def _invalidate_review(catalogue: dict[str, Any]) -> None:
    catalogue["revision"] = int(catalogue.get("revision") or 0) + 1
    catalogue["approved_revision"] = None
    catalogue["submitted_at"] = None
    catalogue["submitted_by"] = None
    catalogue["approved_at"] = None
    catalogue["approved_by"] = None
    catalogue["status"] = "CHANGES_PENDING" if catalogue.get("meta_catalogue_id") else "DRAFT"
    catalogue["updated_at"] = _now()


def update_catalogue_draft(
    catalogue_id: str,
    payload: dict[str, Any],
    *,
    path: str | Path | None = None,
) -> dict[str, Any]:
    clean = _clean_catalogue_payload(payload)
    with _STORE_LOCK:
        store = _load_store(path)
        catalogue = _find_catalogue(store, catalogue_id)
        catalogue.update(clean)
        _invalidate_review(catalogue)
        _save_store(store, path)
        return deepcopy(catalogue)


def _clean_product(payload: dict[str, Any], *, default_currency: str) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise CatalogueValidationError("Thông tin sản phẩm không hợp lệ.")
    sku = str(payload.get("sku") or "").strip().upper()
    name = str(payload.get("name") or "").strip()
    description = str(payload.get("description") or "").strip()
    raw_price = str(payload.get("price") or "").strip().replace(",", ".")
    currency = str(payload.get("currency") or default_currency).strip().upper()
    availability = str(payload.get("availability") or "in stock").strip().lower()
    condition = str(payload.get("condition") or "new").strip().lower()
    url = str(payload.get("url") or "").strip()
    brand = str(payload.get("brand") or "").strip()
    image_asset_id = str(payload.get("image_asset_id") or "").strip()
    additional_ids = [
        str(item).strip()
        for item in (payload.get("additional_image_asset_ids") or [])
        if str(item).strip()
    ]
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9._-]{1,79}", sku):
        raise CatalogueValidationError("SKU phải có 2–80 ký tự gồm chữ, số, chấm, gạch ngang hoặc gạch dưới.")
    if not name or len(name) > 150:
        raise CatalogueValidationError("Tên sản phẩm phải có từ 1 đến 150 ký tự.")
    if len(description) > 5000:
        raise CatalogueValidationError("Mô tả sản phẩm không được quá 5000 ký tự.")
    try:
        price = Decimal(raw_price)
    except InvalidOperation as exc:
        raise CatalogueValidationError("Giá sản phẩm không hợp lệ.") from exc
    if price <= 0:
        raise CatalogueValidationError("Giá sản phẩm phải lớn hơn 0.")
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise CatalogueValidationError("Tiền tệ sản phẩm không hợp lệ.")
    if availability not in ALLOWED_AVAILABILITY:
        raise CatalogueValidationError("Tình trạng hàng của sản phẩm không hợp lệ.")
    if condition not in ALLOWED_CONDITIONS:
        raise CatalogueValidationError("Tình trạng sản phẩm không hợp lệ.")
    if not re.match(r"^https://", url, flags=re.IGNORECASE):
        raise CatalogueValidationError("Link sản phẩm phải là URL HTTPS.")
    if not brand:
        raise CatalogueValidationError("Hãy nhập thương hiệu của sản phẩm.")
    return {
        "sku": sku,
        "name": name,
        "description": description,
        "price": format(price.normalize(), "f"),
        "currency": currency,
        "availability": availability,
        "condition": condition,
        "url": url,
        "brand": brand,
        "image_asset_id": image_asset_id,
        "additional_image_asset_ids": list(dict.fromkeys(additional_ids)),
    }


def _media_index(catalogue: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {item["id"]: item for item in catalogue.get("media_assets") or [] if item.get("id")}


def _validate_product_media(catalogue: dict[str, Any], product: dict[str, Any]) -> None:
    media = _media_index(catalogue)
    primary = product.get("image_asset_id")
    if primary and (primary not in media or media[primary].get("status") == "ARCHIVED"):
        raise CatalogueValidationError("Ảnh chính không tồn tại hoặc đã được lưu trữ.")
    for asset_id in product.get("additional_image_asset_ids") or []:
        if asset_id not in media or media[asset_id].get("status") == "ARCHIVED":
            raise CatalogueValidationError("Có ảnh phụ không tồn tại hoặc đã được lưu trữ.")


def upsert_catalogue_product(
    catalogue_id: str,
    payload: dict[str, Any],
    *,
    path: str | Path | None = None,
) -> dict[str, Any]:
    with _STORE_LOCK:
        store = _load_store(path)
        catalogue = _find_catalogue(store, catalogue_id)
        clean = _clean_product(payload, default_currency=catalogue.get("currency") or "VND")
        _validate_product_media(catalogue, clean)
        products = catalogue.setdefault("products", [])
        existing = next((item for item in products if item.get("sku") == clean["sku"]), None)
        if existing:
            meta_fields = {
                "meta_product_id": existing.get("meta_product_id"),
                "meta_sync_status": existing.get("meta_sync_status"),
                "meta_sync_error": existing.get("meta_sync_error"),
            }
            existing.clear()
            existing.update({**clean, **meta_fields})
        else:
            products.append({**clean, "meta_product_id": None, "meta_sync_status": "PENDING", "meta_sync_error": ""})
        _invalidate_review(catalogue)
        _save_store(store, path)
        return deepcopy(catalogue)


def _validate_image(content_type: str, content: bytes) -> str:
    normalized = str(content_type or "").split(";", 1)[0].strip().lower()
    if normalized not in IMAGE_TYPES:
        raise CatalogueValidationError("Ảnh Catalogue chỉ hỗ trợ JPEG hoặc PNG.")
    if not content or len(content) > MAX_IMAGE_BYTES:
        raise CatalogueValidationError("Ảnh Catalogue trống hoặc vượt quá 10 MB.")
    valid_signature = (
        normalized == "image/jpeg" and content.startswith(b"\xff\xd8\xff")
    ) or (
        normalized == "image/png" and content.startswith(b"\x89PNG\r\n\x1a\n")
    )
    if not valid_signature:
        raise CatalogueValidationError("Nội dung file không khớp định dạng ảnh đã khai báo.")
    return normalized


class SupabaseCatalogueStorage:
    def __init__(self, *, base_url: str | None = None, secret_key: str | None = None, timeout: int = 30):
        self.base_url = str(base_url or os.environ.get("SUPABASE_URL") or "").rstrip("/")
        self.secret_key = str(
            secret_key
            or os.environ.get("SUPABASE_SECRET_KEY")
            or os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
            or ""
        ).strip()
        self.timeout = timeout
        if not self.base_url or not self.secret_key:
            raise CatalogueStorageError(
                "Thiếu SUPABASE_URL hoặc SUPABASE_SECRET_KEY để lưu ảnh Catalogue."
            )

    def _request(
        self,
        method: str,
        path: str,
        *,
        body: bytes | None = None,
        content_type: str = "application/json",
        extra_headers: dict[str, str] | None = None,
        allow_status: set[int] | None = None,
    ) -> tuple[int, bytes]:
        headers = {
            "apikey": self.secret_key,
            "Content-Type": content_type,
            **(extra_headers or {}),
        }
        # Supabase legacy service-role keys are JWTs and may be used as a
        # bearer token. New sb_secret_* keys are opaque API keys; sending one
        # as Bearer makes Storage reject it as an invalid Compact JWS.
        if self.secret_key.count(".") == 2:
            headers["Authorization"] = f"Bearer {self.secret_key}"
        request = Request(
            f"{self.base_url}/storage/v1/{path.lstrip('/')}",
            data=body,
            method=method,
            headers=headers,
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                return response.status, response.read()
        except HTTPError as exc:
            response_body = exc.read()
            effective_status = exc.code
            try:
                body_status = json.loads(response_body.decode("utf-8")).get("statusCode")
                effective_status = int(body_status or exc.code)
            except (AttributeError, TypeError, ValueError, json.JSONDecodeError):
                pass
            if allow_status and (
                exc.code in allow_status or effective_status in allow_status
            ):
                return effective_status, response_body
            detail = response_body.decode("utf-8", errors="replace")
            raise CatalogueStorageError(f"Supabase Storage lỗi {exc.code}: {detail}") from exc
        except (URLError, TimeoutError) as exc:
            reason = exc.reason if isinstance(exc, URLError) else exc
            if isinstance(reason, gaierror) or "getaddrinfo failed" in str(reason).lower():
                raise CatalogueStorageError(
                    "Không thể phân giải tên miền Supabase. Hãy kiểm tra SUPABASE_URL "
                    "và trạng thái dự án Supabase."
                ) from exc
            raise CatalogueStorageError(
                f"Không thể kết nối Supabase Storage. Nguyên nhân: {reason}"
            ) from exc

    def ensure_public_bucket(self) -> None:
        status, _ = self._request(
            "GET", f"bucket/{CATALOGUE_MEDIA_BUCKET}", allow_status={404}
        )
        if status != 404:
            return
        payload = json.dumps(
            {
                "id": CATALOGUE_MEDIA_BUCKET,
                "name": CATALOGUE_MEDIA_BUCKET,
                "public": True,
                "file_size_limit": MAX_IMAGE_BYTES,
                "allowed_mime_types": sorted(IMAGE_TYPES),
            }
        ).encode("utf-8")
        self._request("POST", "bucket", body=payload)

    def upload_catalogue_image(
        self,
        catalogue_id: str,
        sku: str,
        filename: str,
        content_type: str,
        content: bytes,
    ) -> dict[str, Any]:
        normalized = _validate_image(content_type, content)
        self.ensure_public_bucket()
        digest = hashlib.sha256(content).hexdigest()
        clean_sku = re.sub(r"[^A-Z0-9._-]+", "-", str(sku or "UNASSIGNED").upper()).strip("-")
        extension = IMAGE_TYPES[normalized]
        storage_path = f"catalogues/{catalogue_id}/{clean_sku or 'UNASSIGNED'}/{digest}{extension}"
        status, body = self._request(
            "POST",
            f"object/{CATALOGUE_MEDIA_BUCKET}/{quote(storage_path, safe='/')}",
            body=content,
            content_type=normalized,
            extra_headers={"x-upsert": "false"},
            allow_status={409},
        )
        if status not in {200, 201, 409}:
            detail = body.decode("utf-8", errors="replace")
            raise CatalogueStorageError(f"Supabase chưa lưu được ảnh: {detail}")
        public_url = (
            f"{self.base_url}/storage/v1/object/public/{CATALOGUE_MEDIA_BUCKET}/"
            f"{quote(storage_path, safe='/')}"
        )
        return {
            "storage_path": storage_path,
            "public_url": public_url,
            "sha256": digest,
            "content_type": normalized,
            "size": len(content),
            "original_name": Path(filename or "image").name[:180],
        }


def catalogue_storage_status() -> dict[str, Any]:
    return {
        "configured": bool(
            os.environ.get("SUPABASE_URL")
            and (os.environ.get("SUPABASE_SECRET_KEY") or os.environ.get("SUPABASE_SERVICE_ROLE_KEY"))
        ),
        "bucket": CATALOGUE_MEDIA_BUCKET,
        "public_delivery": True,
    }


def add_catalogue_media(
    catalogue_id: str,
    *,
    sku: str,
    filename: str,
    content_type: str,
    content: bytes,
    path: str | Path | None = None,
    storage: Any | None = None,
) -> dict[str, Any]:
    normalized = _validate_image(content_type, content)
    # Validate the local owner before any external write. Otherwise a typo in
    # the Catalogue id uploads an orphan object that the tool cannot manage.
    get_catalogue(catalogue_id, path)
    uploader = storage or SupabaseCatalogueStorage()
    uploaded = uploader.upload_catalogue_image(
        catalogue_id, sku, filename, normalized, content
    )
    with _STORE_LOCK:
        store = _load_store(path)
        catalogue = _find_catalogue(store, catalogue_id)
        duplicate = next(
            (
                item
                for item in catalogue.get("media_assets") or []
                if item.get("sha256") == uploaded.get("sha256") and item.get("status") != "ARCHIVED"
            ),
            None,
        )
        if duplicate:
            return deepcopy(duplicate)
        asset = {
            "id": uuid4().hex,
            **uploaded,
            "source": "supabase",
            "status": "READY",
            "created_at": _now(),
            "archived_at": None,
        }
        catalogue.setdefault("media_assets", []).append(asset)
        _invalidate_review(catalogue)
        _save_store(store, path)
        return deepcopy(asset)


def _asset_usage(catalogue: dict[str, Any], asset_id: str) -> list[str]:
    used_by = []
    for product in catalogue.get("products") or []:
        if product.get("image_asset_id") == asset_id or asset_id in (
            product.get("additional_image_asset_ids") or []
        ):
            used_by.append(product.get("sku") or "SKU chưa rõ")
    return used_by


def archive_catalogue_media(
    catalogue_id: str,
    asset_id: str,
    *,
    path: str | Path | None = None,
) -> dict[str, Any]:
    with _STORE_LOCK:
        store = _load_store(path)
        catalogue = _find_catalogue(store, catalogue_id)
        asset = _media_index(catalogue).get(str(asset_id or ""))
        if not asset:
            raise CatalogueValidationError("Không tìm thấy ảnh trong Catalogue.")
        used_by = _asset_usage(catalogue, asset["id"])
        if used_by:
            raise CatalogueValidationError(
                f"Ảnh đang được sử dụng bởi {', '.join(used_by)}; hãy thay ảnh và đồng bộ Meta trước."
            )
        asset["status"] = "ARCHIVED"
        asset["archived_at"] = _now()
        _invalidate_review(catalogue)
        _save_store(store, path)
        return deepcopy(asset)


def _asset_url(catalogue: dict[str, Any], asset_id: str | None) -> str:
    if not asset_id:
        return ""
    asset = _media_index(catalogue).get(asset_id) or {}
    return str(asset.get("public_url") or "")


def _validate_ready(catalogue: dict[str, Any]) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    products = catalogue.get("products") or []
    if not products:
        issues.append({"code": "CATALOGUE_NO_PRODUCTS", "message": "Catalogue chưa có sản phẩm."})
    for product in products:
        sku = product.get("sku") or "SKU chưa rõ"
        if not _asset_url(catalogue, product.get("image_asset_id")):
            issues.append(
                {"code": "PRODUCT_NO_PUBLIC_IMAGE", "message": f"{sku} chưa có ảnh chính HTTPS."}
            )
    return issues


def catalogue_diff(catalogue: dict[str, Any]) -> dict[str, Any]:
    snapshot = catalogue.get("last_synced_snapshot") or {}
    before = {item.get("sku"): item for item in snapshot.get("products") or [] if item.get("sku")}
    current = {item.get("sku"): item for item in catalogue.get("products") or [] if item.get("sku")}
    added = sorted(set(current) - set(before))
    removed = sorted(set(before) - set(current))
    changed = []
    fields = (
        "name",
        "description",
        "price",
        "currency",
        "availability",
        "condition",
        "url",
        "brand",
        "image_asset_id",
        "additional_image_asset_ids",
    )
    for sku in sorted(set(current) & set(before)):
        changed_fields = [field for field in fields if current[sku].get(field) != before[sku].get(field)]
        if changed_fields:
            changed.append({"sku": sku, "fields": changed_fields})
    catalogue_changed = bool(snapshot) and any(
        catalogue.get(field) != snapshot.get(field) for field in ("name", "vertical", "currency")
    )
    return {
        "added": added,
        "changed": changed,
        "removed": removed,
        "catalogue_changed": catalogue_changed,
        "total": len(added) + len(changed) + len(removed) + int(catalogue_changed),
    }


def submit_catalogue_review(
    catalogue_id: str,
    *,
    submitted_by: str,
    path: str | Path | None = None,
) -> dict[str, Any]:
    with _STORE_LOCK:
        store = _load_store(path)
        catalogue = _find_catalogue(store, catalogue_id)
        issues = _validate_ready(catalogue)
        if issues:
            raise CatalogueValidationError("Không thể gửi duyệt: " + "; ".join(item["message"] for item in issues))
        catalogue["status"] = "PENDING_REVIEW"
        catalogue["submitted_at"] = _now()
        catalogue["submitted_by"] = str(submitted_by or "Nhân viên").strip()[:100] or "Nhân viên"
        catalogue["approved_revision"] = None
        catalogue["updated_at"] = _now()
        _save_store(store, path)
        return deepcopy(catalogue)


def approve_catalogue_review(
    catalogue_id: str,
    *,
    reviewer: str,
    path: str | Path | None = None,
) -> dict[str, Any]:
    with _STORE_LOCK:
        store = _load_store(path)
        catalogue = _find_catalogue(store, catalogue_id)
        if catalogue.get("status") != "PENDING_REVIEW":
            raise CatalogueValidationError("Catalogue chưa ở trạng thái chờ duyệt.")
        catalogue["status"] = "APPROVED"
        catalogue["approved_revision"] = catalogue.get("revision")
        catalogue["approved_at"] = _now()
        catalogue["approved_by"] = str(reviewer or "Người duyệt").strip()[:100] or "Người duyệt"
        catalogue["updated_at"] = _now()
        _save_store(store, path)
        return deepcopy(catalogue)


def _price_for_meta(value: str) -> int:
    return int((Decimal(value) * 100).to_integral_value())


def _meta_product_payload(catalogue: dict[str, Any], product: dict[str, Any]) -> dict[str, Any]:
    image_url = _asset_url(catalogue, product.get("image_asset_id"))
    return {
        "retailer_id": product["sku"],
        "name": product["name"],
        "description": product.get("description") or product["name"],
        "availability": product["availability"],
        "condition": product["condition"],
        "price": _price_for_meta(product["price"]),
        "currency": product["currency"],
        "url": product["url"],
        "image_url": image_url,
        "additional_image_urls": [
            _asset_url(catalogue, asset_id)
            for asset_id in product.get("additional_image_asset_ids") or []
            if _asset_url(catalogue, asset_id)
        ],
        "brand": product["brand"],
    }


def _snapshot(catalogue: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": catalogue.get("name"),
        "vertical": catalogue.get("vertical"),
        "currency": catalogue.get("currency"),
        "products": deepcopy(catalogue.get("products") or []),
    }


def sync_approved_catalogue(
    catalogue_id: str,
    *,
    path: str | Path | None = None,
    config: MetaConfig | None = None,
    client: Any | None = None,
) -> dict[str, Any]:
    api = client or (MetaClient(config) if config else None)
    if api is None:
        raise CatalogueValidationError("Thiếu Meta client để đồng bộ Catalogue.")
    with _STORE_LOCK:
        store = _load_store(path)
        catalogue = _find_catalogue(store, catalogue_id)
        if catalogue.get("status") not in {"APPROVED", "META_PARTIAL"}:
            raise CatalogueValidationError("Catalogue phải được duyệt trước khi đồng bộ Meta.")
        if catalogue.get("approved_revision") != catalogue.get("revision"):
            raise CatalogueValidationError("Catalogue đã thay đổi sau khi duyệt; hãy gửi duyệt lại.")
        issues = _validate_ready(catalogue)
        if issues:
            raise CatalogueValidationError("Catalogue chưa sẵn sàng: " + "; ".join(item["message"] for item in issues))

        meta_catalogue_id = str(catalogue.get("meta_catalogue_id") or "")
        created_catalogue = False
        if not meta_catalogue_id:
            result = api.post(
                f"{catalogue['business_id']}/owned_product_catalogs",
                name=catalogue["name"],
                vertical="commerce" if catalogue.get("vertical") in {"health", "beauty"} else catalogue["vertical"],
            )
            meta_catalogue_id = str(result.get("id") or "")
            if not meta_catalogue_id.isdigit():
                raise CatalogueValidationError("Meta không trả về Catalog ID hợp lệ.")
            catalogue["meta_catalogue_id"] = meta_catalogue_id
            created_catalogue = True

        existing_result = api.get(
            f"{meta_catalogue_id}/products",
            fields="id,retailer_id,name,availability,price,currency,image_url,url,brand",
            limit=500,
        )
        existing = {
            str(item.get("retailer_id") or ""): item
            for item in existing_result.get("data") or []
            if item.get("retailer_id")
        }
        diff = catalogue_diff(catalogue)
        pending_skus = set(diff["added"]) | {item["sku"] for item in diff["changed"]}
        if not catalogue.get("last_synced_snapshot"):
            pending_skus = {item["sku"] for item in catalogue.get("products") or []}
        successes = []
        failures = []
        for product in catalogue.get("products") or []:
            if product["sku"] not in pending_skus and product.get("meta_sync_status") == "SYNCED":
                continue
            try:
                meta_payload = _meta_product_payload(catalogue, product)
                meta_id = str(product.get("meta_product_id") or existing.get(product["sku"], {}).get("id") or "")
                if meta_id:
                    api.post(meta_id, **meta_payload)
                else:
                    result = api.post(f"{meta_catalogue_id}/products", **meta_payload)
                    meta_id = str(result.get("id") or "")
                    if not meta_id:
                        raise CatalogueValidationError("Meta không trả về Product ID.")
                product["meta_product_id"] = meta_id
                product["meta_sync_status"] = "SYNCED"
                product["meta_sync_error"] = ""
                successes.append({"sku": product["sku"], "meta_product_id": meta_id})
            except Exception as exc:
                product["meta_sync_status"] = "ERROR"
                product["meta_sync_error"] = str(exc)
                failures.append({"sku": product["sku"], "message": str(exc)})

        timestamp = _now()
        catalogue["status"] = "META_PARTIAL" if failures else "SYNCED"
        catalogue["last_sync_result"] = {
            "created_catalogue": created_catalogue,
            "successes": successes,
            "failures": failures,
            "synced_at": timestamp,
        }
        if not failures:
            catalogue["last_synced_snapshot"] = _snapshot(catalogue)
            catalogue["last_synced_at"] = timestamp
        catalogue["updated_at"] = timestamp
        _save_store(store, path)
        return deepcopy(catalogue)


def get_meta_catalogue_workspace(
    config: MetaConfig,
    *,
    client: Any | None = None,
) -> dict[str, Any]:
    config.validate()
    api = client or MetaClient(config)
    account = api.get(config.ad_account_id, fields="id,name,business")
    business = account.get("business") or {}
    business_id = str(business.get("id") or "")
    catalogues: list[dict[str, Any]] = []
    if business_id:
        result = api.get(
            f"{business_id}/owned_product_catalogs",
            fields="id,name,vertical,product_count",
            limit=100,
        )
        for item in result.get("data") or []:
            catalogue_id = str(item.get("id") or "")
            if not catalogue_id:
                continue
            catalogues.append(
                {
                    "id": catalogue_id,
                    "name": str(item.get("name") or "Catalogue Meta"),
                    "vertical": str(item.get("vertical") or "commerce"),
                    "product_count": item.get("product_count"),
                    "source": "meta",
                }
            )
    return {
        "account": {"id": str(account.get("id") or ""), "name": str(account.get("name") or "")},
        "business": {"id": business_id, "name": str(business.get("name") or "")},
        "catalogues": catalogues,
    }


def get_meta_catalogue_detail(
    catalogue_id: str,
    config: MetaConfig,
    *,
    client: Any | None = None,
) -> dict[str, Any]:
    clean_id = str(catalogue_id or "").strip()
    if not clean_id.isdigit():
        raise CatalogueValidationError("Meta Catalog ID không hợp lệ.")
    api = client or MetaClient(config)
    catalogue = api.get(clean_id, fields="id,name,vertical,product_count,business")
    products = api.get(
        f"{clean_id}/products",
        fields="id,retailer_id,name,description,availability,condition,price,currency,image_url,url,brand",
        limit=500,
    ).get("data") or []
    warnings: list[str] = []
    try:
        feeds = api.get(
            f"{clean_id}/product_feeds",
            fields="id,name,schedule,latest_upload",
            limit=100,
        ).get("data") or []
    except Exception as exc:
        feeds = []
        warnings.append(f"Không đọc được nguồn cấp dữ liệu Meta: {exc}")
    try:
        product_sets = api.get(
            f"{clean_id}/product_sets", fields="id,name,filter", limit=100
        ).get("data") or []
    except Exception as exc:
        product_sets = []
        warnings.append(f"Không đọc được bộ sản phẩm Meta: {exc}")
    return {
        "id": clean_id,
        "name": str(catalogue.get("name") or "Catalogue Meta"),
        "vertical": str(catalogue.get("vertical") or "commerce"),
        "product_count": catalogue.get("product_count"),
        "business": catalogue.get("business") or {},
        "products": [
            {
                "id": str(item.get("id") or ""),
                "sku": str(item.get("retailer_id") or ""),
                "name": str(item.get("name") or ""),
                "description": str(item.get("description") or ""),
                "availability": str(item.get("availability") or ""),
                "condition": str(item.get("condition") or "new"),
                "price": item.get("price"),
                "currency": str(item.get("currency") or ""),
                "image_url": str(item.get("image_url") or ""),
                "url": str(item.get("url") or ""),
                "brand": str(item.get("brand") or ""),
            }
            for item in products
        ],
        "feeds": feeds,
        "product_sets": product_sets,
        "warnings": warnings,
        "truncated": len(products) >= 500,
    }


def adopt_meta_catalogue(
    meta_catalogue_id: str,
    config: MetaConfig,
    *,
    path: str | Path | None = None,
    client: Any | None = None,
) -> dict[str, Any]:
    detail = get_meta_catalogue_detail(meta_catalogue_id, config, client=client)
    with _STORE_LOCK:
        store = _load_store(path)
        existing = next(
            (
                item
                for item in store["catalogues"]
                if str(item.get("meta_catalogue_id") or "") == detail["id"]
            ),
            None,
        )
        if existing:
            return deepcopy(existing)
        timestamp = _now()
        catalogue = {
            "id": uuid4().hex,
            "name": detail["name"],
            "business_id": str((detail.get("business") or {}).get("id") or ""),
            "ad_account_id": config.ad_account_id,
            "vertical": detail["vertical"],
            "currency": next((item.get("currency") for item in detail["products"] if item.get("currency")), "VND"),
            "note": "Catalogue được đưa từ Meta vào quản lý của tool.",
            "source": "meta_adopted",
            "status": "SYNCED",
            "revision": 1,
            "approved_revision": None,
            "meta_catalogue_id": detail["id"],
            "products": [],
            "media_assets": [],
            "last_sync_result": None,
            "submitted_at": None,
            "submitted_by": None,
            "approved_at": None,
            "approved_by": None,
            "created_at": timestamp,
            "updated_at": timestamp,
            "last_synced_at": timestamp,
        }
        for item in detail["products"]:
            asset_id = ""
            if item.get("image_url"):
                asset_id = uuid4().hex
                catalogue["media_assets"].append(
                    {
                        "id": asset_id,
                        "storage_path": "",
                        "public_url": item["image_url"],
                        "sha256": "",
                        "content_type": "image/remote",
                        "size": None,
                        "original_name": "Ảnh đang dùng trên Meta",
                        "source": "meta",
                        "status": "READY",
                        "created_at": timestamp,
                        "archived_at": None,
                    }
                )
            raw_price = item.get("price")
            try:
                display_price = format((Decimal(str(raw_price)) / 100).normalize(), "f")
            except InvalidOperation:
                display_price = "0"
            catalogue["products"].append(
                {
                    "sku": item.get("sku") or f"META-{item.get('id')}",
                    "name": item.get("name") or "Sản phẩm Meta",
                    "description": item.get("description") or "",
                    "price": display_price,
                    "currency": item.get("currency") or catalogue["currency"],
                    "availability": str(item.get("availability") or "in stock").lower(),
                    "condition": str(item.get("condition") or "new").lower(),
                    "url": item.get("url") or "https://facebook.com",
                    "brand": item.get("brand") or "Chưa rõ",
                    "image_asset_id": asset_id,
                    "additional_image_asset_ids": [],
                    "meta_product_id": item.get("id"),
                    "meta_sync_status": "SYNCED",
                    "meta_sync_error": "",
                }
            )
        catalogue["last_synced_snapshot"] = _snapshot(catalogue)
        store["catalogues"].append(catalogue)
        _save_store(store, path)
        return deepcopy(catalogue)


def build_catalogue_workspace(
    config: MetaConfig,
    *,
    path: str | Path | None = None,
    client: Any | None = None,
) -> dict[str, Any]:
    """Build the complete read model used by the Catalogue tab.

    A Meta read failure must not hide drafts already kept by the tool. The
    warning is returned beside the local list so the frontend can stay useful.
    """
    meta_warning = ""
    try:
        meta = get_meta_catalogue_workspace(config, client=client)
    except Exception as exc:
        meta = {
            "account": {"id": config.ad_account_id, "name": ""},
            "business": {"id": "", "name": ""},
            "catalogues": [],
        }
        meta_warning = str(exc)
    managed = list_tool_catalogues(path)
    managed_meta_ids = {
        str(item.get("meta_catalogue_id") or "") for item in managed if item.get("meta_catalogue_id")
    }
    for item in meta["catalogues"]:
        item["managed_by_tool"] = item["id"] in managed_meta_ids
    return {
        "tool_catalogues": managed,
        "meta": meta,
        "meta_warning": meta_warning,
        "storage": catalogue_storage_status(),
    }
