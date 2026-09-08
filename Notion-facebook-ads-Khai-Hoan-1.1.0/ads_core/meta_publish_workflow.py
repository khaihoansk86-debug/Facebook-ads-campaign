from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from .meta_service import (
    MetaConfig,
    MetaValidationError,
    create_paused_meta_drafts,
)
from .review_service import (
    ReviewValidationError,
    get_review,
    publish_review,
)


ReviewReader = Callable[[str, Path], dict[str, Any]]
MetaPublisher = Callable[[dict[str, Any], MetaConfig], dict[str, Any]]
ReviewPublisher = Callable[
    [str, Callable[[dict[str, Any]], dict[str, Any]], Path],
    dict[str, Any],
]


def publish_review_to_meta_paused(
    review_id: str,
    action_payload: dict[str, Any],
    config: MetaConfig,
    review_store_path: Path,
    *,
    get_review_record: ReviewReader = get_review,
    publish_review_record: ReviewPublisher = publish_review,
    publish_meta: MetaPublisher = create_paused_meta_drafts,
) -> dict[str, Any]:
    """Publish one approved review through the idempotent PAUSED-only path."""
    publish_mode = str(action_payload.get("publish_mode") or "PAUSED").strip().upper()
    if publish_mode != "PAUSED":
        raise MetaValidationError("Tool chỉ được đưa tài sản lên Meta ở trạng thái PAUSED.")

    current_review = get_review_record(review_id, review_store_path)
    previous_write_mode = str(
        (current_review.get("meta_result") or {}).get("write_mode") or ""
    ).upper()
    if previous_write_mode == "PAUSED_ONLY":
        previous_write_mode = "PAUSED"
    if (
        current_review.get("status") == "META_PARTIAL"
        and previous_write_mode
        and publish_mode != previous_write_mode
    ):
        raise ReviewValidationError(
            "Lần thử lại phải giữ nguyên chế độ đăng của lô quảng cáo trước."
        )

    return publish_review_record(
        review_id,
        lambda review_payload: publish_meta(
            {**review_payload, "publish_status": publish_mode},
            config,
        ),
        review_store_path,
    )
