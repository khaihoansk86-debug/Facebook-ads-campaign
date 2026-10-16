from __future__ import annotations

import re
import threading
from copy import deepcopy
from pathlib import Path

from .planner_catalog import PLANNER_BUNDLES_PATH, load_planner_bundles, save_planner_bundles


class PresetValidationError(ValueError):
    pass


def _derived_summary(kind: str | None, values: dict) -> str:
    if kind == "placements":
        platforms = values.get("Nền tảng quảng cáo") or "Chưa chọn nền tảng"
        device = values.get("Thiết bị") or "Chưa chọn thiết bị"
        labels = {"feed":"Bảng feed","facebook_reels":"Facebook Reels","search":"Kết quả tìm kiếm","story":"Stories","instream_video":"Video trong luồng","facebook_reels_overlay":"Lớp phủ Reels","notification":"Thông báo","stream":"Bảng feed Instagram","reels":"Instagram Reels","explore":"Khám phá","explore_home":"Trang chủ Khám phá","profile_feed":"Bảng feed trang cá nhân","messenger_home":"Hộp thư Messenger","sponsored_messages":"Tin nhắn được tài trợ","classic":"Tự nhiên, biểu ngữ và chèn giữa","rewarded_video":"Video kèm phần thưởng"}
        positions = ", ".join(labels.get(item.strip(), item.strip()) for key in ("Vị trí Facebook", "Vị trí Instagram", "Vị trí Messenger", "Vị trí Audience Network") for item in str(values.get(key) or "").split(",") if item.strip())
        note = f" · {values['Ghi chú thiết bị']}" if values.get("Ghi chú thiết bị") else ""
        return f"{platforms} · {device} · {positions or 'Chưa chọn vị trí'}{note}"
    if kind == "audiences":
        parts = [
            str(values.get(key))
            for key in ("Loại tệp đối tượng", "Vị trí địa lý", "Giới tính", "Nhắm mục tiêu chi tiết")
            if values.get(key)
        ]
        if values.get("Pixel/Dataset Meta"):
            parts.append(f"Pixel/Dataset: {values['Pixel/Dataset Meta']}")
        return " · ".join(parts) or "Chưa hoàn thiện tệp đối tượng"
    if kind == "budgets":
        level = {"Campaign": "Ngân sách chiến dịch", "Ad set": "Ngân sách nhóm quảng cáo"}.get(
            values.get("Cấp ngân sách"), "Chưa chọn cấp"
        )
        raw_type = values.get("Loại ngân sách")
        lifetime = raw_type == "Lifetime"
        amount_key = "Ngân sách trọn đời" if lifetime else "Ngân sách/ngày" if raw_type == "Daily" else ""
        budget_type = "Trọn đời" if lifetime else "Mỗi ngày" if raw_type == "Daily" else "Chưa chọn loại"
        parts = [
            level,
            f"{budget_type}: {values.get(amount_key, 'chưa nhập') if amount_key else 'chưa nhập'}",
            str(values.get("Chiến lược giá thầu") or "Chưa chọn giá thầu"),
        ]
        if values.get("Số ngày chạy"):
            parts.insert(2, f"{values['Số ngày chạy']} ngày")
        strategy = values.get("Chiến lược giá thầu")
        if strategy == "Mục tiêu chi phí trên mỗi kết quả":
            parts.append(f"Mục tiêu: {values.get('Mục tiêu chi phí/kết quả', 'chưa nhập')}")
        elif strategy == "Giới hạn giá thầu":
            parts.append(f"Giới hạn: {values.get('Giới hạn giá thầu', 'chưa nhập')}")
        if values.get("Cấp ngân sách") == "Ad set":
            parts.append(f"Chia sẻ nhóm: {values.get('Chia sẻ ngân sách nhóm', 'chưa chọn')}")
        elif values.get("Cấp ngân sách") == "Campaign":
            frequency = values.get("Kiểm soát tần suất")
            if frequency and frequency != "Không áp dụng":
                mode = {"Target": "Mục tiêu", "Cap": "Giới hạn"}.get(
                    values.get("Chế độ tần suất"), values.get("Chế độ tần suất") or "chưa chọn"
                )
                parts.append(
                    f"Tần suất {frequency} · {mode} "
                    f"{values.get('Số lượt hiển thị', 'chưa nhập')}/{values.get('Khoảng ngày tần suất', 'chưa nhập')} ngày"
                )
            elif frequency == "Không áp dụng":
                parts.append("Tần suất: Không áp dụng")
            else:
                parts.append("Tần suất: chưa chọn")
        if values.get("Ghi chú ngân sách"):
            parts.append(f"Ghi chú: {values['Ghi chú ngân sách']}")
        return " · ".join(parts)
    return ""


