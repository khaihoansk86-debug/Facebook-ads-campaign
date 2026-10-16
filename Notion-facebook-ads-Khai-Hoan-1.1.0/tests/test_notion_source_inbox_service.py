import tempfile
import unittest
from pathlib import Path

from ads_core.notion_source_inbox_service import (
    NotionSourceInboxValidationError,
    list_notion_sources,
    receive_notion_sources,
)


class NotionSourceInboxServiceTests(unittest.TestCase):
    def test_receive_preserves_each_article_under_its_notion_source(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store_path = Path(temp_dir) / "notion-source-inbox.json"
            received = receive_notion_sources(
                [{
                    "url": "https://app.notion.com/p/warm-funnel-view",
                    "name": "Warm funnel",
                    "funnel_stage": "warm",
                    "items": [
                        {
                            "url": "https://app.notion.com/p/warm-article-one",
                            "name": "Article one",
                            "summary": "Video testimonial",
                        },
                        {
                            "url": "https://www.notion.so/warm-article-two",
                            "name": "Article two",
                        },
                    ],
                }],
                requested_by="ChatGPT MCP",
                store_path=store_path,
            )

            source = received["sources"][0]
            self.assertEqual(len(source["items"]), 2)
            self.assertEqual([item["name"] for item in source["items"]], ["Article one", "Article two"])
            self.assertEqual(source["items"][0]["content_type"], "notion_page")
            self.assertEqual(source["items"][0]["summary"], "Video testimonial")
            self.assertTrue(all(item["id"].startswith("notion-item-") for item in source["items"]))

    def test_receive_rejects_duplicate_article_links_without_writing(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store_path = Path(temp_dir) / "notion-source-inbox.json"
            with self.assertRaises(NotionSourceInboxValidationError):
                receive_notion_sources(
                    [{
                        "url": "https://app.notion.com/p/warm-funnel-view",
                        "items": [
                            {"url": "https://app.notion.com/p/same-article", "name": "First"},
                            {"url": "https://app.notion.com/p/same-article", "name": "Second"},
                        ],
                    }],
                    requested_by="ChatGPT MCP",
                    store_path=store_path,
                )
            self.assertFalse(store_path.exists())

    def test_receive_deduplicates_by_link_page_and_funnel_stage(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store_path = Path(temp_dir) / "notion-source-inbox.json"
            first = receive_notion_sources(
                [{
                    "url": "https://app.notion.com/p/noi-dung-tang-2-abc",
                    "name": "Nội dung tầng 2",
                    "page_name": "Khải Hoàn Skincare",
                    "funnel_stage": "warm",
                    "scope_note": "Lấy bài đã duyệt",
                }],
                requested_by="ChatGPT",
                store_path=store_path,
            )
            repeated = receive_notion_sources(
                [{
                    "url": "https://app.notion.com/p/noi-dung-tang-2-abc",
                    "name": "Nội dung tầng 2 đã cập nhật",
                    "page_name": "Khải Hoàn Skincare",
                    "funnel_stage": "warm",
                    "scope_note": "Lấy bài hoàn thành",
                }],
                requested_by="ChatGPT MCP",
                store_path=store_path,
            )

            self.assertEqual(first["summary"], {"total": 1, "created": 1, "updated": 0})
            self.assertEqual(repeated["summary"], {"total": 1, "created": 0, "updated": 1})
            listed = list_notion_sources(store_path=store_path)
            self.assertEqual(len(listed["sources"]), 1)
            self.assertEqual(listed["sources"][0]["name"], "Nội dung tầng 2 đã cập nhật")
            self.assertEqual(listed["sources"][0]["requested_by"], "ChatGPT MCP")

    def test_receive_rejects_non_notion_links_without_writing(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store_path = Path(temp_dir) / "notion-source-inbox.json"
            with self.assertRaisesRegex(NotionSourceInboxValidationError, "Notion"):
                receive_notion_sources(
                    [{"url": "https://example.com/not-notion", "name": "Sai nguồn"}],
                    requested_by="ChatGPT",
                    store_path=store_path,
                )
            self.assertFalse(store_path.exists())


if __name__ == "__main__":
    unittest.main()
