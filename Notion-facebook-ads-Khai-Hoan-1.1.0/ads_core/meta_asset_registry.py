from __future__ import annotations

import json
from pathlib import Path
from typing import Any


DEFAULT_META_TEMPLATE_REGISTRY_PATH = (
    Path(__file__).resolve().parent.parent / ".web_state" / "meta_template_registry.json"
)


class MetaAssetRegistryError(ValueError):
    pass


def resolve_template_map(
    account_id: str,
    configured_map: dict[str, str],
    path: Path = DEFAULT_META_TEMPLATE_REGISTRY_PATH,
) -> dict[str, str]:
    """Overlay account-scoped, non-secret Meta template bindings.

    Environment configuration remains the fallback. Runtime bindings only
    apply to their exact ad account, preventing an ID from one account being
    reused silently in another.
    """
    merged = {str(code): str(asset_id) for code, asset_id in configured_map.items() if asset_id}
    registry_path = Path(path)
    if not registry_path.exists():
        return merged
    try:
        payload: Any = json.loads(registry_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MetaAssetRegistryError("Registry ad set mẫu Meta không đúng định dạng.") from exc
    if not isinstance(payload, dict) or payload.get("version") != 1:
        raise MetaAssetRegistryError("Registry ad set mẫu Meta không đúng phiên bản.")
    accounts = payload.get("accounts")
    if not isinstance(accounts, dict):
        raise MetaAssetRegistryError("Registry ad set mẫu Meta thiếu danh sách tài khoản.")
    account = accounts.get(account_id) or {}
    mappings = (account.get("adset_templates") or {}) if isinstance(account, dict) else {}
    if not isinstance(mappings, dict):
        raise MetaAssetRegistryError("Mapping ad set mẫu Meta của tài khoản không hợp lệ.")
    for code, asset_id in mappings.items():
        normalized_code = str(code or "").strip()
        normalized_id = str(asset_id or "").strip()
        if not normalized_code or not normalized_id.isdigit():
            raise MetaAssetRegistryError("Registry ad set mẫu Meta chứa mã hoặc ID không hợp lệ.")
        merged[normalized_code] = normalized_id
    return merged