_PRESET_KEYS = {
    "audiences": "audiencePresets",
    "placements": "placementPresets",
    "budgets": "budgetPresets",
}
_CODE_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{2,63}$")
_WRITE_LOCK = threading.Lock()
_FUNNEL_STAGES = {"cold", "warm", "hot", "unknown"}
_AUDIENCE_SOURCES = {
    "Trang web",
    "Danh sách khách hàng",
    "Hoạt động trong ứng dụng",
    "Hoạt động offline",
    "Danh mục",
    "Video",
    "Trang cá nhân Instagram",
    "Mẫu tìm kiếm khách hàng tiềm năng",
    "Sự kiện",
    "Trải nghiệm tức thì",
    "Trang Facebook",
    "Bài niêm yết trên Facebook / Mua sắm",
}


def _catalog_key(kind: str) -> str:
    try:
        return _PRESET_KEYS[kind]
    except KeyError as exc:
        raise PresetValidationError("Loại bundle không hợp lệ.") from exc


def _clean_payload(payload: dict, *, expected_code: str | None = None, kind: str | None = None, strict: bool = False) -> dict:
    if not isinstance(payload, dict):
        raise PresetValidationError("Dữ liệu bundle phải là một đối tượng.")
    code = str(payload.get("code") or "").strip().upper()
    if expected_code is not None and code != expected_code:
        raise PresetValidationError("Mã bundle trong đường dẫn và nội dung không khớp.")
    if not _CODE_PATTERN.fullmatch(code):
        raise PresetValidationError("Mã bundle phải có 3–64 ký tự, chỉ gồm chữ in hoa, số và dấu gạch dưới.")
    name = str(payload.get("name") or "").strip()
    if not name:
        raise PresetValidationError("Tên bundle không được để trống.")
    notion_values = payload.get("notionValues", {})
    if not isinstance(notion_values, dict):
        raise PresetValidationError("Các thiết lập của bundle không hợp lệ.")
    notion_values = dict(notion_values)
    if strict and kind == "budgets":
        levels = {"Campaign", "Ad set"}
        budget_types = {"Daily", "Lifetime"}
        bid_strategies = {
            "Mức cao nhất (Highest volume)",
            "Mục tiêu chi phí trên mỗi kết quả",
            "Giới hạn giá thầu",
        }
        missing = []
        if notion_values.get("Cấp ngân sách") not in levels:
            missing.append("Cấp ngân sách")
        if notion_values.get("Loại ngân sách") not in budget_types:
            missing.append("Loại ngân sách")
        if notion_values.get("Chiến lược giá thầu") not in bid_strategies:
            missing.append("Chiến lược giá thầu")
        budget_type = notion_values.get("Loại ngân sách")
        try:
            amount = float(notion_values.get("Ngân sách/ngày") if budget_type == "Daily" else notion_values.get("Ngân sách trọn đời"))
        except (TypeError, ValueError):
            amount = 0
        if amount <= 0:
            missing.append("Ngân sách/ngày" if budget_type == "Daily" else "Ngân sách trọn đời")
        def positive_number(value: object) -> bool:
            try:
                return float(value) > 0
            except (TypeError, ValueError):
                return False
        strategy = notion_values.get("Chiến lược giá thầu")
        if strategy == "Mục tiêu chi phí trên mỗi kết quả" and not positive_number(notion_values.get("Mục tiêu chi phí/kết quả")):
            missing.append("Mục tiêu chi phí/kết quả")
        if strategy == "Giới hạn giá thầu" and not positive_number(notion_values.get("Giới hạn giá thầu")):
            missing.append("Giới hạn giá thầu")
        level = notion_values.get("Cấp ngân sách")
        frequency = notion_values.get("Kiểm soát tần suất")
        if level == "Ad set":
            notion_values["Kiểm soát tần suất"] = "Không áp dụng"
            for key in ("Chế độ tần suất", "Số lượt hiển thị", "Khoảng ngày tần suất"):
                notion_values.pop(key, None)
        elif level == "Campaign":
            notion_values["Chia sẻ ngân sách nhóm"] = "Không áp dụng"
            if not frequency or frequency == "Không áp dụng":
                for key in ("Chế độ tần suất", "Số lượt hiển thị", "Khoảng ngày tần suất"):
                    notion_values.pop(key, None)
        if budget_type == "Daily":
            notion_values.pop("Ngân sách trọn đời", None)
        elif budget_type == "Lifetime":
            notion_values.pop("Ngân sách/ngày", None)
        if strategy == "Mức cao nhất (Highest volume)":
            notion_values.pop("Mục tiêu chi phí/kết quả", None)
            notion_values.pop("Giới hạn giá thầu", None)
        elif strategy == "Mục tiêu chi phí trên mỗi kết quả":
            notion_values.pop("Giới hạn giá thầu", None)
        elif strategy == "Giới hạn giá thầu":
            notion_values.pop("Mục tiêu chi phí/kết quả", None)
        if missing:
            raise PresetValidationError("Bundle ngân sách còn thiếu: " + ", ".join(dict.fromkeys(missing)) + ".")
    if strict and kind == "audiences":
        audience_type = str(notion_values.get("Loại tệp đối tượng") or "").strip()
        missing = []
        if audience_type not in {"Tệp rộng", "Đối tượng tùy chỉnh", "Đối tượng tương tự"}:
            missing.append("Loại tệp đối tượng")
        if not str(notion_values.get("Vị trí địa lý") or "").strip():
            missing.append("Vị trí địa lý")
        if audience_type == "Đối tượng tùy chỉnh" and not (
            str(notion_values.get("Đối tượng tuỳ chỉnh") or "").strip()
            or (str(notion_values.get("Nguồn đối tượng") or "").strip() and str(notion_values.get("Ghi chú đối tượng") or "").strip())
        ):
            missing.append("Nguồn/đối tượng tùy chỉnh và ghi chú bàn giao")
        if (
            audience_type == "Đối tượng tùy chỉnh"
            and str(notion_values.get("Nguồn đối tượng") or "").strip() == "Trang web"
            and not re.match(
                r"^\d{5,20}:",
                str(notion_values.get("Pixel/Dataset Meta") or "").strip(),
            )
        ):
            missing.append("Pixel/Dataset Meta")
        if audience_type == "Đối tượng tương tự" and not str(notion_values.get("Đối tượng tương tự") or "").strip():
            missing.append("Đối tượng tương tự")
        if missing:
            raise PresetValidationError("Tệp đối tượng còn thiếu: " + ", ".join(missing) + ".")
    if strict and kind == "placements":
        platforms = str(notion_values.get("Nền tảng quảng cáo") or "").strip()
        device = str(notion_values.get("Thiết bị") or "").strip()
        positions = [str(notion_values.get(key) or "").strip() for key in ("Vị trí Facebook", "Vị trí Instagram", "Vị trí Messenger", "Vị trí Audience Network")]
        missing = []
        if not platforms: missing.append("Nền tảng quảng cáo")
        if not device: missing.append("Thiết bị")
        if not any(positions): missing.append("ít nhất một vị trí quảng cáo")
        if not str(notion_values.get("Ghi chú thiết bị") or "").strip(): missing.append("Ghi chú thiết bị (Android/iOS)")
        if missing:
            raise PresetValidationError("Vị trí quảng cáo còn thiếu: " + ", ".join(missing) + ".")
    audience_note = str(notion_values.get("Ghi chú đối tượng") or "").strip()
    if len(audience_note) > 2000:
        raise PresetValidationError("Ghi chú đối tượng không được vượt quá 2000 ký tự.")
    audience_source = str(notion_values.get("Nguồn đối tượng") or "").strip()
    if audience_source and audience_source not in _AUDIENCE_SOURCES:
        raise PresetValidationError("Nguồn đối tượng không thuộc danh sách nguồn Meta được hỗ trợ.")
    placement_note = str(notion_values.get("Ghi chú thiết bị") or "").strip()
    if len(placement_note) > 1000:
        raise PresetValidationError("Ghi chú thiết bị không được vượt quá 1000 ký tự.")
    cleaned = {
        "code": code,
        "name": name,
        "summary": _derived_summary(kind, notion_values) or str(payload.get("summary") or "").strip(),
        "notionValues": {
            str(key).strip(): value
            for key, value in notion_values.items()
            if str(key).strip() and value not in (None, "")
        },
    }
    if "funnelStage" in payload:
        requested_stage = str(payload.get("funnelStage") or "").strip().lower()
        cleaned["funnelStage"] = requested_stage if requested_stage in _FUNNEL_STAGES else "unknown"
    return cleaned


