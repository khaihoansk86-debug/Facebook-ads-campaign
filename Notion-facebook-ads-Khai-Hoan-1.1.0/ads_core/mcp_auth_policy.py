from __future__ import annotations

from dataclasses import dataclass


AUTHENTICATED_IDENTITY_CONTEXT = "__kh_mcp_authenticated_identity"


@dataclass(frozen=True)
class McpToolAuthPolicy:
    access: str
    actor_field: str | None = None

    @property
    def is_write(self) -> bool:
        return self.access == "write"


TOOL_AUTH_POLICY: dict[str, McpToolAuthPolicy] = {
    "get_planner_catalog": McpToolAuthPolicy("read"),
    "get_planning_context": McpToolAuthPolicy("read"),
    "send_notion_sources_to_planner": McpToolAuthPolicy("write", "requested_by"),
    "get_funnel_map": McpToolAuthPolicy("read"),
    "get_page_posts": McpToolAuthPolicy("read"),
    "get_creative_previews": McpToolAuthPolicy("read"),
    "get_meta_audience_assets": McpToolAuthPolicy("read"),
    "get_saved_presets": McpToolAuthPolicy("read"),
    "get_campaign_work_items": McpToolAuthPolicy("read"),
    "get_meta_campaign_performance": McpToolAuthPolicy("read"),
    "get_meta_ads_analysis": McpToolAuthPolicy("read"),
    "attach_meta_campaign_to_flow": McpToolAuthPolicy("write", "requested_by"),
    "sync_campaign_register": McpToolAuthPolicy("write", "requested_by"),
    "create_audience_preset": McpToolAuthPolicy("write", "requested_by"),
    "create_placement_preset": McpToolAuthPolicy("write", "requested_by"),
    "create_budget_preset": McpToolAuthPolicy("write", "requested_by"),
    "update_saved_preset": McpToolAuthPolicy("write", "requested_by"),
    "delete_saved_preset": McpToolAuthPolicy("write", "requested_by"),
    "preview_planner_plan": McpToolAuthPolicy("read"),
    "preview_meta_publish_contract": McpToolAuthPolicy("read"),
    "submit_planner_review": McpToolAuthPolicy("write", "submitted_by"),
    "list_meta_errors": McpToolAuthPolicy("read"),
    "create_improvement_suggestion": McpToolAuthPolicy("write", "requested_by"),
    "list_improvement_suggestions": McpToolAuthPolicy("read"),
    "list_planner_reviews": McpToolAuthPolicy("read"),
    "get_planner_review": McpToolAuthPolicy("read"),
}


def tool_auth_policy(tool_name: str) -> McpToolAuthPolicy | None:
    return TOOL_AUTH_POLICY.get(str(tool_name or ""))


def tool_required_scopes(tool_name: str, read_scope: str, write_scope: str) -> frozenset[str]:
    policy = tool_auth_policy(tool_name)
    scopes = {read_scope}
    if policy is not None and policy.is_write:
        scopes.add(write_scope)
    return frozenset(scopes)
