from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path


if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ads_core.campaign_tracking_service import (  # noqa: E402
    CampaignTrackingValidationError,
    archive_campaign_summary_table,
    create_campaign_tracking_database,
    create_campaign_tracking_summary_page,
    queue_all_work_items_notion_sync,
    resolve_notion_parent_page_id,
    sync_campaign_tracking_to_notion,
    sync_pending_work_items_to_notion,
)
from ads_core.meta_service import MetaConfig  # noqa: E402
from ads_core.notion_api import load_env  # noqa: E402


def _set_env_value(path: Path, key: str, value: str) -> None:
    lines = path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else []
    prefix = f"{key}="
    replacement = f"{prefix}{value}"
    for index, line in enumerate(lines):
        if line.strip().startswith(prefix):
            lines[index] = replacement
            break
    else:
        lines.append(replacement)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Tạo một trang Notion Tổng hợp Campaign Ads và lưu ID vào .env."
    )
    parser.add_argument("--env", default=str(ROOT / ".env"))
    parser.add_argument("--parent-page-id", default="")
    parser.add_argument(
        "--ads-operator-user-id",
        default="",
        help="Notion User ID của Ads thủ mặc định để gán thuộc tính People khi có việc mới.",
    )
    parser.add_argument("--write-env", action="store_true")
    parser.add_argument(
        "--force-new",
        action="store_true",
        help="Tạo trang tổng hợp mới dù .env đã có NOTION_CAMPAIGN_SUMMARY_PAGE_ID.",
    )
    parser.add_argument(
        "--force-new-database",
        action="store_true",
        help="Tạo database Campaign mới bên trong trang tổng hợp hiện có.",
    )
    parser.add_argument(
        "--sync-now",
        action="store_true",
        help="Không tạo database; đọc Meta và đồng bộ ngay vào database đã cấu hình.",
    )
    args = parser.parse_args()

    env_path = Path(args.env).resolve()
    load_env(env_path, override=True)
    if not os.environ.get("NOTION_TOKEN", "").strip():
        raise CampaignTrackingValidationError("Thiếu NOTION_TOKEN trong .env.")
    if args.sync_now:
        review_path = Path(
            os.environ.get("PLANNER_REVIEW_STORE", "").strip()
            or ROOT / ".web_state" / "planner_reviews.json"
        )
        result = sync_campaign_tracking_to_notion(
            MetaConfig.from_env(),
            review_path,
        )
        summary = result.get("summary") or {}
        print("Đã đồng bộ trang Tổng hợp Campaign Ads.")
        print(f"Campaign ACTIVE/PAUSED đọc được: {summary.get('total', 0)}")
        print(f"Campaign đang chạy: {summary.get('running', 0)}")
        print(f"Campaign tạm dừng: {summary.get('paused', 0)}")
        print(f"Campaign trạng thái khác đã bỏ qua: {summary.get('ignored', 0)}")
        print(f"Đã thêm: {result.get('created', 0)}")
        print(f"Đã cập nhật: {result.get('updated', 0)}")
        print(f"Tạm dừng chưa từng theo dõi đã bỏ qua: {result.get('skipped_paused', 0)}")
        if result.get("warning"):
            print(f"Cảnh báo: {result['warning']}")
        return 0
    existing_summary_page_id = os.environ.get("NOTION_CAMPAIGN_SUMMARY_PAGE_ID", "").strip()
    existing_source_id = os.environ.get("NOTION_CAMPAIGN_DATA_SOURCE_ID", "").strip()
    existing_database_id = os.environ.get("NOTION_CAMPAIGN_DATABASE_ID", "").strip()
    summary_page_id = existing_summary_page_id
    if not summary_page_id or args.force_new:
        configured_parent = args.parent_page_id.strip() or os.environ.get("PARENT_PAGE_ID", "").strip()
        parent_page_id = resolve_notion_parent_page_id(configured_parent)
        if parent_page_id != configured_parent:
            print("PARENT_PAGE_ID đang là Database ID; đã dùng Page cha của database đó.")
        summary = create_campaign_tracking_summary_page(parent_page_id)
        summary_page_id = summary["page_id"]
        print("Đã tạo trang Notion: Tổng hợp Campaign Ads")
        print(f"Page ID: {summary_page_id}")
        print(f"Link: {summary['url']}")
    else:
        print("Đang dùng trang Tổng hợp Campaign Ads hiện có.")
        print(f"Page ID: {summary_page_id}")

    if (existing_source_id or existing_database_id) and not args.force_new_database:
        print("Database Campaign đã được cấu hình; không tạo thêm database.")
        print("Dùng --sync-now để đồng bộ hoặc --force-new-database để chủ động tạo database mới.")
        return 0

    result = create_campaign_tracking_database(
        summary_page_id,
        inline=True,
        title="Bảng quản lý Campaign",
    )
    print("Đã tạo database trong trang tổng hợp: Bảng quản lý Campaign")
    print(f"Database ID: {result['database_id']}")
    if result["data_source_id"]:
        print(f"Data Source ID: {result['data_source_id']}")
    if args.write_env:
        _set_env_value(env_path, "NOTION_CAMPAIGN_SUMMARY_PAGE_ID", summary_page_id)
        _set_env_value(env_path, "NOTION_CAMPAIGN_DATA_SOURCE_ID", result["data_source_id"])
        _set_env_value(env_path, "NOTION_CAMPAIGN_DATABASE_ID", result["database_id"])
        if args.ads_operator_user_id.strip():
            _set_env_value(
                env_path,
                "NOTION_ADS_OPERATOR_USER_ID",
                args.ads_operator_user_id.strip(),
            )
        print("Đã lưu Page ID và database Campaign vào .env.")
        load_env(env_path, override=True)
        migration = queue_all_work_items_notion_sync()
        synced = sync_pending_work_items_to_notion()
        print(f"Đã đưa lại {migration['queued']} flow cũ vào hàng đợi database mới.")
        if synced.get("ok"):
            print(
                "Đã chuyển dữ liệu cũ: "
                f"thêm {synced.get('created', 0)}, cập nhật {synced.get('updated', 0)} Campaign."
            )
        else:
            print(
                "Cảnh báo: database đã tạo nhưng dữ liệu cũ còn chờ đồng bộ. "
                f"Nguyên nhân: {synced.get('error') or 'Notion không phản hồi.'}"
            )
    else:
        print("Chưa sửa .env. Chạy lại với --write-env nếu muốn lưu cấu hình.")
    if existing_summary_page_id:
        archived = archive_campaign_summary_table(existing_summary_page_id)
        if archived:
            print("Đã lưu trữ bảng thường cũ sau khi database mới được tạo thành công; có thể khôi phục trong Notion.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
