from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import quote


APP_ROOT = Path(__file__).resolve().parent.parent
KNOWLEDGE_ROOT = APP_ROOT / "skills" / "khai-hoan-meta-ads-planning" / "references"
KNOWLEDGE_ASSETS_ROOT = APP_ROOT / "skills" / "khai-hoan-meta-ads-planning" / "assets"
RULES_PATH = APP_ROOT / "config" / "meta_ads_business_rules.json"
QUICK_GUIDES_PATH = APP_ROOT / "config" / "meta_ads_quick_guides.json"
MAX_KNOWLEDGE_CHARS = 18_000

CORE_REFERENCES = (
    "product-principles.md",
    "audience-taxonomy.md",
)
TAB_REFERENCES = {
    "planner": ("khai-hoan-funnel.md", "planner-analysis.md", "placement-planning.md", "budget-and-bidding.md", "decision-examples.md"),
    "audiences": ("decision-examples.md",),
    "placements": ("placement-planning.md", "planner-analysis.md"),
    "budgets": ("budget-and-bidding.md", "planner-analysis.md", "decision-examples.md"),
    "reviews": ("khai-hoan-funnel.md", "planner-analysis.md", "budget-and-bidding.md"),
    "delivery": ("product-principles.md",),
}


class KnowledgeValidationError(ValueError):
    pass


def _read_text(path: Path) -> str:
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8").strip()


def load_business_rules() -> dict[str, Any]:
    if not RULES_PATH.is_file():
        return {}
    payload = json.loads(RULES_PATH.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Bộ quy tắc Meta Ads phải là một object JSON.")
    return payload


def load_quick_guides() -> dict[str, Any]:
    if not QUICK_GUIDES_PATH.is_file():
        raise KnowledgeValidationError("Chưa có bộ kiến thức nhanh trong source.")
    payload = json.loads(QUICK_GUIDES_PATH.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("guides"), dict):
        raise KnowledgeValidationError("Bộ kiến thức nhanh không hợp lệ.")
    rules_version = str(load_business_rules().get("knowledge_version") or "")
    if str(payload.get("knowledge_version") or "") != rules_version:
        raise KnowledgeValidationError("Phiên bản kiến thức nhanh chưa khớp bộ quy tắc AI.")
    return payload


def get_quick_guide(tab: str) -> dict[str, Any]:
    active_tab = str(tab or "planner").strip().lower()
    payload = load_quick_guides()
    guide = payload["guides"].get(active_tab)
    if not isinstance(guide, dict):
        raise KnowledgeValidationError("Tab này chưa có kiến thức nhanh.")
    normalized = json.loads(json.dumps(guide, ensure_ascii=False))
    for illustration in normalized.get("illustrations", []):
        filename = str(illustration.get("file") or "")
        illustration["asset_url"] = f"/api/knowledge/assets/{quote(filename)}"
    return {
        "tab": active_tab,
        "knowledge_version": payload["knowledge_version"],
        "reviewed_at": payload.get("reviewed_at"),
        "guide": normalized,
    }


def get_knowledge_asset(filename: str) -> dict[str, Any]:
    safe_name = str(filename or "").strip()
    if not safe_name or Path(safe_name).name != safe_name or not safe_name.lower().endswith(".png"):
        raise KnowledgeValidationError("Hình kiến thức không hợp lệ.")
    payload = load_quick_guides()
    allowed = {
        str(item.get("file") or "")
        for guide in payload["guides"].values()
        for item in guide.get("illustrations", [])
        if isinstance(item, dict)
    }
    if safe_name not in allowed:
        raise KnowledgeValidationError("Hình kiến thức không tồn tại trong danh mục.")
    path = KNOWLEDGE_ASSETS_ROOT / safe_name
    if not path.is_file():
        raise KnowledgeValidationError("Chưa tìm thấy file hình kiến thức.")
    return {"filename": safe_name, "content_type": "image/png", "content": path.read_bytes()}


SCOPE_RULE_KEYS = {
    "audiences": ("audience_builder", "custom_audience_sources", "lookalike_audience", "inference_rules"),
    "placements": ("placement_planning", "inference_rules"),
    "budgets": ("budget_and_bidding", "inference_rules"),
    "planner": ("audience_builder", "budget_and_bidding", "placement_planning", "inference_rules"),
    "reviews": ("inference_rules", "budget_and_bidding", "placement_planning"),
    "delivery": ("inference_rules",),
    "general": ("inference_rules",),
}


def build_knowledge_context(context: dict[str, Any] | None = None, *, scope: str | None = None) -> str:
    """Build trusted Meta Ads context, limited to the current Copilot intent."""
    active_tab = str((context or {}).get("activeTab") or "planner").strip().lower()
    selected_scope = str(scope or (context or {}).get("knowledgeScope") or active_tab).strip().lower()
    if selected_scope not in SCOPE_RULE_KEYS:
        selected_scope = "general"
    filenames = list(CORE_REFERENCES)
    for filename in TAB_REFERENCES.get(active_tab, ()):
        if filename not in filenames:
            filenames.append(filename)

    rules = load_business_rules()
    scoped_rules = {
        key: rules[key]
        for key in SCOPE_RULE_KEYS[selected_scope]
        if key in rules
    }
    sections = [
        "BỘ KIẾN THỨC META ADS ĐÃ ĐƯỢC DUYỆT (nguồn tin cậy trong source):",
        f"Phạm vi kiến thức hiện tại: {selected_scope}",
        json.dumps(scoped_rules, ensure_ascii=False, indent=2),
    ]
    for filename in filenames:
        content = _read_text(KNOWLEDGE_ROOT / filename)
        if content:
            sections.extend((f"\n--- {filename} ---", content))

    result = "\n".join(sections)
    if len(result) > MAX_KNOWLEDGE_CHARS:
        return result[:MAX_KNOWLEDGE_CHARS] + "\n[Đã cắt bớt tài liệu theo giới hạn ngữ cảnh]"
    return result
