from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable


DEFAULT_RULES_PATH = Path(__file__).resolve().parent.parent / "config" / "meta_ads_business_rules.json"


@dataclass(frozen=True)
class MetaCompilerIssue:
    code: str
    message: str
    flow_position: int | None = None
    field: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "flow_position": self.flow_position,
            "field": self.field,
        }


class MetaCompilerError(ValueError):
    def __init__(self, issues: list[MetaCompilerIssue]):
        self.issues = issues
        details = "; ".join(issue.message for issue in issues[:5])
        if len(issues) > 5:
            details += f"; và {len(issues) - 5} lỗi khác"
        super().__init__(f"Trình biên dịch Meta chặn kế hoạch: {details}")


@lru_cache(maxsize=4)
def load_meta_compiler_rules(path: Path = DEFAULT_RULES_PATH) -> dict[str, Any]:
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MetaCompilerError(
            [MetaCompilerIssue("COMPILER_RULES_INVALID", "Không đọc được bộ quy tắc Meta Compiler đã duyệt.")]
        ) from exc
    compiler = payload.get("meta_compiler")
    if not isinstance(compiler, dict):
        raise MetaCompilerError(
            [MetaCompilerIssue("COMPILER_RULES_MISSING", "Bộ kiến thức chưa có quy tắc Meta Compiler.")]
        )
    return {
        "knowledge_version": str(payload.get("knowledge_version") or ""),
        **compiler,
    }


def _contract_for(flow: dict[str, Any], rules: dict[str, Any]) -> dict[str, Any]:
    position = int(flow.get("position") or 0) or None
    code = str(flow.get("adset_code") or "")
    contract = (rules.get("adset_contracts") or {}).get(code)
    if not isinstance(contract, dict):
        raise MetaCompilerError(
            [
                MetaCompilerIssue(
                    "ADSET_CONTRACT_MISSING",
                    f"Nhóm {code or 'không rõ mã'} chưa có hợp đồng Meta đã được duyệt; chỉ có thể lưu note, chưa được publish.",
                    position,
                    "adset_code",
                )
            ]
        )
    expected_goal = str(contract.get("performance_goal") or "").strip()
    actual_goal = str(flow.get("performance_goal") or "").strip()
    if expected_goal and actual_goal != expected_goal:
        raise MetaCompilerError(
            [
                MetaCompilerIssue(
                    "PERFORMANCE_GOAL_DRIFT",
                    f"Nhóm {code} đang ghi “{actual_goal or 'trống'}” nhưng hợp đồng chuẩn là “{expected_goal}”.",
                    position,
                    "performance_goal",
                )
            ]
        )
    return contract


def _compile_bid_strategy(flow: dict[str, Any], position: int | None) -> dict[str, Any]:
    requested = str(flow.get("bid_strategy") or "Mức cao nhất (Highest volume)").strip()
    if requested in {"Highest volume", "Mức cao nhất", "Mức cao nhất (Highest volume)"}:
        return {
            "tool_value": "Mức cao nhất (Highest volume)",
            "meta_value": "LOWEST_COST_WITHOUT_CAP",
            "remove_fields": ["bid_amount"],
        }
    raise MetaCompilerError(
        [
            MetaCompilerIssue(
                "BID_STRATEGY_UNSUPPORTED",
                f"Chiến lược “{requested}” chưa có mapping Meta đã kiểm chứng; Ads thủ cần xác nhận trước khi publish.",
                position,
                "bid_strategy",
            )
        ]
    )


