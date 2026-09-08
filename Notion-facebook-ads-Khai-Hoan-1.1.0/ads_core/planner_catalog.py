from __future__ import annotations

import json
import os
import threading
from copy import deepcopy
from pathlib import Path


PLANNER_BUNDLES_PATH = Path(__file__).resolve().parent.parent / "config" / "planner_bundles.json"
DEFAULT_USER_BUNDLES_PATH = (
    Path(__file__).resolve().parent.parent / ".web_state" / "planner_user_bundles.json"
)
USER_MANAGED_KEYS = (
    "audiencePresets",
    "datasetPresets",
    "budgetPresets",
    "placementPresets",
)
_CATALOG_LOCK = threading.RLock()

EMPTY_CATALOG = {
    "campaignBundles": [],
    "adSetBundles": [],
    "audiencePresets": [],
    "datasetPresets": [],
    "budgetPresets": [],
    "placementPresets": [],
    "funnelBlueprints": [],
}


def _same_path(left: Path, right: Path) -> bool:
    return left.resolve(strict=False) == right.resolve(strict=False)


def _selected_runtime_path(planner_path: Path, runtime_path: str | Path | None) -> Path | None:
    if runtime_path is not None:
        normalized = str(runtime_path).strip()
        if normalized.casefold() in {"disabled", "none", "false", "0"}:
            return None
        return Path(runtime_path)
    if _same_path(planner_path, PLANNER_BUNDLES_PATH):
        configured = os.environ.get("PLANNER_USER_BUNDLES_PATH", "").strip()
        if configured.casefold() in {"disabled", "none", "false", "0"}:
            return None
        if configured:
            return Path(configured)
        return DEFAULT_USER_BUNDLES_PATH
    return None


def _read_catalog(path: Path) -> dict:
    if not path.exists():
        return deepcopy(EMPTY_CATALOG)
    catalog = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(catalog, dict):
        raise ValueError("Catalog Planner phải là một đối tượng JSON.")
    return catalog


def _merge_user_overlay(catalog: dict, overlay: dict) -> dict:
    if overlay.get("version") != 1 or not isinstance(overlay.get("presets"), dict):
        raise ValueError("Kho bundle người dùng không đúng định dạng.")
    merged = deepcopy(catalog)
    for key in USER_MANAGED_KEYS:
        changes = overlay["presets"].get(key) or {}
        if not isinstance(changes, dict):
            raise ValueError("Kho bundle người dùng không đúng định dạng.")
        deleted_codes = {str(code) for code in changes.get("deleted_codes") or []}
        upserts = changes.get("upserts") or []
        if not isinstance(upserts, list):
            raise ValueError("Kho bundle người dùng không đúng định dạng.")
        pending = {
            str(item.get("code")): deepcopy(item)
            for item in upserts
            if isinstance(item, dict) and item.get("code")
        }
        items = []
        for item in merged.get(key) or []:
            code = str(item.get("code") or "")
            if code in deleted_codes:
                continue
            items.append(pending.pop(code, deepcopy(item)))
        items.extend(pending.values())
        merged[key] = items
    return merged


def _build_user_overlay(catalog: dict, static_catalog: dict) -> dict:
    presets = {}
    for key in USER_MANAGED_KEYS:
        base_items = static_catalog.get(key) or []
        target_items = catalog.get(key) or []
        base_by_code = {
            str(item.get("code")): item
            for item in base_items
            if isinstance(item, dict) and item.get("code")
        }
        target_codes = {
            str(item.get("code"))
            for item in target_items
            if isinstance(item, dict) and item.get("code")
        }
        presets[key] = {
            "upserts": [
                deepcopy(item)
                for item in target_items
                if isinstance(item, dict)
                and item.get("code")
                and base_by_code.get(str(item.get("code"))) != item
            ],
            "deleted_codes": sorted(set(base_by_code) - target_codes),
        }
    return {"version": 1, "presets": presets}


def _write_json_atomic(path: Path, payload: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f"{path.suffix}.tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)
    return path


def load_planner_bundles(path=PLANNER_BUNDLES_PATH, *, runtime_path=None):
    with _CATALOG_LOCK:
        planner_path = Path(path)
        catalog = _read_catalog(planner_path)
        selected_runtime = _selected_runtime_path(planner_path, runtime_path)
        if selected_runtime is None or not selected_runtime.exists():
            return catalog
        overlay = json.loads(selected_runtime.read_text(encoding="utf-8"))
        if not isinstance(overlay, dict):
            raise ValueError("Kho bundle người dùng không đúng định dạng.")
        return _merge_user_overlay(catalog, overlay)


def save_planner_bundles(catalog, path=PLANNER_BUNDLES_PATH, *, runtime_path=None):
    with _CATALOG_LOCK:
        planner_path = Path(path)
        selected_runtime = _selected_runtime_path(planner_path, runtime_path)
        if selected_runtime is None:
            return _write_json_atomic(planner_path, catalog)
        static_catalog = _read_catalog(planner_path)
        overlay = _build_user_overlay(catalog, static_catalog)
        return _write_json_atomic(selected_runtime, overlay)


def planner_campaign_bundles(path=PLANNER_BUNDLES_PATH):
    return load_planner_bundles(path).get("campaignBundles", [])


def planner_adset_bundles(campaign_bundle_code=None, path=PLANNER_BUNDLES_PATH):
    bundles = load_planner_bundles(path).get("adSetBundles", [])
    if not campaign_bundle_code:
        return bundles
    return [bundle for bundle in bundles if bundle.get("campaignBundleCode") == campaign_bundle_code]


def planner_audience_presets(campaign_bundle_code=None, path=PLANNER_BUNDLES_PATH):
    catalog = load_planner_bundles(path)
    presets = catalog.get("audiencePresets", [])
    if not campaign_bundle_code:
        return presets
    campaign = next(
        (item for item in catalog.get("campaignBundles", []) if item.get("code") == campaign_bundle_code),
        None,
    )
    if not campaign:
        return []
    allowed_codes = set(campaign.get("allowedAudiencePresetCodes", []))
    return [preset for preset in presets if preset.get("code") in allowed_codes]
