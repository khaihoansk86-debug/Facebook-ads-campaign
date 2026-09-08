import unittest
from unittest.mock import Mock

from ads_core.meta_publish_workflow import publish_review_to_meta_paused
from ads_core.meta_service import MetaValidationError
from ads_core.review_service import ReviewValidationError


class MetaPublishWorkflowTests(unittest.TestCase):
    def test_active_mode_is_rejected_before_reading_or_writing_review(self):
        get_review = Mock()
        publish_review = Mock()
        publish_meta = Mock()

        with self.assertRaisesRegex(MetaValidationError, "PAUSED"):
            publish_review_to_meta_paused(
                "review-1",
                {"publish_mode": "ACTIVE"},
                "meta-config",
                "review-store",
                get_review_record=get_review,
                publish_review_record=publish_review,
                publish_meta=publish_meta,
            )

        get_review.assert_not_called()
        publish_review.assert_not_called()
        publish_meta.assert_not_called()

    def test_approved_review_is_published_with_paused_status(self):
        published_payloads = []

        def publish_meta(payload, config):
            published_payloads.append((payload, config))
            return {"status": "created", "created": 2}

        def publish_review(review_id, callback, store_path):
            self.assertEqual((review_id, store_path), ("review-1", "review-store"))
            result = callback({"links": ["https://facebook.com/post/1"]})
            self.assertEqual(result["created"], 2)
            return {"id": review_id, "status": "META_CREATED", "meta_result": result}

        result = publish_review_to_meta_paused(
            "review-1",
            {},
            "meta-config",
            "review-store",
            get_review_record=Mock(return_value={"status": "APPROVED"}),
            publish_review_record=publish_review,
            publish_meta=publish_meta,
        )

        self.assertEqual(result["status"], "META_CREATED")
        self.assertEqual(published_payloads[0][0]["publish_status"], "PAUSED")
        self.assertEqual(published_payloads[0][1], "meta-config")

    def test_partial_retry_cannot_change_previous_write_mode(self):
        publish_review = Mock()
        with self.assertRaisesRegex(ReviewValidationError, "giữ nguyên chế độ"):
            publish_review_to_meta_paused(
                "review-1",
                {},
                "meta-config",
                "review-store",
                get_review_record=Mock(
                    return_value={
                        "status": "META_PARTIAL",
                        "meta_result": {"write_mode": "ACTIVE"},
                    }
                ),
                publish_review_record=publish_review,
                publish_meta=Mock(),
            )

        publish_review.assert_not_called()


if __name__ == "__main__":
    unittest.main()