def compile_tool_plan(
    plan: dict[str, Any],
    *,
    currency: str,
    template_map: dict[str, str],
    minor_amount: Callable[[Any, str], int],
    targeting_translator: Callable[[dict[str, Any]], dict[str, Any]],
    rules_path: Path = DEFAULT_RULES_PATH,
    allow_partial: bool = False,
) -> dict[str, Any]:
    """Compile validated Planner language into canonical Meta intent.

    This phase is pure: it reads versioned rules and returns an intermediate
    representation. It never calls Meta and never writes runtime state.
    """
    rules = load_meta_compiler_rules(Path(rules_path))
    campaign_objectives = rules.get("campaign_objectives") or {}
    flows: list[dict[str, Any]] = []
    blocked_flows: list[dict[str, Any]] = []
    issues: list[MetaCompilerIssue] = []
    warnings: list[MetaCompilerIssue] = []

    for flow in plan.get("flows") or []:
        position = int(flow.get("position") or 0) or None
        campaign_code = str(flow.get("campaign_code") or "")
        adset_code = str(flow.get("adset_code") or "")
        objective = str(campaign_objectives.get(campaign_code) or "")
        flow_issues: list[MetaCompilerIssue] = []
        if not objective:
            flow_issues.append(
                MetaCompilerIssue(
                    "CAMPAIGN_OBJECTIVE_MISSING",
                    f"Chiến dịch {campaign_code or 'không rõ mã'} chưa có objective Meta đã duyệt.",
                    position,
                    "campaign_code",
                )
            )
        contract: dict[str, Any] = {}
        bid: dict[str, Any] = {}
        if not flow_issues:
            try:
                contract = _contract_for(flow, rules)
                bid = _compile_bid_strategy(flow, position)
            except MetaCompilerError as exc:
                flow_issues.extend(exc.issues)

        template_id = str(template_map.get(adset_code) or "").strip()
        if not flow_issues and not template_id:
            flow_issues.append(
                MetaCompilerIssue(
                    "TEMPLATE_MAPPING_MISSING",
                    f"Nhóm {adset_code} chưa được gán ad set mẫu trong META_ADSET_TEMPLATE_MAP.",
                    position,
                    "source_adset_id",
                )
            )
        custom = flow.get("custom_budget_values") or {}
        if "Ngân sách trọn đời" in custom:
            budget_field, amount = "lifetime_budget", custom["Ngân sách trọn đời"]
        elif "Ngân sách/ngày" in custom:
            budget_field, amount = "daily_budget", custom["Ngân sách/ngày"]
        else:
            budget_field, amount = "", ""
            flow_issues.append(
                MetaCompilerIssue(
                    "BUDGET_MISSING",
                    "Mỗi cách chạy phải có ngân sách tùy chỉnh để dịch sang Meta.",
                    position,
                    "budget",
                )
            )

        if any(flow.get(key) not in (None, "") for key in ("frequency_count", "frequency_window_days")):
            flow_issues.append(
                MetaCompilerIssue(
                    "FREQUENCY_NOT_PUBLISHABLE",
                    "Kiểm soát tần suất hiện chỉ là note bàn giao và chưa được compiler publish lên Meta.",
                    position,
                    "frequency",
                )
            )

        if flow_issues:
            issues.extend(flow_issues)
            blocked_flows.append(
                {
                    "position": flow.get("position"),
                    "campaign_code": campaign_code,
                    "campaign_name": flow.get("campaign_name"),
                    "campaign_mode": flow.get("campaign_mode") or "new",
                    "meta_campaign_id": flow.get("meta_campaign_id"),
                    "objective": objective,
                    "adset_code": adset_code,
                    "adset_name": flow.get("adset_name"),
                    "status": "PAUSED",
                    "publish_level": "campaign" if objective else "none",
                    "issues": [issue.as_dict() for issue in flow_issues],
                }
            )
            continue

        placement_note = str(flow.get("placement_note") or "").strip()
        if placement_note:
            warnings.append(
                MetaCompilerIssue(
                    "OS_NOTE_NOT_COMPILED",
                    f"Ghi chú hệ điều hành “{placement_note}” chưa biến thành cấu hình Meta; Ads thủ phải kiểm tra bản PAUSED.",
                    position,
                    "placement_note",
                )
            )
        audience_note = str(flow.get("audience_note") or "").strip()
        if audience_note:
            warnings.append(
                MetaCompilerIssue(
                    "AUDIENCE_NOTE_NOT_COMPILED",
                    "Ghi chú đối tượng vẫn là thông tin bàn giao; chỉ ID tệp Meta hoặc targeting đã ánh xạ mới được đưa vào spec.",
                    position,
                    "audience_note",
                )
            )

        flows.append(
            {
                "position": flow["position"],
                "campaign_code": campaign_code,
                "campaign_name": flow["campaign_name"],
                "campaign_mode": flow.get("campaign_mode") or "new",
                "meta_campaign_id": flow.get("meta_campaign_id"),
                "objective": objective,
                "adset_code": adset_code,
                "adset_name": flow["adset_name"],
                "conversion_location": flow.get("conversion_location"),
                "performance_goal": flow.get("performance_goal"),
                "source_adset_id": template_id,
                "budget_field": budget_field,
                "budget_level": str(flow.get("budget_level") or "Ad set").strip(),
                "budget_major": str(amount),
                "budget_minor": minor_amount(amount, currency),
                "currency": currency,
                "start_time": flow.get("start_time"),
                "end_time": flow.get("end_time"),
                "targeting_overrides": targeting_translator(flow.get("notion_values") or {}),
                "status": "PAUSED",
                "bid_strategy": bid["tool_value"],
                "meta_bid_strategy": bid["meta_value"],
                "bid_strategy_remove_fields": bid["remove_fields"],
                "contract": {
                    "performance_goal": contract.get("performance_goal"),
                    "optimization_goals": list(contract.get("optimization_goals") or []),
                    "billing_events": list(contract.get("billing_events") or []),
                    "destination_types": list(contract.get("destination_types") or []),
                    "template_overrides": dict(contract.get("template_overrides") or {}),
                },
            }
        )

    if issues and not allow_partial:
        raise MetaCompilerError(issues)
    return {
        "compiler_version": str(rules.get("compiler_version") or ""),
        "knowledge_version": str(rules.get("knowledge_version") or ""),
        "status": "COMPILED_WITH_HANDOFF" if issues else "COMPILED",
        "issues": [issue.as_dict() for issue in issues],
        "warnings": [warning.as_dict() for warning in warnings],
        "flows": flows,
        "blocked_flows": blocked_flows,
    }


