from __future__ import annotations

from typing import Any
from ai_core.ai_client import AIClient
from ads_core.creative_preview_service import get_creative_previews
from ads_core.meta_service import MetaConfig
from ai_core.ai_ledger_service import record_ai_usage


def analyze_creatives_service(links: list[str], config: MetaConfig) -> dict[str, Any]:
    """Phân tích các bài viết bằng Gemini API và ghi nhận chi phí token vào sổ cái."""
    if not isinstance(links, list):
        links = []
    previews = get_creative_previews(links, config).get("previews", [])
    preview_map = {p.get("link"): p for p in previews if isinstance(p, dict)}

    client = AIClient()
    results = []
    total_prompt_tokens = 0
    total_completion_tokens = 0
    total_cost_usd = 0.0
    total_cost_vnd = 0.0

    for link in links:
        preview = preview_map.get(link, {})
        media_items = preview.get("media_items") or []
        if not media_items and preview.get("thumbnail_url"):
            media_items = [preview.get("thumbnail_url")]

        if media_items:
            analysis = client.analyze_creative(media_items)
            usage = analysis.get("usage", {})
            total_prompt_tokens += usage.get("prompt_tokens", 0)
            total_completion_tokens += usage.get("completion_tokens", 0)
            total_cost_usd += usage.get("cost_usd", 0.0)
            total_cost_vnd += usage.get("cost_vnd", 0.0)

            results.append({
                "link": link,
                "type": analysis.get("type", "unknown"),
                "reasoning": analysis.get("reasoning", ""),
                "usage": usage
            })
        else:
            results.append({
                "link": link,
                "type": "unknown",
                "reasoning": "Không lấy được hình ảnh để AI phân tích."
            })

    rounded_vnd = round(total_cost_vnd, 2)
    rounded_usd = round(total_cost_usd, 6)

    cumulative = record_ai_usage(
        prompt_tokens=total_prompt_tokens,
        completion_tokens=total_completion_tokens,
        cost_usd=rounded_usd,
        cost_vnd=rounded_vnd,
        calls=len(links)
    )

    return {
        "ok": True,
        "creative_analysis": results,
        "usage": {
            "prompt_tokens": total_prompt_tokens,
            "completion_tokens": total_completion_tokens,
            "total_tokens": total_prompt_tokens + total_completion_tokens,
            "cost_usd": rounded_usd,
            "cost_vnd": rounded_vnd,
            "formatted": f"{rounded_vnd:,.2f} đ (${rounded_usd:.5f} USD)"
        },
        "cumulative_ledger": cumulative
    }
