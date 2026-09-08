from __future__ import annotations

from typing import Any, Callable

from .meta_service import (
    MetaConfig,
    MetaValidationError,
    create_page_engagement_audience,
    create_website_custom_audience,
)
from .preset_service import (
    PresetValidationError,
    create_audience_preset_from_meta,
    validate_preset_for_create,
)


AudienceCreator = Callable[[dict[str, Any], MetaConfig], dict[str, Any]]
PresetValidator = Callable[[str, dict[str, Any]], Any]
PresetSaver = Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]


def create_and_save_meta_audience(
    payload: dict[str, Any],
    config: MetaConfig,
    *,
    validate_preset: PresetValidator = validate_preset_for_create,
    create_page_audience: AudienceCreator = create_page_engagement_audience,
    create_website_audience: AudienceCreator = create_website_custom_audience,
    save_preset: PresetSaver = create_audience_preset_from_meta,
) -> dict[str, Any]:
    """Create one supported Meta audience and persist its Planner preset.

    The local preset is always validated before the first remote Meta write.
    HTTP authorization remains the responsibility of the caller.
    """
    if not isinstance(payload, dict):
        raise MetaValidationError("Dữ liệu tạo tệp đối tượng không hợp lệ.")
    preset_payload = payload.get("preset")
    if not isinstance(preset_payload, dict):
        raise PresetValidationError("Cần cấu hình preset để lưu tệp vào Planner.")

    validate_preset("audiences", preset_payload)
    source_type = str(payload.get("source_type") or "page").strip().lower()
    if source_type == "website":
        audience = create_website_audience(payload, config)
    elif source_type == "page":
        audience = create_page_audience(payload, config)
    else:
        raise MetaValidationError(
            "Nguồn này hiện chỉ hỗ trợ lưu note bàn giao, chưa tạo tự động trên Meta."
        )

    preset = save_preset(preset_payload, audience)
    return {"audience": audience, "preset": preset, "saved": True}