def bind_meta_templates(
    compiled: dict[str, Any],
    templates: dict[str, dict[str, Any]],
    *,
    allow_partial: bool = False,
) -> dict[str, Any]:
    """Bind Meta assets and reject semantic drift before any write occurs."""
    issues: list[MetaCompilerIssue] = []
    checks: list[dict[str, Any]] = []
    ready_flows: list[dict[str, Any]] = []
    blocked_flows = list(compiled.get("blocked_flows") or [])
    for flow in compiled.get("flows") or []:
        template_id = str(flow.get("source_adset_id") or "")
        template = templates.get(template_id) or {}
        spec = dict(template.get("create_spec") or {})
        position = int(flow.get("position") or 0) or None
        contract = flow.get("contract") or {}
        flow_issues: list[MetaCompilerIssue] = []
        if not template:
            flow_issues.append(
                MetaCompilerIssue(
                    "TEMPLATE_NOT_FOUND",
                    f"Không đọc được ad set mẫu Meta {template_id} cho nhóm {flow.get('adset_code') or 'không rõ mã'}.",
                    position,
                    "source_adset_id",
                )
            )
        template_overrides = contract.get("template_overrides") or {}
        allowed_override_fields = {"optimization_goal", "billing_event", "destination_type"}
        unknown_override_fields = sorted(set(template_overrides) - allowed_override_fields)
        if unknown_override_fields:
            flow_issues.append(
                MetaCompilerIssue(
                    "CONTRACT_TEMPLATE_OVERRIDE_INVALID",
                    f"Hợp đồng nhóm {flow.get('adset_code') or 'không rõ mã'} chứa trường ghi đè chưa được phép: {', '.join(unknown_override_fields)}.",
                    position,
                    "template_overrides",
                )
            )
        else:
            spec.update(template_overrides)
        comparisons = (
            ("optimization_goal", "optimization_goals", "mục tiêu tối ưu"),
            ("billing_event", "billing_events", "sự kiện tính phí"),
            ("destination_type", "destination_types", "đích chuyển đổi"),
        )
        for meta_field, contract_field, label in comparisons:
            expected = [str(value) for value in contract.get(contract_field) or [] if value]
            actual = str(spec.get(meta_field) or "")
            if expected and actual not in expected:
                flow_issues.append(
                    MetaCompilerIssue(
                        f"TEMPLATE_{meta_field.upper()}_MISMATCH",
                        f"Nhóm {flow['adset_code']} cần {label} {', '.join(expected)} nhưng mẫu Meta “{template.get('name') or template_id}” đang là {actual or 'trống'}.",
                        position,
                        meta_field,
                    )
                )
            elif template:
                checks.append(
                    {
                        "flow_position": position,
                        "field": meta_field,
                        "expected": expected,
                        "actual": actual,
                        "status": "MATCHED",
                    }
                )
        if flow_issues:
            issues.extend(flow_issues)
            blocked_flows.append(
                {
                    **flow,
                    "publish_level": "campaign" if flow.get("objective") else "none",
                    "issues": [issue.as_dict() for issue in flow_issues],
                }
            )
            continue
        if template:
            source_spec = dict(spec)
            for field in flow.get("bid_strategy_remove_fields") or []:
                source_spec.pop(field, None)
            source_spec["bid_strategy"] = flow["meta_bid_strategy"]
            if flow["meta_bid_strategy"] == "LOWEST_COST_WITHOUT_CAP":
                source_spec.pop("pacing_type", None)
            flow["source_adset"] = {**template, "create_spec": source_spec}
            ready_flows.append(flow)

    all_issues = [*(compiled.get("issues") or []), *[issue.as_dict() for issue in issues]]
    if issues and not allow_partial:
        raise MetaCompilerError(issues)
    return {
        **compiled,
        "status": "READY_WITH_HANDOFF" if all_issues else "READY_FOR_META_REVIEW",
        "issues": all_issues,
        "checks": checks,
        "flows": ready_flows,
        "blocked_flows": blocked_flows,
    }
