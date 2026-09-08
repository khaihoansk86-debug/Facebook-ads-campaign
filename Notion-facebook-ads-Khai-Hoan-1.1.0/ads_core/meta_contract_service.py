from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Callable

from ads_core.meta_service import MetaApiError, MetaConfig, MetaValidationError, preview_meta_plan
from ads_core.planner_service import PlannerValidationError
from ads_core.funnel_service import flow_page_gaps


META_READY = "META_READY"
META_READY_WITH_HANDOFF = "META_READY_WITH_HANDOFF"
META_BLOCKED = "META_BLOCKED"
META_CHECK_UNAVAILABLE = "META_CHECK_UNAVAILABLE"

MetaPreviewFunc = Callable[[dict[str, Any], MetaConfig], dict[str, Any]]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def meta_check_unavailable(
    reason: str,
    *,
    code: str = "META_CHECK_NOT_RUN",
) -> dict[str, Any]:
    return {
        "status": META_CHECK_UNAVAILABLE,
        "ok": False,
        "checked_at": _now(),
        "code": code,
        "message": str(reason or "Chưa chạy kiểm tra Meta dry-run.").strip()[:1000],
        "write_mode": "READ_ONLY",
        "can_publish": False,
        "issues": [
            {
                "code": code,
                "stage": "meta_check",
                "message": str(reason or "Chưa chạy kiểm tra Meta dry-run.").strip()[:1000],
            }
        ],
    }


def _compact_flow(flow: dict[str, Any]) -> dict[str, Any]:
    source_adset = flow.get("source_adset") if isinstance(flow.get("source_adset"), dict) else {}
    return {
        "position": flow.get("position"),
        "campaign_code": flow.get("campaign_code"),
        "campaign_name": flow.get("campaign_name"),
        "campaign_mode": flow.get("campaign_mode"),
        "meta_campaign_id": flow.get("meta_campaign_id"),
        "objective": flow.get("objective"),
        "adset_code": flow.get("adset_code"),
        "adset_name": flow.get("adset_name"),
        "performance_goal": flow.get("performance_goal"),
        "source_adset_id": flow.get("source_adset_id"),
        "source_adset_name": source_adset.get("name"),
        "budget_field": flow.get("budget_field"),
        "budget_level": flow.get("budget_level"),
        "budget_major": flow.get("budget_major"),
        "currency": flow.get("currency"),
        "links_count": len(flow.get("links") or []),
    }


def _compact_preview(preview: dict[str, Any]) -> dict[str, Any]:
    links = preview.get("links") if isinstance(preview.get("links"), list) else []
    compiler = preview.get("compiler") if isinstance(preview.get("compiler"), dict) else {}
    return {
        "write_mode": preview.get("write_mode") or "PAUSED_ONLY",
        "publish_status": preview.get("publish_status") or "PAUSED",
        "account": preview.get("account") if isinstance(preview.get("account"), dict) else {},
        "summary": preview.get("summary") if isinstance(preview.get("summary"), dict) else {},
        "compiler": {
            "version": compiler.get("version"),
            "knowledge_version": compiler.get("knowledge_version"),
            "status": compiler.get("status"),
            "checks": compiler.get("checks") or [],
            "warnings": compiler.get("warnings") or [],
            "issues": compiler.get("issues") or [],
        },
        "resolved_links": [
            {
                "url": item.get("url"),
                "object_story_id": item.get("object_story_id"),
            }
            for item in links
            if isinstance(item, dict)
        ],
        "flows": [
            _compact_flow(flow)
            for flow in (preview.get("flows") or [])
            if isinstance(flow, dict)
        ],
        "blocked_flows": [
            {
                **_compact_flow(flow),
                "publish_level": flow.get("publish_level") or "campaign",
                "issues": flow.get("issues") or [],
            }
            for flow in (preview.get("blocked_flows") or [])
            if isinstance(flow, dict)
        ],
    }


def _meta_validation_is_unavailable(message: str) -> bool:
    normalized = message.lower()
    return (
        "meta_access_token" in normalized
        or "meta_ad_account_id" in normalized
        or "thiếu cấu hình meta backend" in normalized
        or "backend chưa cấu hình" in normalized
    )


def _meta_api_is_unavailable(message: str) -> bool:
    normalized = message.lower()
    return "không thể kết nối meta api" in normalized or "timeout" in normalized


def _blocked_result(
    status: str,
    *,
    code: str,
    stage: str,
    message: str,
    exc: Exception,
) -> dict[str, Any]:
    safe_message = str(message or exc).strip()[:1000]
    return {
        "status": status,
        "ok": False,
        "checked_at": _now(),
        "code": code,
        "message": safe_message,
        "write_mode": "READ_ONLY",
        "can_publish": False,
        "issues": [
            {
                "code": code,
                "stage": stage,
                "message": safe_message,
                "error_type": exc.__class__.__name__,
            }
        ],
    }