def list_presets(kind: str, path: str | Path = PLANNER_BUNDLES_PATH) -> list[dict]:
    key = _catalog_key(kind)
    # Keep the API/MCP preset list consistent with the Planner catalog.  The
    # origin metadata is derived at read time so it never pollutes the static
    # catalog or the user's runtime overlay.
    from .planner_service import public_catalog

    catalog = load_planner_bundles(path)
    items = deepcopy(public_catalog(catalog).get(kind, []))
    if kind in {"placements", "budgets"}:
        for item in items:
            values = item.get("notionValues") if isinstance(item.get("notionValues"), dict) else {}
            item["summary"] = _derived_summary(kind, values)
    return items


def _is_system_locked(kind: str, catalog: dict, code: str) -> bool:
    if kind != "audiences":
        return False
    from .planner_service import public_catalog

    return any(
        str(item.get("code") or "") == code and item.get("origin") == "system"
        for item in public_catalog(catalog).get(kind, [])
    )


def validate_preset_for_create(kind: str, payload: dict, path: str | Path = PLANNER_BUNDLES_PATH, *, strict: bool = False) -> dict:
    """Validate a new preset without writing it, for remote-write preflight."""
    key = _catalog_key(kind)
    preset = _clean_payload(payload, kind=kind, strict=strict)
    if any(item.get("code") == preset["code"] for item in load_planner_bundles(path).get(key, [])):
        raise PresetValidationError("Mã bundle này đã tồn tại.")
    return deepcopy(preset)


