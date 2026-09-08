from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CATALOG = ROOT / "config" / "planner_bundles.json"


def suggest(item: dict, campaigns: dict[str, dict]) -> tuple[str, str]:
    current = str(item.get("funnelStage") or "").strip().lower()
    if current in {"cold", "warm", "hot"}:
        return current, "đã gán"
    text = " ".join(str(item.get(key) or "") for key in ("code", "name", "summary")).casefold()
    hot_terms = ("đã nhắn", "tin nhắn", "remarketing", "đã mua", "purchase", "chốt")
    warm_terms = ("tương tác", "xem video", "thruplay", "page", "ấm")
    cold_terms = ("khách lạnh", "nhận biết", "lạnh", "broad")
    if any(term in text for term in hot_terms):
        return "hot", "từ khóa mô tả"
    if any(term in text for term in warm_terms):
        return "warm", "từ khóa mô tả"
    if any(term in text for term in cold_terms):
        return "cold", "từ khóa mô tả"
    campaign = campaigns.get(str(item.get("campaignBundleCode") or ""), {})
    objective = str(campaign.get("objectiveCode") or "").upper()
    fallback = {"AWARENESS": "cold", "TRAFFIC": "cold", "ENGAGEMENT": "cold", "LEADS": "hot", "SALES": "hot"}
    return fallback.get(objective, "unknown"), "fallback objective" if objective in fallback else "chưa đủ dữ liệu"


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="In gợi ý tầng phễu; không sửa catalog.")
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    args = parser.parse_args()
    catalog = json.loads(args.catalog.read_text(encoding="utf-8"))
    campaigns = {str(item.get("code")): item for item in catalog.get("campaignBundles", [])}
    print("code\tloại\ttầng gợi ý\tcơ sở\ttên")
    for kind, key in (("adset", "adSetBundles"), ("audience", "audiencePresets")):
        for item in catalog.get(key, []):
            stage, basis = suggest(item, campaigns)
            print(f"{item.get('code','')}\t{kind}\t{stage}\t{basis}\t{item.get('name','')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