def build_meta_publish_check(
    payload: dict[str, Any],
    config: MetaConfig,
    *,
    preview_func: MetaPreviewFunc = preview_meta_plan,
    include_preview: bool = False,
) -> dict[str, Any]:
    """Run the same read-only Meta preview used before publishing.

    This function does not create, update, activate, pause or delete Meta assets.
    It only calls the preview/compile path so GPT and reviewers can see whether
    a Planner snapshot is publishable as PAUSED before they approve it.
    """
    mixed_page_issues = flow_page_gaps(
        payload.get("flows") if isinstance(payload, dict) else [],
        payload.get("link_metadata") if isinstance(payload, dict) else {},
        payload.get("links") if isinstance(payload, dict) else [],
    )
    if mixed_page_issues:
        return {
            "status": META_BLOCKED,
            "ok": False,
            "checked_at": _now(),
            "code": "FLOW_MIXED_PAGES",
            "message": mixed_page_issues[0]["message"],
            "write_mode": "READ_ONLY",
            "can_publish": False,
            "issues": mixed_page_issues,
        }
    try:
        preview = preview_func(deepcopy(payload), config)
    except PlannerValidationError as exc:
        return _blocked_result(
            META_BLOCKED,
            code="PLANNER_INVALID",
            stage="planner",
            message=str(exc),
            exc=exc,
        )
    except MetaValidationError as exc:
        message = str(exc)
        if _meta_validation_is_unavailable(message):
            return _blocked_result(
                META_CHECK_UNAVAILABLE,
                code="META_CONFIG_UNAVAILABLE",
                stage="meta_config",
                message=message,
                exc=exc,
            )
        return _blocked_result(
            META_BLOCKED,
            code="META_VALIDATION_BLOCKED",
            stage="meta_validation",
            message=message,
            exc=exc,
        )
    except MetaApiError as exc:
        message = str(exc)
        category = str(getattr(exc, "category", "") or "").strip().upper()
        unavailable = category in {
            "META_SOCKET_BLOCKED",
            "META_NETWORK_TIMEOUT",
            "META_DNS_ERROR",
            "META_TLS_ERROR",
            "META_CONNECTION_RESET",
            "META_NETWORK_ERROR",
            "META_RATE_LIMITED",
        } or _meta_api_is_unavailable(message)
        return _blocked_result(
            META_CHECK_UNAVAILABLE if unavailable else META_BLOCKED,
            code=category or ("META_API_UNAVAILABLE" if unavailable else "META_API_BLOCKED"),
            stage="meta_api",
            message=message,
            exc=exc,
        )
    except Exception as exc:
        return _blocked_result(
            META_CHECK_UNAVAILABLE,
            code="META_CHECK_EXCEPTION",
            stage="meta_check",
            message=str(exc),
            exc=exc,
        )

    compact = _compact_preview(preview)
    compiler_issues = compact["compiler"].get("issues") or []
    blocked_issues = [
        issue
        for flow in compact.get("blocked_flows") or []
        for issue in flow.get("issues") or []
    ]
    issues = [*compiler_issues, *blocked_issues]
    deduplicated_issues: list[dict[str, Any]] = []
    seen_issues: set[tuple[Any, Any, Any]] = set()
    for issue in issues:
        if not isinstance(issue, dict):
            continue
        key = (issue.get("code"), issue.get("flow_position"), issue.get("message"))
        if key in seen_issues:
            continue
        seen_issues.add(key)
        deduplicated_issues.append(issue)
    has_handoff = bool(deduplicated_issues or compact.get("blocked_flows"))
    can_publish = bool(compact.get("flows")) or any(
        flow.get("objective") and flow.get("publish_level") != "none"
        for flow in compact.get("blocked_flows") or []
    )
    status = META_READY_WITH_HANDOFF if has_handoff and can_publish else (META_READY if can_publish else META_BLOCKED)
    result = {
        "status": status,
        "ok": can_publish,
        "checked_at": _now(),
        "code": status,
        "message": (
            "Có thể tạo phần hợp lệ lên Meta ở trạng thái PAUSED; phần chưa tương thích sẽ được ghi rõ để Ads thủ hoàn thiện trong Ads Manager."
            if has_handoff and can_publish
            else (
                "Kế hoạch đã qua dry-run Meta: account, bài viết, campaign/ad set mẫu và hợp đồng compiler đều sẵn sàng để publish PAUSED."
                if can_publish
                else "Không có campaign hoặc flow nào đủ thông tin để tạo an toàn trên Meta."
            )
        ),
        "can_publish": can_publish,
        "issues": deduplicated_issues,
        **compact,
    }
    if include_preview:
        result["preview"] = preview
    return result
