#!/usr/bin/env python3
"""Private MCP surface for the Khai Hoan Ads Planner.

The server exposes planning, review handoff, and operational diagnostics. It
never exposes Meta publish, approval, activation, deletion, or secret-management
tools. It supports newline-delimited JSON-RPC
over stdio and an authenticated Streamable HTTP-compatible endpoint for trusted
LAN clients.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import threading
import time
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from typing import Any, Callable

import bulk_ads_tool as tool
from ads_core.campaign_tracking_service import (
    attach_meta_campaign,
    get_account_ads_analysis,
    get_campaign_performance,
    list_campaign_work_items,
    record_review_handoff,
    sync_campaign_tracking_to_notion,
)
from ads_core.creative_preview_service import get_creative_previews, get_page_posts_by_date
from ads_core.funnel_service import build_funnel_snapshot
from ads_core.meta_contract_service import build_meta_publish_check, meta_check_unavailable
from ads_core.meta_service import (
    MetaApiError,
    MetaConfig,
    MetaValidationError,
    get_meta_audiences,
    get_meta_campaigns,
    get_meta_connection_assets,
    page_hints_from_link_metadata,
)
from ads_core.mcp_auth_policy import TOOL_AUTH_POLICY, tool_auth_policy
from ads_core.mcp_http_transport import (
    McpAuthenticatedIdentity,
    McpHttpIdentity,
    create_mcp_http_server,
    load_allowed_origins,
    load_identities,
    trusted_identity_from_request,
)
from ads_core.mcp_oauth import McpOAuthConfig, McpOAuthIdentity, McpOAuthJwtVerifier, load_mcp_auth_mode
from ads_core.notion_source_inbox_service import (
    NotionSourceInboxValidationError,
    receive_notion_sources,
)
from ads_core.mcp_skill_catalog import (
    McpSkillCatalogError,
    get_skill,
    list_skills,
    read_skill_resource,
)
from ads_core.ops_insight_service import (
    OpsInsightValidationError,
    create_improvement_suggestion,
    list_improvement_suggestions,
    list_meta_errors,
)
from ads_core.planning_context_service import (
    PlanningContextError,
    get_live_planner_context,
    get_planning_context,
)
from ads_core.planner_service import PlannerValidationError, preview_plan, public_catalog, clean_plan_destination
from ads_core.preset_service import PresetValidationError, create_preset, delete_preset, list_presets, update_preset
from ads_core.review_service import (
    DEFAULT_REVIEW_STORE_PATH,
    ReviewValidationError,
    get_review,
    list_reviews,
    submit_review,
)
from ads_core.ai_activity_service import (
    DEFAULT_AI_ACTIVITY_PATH,
    AiActivityValidationError,
    list_ai_activities,
    list_ai_decisions,
    record_ai_activity,
    record_ai_decision,
)
from ads_core.page_workspace_service import (
    DEFAULT_PAGE_WORKSPACES_PATH,
    PageWorkspaceValidationError,
    list_page_workspaces,
    select_active_page_workspace,
    upsert_page_workspace,
)
from ads_core.content_hub_bridge import (
    DEFAULT_FEEDBACK_LEDGER_PATH,
    ContentHubBridgeError,
    fetch_content_hub_posts,
    push_ads_feedback_to_content_hub,
)
from ads_core.page_audit_service import (
    DEFAULT_PAGE_AUDITS_PATH,
    PageAuditValidationError,
    get_page_audit,
    ingest_page_scan,
    list_page_audits,
    run_page_ocr_and_audit,
    scan_page_via_meta_api,
)


APP_DIR = Path(__file__).resolve().parent
ENV_PATH = APP_DIR / ".env"
DEFAULT_AUDIT_PATH = APP_DIR / ".web_state" / "mcp_audit.jsonl"
SERVER_NAME = "khai-hoan-ads-planner"
SERVER_VERSION = "0.3.0"
PROTOCOL_VERSION = "2025-06-18"
_AUDIT_LOCK = threading.Lock()


@dataclass(frozen=True)
class McpInvocationContext:
    identity: McpAuthenticatedIdentity | None
    request_id: str | int | None


_INVOCATION_CONTEXT: ContextVar[McpInvocationContext | None] = ContextVar(
    "mcp_invocation_context",
    default=None,
)

AUDIENCE_NOTION_FIELDS = {
    "Mẫu đối tượng",
    "Loại tệp đối tượng",
    "Vị trí địa lý",
    "Tuổi kiểm soát min",
    "Ngôn ngữ",
    "Loại trừ đối tượng",
    "Đối tượng tuỳ chỉnh",
    "Đối tượng tương tự",
    "Nguồn đối tượng",
    "Pixel/Dataset Meta",
    "Ghi chú đối tượng",
    "Tuổi min",
    "Tuổi max",
    "Giới tính",
    "Nhắm mục tiêu chi tiết",
}
PLACEMENT_NOTION_FIELDS = {
    "Nền tảng quảng cáo",
    "Vị trí Facebook",
    "Vị trí Instagram",
    "Vị trí Messenger",
    "Vị trí Audience Network",
    "Thiết bị",
    "Mở rộng nhắm chọn",
    "Ghi chú thiết bị",
}
BUDGET_NOTION_FIELDS = {
    "Cấp ngân sách",
    "Loại ngân sách",
    "Ngân sách/ngày",
    "Ngân sách trọn đời",
    "Đơn vị tiền tệ",  # Khóa cũ, chỉ để tương thích ngược.
    "Số ngày chạy",
    "Chiến lược giá thầu",
    "Mục tiêu chi phí/kết quả",
    "Giới hạn giá thầu",
    "Chia sẻ ngân sách nhóm",
    "Kiểm soát tần suất",
    "Chế độ tần suất",
    "Số lượt hiển thị",
    "Khoảng ngày tần suất",
    "Ghi chú ngân sách",
}


class McpToolError(ValueError):
    pass


def _object_schema(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
        "additionalProperties": False,
    }


CONTENT_REF_SCHEMA = _object_schema(
    {
        "type": {"type": "string", "enum": ["notion_view", "notion_page"]},
        "id": {"type": "string", "minLength": 1, "maxLength": 80},
        "url": {"type": "string", "minLength": 1, "maxLength": 2048},
        "name": {"type": "string", "maxLength": 200},
        "page_id": {"type": "string", "maxLength": 80},
        "page_name": {"type": "string", "maxLength": 160},
        "funnel_stage": {"type": "string", "enum": ["cold", "warm", "hot", "unknown"]},
        "scope_note": {"type": "string", "maxLength": 1000},
        "source_url": {"type": "string", "maxLength": 2048},
        "source_name": {"type": "string", "maxLength": 200},
        "summary": {"type": "string", "maxLength": 1000},
    },
    ["type", "id", "url"],
)


FLOW_SCHEMA = _object_schema(
    {
        "campaign_code": {"type": "string", "minLength": 3, "maxLength": 64},
        "adset_code": {"type": "string", "minLength": 3, "maxLength": 64},
        "audience_codes": {
            "type": "array",
            "items": {"type": "string", "minLength": 3, "maxLength": 64},
            "minItems": 1,
            "maxItems": 20,
        },
        "dataset_code": {"type": "string", "maxLength": 64},
        "budget_code": {"type": "string", "maxLength": 64},
        "budget_type": {"type": "string", "maxLength": 50},
        "custom_budget_values": {"type": "object", "additionalProperties": True},
        "start_time": {"type": ["string", "null"], "maxLength": 40},
        "end_time": {"type": ["string", "null"], "maxLength": 40},
        "placement_code": {"type": "string", "maxLength": 64},
        "creative_mode": {"type": "string", "enum": ["existing_post", "new_creative"]},
        "campaign_mode": {"type": "string", "enum": ["new", "existing"]},
        "meta_campaign_id": {"type": ["string", "null"], "maxLength": 32},
        "content_note": {"type": "string", "maxLength": 2000},
        "ai_note": {"type": "string", "maxLength": 2000},
        "operator_note": {"type": "string", "maxLength": 2000},
        "handoff_status": {
            "type": "string",
            "enum": ["DRAFT", "READY_FOR_REVIEW", "NEEDS_CHANGES"],
        },
        "link_urls": {
            "type": "array",
            "items": {"type": "string", "maxLength": 2048},
            "maxItems": 100,
        },
        "content_ref_ids": {
            "type": "array",
            "items": {"type": "string", "minLength": 1, "maxLength": 80},
            "maxItems": 100,
        },
    },
    ["campaign_code", "adset_code", "audience_codes", "placement_code"],
)


def _planner_payload_schema(*, include_submitter: bool) -> dict[str, Any]:
    properties: dict[str, Any] = {
        "links": {
            "type": "array",
            "items": {"type": "string", "maxLength": 2048},
            "maxItems": 100,
        },
        "content_refs": {"type": "array", "items": CONTENT_REF_SCHEMA, "maxItems": 100},
        "flows": {"type": "array", "items": FLOW_SCHEMA, "minItems": 1, "maxItems": 100},
        "ad_name": {"type": "string", "maxLength": 200},
        "plan_name": {"type": "string", "maxLength": 200, "description": "Tên kế hoạch do người dùng sửa được: Cách lập | Page | Mục tiêu | Chủ đề | YYYY-MM-DD. Khác ad_name; không đổi tên tài sản Meta."},
        "plan_destination": _object_schema({
            "account_id": {"type": "string", "pattern": "^(act_)?[0-9]+$", "maxLength": 36},
            "account_name": {"type": "string", "maxLength": 200},
            "page_id": {"type": "string", "pattern": "^[0-9]+$", "maxLength": 32},
            "page_name": {"type": "string", "maxLength": 200},
        }),
        "plan_note": {"type": "string", "maxLength": 4000},
        "link_metadata": {
            "type": "object",
            "description": "Nhãn Page theo từng link để resolve đúng bài khi kế hoạch dùng nhiều Page.",
            "additionalProperties": {
                "type": "object",
                "properties": {
                    "page_id": {"type": "string", "maxLength": 80},
                    "page_name": {"type": "string", "maxLength": 160},
                },
                "additionalProperties": False,
            },
        },
    }
    required = ["links", "flows"]
    if include_submitter:
        properties["submitted_by"] = {
            "type": "string",
            "minLength": 1,
            "maxLength": 100,
            "description": "Tên nhân viên yêu cầu gửi kế hoạch, dùng cho nhật ký nội bộ.",
        }
        required.append("submitted_by")
    return _object_schema(properties, required)


PRESET_PROPERTIES = {
    "code": {
        "type": "string",
        "pattern": "^[A-Z][A-Z0-9_]{2,63}$",
        "description": "Mã duy nhất viết hoa, ví dụ AUD_WOMEN_25_45_PT.",
    },
    "name": {"type": "string", "minLength": 1, "maxLength": 200},
    "summary": {"type": "string", "maxLength": 1000},
    "notion_values": {
        "type": "object",
        "description": "Các trường nghiệp vụ đúng tên đang dùng trong catalog Planner.",
        "additionalProperties": True,
    },
    "requested_by": {
        "type": "string",
        "minLength": 1,
        "maxLength": 100,
        "description": "Tên nhân viên yêu cầu lưu preset, dùng cho nhật ký nội bộ.",
    },
}


TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_meta_connection_assets",
        "title": "Đọc tài khoản quảng cáo và Page",
        "description": "Đọc tài khoản đang cấu hình và danh sách tài khoản/Page token nhìn thấy. Gọi trước khi chọn Page cho kế hoạch. Không đổi tài khoản, không trả token; Page không mặc nhiên thuộc tài khoản đang dùng. Warnings nghĩa là danh sách có thể chưa đầy đủ.",
        "inputSchema": _object_schema({}),
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
    },
    {
        "name": "get_planner_catalog",
        "title": "Đọc catalog Planner",
        "description": (
            "Dùng khi cần hiểu các campaign, nhóm quảng cáo, đối tượng, ngân sách hoặc vị trí "
            "đang được Planner Khải Hoàn hỗ trợ trước khi đề xuất cấu hình."
        ),
        "inputSchema": _object_schema(
            {
                "sections": {
                    "type": "array",
                    "items": {
                        "type": "string",
                        "enum": ["campaigns", "adsets", "audiences", "datasets", "budgets", "placements"],
                    },
                    "minItems": 1,
                    "maxItems": 6,
                },
                "campaign_code": {
                    "type": "string",
                    "maxLength": 64,
                    "description": "Nếu có, chỉ trả ad set và audience được campaign này cho phép.",
                },
            }
        ),
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "get_planning_context",
        "title": "Đọc ngữ cảnh lập kế hoạch thông minh",
        "description": (
            "Dùng trước khi GPT tư vấn chiến lược, tạo tệp đối tượng, placement, ngân sách hoặc plan. "
            "Tool trả về gói ngữ cảnh gọn gồm quy tắc Meta Ads đã duyệt của Khải Hoàn, giới hạn hiện tại của tool, "
            "checklist suy luận và tóm tắt catalog/preset đang có để GPT kết hợp với kiến thức Meta Ads phổ thông."
        ),
        "inputSchema": _object_schema(
            {
                "intent": {
                    "type": "string",
                    "maxLength": 2000,
                    "description": "Yêu cầu tự nhiên của người dùng, ví dụ chiến lược tệp khách hàng hoặc phễu muốn tạo.",
                },
                "focus": {
                    "type": "array",
                    "items": {
                        "type": "string",
                        "enum": ["audience", "funnel", "planner", "budget", "placement", "creative", "publish"],
                    },
                    "maxItems": 7,
                },
                "catalog_limit": {"type": "integer", "minimum": 1, "maximum": 30, "default": 8},
                "live_session_id": {
                    "type": "string",
                    "maxLength": 80,
                    "description": "Mã phiên Planner live nếu người dùng copy từ tool; bỏ trống để đọc phiên web được đồng bộ gần nhất.",
                },
            }
        ),
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "get_funnel_map",
        "title": "Đọc bản đồ phễu",
        "description": "Xếp flow Planner vào Phễu lớn, giữa, cuối và cảnh báo tầng thiếu hoặc nguy cơ chồng lấn.",
        "inputSchema": _object_schema({
            "live_session_id": {"type": "string", "maxLength": 80}
        }),
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": True,
        },
    },
    {
        "name": "send_notion_sources_to_planner",
        "title": "Tương thích cũ: gửi nguồn Notion vào Planner",
        "description": (
            "Đường tương thích cũ; giao diện hiện tại không hiển thị hàng chờ Notion. Không dùng cho Planner hiện tại. "
            "Với luồng mới, ChatGPT đưa từng bài Notion vào content_refs, gọi preview_planner_plan rồi gọi submit_planner_review sau khi người dùng đồng ý. "
            "Chỉ dùng tool này nếu cần khởi tạo lại một Planner web cũ. "
            "Phải gửi cả link nguồn và từng bài cụ thể đã lấy (tên + link bài) để người dùng chọn trong Planner; "
            "không chỉ gửi link folder rỗng. Tool không tự quét Notion và không tạo quảng cáo Meta."
        ),
        "inputSchema": _object_schema(
            {
                "sources": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 50,
                    "items": _object_schema(
                        {
                            "url": {"type": "string", "minLength": 1, "maxLength": 2048},
                            "name": {"type": "string", "maxLength": 200},
                            "page_id": {"type": "string", "maxLength": 80},
                            "page_name": {"type": "string", "maxLength": 160},
                            "funnel_stage": {"type": "string", "enum": ["cold", "warm", "hot", "unknown"]},
                            "scope_note": {"type": "string", "maxLength": 1000},
                            "items": {
                                "type": "array",
                                "minItems": 1,
                                "maxItems": 100,
                                "description": "Từng bài ChatGPT đã đọc trong nguồn; gửi tên và link bài cụ thể, không chỉ gửi link folder/view.",
                                "items": _object_schema(
                                    {
                                        "url": {"type": "string", "minLength": 1, "maxLength": 2048},
                                        "name": {"type": "string", "minLength": 1, "maxLength": 200},
                                        "content_type": {"type": "string", "enum": ["notion_page"]},
                                        "summary": {"type": "string", "maxLength": 1000},
                                    },
                                    ["url", "name"],
                                ),
                            },
                        },
                        ["url", "items"],
                    ),
                },
                "requested_by": PRESET_PROPERTIES["requested_by"],
            },
            ["sources", "requested_by"],
        ),
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "get_page_posts",
        "title": "Lấy bài viết Page theo ngày",
        "description": (
            "Dùng khi cần lấy nội dung, ngày đăng, thumbnail và permalink các bài đã xuất bản "
            "trên Page trong khoảng ngày Việt Nam. Tối đa 90 ngày mỗi lần."
        ),
        "inputSchema": _object_schema(
            {
                "page_id": {"type": "string", "pattern": "^[0-9]+$", "maxLength": 32, "description": "Page ID đã chọn từ get_meta_connection_assets; bỏ trống để dùng Page mặc định."},
                "since": {"type": "string", "format": "date", "description": "Ngày bắt đầu YYYY-MM-DD."},
                "until": {"type": "string", "format": "date", "description": "Ngày kết thúc YYYY-MM-DD, có tính ngày này."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 50},
            },
            ["since", "until"],
        ),
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": True,
        },
    },
    {
        "name": "get_creative_previews",
        "title": "Đọc creative preview theo link",
        "description": (
            "Dùng khi GPT cần xem nội dung, loại media, thumbnail và media_items của các bài đang lập plan. "
            "Ưu tiên truyền links rõ ràng; live_session_id chỉ là fallback khi người dùng đang mở Planner song song."
        ),
        "inputSchema": _object_schema(
            {
                "links": {
                    "type": "array",
                    "items": {"type": "string", "maxLength": 2048},
                    "maxItems": 100,
                    "description": "Danh sách link bài viết Facebook cần đọc creative. Bỏ trống để fallback sang live context.",
                },
                "live_session_id": {
                    "type": "string",
                    "maxLength": 80,
                    "description": "Mã phiên Planner live nếu muốn lấy các bài đang chọn trong giao diện.",
                },
                "selected_only": {
                    "type": "boolean",
                    "default": True,
                    "description": "Khi dùng live context, chỉ lấy bài đang tick chọn thay vì toàn bộ link trong Planner.",
                },
                "refresh": {
                    "type": "boolean",
                    "default": False,
                    "description": "Bỏ cache preview và đọc lại từ Meta nếu cần.",
                },
                "page_hints": {
                    "type": "object",
                    "description": "Page ID theo từng link khi đọc creative của nhiều Page ngoài live context.",
                    "additionalProperties": {"type": "string", "maxLength": 80},
                },
            }
        ),
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": True,
        },
    },
    {
        "name": "get_meta_audience_assets",
        "title": "Đọc tài sản đối tượng Meta",
        "description": (
            "Dùng trước khi đề xuất Đối tượng tùy chỉnh hoặc Đối tượng tương tự để lấy đúng ID "
            "tài sản hiện có trong tài khoản quảng cáo. Không trả token."
        ),
        "inputSchema": _object_schema(
            {
                "kind": {"type": "string", "enum": ["all", "custom", "lookalike"], "default": "all"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 50},
            }
        ),
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": True,
        },
    },
    {
        "name": "get_saved_presets",
        "title": "Đọc preset đã lưu",
        "description": "Dùng để xem các tệp đối tượng, vị trí quảng cáo hoặc ngân sách đã được lưu trong Planner.",
        "inputSchema": _object_schema(
            {"kind": {"type": "string", "enum": ["audiences", "placements", "budgets"]}},
            ["kind"],
        ),
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "get_campaign_work_items",
        "title": "Đọc sổ triển khai Campaign",
        "description": "Đọc từng flow đã giao, Campaign Meta đã gắn, trạng thái thực tế, Page, link nội dung, cảnh báo và trạng thái đồng bộ Notion.",
        "inputSchema": _object_schema({
            "review_id": {"type": "string", "maxLength": 32}
        }),
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    },
    {
        "name": "get_meta_campaign_performance",
        "title": "Đọc hiệu quả Campaign Meta",
        "description": (
            "Đọc cây Campaign → Nhóm quảng cáo → Quảng cáo và số liệu Meta theo tổng quan, ngày, "
            "tuổi/giới tính, quốc gia, khu vực, vị trí và thiết bị. Chỉ GET Meta, không thay đổi quảng cáo."
        ),
        "inputSchema": _object_schema({
            "campaign_id": {"type": "string", "pattern": "^[0-9]+$", "maxLength": 32},
            "date_preset": {
                "type": "string",
                "enum": ["today", "yesterday", "last_7d", "last_14d", "last_30d", "this_month", "last_month", "maximum"],
                "default": "last_30d",
            },
        }, ["campaign_id"]),
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
    },
    {
        "name": "get_meta_ads_analysis",
        "title": "Phân tích toàn bộ quảng cáo Meta",
        "description": (
            "Đọc toàn bộ cây Campaign → Nhóm quảng cáo → Quảng cáo trong phạm vi chọn, gồm số liệu tổng quan, ngày, "
            "tuổi/giới tính, địa lý, vị trí và thiết bị. Trả gợi ý có bằng chứng cho Ads thủ; không tự bật, tắt hoặc sửa Meta."
        ),
        "inputSchema": _object_schema({
            "date_preset": {
                "type": "string",
                "enum": ["today", "yesterday", "last_7d", "last_14d", "last_30d", "this_month", "last_month", "maximum"],
                "default": "last_30d",
            },
            "campaign_status": {"type": "string", "enum": ["ACTIVE", "ALL"], "default": "ACTIVE"},
        }),
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
    },
    {
        "name": "attach_meta_campaign_to_flow",
        "title": "Gắn Campaign Meta vào flow",
        "description": "Gắn Campaign ID do Ads thủ đã tạo vào đúng flow. Tool chỉ GET Meta để kiểm tra tài khoản, Page và mục tiêu; không tạo, sửa, bật hoặc xóa quảng cáo.",
        "inputSchema": _object_schema({
            "work_item_key": {"type": "string", "minLength": 3, "maxLength": 80},
            "campaign_id": {"type": "string", "pattern": "^[0-9]+$", "maxLength": 32},
            "requested_by": PRESET_PROPERTIES["requested_by"],
        }, ["work_item_key", "campaign_id", "requested_by"]),
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
    },
    {
        "name": "sync_campaign_register",
        "title": "Đồng bộ sổ Campaign",
        "description": "Yêu cầu tool GET trạng thái Campaign đã gắn và cập nhật sổ Notion. Không ghi Meta.",
        "inputSchema": _object_schema({
            "requested_by": PRESET_PROPERTIES["requested_by"],
        }, ["requested_by"]),
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
    },
    {
        "name": "create_audience_preset",
        "title": "Lưu tệp đối tượng",
        "description": (
            "Dùng sau khi người dùng đã xem và đồng ý đề xuất để lưu một tệp đối tượng mới vào Planner. "
            "Hãy gọi get_planner_catalog sections=[audiences] trước để dùng đúng tên trường và tránh trùng mã."
        ),
        "inputSchema": _object_schema(PRESET_PROPERTIES, ["code", "name", "summary", "notion_values", "requested_by"]),
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
    },
    {
        "name": "create_placement_preset",
        "title": "Lưu vị trí quảng cáo",
        "description": (
            "Dùng sau khi người dùng đã xem và đồng ý đề xuất để lưu một preset vị trí quảng cáo mới vào Planner. "
            "Hãy gọi get_planner_catalog sections=[placements] trước để dùng đúng tên trường và tránh trùng mã."
        ),
        "inputSchema": _object_schema(PRESET_PROPERTIES, ["code", "name", "summary", "notion_values", "requested_by"]),
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
    },
    {
        "name": "create_budget_preset",
        "title": "Lưu ngân sách",
        "description": (
            "Lưu bundle ngân sách dùng chung vào Planner sau khi người dùng xác nhận đủ cấp ngân sách, loại ngân sách, "
            "số tiền, số ngày, tiền tệ tài khoản, giá thầu và các lựa chọn chia sẻ/tần suất liên quan."
        ),
        "inputSchema": _object_schema(PRESET_PROPERTIES, ["code", "name", "summary", "notion_values", "requested_by"]),
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
    },
    {
        "name": "update_saved_preset",
        "title": "Cập nhật bundle đã lưu",
        "description": (
            "Cập nhật một bundle do tool lưu. Phải đọc get_saved_presets trước, giữ nguyên code và được người dùng xác nhận nội dung mới. "
            "Không dùng cho mẫu hệ thống hoặc tài sản Meta chỉ đọc."
        ),
        "inputSchema": _object_schema(
            {
                "kind": {"type": "string", "enum": ["audiences", "placements", "budgets"]},
                **PRESET_PROPERTIES,
            },
            ["kind", "code", "name", "summary", "notion_values", "requested_by"],
        ),
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    },
    {
        "name": "delete_saved_preset",
        "title": "Xóa preset đã lưu trong tool",
        "description": (
            "Xóa một preset do người dùng tạo hoặc mẫu nội bộ có thể xóa khỏi Planner. "
            "Phải gọi get_saved_presets trước và chỉ thực hiện khi người dùng xác nhận rõ. "
            "Không xóa preset Meta/hệ thống và không xóa bất kỳ tài sản nào trên Meta."
        ),
        "inputSchema": _object_schema(
            {
                "kind": {"type": "string", "enum": ["audiences", "placements", "budgets"]},
                "code": PRESET_PROPERTIES["code"],
                "confirm_delete": {
                    "type": "boolean",
                    "description": "Phải là true sau khi người dùng xác nhận xóa preset trong tool.",
                },
                "requested_by": PRESET_PROPERTIES["requested_by"],
            },
            ["kind", "code", "confirm_delete", "requested_by"],
        ),
        "annotations": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": False, "openWorldHint": False},
    },
    {
        "name": "preview_planner_plan",
        "title": "Kiểm tra kế hoạch Planner",
        "description": (
            "Dùng để kiểm tra cấu trúc Campaign → Nhóm quảng cáo → Quảng cáo và các lỗi nghiệp vụ. "
            "Chấp nhận bài Facebook, link nguồn notion_view hoặc từng bài notion_page do người dùng đã chọn. "
            "Chỉ đọc, không lưu và không tạo gì trên Meta."
        ),
        "inputSchema": _planner_payload_schema(include_submitter=False),
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "preview_meta_publish_contract",
        "title": "Kiểm tra dry-run Meta trước khi gửi duyệt",
        "description": (
            "Dùng trước khi submit_planner_review để đối chiếu kế hoạch Planner với Meta thật: account, currency, "
            "object_story_id, campaign cũ, ad set mẫu và hợp đồng compiler. Chỉ dùng cho flow có bài Facebook; "
            "không gọi cho kế hoạch chỉ dùng bài Notion vì Ads thủ sẽ hoàn thiện creative. "
            "Chỉ đọc, không lưu review và không tạo tài sản Meta."
        ),
        "inputSchema": _planner_payload_schema(include_submitter=False),
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": True,
        },
    },
    {
        "name": "submit_planner_review",
        "title": "Gửi phiếu cho Ads thủ",
        "description": (
            "Chỉ dùng sau khi người dùng xác nhận cây kế hoạch. Lưu snapshot bàn giao để Ads thủ "
            "đọc và chủ động triển khai trong Ads Manager. Với Notion, GPT phải gửi từng bài đã đọc bằng "
            "content_refs kiểu notion_page, giữ source_url của folder/view, rồi gán vào flow bằng content_ref_ids; không đưa link Notion vào links. "
            "Không duyệt và không tạo quảng cáo trên Meta. Phiếu vừa gửi có trạng thái nghiệp vụ Mới giao (NEW), "
            "không phải chưa duyệt hay đang chờ AI xử lý."
        ),
        "inputSchema": _planner_payload_schema(include_submitter=True),
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    },
    {
        "name": "list_meta_errors",
        "title": "Xem lỗi Meta gần đây",
        "description": (
            "Dùng khi GPT hoặc Ads thủ cần xem các lỗi tạo Campaign/Ad set/Ad gần đây để biết camp nào chưa lên được, "
            "lỗi ở tầng nào và cần con người sửa gì. Chỉ đọc sổ lỗi nội bộ, không gọi Meta và không thay đổi dữ liệu."
        ),
        "inputSchema": _object_schema(
            {
                "status": {
                    "type": "string",
                    "enum": ["ALL", "OPEN", "ACKNOWLEDGED", "RESOLVED"],
                    "default": "OPEN",
                },
                "category": {
                    "type": "string",
                    "enum": [
                        "ALL",
                        "META_CONNECTION",
                        "META_DELIVERY_CONFIG",
                        "META_PERMISSION",
                        "META_TEMPLATE",
                        "META_CREATIVE",
                        "META_ADSET",
                        "META_CAMPAIGN",
                        "META_PUBLISH",
                    ],
                    "default": "ALL",
                },
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
            }
        ),
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "create_improvement_suggestion",
        "title": "Ghi đề xuất cải tiến tool",
        "description": (
            "Dùng sau khi GPT phát hiện lỗi lặp lại hoặc điểm vận hành chưa hợp lý. Tool chỉ ghi đề xuất cho Codex/developer xem sau; "
            "không tự sửa source, không tự đổi cấu hình và không tác động Meta."
        ),
        "inputSchema": _object_schema(
            {
                "area": {
                    "type": "string",
                    "enum": ["ui", "meta", "compiler", "mcp", "workflow", "knowledge", "ops"],
                },
                "priority": {"type": "string", "enum": ["P0", "P1", "P2", "P3"], "default": "P2"},
                "title": {"type": "string", "minLength": 1, "maxLength": 160},
                "problem": {"type": "string", "minLength": 1, "maxLength": 1500},
                "proposed_change": {"type": "string", "minLength": 1, "maxLength": 1500},
                "evidence_review_id": {"type": "string", "maxLength": 64},
                "evidence_error_id": {"type": "string", "maxLength": 64},
                "requested_by": {"type": "string", "minLength": 1, "maxLength": 100},
            },
            ["area", "title", "problem", "proposed_change", "requested_by"],
        ),
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
    },
    {
        "name": "list_improvement_suggestions",
        "title": "Xem đề xuất cải tiến tool",
        "description": "Dùng để xem các đề xuất cải tiến do GPT/người vận hành đã ghi lại cho Codex/developer xử lý.",
        "inputSchema": _object_schema(
            {
                "status": {"type": "string", "enum": ["ALL", "PROPOSED", "ACCEPTED", "DONE", "REJECTED"], "default": "ALL"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
            }
        ),
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "list_planner_reviews",
        "title": "Xem danh sách phiếu bàn giao",
        "description": "Dùng để theo dõi các kế hoạch đã gửi cho Ads thủ; không trả payload chi tiết.",
        "inputSchema": _object_schema(
            {
                "status": {
                    "type": "string",
                    "enum": ["ALL", "NEW", "ACCEPTED", "NEEDS_CHANGES", "IN_PROGRESS", "NEEDS_ATTENTION", "META_READY"],
                    "default": "ALL",
                },
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20},
            }
        ),
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "get_planner_review",
        "title": "Xem chi tiết phiếu bàn giao",
        "description": "Dùng khi cần xem cây và cấu hình chi tiết của một phiếu theo review_id.",
        "inputSchema": _object_schema(
            {"review_id": {"type": "string", "pattern": "^[a-f0-9]{32}$"}},
            ["review_id"],
        ),
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "list_page_workspaces",
        "title": "Xem danh sách Page Workspace (Multi-Page)",
        "description": "Trả về tất cả Facebook Page, Ad Account, Pixel và trần ngân sách đang được quản lý cùng active_page_id.",
        "inputSchema": _object_schema({}),
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "upsert_page_workspace",
        "title": "Đăng ký hoặc cập nhật Page Workspace",
        "description": "Thêm mới hoặc cập nhật cấu hình một Facebook Page (page_id, page_name, ad_account_id, pixel_id, content_hub_channel, daily_budget_cap).",
        "inputSchema": _object_schema(
            {
                "page_id": {"type": "string", "minLength": 1, "maxLength": 64},
                "page_name": {"type": "string", "minLength": 1, "maxLength": 160},
                "ad_account_id": {"type": "string", "maxLength": 64},
                "pixel_id": {"type": "string", "maxLength": 64},
                "content_hub_channel": {"type": "string", "maxLength": 120},
                "daily_budget_cap": {"type": "number", "minimum": 0},
                "default_geo": {"type": "string", "maxLength": 200},
                "funnel_notes": {"type": "string", "maxLength": 1000},
                "status": {"type": "string", "enum": ["ACTIVE", "PAUSED", "ARCHIVED"], "default": "ACTIVE"},
                "set_active": {"type": "boolean", "default": False},
                "requested_by": {"type": "string", "maxLength": 80},
            },
            ["page_id", "page_name"],
        ),
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    },
    {
        "name": "select_active_page_workspace",
        "title": "Chuyển Page Workspace đang làm việc",
        "description": "Chọn active_page_id để đồng bộ ngữ cảnh làm việc giữa AI và giao diện quan sát AI Console.",
        "inputSchema": _object_schema(
            {
                "page_id": {"type": "string", "minLength": 1, "maxLength": 64},
                "requested_by": {"type": "string", "maxLength": 80},
            },
            ["page_id"],
        ),
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    },
    {
        "name": "get_content_hub_posts",
        "title": "Lấy bài đã đăng từ Content Hub",
        "description": "Kéo danh sách bài viết từ Content Hub (mặc định http://127.0.0.1:8896) để AI chọn bài đưa vào kế hoạch quảng cáo.",
        "inputSchema": _object_schema(
            {
                "page_id": {"type": "string", "maxLength": 64},
                "channel": {"type": "string", "maxLength": 120},
                "status": {"type": "string", "maxLength": 64},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 30},
            }
        ),
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
    },
    {
        "name": "push_ads_feedback_to_content_hub",
        "title": "Gửi kết quả Ads (WINNER/LOSER) về Content Hub",
        "description": "Đồng bộ kết quả chạy quảng cáo của một bài viết (verdict, spend, cost_per_result, ctr) ngược về Content Hub và lưu sổ cái cục bộ.",
        "inputSchema": _object_schema(
            {
                "verdict": {"type": "string", "enum": ["WINNER", "LOSER", "RUNNING", "PAUSED", "FATIGUED", "TESTING"]},
                "summary": {"type": "string", "minLength": 1, "maxLength": 1000},
                "post_id": {"type": "string", "maxLength": 120},
                "post_url": {"type": "string", "maxLength": 500},
                "page_id": {"type": "string", "maxLength": 64},
                "campaign_id": {"type": "string", "maxLength": 64},
                "ad_id": {"type": "string", "maxLength": 64},
                "spend": {"type": "number", "minimum": 0},
                "cost_per_result": {"type": "number", "minimum": 0},
                "ctr": {"type": "number", "minimum": 0},
                "requested_by": {"type": "string", "maxLength": 80},
            },
            ["verdict", "summary"],
        ),
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": True},
    },
    {
        "name": "get_ai_activity_log",
        "title": "Xem nhật ký thao tác và khuyến nghị AI",
        "description": "Đọc các thao tác MCP gần nhất và danh sách khuyến nghị AI đang hiển thị cho con người trên AI Console.",
        "inputSchema": _object_schema(
            {
                "page_id": {"type": "string", "maxLength": 64},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 30},
            }
        ),
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    },
    {
        "name": "log_ai_decision",
        "title": "Ghi bản phân tích và khuyến nghị AI lên AI Console",
        "description": "Dùng để AI công bố bản đánh giá Page/Campaign, danh sách bài nên chọn, hoặc đề xuất Scale/Kill/Refresh lên màn hình cho con người duyệt.",
        "inputSchema": _object_schema(
            {
                "title": {"type": "string", "minLength": 1, "maxLength": 200},
                "summary": {"type": "string", "minLength": 1, "maxLength": 1500},
                "decision_type": {
                    "type": "string",
                    "enum": ["SELECT_POSTS", "FUNNEL_PLAN", "SCALE", "PAUSE", "REFRESH", "BUDGET_SHIFT", "AUDIT", "GENERAL"],
                    "default": "GENERAL",
                },
                "confidence": {"type": "string", "enum": ["HIGH", "MEDIUM", "LOW"], "default": "MEDIUM"},
                "rationale": {"type": "string", "maxLength": 1500},
                "recommended_actions": {"type": "array", "items": {"type": "string", "maxLength": 300}, "maxItems": 15},
                "metrics_snapshot": {"type": "object"},
                "page_id": {"type": "string", "maxLength": 64},
                "campaign_id": {"type": "string", "maxLength": 64},
                "review_id": {"type": "string", "maxLength": 64},
                "requested_by": {"type": "string", "maxLength": 80},
            },
            ["title", "summary"],
        ),
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
    },
    {
        "name": "ingest_page_scan",
        "title": "Nạp dữ liệu lướt Page (Chrome/API) vào hệ thống",
        "description": "Bước 1 của quy trình AI-first: lưu danh sách bài viết vừa lướt trên Page (post_url, caption, image_urls, ocr_text, reactions, comments, shares, views) để chạy OCR và phân tích hướng chạy Ads.",
        "inputSchema": _object_schema(
            {
                "page_id": {"type": "string", "maxLength": 64},
                "page_name": {"type": "string", "maxLength": 160},
                "page_url": {"type": "string", "maxLength": 400},
                "followers": {"type": "integer", "minimum": 0},
                "likes": {"type": "integer", "minimum": 0},
                "source": {"type": "string", "maxLength": 60, "default": "chrome_extension"},
                "posts": {"type": "array", "minItems": 1, "maxItems": 60, "items": {"type": "object"}},
                "auto_analyze": {"type": "boolean", "default": False},
                "requested_by": {"type": "string", "maxLength": 80},
            },
            ["posts"],
        ),
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
    },
    {
        "name": "run_page_ocr_and_audit",
        "title": "Chạy OCR ảnh/creative và phân tích hướng chạy Ads cho Page",
        "description": "Chạy Gemini Vision OCR đọc chữ trên ảnh bài viết của một phiên quét Page (scan_id), chấm điểm từng bài, phân tầng T1/T2/T3, chỉ ra hướng chạy hợp lý và bài nên lên Ads ngay.",
        "inputSchema": _object_schema(
            {
                "scan_id": {"type": "string", "minLength": 1, "maxLength": 64},
                "max_ocr_posts": {"type": "integer", "minimum": 0, "maximum": 30, "default": 15},
                "run_vision_ocr": {"type": "boolean", "default": True},
                "requested_by": {"type": "string", "maxLength": 80},
            },
            ["scan_id"],
        ),
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": True},
    },
    {
        "name": "scan_page_via_meta_api",
        "title": "Quét toàn bộ bài + ảnh (subattachments) + video Page qua Meta Graph API & OCR",
        "description": "Dùng System User Token kéo 100% ảnh gốc (kể cả bài 3-5-10 hình) và video/reel (kèm source .mp4 & views) từ Meta Graph API, chạy Gemini Vision OCR và ra chiến thuật chạy Ads tối ưu cho từng bài.",
        "inputSchema": _object_schema(
            {
                "page_id": {"type": "string", "maxLength": 64},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20},
                "auto_analyze": {"type": "boolean", "default": True},
                "max_ocr_posts": {"type": "integer", "minimum": 0, "maximum": 30, "default": 10},
                "run_vision_ocr": {"type": "boolean", "default": True},
                "requested_by": {"type": "string", "maxLength": 80},
            }
        ),
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": True},
    },
    {
        "name": "get_page_audits",
        "title": "Xem kết quả lướt Page, OCR và phân tích hướng chạy Ads",
        "description": "Đọc danh sách các phiên quét Page hoặc chi tiết 1 phiên theo scan_id (kèm chữ OCR, điểm chấm từng bài, hướng chạy và lỗ hổng nội dung).",
        "inputSchema": _object_schema(
            {
                "scan_id": {"type": "string", "maxLength": 64},
                "page_id": {"type": "string", "maxLength": 64},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 15},
            }
        ),
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    },
]


# ---------------------------------------------------------------------------
# Lược đồ đầu ra (outputSchema) cho client MCP.
#
# Máy chủ vốn đã trả structuredContent, nhưng không tool nào khai báo
# outputSchema, nên ChatGPT phải tự đoán bằng cách parse chuỗi trong content —
# đó là chỗ GPT hay đọc sai kết quả. Khai báo ở đây, một chỗ, thay vì sửa 20
# khối dict phía trên.
#
# Hai nguyên tắc bắt buộc, đừng gỡ:
#   1. additionalProperties=True — server có thể thêm khoá mà không vỡ client cũ.
#   2. KHÔNG có "required" — mọi tool khi lỗi trả {"error": {...}}; nếu ép
#      required theo dạng thành công thì phản hồi lỗi sẽ trượt validate và
#      ChatGPT báo hỏng thay vì hiện đúng thông báo lỗi tiếng Việt.
# Chỉ liệt kê khoá đã kiểm chứng bằng lệnh gọi thật; tool chưa kiểm thì để
# lược đồ mở, vẫn đủ để client biết dùng structuredContent.
# ---------------------------------------------------------------------------

_OUTPUT_PROPERTIES: dict[str, dict[str, Any]] = {
    "get_planner_catalog": {
        "campaign_code": {"type": ["string", "null"]},
        "catalog": {"type": "object"},
    },
    "get_planning_context": {
        "intent": {"type": "string"},
        "focus": {"type": "array"},
        "knowledge_version": {"type": "string"},
        "reviewed_at": {"type": "string"},
        "operating_principles": {"type": "array"},
        "reasoning_checklist": {"type": "array"},
        "selected_rules": {"type": "array"},
        "tool_capabilities": {"type": "object"},
        "missing_information_prompts": {"type": "array"},
        "catalog_summary": {"type": "object"},
    },
    "get_funnel_map": {
        "stages": {"type": "object"},
        "counts": {"type": "object"},
        "gaps": {"type": "array"},
        "overlaps": {"type": "array"},
        "warnings": {"type": "array"},
    },
    "get_saved_presets": {
        "kind": {"type": "string"},
        "presets": {"type": "array"},
        "summary": {"type": "object"},
    },
    "delete_saved_preset": {
        "preset": {"type": "object"},
        "deleted": {"type": "boolean"},
        "requested_by": {"type": "string"},
    },
    "list_planner_reviews": {
        "status": {"type": "string"},
        "reviews": {"type": "array"},
        "summary": {"type": "object"},
    },
    "list_meta_errors": {
        "status": {"type": "string"},
        "category": {"type": "string"},
        "errors": {"type": "array"},
        "summary": {"type": "object"},
    },
    "list_improvement_suggestions": {
        "status": {"type": "string"},
        "suggestions": {"type": "array"},
        "summary": {"type": "object"},
    },
}

_ERROR_PROPERTY: dict[str, Any] = {
    "error": {
        "type": "object",
        "description": "Có mặt khi tool không chạy được; message là câu tiếng Việt cho người dùng.",
        "properties": {
            "code": {"type": "string"},
            "message": {"type": "string"},
        },
        "additionalProperties": True,
    }
}


def _attach_output_schemas(tools: list[dict[str, Any]]) -> None:
    for tool_definition in tools:
        if "outputSchema" in tool_definition:
            continue
        name = str(tool_definition.get("name") or "")
        properties = {**_OUTPUT_PROPERTIES.get(name, {}), **_ERROR_PROPERTY}
        tool_definition["outputSchema"] = {
            "type": "object",
            "properties": properties,
            "additionalProperties": True,
        }


_attach_output_schemas(TOOLS)



def tools_for_transport(
    *,
    advertise_oauth: bool = False,
    oauth_config: McpOAuthConfig | None = None,
) -> list[dict[str, Any]]:
    tool_names = {str(item.get("name") or "") for item in TOOLS}
    if tool_names != set(TOOL_AUTH_POLICY):
        raise McpToolError("Chính sách quyền MCP chưa đồng bộ với danh sách tool.")
    for tool_definition in TOOLS:
        policy = tool_auth_policy(str(tool_definition.get("name") or ""))
        if policy is None:
            raise McpToolError("Thiếu chính sách quyền cho MCP tool.")
        read_only = bool((tool_definition.get("annotations") or {}).get("readOnlyHint"))
        if read_only == policy.is_write:
            raise McpToolError("Annotation và chính sách quyền MCP không đồng bộ.")
    if not advertise_oauth:
        return TOOLS
    active_oauth_config = oauth_config or McpOAuthConfig.from_env()
    result: list[dict[str, Any]] = []
    for tool_definition in TOOLS:
        policy = tool_auth_policy(str(tool_definition.get("name") or ""))
        if policy is None:  # Validation above keeps this unreachable.
            raise McpToolError("Thiếu chính sách quyền cho MCP tool.")
        scopes = [active_oauth_config.read_scope]
        if policy.is_write:
            scopes.append(active_oauth_config.write_scope)
        security_schemes = [{"type": "oauth2", "scopes": scopes}]
        result.append(
            {
                **tool_definition,
                "securitySchemes": security_schemes,
                "_meta": {
                    **(tool_definition.get("_meta") or {}),
                    "securitySchemes": security_schemes,
                },
            }
        )
    return result


def _bounded_int(value: Any, *, default: int, minimum: int, maximum: int) -> int:
    if value is None:
        return default
    if isinstance(value, bool):
        raise McpToolError("Giá trị giới hạn phải là số nguyên.")
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise McpToolError("Giá trị giới hạn phải là số nguyên.") from exc
    if parsed < minimum or parsed > maximum:
        raise McpToolError(f"Giá trị giới hạn phải từ {minimum} đến {maximum}.")
    return parsed


def _clean_actor(value: Any) -> str:
    actor = str(value or "").strip()[:100]
    if not actor:
        raise McpToolError("Cần cung cấp tên nhân viên thực hiện.")
    return actor


def _sanitize(value: Any) -> Any:
    sensitive_keys = {
        "access_token",
        "refresh_token",
        "meta_access_token",
        "openai_api_key",
        "planner_approver_key",
        "planner_session_secret",
        "password",
        "secret",
    }
    if isinstance(value, dict):
        return {
            str(key): _sanitize(item)
            for key, item in value.items()
            if str(key).strip().lower() not in sensitive_keys
        }
    if isinstance(value, list):
        return [_sanitize(item) for item in value]
    return value


def _audit_path() -> Path:
    configured = os.environ.get("MCP_AUDIT_LOG")
    return Path(configured).resolve() if configured else DEFAULT_AUDIT_PATH


def _review_store_path() -> Path:
    configured = os.environ.get("PLANNER_REVIEW_STORE")
    return Path(configured).resolve() if configured else DEFAULT_REVIEW_STORE_PATH


def _record_write(tool_name: str, actor: str, target: str, result: dict[str, Any]) -> None:
    invocation = _INVOCATION_CONTEXT.get()
    identity = invocation.identity if invocation else None
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tool": tool_name,
        "actor": actor,
        "auth_mode": "unverified_local",
        "target": target[:200],
        "result": {
            key: result.get(key)
            for key in ("id", "code", "name", "status", "deduplicated")
            if key in result
        },
    }
    if invocation and isinstance(invocation.request_id, (str, int)):
        entry["request_id"] = str(invocation.request_id)[:100]
    if isinstance(identity, McpOAuthIdentity):
        entry["auth_mode"] = "oauth"
        entry["actor_subject"] = identity.subject
        if identity.organization_id:
            entry["organization_id"] = identity.organization_id
    elif isinstance(identity, McpHttpIdentity):
        entry["auth_mode"] = "static"
        entry["actor_subject"] = identity.name
    path = _audit_path()
    with _AUDIT_LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n")


def _load_meta_config() -> MetaConfig:
    tool.load_env(ENV_PATH, override=True)
    return MetaConfig.from_env()


def _meta_dry_run_enabled_on_submit() -> bool:
    return os.environ.get("PLANNER_META_DRY_RUN_ON_SUBMIT", "1").strip().lower() not in {
        "0",
        "false",
        "no",
        "off",
    }


def _review_meta_check(payload: dict[str, Any]) -> dict[str, Any]:
    if not _meta_dry_run_enabled_on_submit():
        return meta_check_unavailable(
            "Meta dry-run khi submit review dang tat trong moi truong nay.",
            code="META_DRY_RUN_DISABLED",
        )
    return build_meta_publish_check(payload, _load_meta_config())


def _get_planner_catalog(arguments: dict[str, Any]) -> dict[str, Any]:
    catalog = public_catalog()
    sections = arguments.get("sections") or ["campaigns", "audiences", "placements", "budgets"]
    if not isinstance(sections, list) or not sections:
        raise McpToolError("sections phải là danh sách không rỗng.")
    allowed = {"campaigns", "adsets", "audiences", "datasets", "budgets", "placements"}
    unknown = [str(item) for item in sections if item not in allowed]
    if unknown:
        raise McpToolError(f"Phần catalog không hợp lệ: {', '.join(unknown)}")
    campaign_code = str(arguments.get("campaign_code") or "").strip()
    result = {section: catalog[section] for section in sections}
    if campaign_code:
        campaign = next((item for item in catalog["campaigns"] if item.get("code") == campaign_code), None)
        if not campaign:
            raise McpToolError("Không tìm thấy campaign_code trong catalog.")
        if "adsets" in result:
            allowed_adsets = set(campaign.get("allowedAdSetBundleCodes") or [])
            result["adsets"] = [item for item in result["adsets"] if item.get("code") in allowed_adsets]
        if "audiences" in result:
            allowed_audiences = set(campaign.get("allowedAudiencePresetCodes") or [])
            result["audiences"] = [item for item in result["audiences"] if item.get("code") in allowed_audiences]
    return {"campaign_code": campaign_code or None, "catalog": result}


def _get_planning_context(arguments: dict[str, Any]) -> dict[str, Any]:
    focus = arguments.get("focus")
    if focus is not None and not isinstance(focus, list):
        raise McpToolError("focus phải là danh sách hoặc bỏ trống.")
    return get_planning_context(
        intent=str(arguments.get("intent") or ""),
        focus=focus,
        catalog_limit=_bounded_int(arguments.get("catalog_limit"), default=8, minimum=1, maximum=30),
        live_session_id=str(arguments.get("live_session_id") or "") or None,
    )


def _get_page_posts(arguments: dict[str, Any]) -> dict[str, Any]:
    limit = _bounded_int(arguments.get("limit"), default=50, minimum=1, maximum=100)
    page_id = str(arguments.get("page_id") or "").strip()
    if page_id and (not page_id.isascii() or not page_id.isdigit() or len(page_id) > 32):
        raise McpToolError("page_id phải là ID Page dạng số lấy từ get_meta_connection_assets.")
    options = {"page_id": page_id} if page_id else {}
    result = get_page_posts_by_date(arguments.get("since"), arguments.get("until"), _load_meta_config(), **options)
    posts = result.get("posts") or []
    return {
        **result,
        "posts": posts[:limit],
        "summary": {
            **(result.get("summary") or {}),
            "returned": min(len(posts), limit),
            "limited_for_chat": len(posts) > limit,
        },
    }


def _get_funnel_map(arguments: dict[str, Any]) -> dict[str, Any]:
    context = get_live_planner_context(
        session_id=str(arguments.get("live_session_id") or "") or None,
    )
    return build_funnel_snapshot(
        context.get("flows") or [], public_catalog(), _load_meta_config(),
        campaign_reader=get_meta_campaigns, audience_reader=get_meta_audiences,
    )


def _send_notion_sources_to_planner(arguments: dict[str, Any]) -> dict[str, Any]:
    actor = _clean_actor(arguments.get("requested_by"))
    result = receive_notion_sources(arguments.get("sources"), requested_by=actor)
    _record_write(
        "send_notion_sources_to_planner",
        actor,
        "notion-source-inbox",
        {"status": "RECEIVED", "created": result["summary"]["created"]},
    )
    return {**result, "saved": True, "requested_by": actor}


def _clean_mcp_links(value: Any) -> list[str]:
    if value in (None, ""):
        return []
    if not isinstance(value, list):
        raise McpToolError("links phai la danh sach hoac bo trong de dung live context.")
    links: list[str] = []
    seen: set[str] = set()
    for item in value:
        link = str(item or "").strip()
        if not link:
            continue
        if len(link) > 2048:
            raise McpToolError("Moi link chi duoc toi da 2048 ky tu.")
        if link not in seen:
            seen.add(link)
            links.append(link)
        if len(links) > 100:
            raise McpToolError("Moi lan chi doc toi da 100 link creative.")
    return links


def _links_from_live_context(arguments: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
    live_context = get_live_planner_context(
        session_id=str(arguments.get("live_session_id") or "") or None,
    )
    if not live_context.get("available"):
        return [], live_context
    selected_only = arguments.get("selected_only") is not False
    source_key = "selected_links" if selected_only else "links"
    return _clean_mcp_links(live_context.get(source_key) or []), live_context


def _get_creative_previews(arguments: dict[str, Any]) -> dict[str, Any]:
    links = _clean_mcp_links(arguments.get("links"))
    live_context: dict[str, Any] = {}
    if not links:
        links, live_context = _links_from_live_context(arguments)
    if not links:
        reason = live_context.get("reason") if isinstance(live_context, dict) else ""
        raise McpToolError(
            reason
            or "Hay truyen links can doc creative, hoac mo Planner va dong bo live context truoc."
        )
    result = get_creative_previews(
        links,
        _load_meta_config(),
        refresh=arguments.get("refresh") is True,
        allow_stale_cache=True,
        page_hints=(
            {
                str(link): str(page_id or "").strip()
                for link, page_id in (arguments.get("page_hints") or {}).items()
                if link in links and str(page_id or "").strip()
            }
            or page_hints_from_link_metadata(
                live_context.get("link_metadata") if isinstance(live_context, dict) else {},
                links,
            )
        ),
    )
    return {
        **result,
        "source": {
            "links_source": "live_context" if live_context else "arguments",
            "live_session_id": live_context.get("session_id", "") if isinstance(live_context, dict) else "",
            "selected_only": arguments.get("selected_only") is not False,
        },
    }


def _get_meta_audience_assets(arguments: dict[str, Any]) -> dict[str, Any]:
    kind = str(arguments.get("kind") or "all")
    if kind not in {"all", "custom", "lookalike"}:
        raise McpToolError("kind phải là all, custom hoặc lookalike.")
    limit = _bounded_int(arguments.get("limit"), default=50, minimum=1, maximum=100)
    result = get_meta_audiences(_load_meta_config())
    audiences = result.get("audiences") or []
    if kind != "all":
        audiences = [item for item in audiences if item.get("kind") == kind]
    return {
        "account_id": result.get("account_id"),
        "kind": kind,
        "audiences": audiences[:limit],
        "summary": {"matched": len(audiences), "returned": min(len(audiences), limit)},
    }


def _get_saved_presets(arguments: dict[str, Any]) -> dict[str, Any]:
    kind = str(arguments.get("kind") or "")
    if kind not in {"audiences", "placements", "budgets"}:
        raise McpToolError("kind phải là audiences, placements hoặc budgets.")
    presets = list_presets(kind)
    return {"kind": kind, "presets": presets, "summary": {"total": len(presets)}}


def _clean_notion_values(kind: str, value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or not value:
        raise McpToolError("notion_values phải là object không rỗng.")
    allowed_fields = {
        "audiences": AUDIENCE_NOTION_FIELDS,
        "placements": PLACEMENT_NOTION_FIELDS,
        "budgets": BUDGET_NOTION_FIELDS,
    }
    try:
        allowed = allowed_fields[kind]
    except KeyError as exc:
        raise McpToolError("Loại bundle không hợp lệ.") from exc
    unknown = [str(key) for key in value if str(key) not in allowed]
    if unknown:
        raise McpToolError(f"Trường notion_values không được hỗ trợ: {', '.join(unknown)}")
    if len(value) > len(allowed):
        raise McpToolError("notion_values có quá nhiều trường.")
    cleaned: dict[str, Any] = {}
    for raw_key, raw_value in value.items():
        key = str(raw_key)
        if isinstance(raw_value, bool):
            cleaned[key] = raw_value
        elif isinstance(raw_value, (int, float)):
            if isinstance(raw_value, float) and not math.isfinite(raw_value):
                raise McpToolError(f"Giá trị {key} không hợp lệ.")
            cleaned[key] = raw_value
        elif isinstance(raw_value, str):
            text = raw_value.strip()
            if len(text) > 2000:
                raise McpToolError(f"Giá trị {key} dài quá 2000 ký tự.")
            if text:
                cleaned[key] = text
        else:
            raise McpToolError(f"Giá trị {key} phải là chuỗi, số hoặc boolean.")
    if not cleaned:
        raise McpToolError("notion_values không có giá trị sử dụng được.")
    return cleaned


def _create_preset(kind: str, arguments: dict[str, Any], tool_name: str) -> dict[str, Any]:
    actor = _clean_actor(arguments.get("requested_by"))
    name = str(arguments.get("name") or "").strip()
    summary = str(arguments.get("summary") or "").strip()
    if not name or len(name) > 200:
        raise McpToolError("Tên preset phải có từ 1 đến 200 ký tự.")
    if len(summary) > 1000:
        raise McpToolError("Mô tả preset không được dài quá 1000 ký tự.")
    payload = {
        "code": arguments.get("code"),
        "name": name,
        "summary": summary,
        "notionValues": _clean_notion_values(kind, arguments.get("notion_values")),
    }
    preset = create_preset(kind, payload, strict=True)
    _record_write(tool_name, actor, str(preset.get("code") or ""), preset)
    return {"preset": preset, "saved": True, "requested_by": actor}


def _update_preset(arguments: dict[str, Any]) -> dict[str, Any]:
    kind = str(arguments.get("kind") or "")
    if kind not in {"audiences", "placements", "budgets"}:
        raise McpToolError("kind phải là audiences, placements hoặc budgets.")
    actor = _clean_actor(arguments.get("requested_by"))
    code = str(arguments.get("code") or "").strip().upper()
    payload = {
        "code": code,
        "name": str(arguments.get("name") or "").strip(),
        "summary": str(arguments.get("summary") or "").strip(),
        "notionValues": _clean_notion_values(kind, arguments.get("notion_values")),
    }
    preset = update_preset(kind, code, payload, strict=True)
    _record_write("update_saved_preset", actor, code, preset)
    return {"preset": preset, "saved": True, "updated": True, "requested_by": actor}


def _delete_saved_preset(arguments: dict[str, Any]) -> dict[str, Any]:
    kind = str(arguments.get("kind") or "")
    if kind not in {"audiences", "placements", "budgets"}:
        raise McpToolError("kind phải là audiences, placements hoặc budgets.")
    actor = _clean_actor(arguments.get("requested_by"))
    if arguments.get("confirm_delete") is not True:
        raise McpToolError("Cần người dùng xác nhận xóa bằng confirm_delete=true.")
    code = str(arguments.get("code") or "").strip().upper()
    if not code:
        raise McpToolError("Cần cung cấp mã preset muốn xóa.")
    preset = next((item for item in list_presets(kind) if str(item.get("code") or "") == code), None)
    if preset is None:
        raise McpToolError(f"Không tìm thấy preset {code} trong tool.")
    if preset.get("origin") == "system":
        raise McpToolError(
            f"Preset {code} là preset Meta/hệ thống chỉ đọc; không thể sửa hoặc xóa trong tool."
        )
    deleted = delete_preset(kind, code)
    result = {"kind": kind, "code": code, "deleted": True}
    _record_write("delete_saved_preset", actor, code, result)
    return {"preset": deleted, "deleted": True, "requested_by": actor}


def _clean_planner_payload(arguments: dict[str, Any], *, actor_key: str | None = None) -> dict[str, Any]:
    try:
        serialized_size = len(json.dumps(arguments, ensure_ascii=False).encode("utf-8"))
    except (TypeError, ValueError) as exc:
        raise McpToolError("Dữ liệu Planner không phải JSON hợp lệ.") from exc
    if serialized_size > 512 * 1024:
        raise McpToolError("Dữ liệu Planner vượt quá giới hạn 512 KB.")
    links = arguments.get("links")
    content_refs = arguments.get("content_refs") or []
    flows = arguments.get("flows")
    if not isinstance(links, list) or len(links) > 100:
        raise McpToolError("Danh sách links phải có từ 0 đến 100 bài.")
    if not isinstance(content_refs, list) or len(content_refs) > 100:
        raise McpToolError("Danh sách content_refs phải có từ 0 đến 100 nguồn Notion.")
    if not links and not content_refs:
        raise McpToolError("Cần ít nhất một bài Facebook hoặc một nguồn nội dung Notion.")
    if not isinstance(flows, list) or not 1 <= len(flows) <= 100:
        raise McpToolError("Danh sách flows phải có từ 1 đến 100 cách chạy.")
    if any(not isinstance(link, str) or len(link) > 2048 for link in links):
        raise McpToolError("Mỗi link phải là chuỗi không dài quá 2048 ký tự.")
    if any(not isinstance(flow, dict) for flow in flows):
        raise McpToolError("Mỗi flow phải là một JSON object.")
    if any(not isinstance(ref, dict) for ref in content_refs):
        raise McpToolError("Mỗi nguồn Notion phải là một JSON object.")
    ad_name = str(arguments.get("ad_name") or "").strip()
    if len(ad_name) > 200:
        raise McpToolError("Tên quảng cáo không được dài quá 200 ký tự.")
    plan_note = str(arguments.get("plan_note") or "").strip()
    if len(plan_note) > 4000:
        raise McpToolError("Ghi chú chung không được dài quá 4000 ký tự.")
    payload: dict[str, Any] = {
        "links": links,
        "content_refs": content_refs,
        "flows": flows,
        "ad_name": ad_name,
        "plan_note": plan_note,
    }
    if "plan_name" in arguments:
        plan_name = str(arguments.get("plan_name") or "").strip()
        if len(plan_name) > 200:
            raise McpToolError("Tên kế hoạch không được dài quá 200 ký tự.")
        if plan_name:
            payload["plan_name"] = plan_name
    if arguments.get("plan_destination"):
        payload["plan_destination"] = clean_plan_destination(arguments["plan_destination"])
    if actor_key:
        payload[actor_key] = _clean_actor(arguments.get(actor_key))
    return payload


def _preview_planner_plan(arguments: dict[str, Any]) -> dict[str, Any]:
    payload = _clean_planner_payload(arguments)
    return {"plan": preview_plan(payload), "write_mode": "READ_ONLY"}


def _preview_meta_publish_contract(arguments: dict[str, Any]) -> dict[str, Any]:
    payload = _clean_planner_payload(arguments)
    meta_check = build_meta_publish_check(payload, _load_meta_config())
    return {
        "meta_check": meta_check,
        "write_mode": "READ_ONLY",
        "safety": {
            "creates_meta_assets": False,
            "can_activate_ads": False,
            "can_delete_meta_assets": False,
        },
    }


def _submit_planner_review(arguments: dict[str, Any]) -> dict[str, Any]:
    payload = _clean_planner_payload(arguments, actor_key="submitted_by")
    payload["submission_source"] = "mcp_chatgpt"
    actor = payload["submitted_by"]
    review, deduplicated = submit_review(
        payload,
        _review_store_path(),
        meta_preview_func=_review_meta_check,
    )
    work_order_sync = record_review_handoff(review)
    audit_result = {
        "id": review.get("id"),
        "status": review.get("status"),
        "deduplicated": deduplicated,
    }
    _record_write("submit_planner_review", actor, str(review.get("id") or ""), audit_result)
    return {
        "review": _mcp_handoff_review(review),
        "deduplicated": deduplicated,
        "work_order_sync": work_order_sync,
    }


def _get_campaign_work_items(arguments: dict[str, Any]) -> dict[str, Any]:
    review_id = str(arguments.get("review_id") or "").strip()
    if review_id and (len(review_id) != 32 or any(character not in "0123456789abcdef" for character in review_id)):
        raise McpToolError("review_id không hợp lệ.")
    return list_campaign_work_items(review_id=review_id)


def _get_meta_campaign_performance(arguments: dict[str, Any]) -> dict[str, Any]:
    return get_campaign_performance(
        _load_meta_config(),
        str(arguments.get("campaign_id") or ""),
        date_preset=str(arguments.get("date_preset") or "last_30d"),
    )


def _get_meta_ads_analysis(arguments: dict[str, Any]) -> dict[str, Any]:
    return get_account_ads_analysis(
        _load_meta_config(),
        date_preset=str(arguments.get("date_preset") or "last_30d"),
        campaign_status=str(arguments.get("campaign_status") or "ACTIVE"),
    )


def _attach_meta_campaign_to_flow(arguments: dict[str, Any]) -> dict[str, Any]:
    actor = _clean_actor(arguments.get("requested_by"))
    key = str(arguments.get("work_item_key") or "").strip()
    result = attach_meta_campaign(
        key,
        str(arguments.get("campaign_id") or ""),
        _load_meta_config(),
    )
    audit_result = {
        "work_item_key": key,
        "campaign_id": result["work_item"].get("meta_campaign_id"),
        "warnings": len(result.get("warnings") or []),
    }
    _record_write("attach_meta_campaign_to_flow", actor, key, audit_result)
    return result


def _sync_campaign_register(arguments: dict[str, Any]) -> dict[str, Any]:
    actor = _clean_actor(arguments.get("requested_by"))
    result = sync_campaign_tracking_to_notion(_load_meta_config(), _review_store_path())
    _record_write(
        "sync_campaign_register",
        actor,
        "campaign-register",
        {
            "created": result.get("created", 0),
            "updated": result.get("updated", 0),
            "pending": result.get("pending", 0),
        },
    )
    return result


def _list_meta_errors(arguments: dict[str, Any]) -> dict[str, Any]:
    return list_meta_errors(
        status=str(arguments.get("status") or "OPEN"),
        category=str(arguments.get("category") or "ALL"),
        limit=_bounded_int(arguments.get("limit"), default=20, minimum=1, maximum=100),
    )


def _create_improvement_suggestion(arguments: dict[str, Any]) -> dict[str, Any]:
    actor = _clean_actor(arguments.get("requested_by"))
    payload = {
        "area": arguments.get("area"),
        "priority": arguments.get("priority") or "P2",
        "title": arguments.get("title"),
        "problem": arguments.get("problem"),
        "proposed_change": arguments.get("proposed_change"),
        "evidence_review_id": arguments.get("evidence_review_id"),
        "evidence_error_id": arguments.get("evidence_error_id"),
        "requested_by": actor,
    }
    suggestion = create_improvement_suggestion(payload)
    _record_write(
        "create_improvement_suggestion",
        actor,
        str(suggestion.get("id") or ""),
        {"id": suggestion.get("id"), "status": suggestion.get("status")},
    )
    return {"suggestion": suggestion, "saved": True, "requested_by": actor}


def _list_improvement_suggestions(arguments: dict[str, Any]) -> dict[str, Any]:
    return list_improvement_suggestions(
        status=str(arguments.get("status") or "ALL"),
        limit=_bounded_int(arguments.get("limit"), default=20, minimum=1, maximum=100),
    )


_HANDOFF_STATUS_BY_INTERNAL = {
    "PENDING_REVIEW": ("NEW", "Mới giao"),
    "APPROVED": ("ACCEPTED", "Đã tiếp nhận"),
    "REJECTED": ("NEEDS_CHANGES", "Cần chỉnh lại"),
    "PUBLISHING": ("IN_PROGRESS", "Đang tạo Meta"),
    "META_PARTIAL": ("NEEDS_ATTENTION", "Có phần cần Ads thủ xử lý"),
    "META_CREATED": ("META_READY", "Đã tạo PAUSED"),
}
_INTERNAL_STATUS_BY_HANDOFF = {value[0]: key for key, value in _HANDOFF_STATUS_BY_INTERNAL.items()}


def _mcp_handoff_review(review: dict[str, Any]) -> dict[str, Any]:
    result = dict(review)
    internal_status = str(result.pop("status", ""))
    handoff_status, label = _HANDOFF_STATUS_BY_INTERNAL.get(
        internal_status,
        (internal_status or "UNKNOWN", internal_status or "Chưa rõ"),
    )
    result["handoff_status"] = handoff_status
    result["handoff_status_label"] = label
    return result


def _list_planner_reviews(arguments: dict[str, Any]) -> dict[str, Any]:
    requested_status = str(arguments.get("status") or "ALL")
    internal_status = _INTERNAL_STATUS_BY_HANDOFF.get(requested_status, requested_status)
    allowed = {"ALL", *_HANDOFF_STATUS_BY_INTERNAL}
    if internal_status not in allowed:
        raise McpToolError("Trạng thái review không hợp lệ.")
    limit = _bounded_int(arguments.get("limit"), default=20, minimum=1, maximum=50)
    reviews = list_reviews(_review_store_path())
    if internal_status != "ALL":
        reviews = [item for item in reviews if item.get("status") == internal_status]
    visible_reviews = [_mcp_handoff_review(item) for item in reviews[:limit]]
    return {"status": requested_status, "reviews": visible_reviews, "summary": {"matched": len(reviews), "returned": len(visible_reviews)}}


def _get_planner_review(arguments: dict[str, Any]) -> dict[str, Any]:
    review_id = str(arguments.get("review_id") or "").strip()
    if len(review_id) != 32 or any(character not in "0123456789abcdef" for character in review_id):
        raise McpToolError("review_id không hợp lệ.")
    return {"review": _mcp_handoff_review(get_review(review_id, _review_store_path()))}


def _ai_activity_store_path() -> Path:
    configured = str(os.environ.get("AI_ACTIVITY_STORE_PATH") or "").strip()
    if configured:
        return Path(configured)
    review_store = str(os.environ.get("PLANNER_REVIEW_STORE") or "").strip()
    if review_store:
        return Path(review_store).resolve().parent / "ai_activity_log.json"
    return DEFAULT_AI_ACTIVITY_PATH


def _page_workspace_store_path() -> Path:
    configured = str(os.environ.get("PAGE_WORKSPACES_STORE_PATH") or "").strip()
    return Path(configured) if configured else DEFAULT_PAGE_WORKSPACES_PATH


def _content_hub_feedback_path() -> Path:
    configured = str(os.environ.get("CONTENT_HUB_FEEDBACK_STORE_PATH") or "").strip()
    return Path(configured) if configured else DEFAULT_FEEDBACK_LEDGER_PATH


def _page_audits_store_path() -> Path:
    configured = str(os.environ.get("PAGE_AUDITS_STORE_PATH") or "").strip()
    return Path(configured) if configured else DEFAULT_PAGE_AUDITS_PATH


def _ingest_page_scan(arguments: dict[str, Any]) -> dict[str, Any]:
    tool.load_env(ENV_PATH, override=True)
    scan = ingest_page_scan(
        arguments,
        requested_by=str(arguments.get("requested_by") or "AI / MCP"),
        store_path=_page_audits_store_path(),
    )
    if arguments.get("auto_analyze"):
        scan = run_page_ocr_and_audit(
            scan["id"],
            requested_by=str(arguments.get("requested_by") or "AI / MCP"),
            store_path=_page_audits_store_path(),
            activity_store_path=_ai_activity_store_path(),
        )
    return {"scan": scan}


def _run_page_ocr_and_audit(arguments: dict[str, Any]) -> dict[str, Any]:
    tool.load_env(ENV_PATH, override=True)
    scan = run_page_ocr_and_audit(
        str(arguments.get("scan_id") or ""),
        max_ocr_posts=int(arguments.get("max_ocr_posts", 15)),
        run_vision_ocr=bool(arguments.get("run_vision_ocr", True)),
        requested_by=str(arguments.get("requested_by") or "AI / MCP"),
        store_path=_page_audits_store_path(),
        activity_store_path=_ai_activity_store_path(),
    )
    return {"scan": scan}


def _scan_page_via_meta_api(arguments: dict[str, Any]) -> dict[str, Any]:
    tool.load_env(ENV_PATH, override=True)
    scan = scan_page_via_meta_api(
        page_id=str(arguments.get("page_id") or ""),
        limit=int(arguments.get("limit") or 20),
        auto_analyze=bool(arguments.get("auto_analyze", True)),
        max_ocr_posts=int(arguments.get("max_ocr_posts", 10)),
        run_vision_ocr=bool(arguments.get("run_vision_ocr", True)),
        requested_by=str(arguments.get("requested_by") or "AI / MCP"),
        store_path=_page_audits_store_path(),
        activity_store_path=_ai_activity_store_path(),
        config=_load_meta_config(),
    )
    return {"scan": scan}


def _get_page_audits(arguments: dict[str, Any]) -> dict[str, Any]:
    scan_id = str(arguments.get("scan_id") or "").strip()
    if scan_id:
        return {"scan": get_page_audit(scan_id, store_path=_page_audits_store_path())}
    return list_page_audits(
        page_id=str(arguments.get("page_id") or ""),
        limit=int(arguments.get("limit") or 15),
        store_path=_page_audits_store_path(),
    )


def _list_page_workspaces(arguments: dict[str, Any]) -> dict[str, Any]:
    _ = arguments
    tool.load_env(ENV_PATH, override=True)
    return list_page_workspaces(store_path=_page_workspace_store_path())


def _upsert_page_workspace(arguments: dict[str, Any]) -> dict[str, Any]:
    return upsert_page_workspace(
        arguments,
        requested_by=str(arguments.get("requested_by") or "AI / MCP"),
        store_path=_page_workspace_store_path(),
    )


def _select_active_page_workspace(arguments: dict[str, Any]) -> dict[str, Any]:
    return select_active_page_workspace(
        str(arguments.get("page_id") or ""),
        store_path=_page_workspace_store_path(),
    )


def _get_content_hub_posts(arguments: dict[str, Any]) -> dict[str, Any]:
    tool.load_env(ENV_PATH, override=True)
    return fetch_content_hub_posts(
        page_id=str(arguments.get("page_id") or ""),
        channel=str(arguments.get("channel") or ""),
        status=str(arguments.get("status") or ""),
        limit=int(arguments.get("limit") or 30),
    )


def _push_ads_feedback_to_content_hub(arguments: dict[str, Any]) -> dict[str, Any]:
    tool.load_env(ENV_PATH, override=True)
    record = push_ads_feedback_to_content_hub(
        verdict=str(arguments.get("verdict") or ""),
        summary=str(arguments.get("summary") or ""),
        post_id=str(arguments.get("post_id") or ""),
        post_url=str(arguments.get("post_url") or ""),
        page_id=str(arguments.get("page_id") or ""),
        campaign_id=str(arguments.get("campaign_id") or ""),
        ad_id=str(arguments.get("ad_id") or ""),
        spend=arguments.get("spend"),
        cost_per_result=arguments.get("cost_per_result"),
        ctr=arguments.get("ctr"),
        requested_by=str(arguments.get("requested_by") or "AI / MCP"),
        ledger_path=_content_hub_feedback_path(),
    )
    return {"feedback": record}


def _get_ai_activity_log(arguments: dict[str, Any]) -> dict[str, Any]:
    page_id = str(arguments.get("page_id") or "")
    limit = int(arguments.get("limit") or 30)
    store = _ai_activity_store_path()
    return {
        "activity": list_ai_activities(limit=limit, page_id=page_id, store_path=store),
        "decisions": list_ai_decisions(limit=limit, page_id=page_id, store_path=store),
    }


def _log_ai_decision(arguments: dict[str, Any]) -> dict[str, Any]:
    decision = record_ai_decision(
        title=str(arguments.get("title") or ""),
        summary=str(arguments.get("summary") or ""),
        decision_type=str(arguments.get("decision_type") or "GENERAL"),
        confidence=str(arguments.get("confidence") or "MEDIUM"),
        rationale=str(arguments.get("rationale") or ""),
        recommended_actions=arguments.get("recommended_actions"),
        metrics_snapshot=arguments.get("metrics_snapshot"),
        page_id=str(arguments.get("page_id") or ""),
        campaign_id=str(arguments.get("campaign_id") or ""),
        review_id=str(arguments.get("review_id") or ""),
        requested_by=str(arguments.get("requested_by") or "AI / MCP"),
        store_path=_ai_activity_store_path(),
    )
    return {"decision": decision}


TOOL_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "get_meta_connection_assets": lambda arguments: get_meta_connection_assets(_load_meta_config()),
    "get_planner_catalog": _get_planner_catalog,
    "get_planning_context": _get_planning_context,
    "send_notion_sources_to_planner": _send_notion_sources_to_planner,
    "get_funnel_map": _get_funnel_map,
    "get_page_posts": _get_page_posts,
    "get_creative_previews": _get_creative_previews,
    "get_meta_audience_assets": _get_meta_audience_assets,
    "get_saved_presets": _get_saved_presets,
    "get_campaign_work_items": _get_campaign_work_items,
    "get_meta_campaign_performance": _get_meta_campaign_performance,
    "get_meta_ads_analysis": _get_meta_ads_analysis,
    "attach_meta_campaign_to_flow": _attach_meta_campaign_to_flow,
    "sync_campaign_register": _sync_campaign_register,
    "create_audience_preset": lambda arguments: _create_preset("audiences", arguments, "create_audience_preset"),
    "create_placement_preset": lambda arguments: _create_preset("placements", arguments, "create_placement_preset"),
    "create_budget_preset": lambda arguments: _create_preset("budgets", arguments, "create_budget_preset"),
    "update_saved_preset": _update_preset,
    "delete_saved_preset": _delete_saved_preset,
    "preview_planner_plan": _preview_planner_plan,
    "preview_meta_publish_contract": _preview_meta_publish_contract,
    "submit_planner_review": _submit_planner_review,
    "list_meta_errors": _list_meta_errors,
    "create_improvement_suggestion": _create_improvement_suggestion,
    "list_improvement_suggestions": _list_improvement_suggestions,
    "list_planner_reviews": _list_planner_reviews,
    "get_planner_review": _get_planner_review,
    "list_page_workspaces": _list_page_workspaces,
    "upsert_page_workspace": _upsert_page_workspace,
    "select_active_page_workspace": _select_active_page_workspace,
    "get_content_hub_posts": _get_content_hub_posts,
    "push_ads_feedback_to_content_hub": _push_ads_feedback_to_content_hub,
    "get_ai_activity_log": _get_ai_activity_log,
    "log_ai_decision": _log_ai_decision,
    "ingest_page_scan": _ingest_page_scan,
    "run_page_ocr_and_audit": _run_page_ocr_and_audit,
    "scan_page_via_meta_api": _scan_page_via_meta_api,
    "get_page_audits": _get_page_audits,
}


def call_tool(
    name: str,
    arguments: Any,
    *,
    authenticated_identity: McpAuthenticatedIdentity | None = None,
    request_id: str | int | None = None,
) -> dict[str, Any]:
    handler = TOOL_HANDLERS.get(name)
    if handler is None:
        raise McpToolError(f"Không có MCP tool: {name}")
    policy = tool_auth_policy(name)
    if policy is None:
        raise McpToolError("MCP tool chưa có chính sách quyền được duyệt.")
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        raise McpToolError("arguments phải là một JSON object.")
    clean_arguments = dict(arguments)
    if authenticated_identity is not None and policy is not None and policy.actor_field:
        clean_arguments[policy.actor_field] = authenticated_identity.name
    context_token = _INVOCATION_CONTEXT.set(
        McpInvocationContext(authenticated_identity, request_id)
    )
    started = time.perf_counter()
    actor_label = (
        authenticated_identity.name
        if authenticated_identity is not None
        else str(clean_arguments.get("requested_by") or clean_arguments.get("submitted_by") or "AI / MCP")
    )
    page_hint = str(clean_arguments.get("page_id") or "")
    try:
        result = _sanitize(handler(clean_arguments))
    except Exception as exc:
        if name != "get_ai_activity_log":
            try:
                record_ai_activity(
                    name,
                    actor=actor_label,
                    summary=f"Lỗi khi AI chạy {name}",
                    status="ERROR",
                    access=policy.access,
                    page_id=page_hint,
                    duration_ms=int((time.perf_counter() - started) * 1000),
                    error_message=str(exc),
                    store_path=_ai_activity_store_path(),
                )
            except Exception:
                pass
        raise
    finally:
        _INVOCATION_CONTEXT.reset(context_token)
    if name != "get_ai_activity_log":
        try:
            review_hint = ""
            if isinstance(result, dict):
                rev = result.get("review")
                if isinstance(rev, dict):
                    review_hint = str(rev.get("id") or "")
            status_tag = "PENDING_APPROVAL" if name in {"submit_planner_review", "log_ai_decision"} else "OK"
            record_ai_activity(
                name,
                actor=actor_label,
                summary=f"AI chạy {name}",
                status=status_tag,
                access=policy.access,
                page_id=page_hint,
                review_id=review_hint,
                duration_ms=int((time.perf_counter() - started) * 1000),
                store_path=_ai_activity_store_path(),
            )
        except Exception:
            pass
    text = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
    return {
        "content": [{"type": "text", "text": text}],
        "structuredContent": result,
        "isError": False,
    }


def _error_tool_result(exc: Exception) -> dict[str, Any]:
    message = str(exc) or "Không thể hoàn tất yêu cầu MCP."
    safe = {"error": {"code": "tool_error", "message": message[:1000]}}
    return {
        "content": [{"type": "text", "text": json.dumps(safe, ensure_ascii=False)}],
        "structuredContent": safe,
        "isError": True,
    }


def handle_request(
    request: Any,
    *,
    advertise_oauth: bool = False,
    oauth_config: McpOAuthConfig | None = None,
) -> dict[str, Any] | None:
    if not isinstance(request, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
    request_id = request.get("id")
    authenticated_identity = trusted_identity_from_request(request)
    method = request.get("method")
    if method and str(method).startswith("notifications/"):
        return None
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {
                    "tools": {"listChanged": False},
                    "extensions": {"io.modelcontextprotocol/skills": {}},
                },
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                "instructions": (
                    "Đây là Planner quảng cáo Khải Hoàn. Luôn gọi get_planning_context rồi đọc catalog/preset liên quan trước khi đề xuất. "
                    "Mọi cấu hình ghi phải được người dùng xác nhận. MCP chỉ lập và bàn giao phiếu cho Ads thủ; "
                    "không có quyền publish, duyệt, kích hoạt hoặc xóa quảng cáo Meta."
                ),
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": request_id, "result": {}}
    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "tools": tools_for_transport(
                    advertise_oauth=advertise_oauth,
                    oauth_config=oauth_config,
                )
            },
        }
    if method in {"skills/list", "skills/get", "resources/read"}:
        params = request.get("params")
        try:
            if method == "skills/list":
                result = list_skills(APP_DIR, params)
            elif method == "skills/get":
                result = get_skill(APP_DIR, params)
            else:
                result = read_skill_resource(APP_DIR, params)
        except McpSkillCatalogError as exc:
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {"code": -32602, "message": str(exc)[:500]},
            }
        return {"jsonrpc": "2.0", "id": request_id, "result": result}
    if method == "tools/call":
        params = request.get("params") if isinstance(request.get("params"), dict) else {}
        try:
            result = call_tool(
                str(params.get("name") or ""),
                params.get("arguments"),
                authenticated_identity=authenticated_identity,
                request_id=request_id if isinstance(request_id, (str, int)) else None,
            )
        except (
            McpToolError,
            PlannerValidationError,
            PresetValidationError,
            MetaValidationError,
            MetaApiError,
            ReviewValidationError,
            OpsInsightValidationError,
            PlanningContextError,
            NotionSourceInboxValidationError,
            AiActivityValidationError,
            PageWorkspaceValidationError,
            ContentHubBridgeError,
            PageAuditValidationError,
        ) as exc:
            result = _error_tool_result(exc)
        except Exception:
            print("Unexpected MCP tool failure", file=sys.stderr)
            result = _error_tool_result(McpToolError("Lỗi nội bộ khi chạy MCP tool."))
        return {"jsonrpc": "2.0", "id": request_id, "result": result}
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": -32601, "message": "Method not found"},
    }


def serve_stdio(input_stream: Any = None, output_stream: Any = None) -> None:
    source = input_stream or sys.stdin
    destination = output_stream or sys.stdout
    for raw_line in source:
        line = raw_line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
            response = handle_request(request)
        except json.JSONDecodeError:
            response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        if response is not None:
            destination.write(json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n")
            destination.flush()


def main() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Khải Hoàn Ads Planner MCP server.")
    parser.add_argument("--self-test", action="store_true", help="Kiểm tra initialize và tools/list rồi thoát.")
    parser.add_argument("--transport", choices=("stdio", "http"), default="stdio")
    parser.add_argument("--host", default="127.0.0.1", help="Địa chỉ bind khi dùng HTTP.")
    parser.add_argument("--port", type=int, default=8765, help="Cổng MCP khi dùng HTTP.")
    args = parser.parse_args()
    if args.self_test:
        initialize = handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        tools_list = handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        print(json.dumps({"initialize": initialize, "tools": tools_list}, ensure_ascii=False))
        return
    if args.transport == "http":
        tool.load_env(ENV_PATH, override=True)
        auth_mode = load_mcp_auth_mode()
        oauth_verifier = None
        identities = ()
        request_handler: Callable[[Any], dict[str, Any] | None] = handle_request
        if auth_mode == "oauth":
            oauth_config = McpOAuthConfig.from_env()
            oauth_verifier = McpOAuthJwtVerifier(oauth_config)
            request_handler = partial(
                handle_request,
                advertise_oauth=True,
                oauth_config=oauth_config,
            )
        elif auth_mode == "static":
            identities = load_identities()
        server = create_mcp_http_server(
            args.host,
            args.port,
            identities=identities,
            auth_mode=auth_mode,
            oauth_verifier=oauth_verifier,
            allowed_origins=load_allowed_origins(),
            request_handler=request_handler,
        )
        print(f"Khai Hoan Ads MCP LAN: http://{args.host}:{args.port}/mcp", file=sys.stderr)
        server.serve_forever()
        return
    serve_stdio()


if __name__ == "__main__":
    main()