def create_preset(kind: str, payload: dict, path: str | Path = PLANNER_BUNDLES_PATH, *, strict: bool = False) -> dict:
    key = _catalog_key(kind)
    preset = _clean_payload(payload, kind=kind, strict=strict)
    preset.setdefault("funnelStage", "unknown")
    with _WRITE_LOCK:
        catalog = load_planner_bundles(path)
        items = catalog.setdefault(key, [])
        if any(item.get("code") == preset["code"] for item in items):
            raise PresetValidationError("Mã bundle này đã tồn tại.")
        items.append(preset)
        save_planner_bundles(catalog, path)
    return deepcopy(preset)


def create_audience_preset_from_meta(
    payload: dict,
    meta_audience: dict,
    path: str | Path = PLANNER_BUNDLES_PATH,
) -> dict:
    """Save a Meta audience as a Planner preset with its Meta ID locked in."""
    if not isinstance(meta_audience, dict):
        raise PresetValidationError("Tệp đối tượng Meta không hợp lệ.")
    audience_id = str(meta_audience.get("id") or "").strip()
    audience_name = str(meta_audience.get("name") or "").strip()
    if not audience_id.isdigit() or not audience_name:
        raise PresetValidationError("Tệp đối tượng Meta thiếu ID hoặc tên hợp lệ.")
    if not isinstance(payload, dict):
        raise PresetValidationError("Dữ liệu preset không hợp lệ.")

    notion_values = payload.get("notionValues") or {}
    if not isinstance(notion_values, dict):
        raise PresetValidationError("Các thiết lập của preset không hợp lệ.")
    notion_values = dict(notion_values)
    notion_values["Mẫu đối tượng"] = str(payload.get("name") or audience_name).strip()
    notion_values["Loại tệp đối tượng"] = "Đối tượng tùy chỉnh"
    notion_values["Đối tượng tuỳ chỉnh"] = f"{audience_id}:{audience_name}"
    notion_values.pop("Đối tượng tương tự", None)
    return create_preset("audiences", {**payload, "notionValues": notion_values}, path)


def update_preset(
    kind: str,
    code: str,
    payload: dict,
    path: str | Path = PLANNER_BUNDLES_PATH,
    *,
    strict: bool = False,
) -> dict:
    key = _catalog_key(kind)
    normalized_code = str(code).strip().upper()
    with _WRITE_LOCK:
        catalog = load_planner_bundles(path)
        items = catalog.setdefault(key, [])
        for index, existing in enumerate(items):
            if existing.get("code") == normalized_code:
                if _is_system_locked(kind, catalog, normalized_code):
                    raise PresetValidationError(
                        "Preset Meta/hệ thống là dữ liệu chỉ đọc; không thể sửa trong tool."
                    )
                existing_values = existing.get("notionValues")
                incoming_values = payload.get("notionValues") if isinstance(payload, dict) else None
                merged_payload = dict(payload) if isinstance(payload, dict) else payload
                if isinstance(existing_values, dict) and isinstance(incoming_values, dict):
                    merged_payload["notionValues"] = {**existing_values, **incoming_values}
                preset = _clean_payload(
                    merged_payload,
                    expected_code=normalized_code,
                    kind=kind,
                    strict=strict,
                )
                items[index] = {**existing, **preset}
                save_planner_bundles(catalog, path)
                return deepcopy(items[index])
    raise PresetValidationError("Không tìm thấy bundle cần cập nhật.")


def delete_preset(
    kind: str,
    code: str,
    path: str | Path = PLANNER_BUNDLES_PATH,
) -> dict:
    key = _catalog_key(kind)
    normalized_code = str(code).strip().upper()
    if not _CODE_PATTERN.fullmatch(normalized_code):
        raise PresetValidationError("Mã bundle cần xóa không hợp lệ.")
    with _WRITE_LOCK:
        catalog = load_planner_bundles(path)
        items = catalog.setdefault(key, [])
        for index, existing in enumerate(items):
            if existing.get("code") == normalized_code:
                if _is_system_locked(kind, catalog, normalized_code):
                    raise PresetValidationError(
                        "Preset Meta/hệ thống là dữ liệu chỉ đọc; không thể xóa trong tool."
                    )
                deleted = items.pop(index)
                save_planner_bundles(catalog, path)
                return deepcopy(deleted)
    raise PresetValidationError("Không tìm thấy bundle cần xóa.")
