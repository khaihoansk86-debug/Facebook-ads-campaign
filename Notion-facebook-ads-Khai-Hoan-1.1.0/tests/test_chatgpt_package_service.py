import json
import tempfile
import unittest
import zipfile
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from ads_core.chatgpt_package_service import (
    ChatGptPackageArtifact,
    ChatGptPackageValidationError,
    _fetch_media,
    build_chatgpt_package,
    import_chatgpt_result,
)
from ads_core.meta_service import MetaConfig


class FakePageMediaClient:
    def get(self, path, **params):
        if path == "video-1":
            return {"source": "https://video.xx.fbcdn.net/video.mp4"}
        raise AssertionError(f"Unexpected Page GET {path}")


class FakeMetaClient:
    def __init__(self):
        self.page_token_used = ""

    def get(self, path, **params):
        raise AssertionError(f"Ad-account client must not read Page media: {path}")

    def with_access_token(self, access_token):
        self.page_token_used = access_token
        return FakePageMediaClient()


class ChatGptPackageServiceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.store = Path(self.temporary.name)
        self.config = MetaConfig(
            access_token="secret-meta-token-must-not-export",
            api_version="v25.0",
            ad_account_id="act_123",
            page_id="123",
            adset_template_map={},
            default_adset_template_id="",
            allow_default_template=False,
            test_mode=True,
            page_access_token="page-read-secret-must-not-export",
        )
        self.links = [
            "https://www.facebook.com/page/posts/photo-post",
            "https://www.facebook.com/page/videos/video-post",
        ]
        self.previews = {
            "previews": [
                {
                    "link": self.links[0],
                    "status": "ready",
                    "object_story_id": "123_456",
                    "page_name": "Khải Hoàn",
                    "message": "Bài có bốn ảnh",
                    "media_type": "album",
                    "media_items": [
                        f"https://scontent.xx.fbcdn.net/photo-{index}.jpg" for index in range(1, 5)
                    ],
                    "thumbnail_url": "https://scontent.xx.fbcdn.net/photo-1.jpg",
                    "permalink_url": self.links[0],
                    "created_time": "2026-08-14T01:00:00+0000",
                },
                {
                    "link": self.links[1],
                    "status": "ready",
                    "object_story_id": "123_789",
                    "page_name": "Khải Hoàn",
                    "message": "Bài video",
                    "media_type": "video_inline",
                    "media_target_id": "video-1",
                    "media_items": ["https://scontent.xx.fbcdn.net/video-poster.jpg"],
                    "thumbnail_url": "https://scontent.xx.fbcdn.net/video-poster.jpg",
                    "permalink_url": self.links[1],
                    "created_time": "2026-08-14T02:00:00+0000",
                },
            ]
        }

    def tearDown(self):
        self.temporary.cleanup()

    def test_artifact_exposes_transport_metadata_without_handler_parsing_manifest(self):
        artifact = ChatGptPackageArtifact(
            package_id="KH-20260814T010203Z-1234abcd",
            filename="package.zip",
            content=b"PK",
            manifest={
                "posts_count": 3,
                "posts": [
                    {"media_status": "complete"},
                    {"media_status": "partial"},
                    {"media_status": "unavailable"},
                ],
            },
        )

        self.assertEqual(artifact.posts_count, 3)
        self.assertEqual(artifact.media_warning_count, 2)

    @staticmethod
    def media_fetcher(url, max_bytes):
        if url.endswith(".mp4"):
            return b"\x00\x00\x00\x18ftypmp42video", "video/mp4"
        return b"\xff\xd8\xff\xe0image", "image/jpeg"

    def build_package(self):
        with patch(
            "ads_core.chatgpt_package_service.get_creative_previews",
            return_value=self.previews,
        ):
            client = FakeMetaClient()
            artifact = build_chatgpt_package(
                self.links,
                self.config,
                client,
                media_fetcher=self.media_fetcher,
                package_store=self.store,
                now=datetime(2026, 8, 14, 3, 4, 5, tzinfo=timezone.utc),
            )
            self.assertEqual(client.page_token_used, self.config.page_access_token)
            return artifact

    def test_exports_every_album_image_and_video_as_one_post_each(self):
        artifact = self.build_package()
        self.assertRegex(artifact.package_id, r"^KH-20260814T030405Z-[a-f0-9]{8}$")
        with zipfile.ZipFile(BytesIO(artifact.content)) as archive:
            names = set(archive.namelist())
            manifest = json.loads(archive.read("manifest.json"))
            self.assertIn("README_FOR_CHATGPT.md", names)
            self.assertIn("planner_catalog.json", names)
            self.assertIn("result_template.json", names)
            self.assertEqual(manifest["posts_count"], 2)
            self.assertEqual(manifest["posts"][0]["media_count"], 4)
            self.assertEqual(manifest["posts"][1]["media_count"], 2)
            self.assertEqual(manifest["posts"][0]["media_type"], "multi_image")
            self.assertEqual(manifest["posts"][1]["media_type"], "video")
            self.assertEqual(manifest["posts"][1]["media"][1]["type"], "video")
            self.assertEqual(
                [item["order"] for item in manifest["posts"][0]["media"]],
                [1, 2, 3, 4],
            )
            all_text = "\n".join(
                archive.read(name).decode("utf-8", errors="ignore")
                for name in names
            )
            self.assertNotIn(self.config.access_token, all_text)
            self.assertNotIn(self.config.page_access_token, all_text)
        self.assertTrue((self.store / f"{artifact.package_id}.json").is_file())

    def test_imports_chatgpt_result_as_validated_planner_draft(self):
        artifact = self.build_package()
        post_ids = [item["post_id"] for item in artifact.manifest["posts"]]
        result = {
            "schema_version": "1.0",
            "package_id": artifact.package_id,
            "plan_note": "Phễu thử nghiệm từ ChatGPT Web",
            "flows": [
                {
                    "campaign_code": "ENG_BASE",
                    "adset_code": "ENG_VIDEO_COLD",
                    "audience_codes": ["AUD_BROAD_PHAN_THIET"],
                    "dataset_code": "DATASET_NONE",
                    "budget_code": "BUD_DAILY_ACCOUNT_CURRENCY",
                    "placement_code": "PLC_FB_FEED_REELS_SEARCH_MOBILE",
                    "post_ids": post_ids,
                    "ai_note": "Dùng cả bài ảnh và video cho tầng lạnh",
                }
            ],
        }
        imported = import_chatgpt_result(result, package_store=self.store)
        self.assertEqual(imported["summary"]["items_count"], 2)
        self.assertEqual(imported["payload"]["links"], self.links)
        self.assertEqual(imported["payload"]["flows"][0]["link_urls"], self.links)
        self.assertEqual(imported["payload"]["flows"][0]["campaign_mode"], "new")

    def test_rejects_unknown_posts_and_path_traversal_package_ids(self):
        artifact = self.build_package()
        base = {
            "schema_version": "1.0",
            "package_id": artifact.package_id,
            "flows": [
                {
                    "campaign_code": "ENG_BASE",
                    "adset_code": "ENG_VIDEO_COLD",
                    "audience_codes": ["AUD_BROAD_PHAN_THIET"],
                    "post_ids": ["UNKNOWN_POST"],
                }
            ],
        }
        with self.assertRaisesRegex(ChatGptPackageValidationError, "không có trong gói"):
            import_chatgpt_result(base, package_store=self.store)
        base["package_id"] = "../../secret"
        with self.assertRaisesRegex(ChatGptPackageValidationError, "package_id"):
            import_chatgpt_result(base, package_store=self.store)

    def test_media_downloader_rejects_non_meta_hosts_before_network_access(self):
        with self.assertRaisesRegex(ChatGptPackageValidationError, "Facebook/Meta"):
            _fetch_media("https://example.com/private-file.jpg", 1024)

    def test_refuses_to_export_a_package_without_any_media(self):
        unavailable = {
            "previews": [
                {
                    "link": self.links[0],
                    "status": "unavailable",
                    "permalink_url": self.links[0],
                    "media_items": [],
                    "thumbnail_url": "",
                }
            ]
        }
        with patch(
            "ads_core.chatgpt_package_service.get_creative_previews",
            return_value=unavailable,
        ):
            with self.assertRaisesRegex(ChatGptPackageValidationError, "Không lấy được media nào"):
                build_chatgpt_package(
                    [self.links[0]],
                    self.config,
                    FakeMetaClient(),
                    media_fetcher=self.media_fetcher,
                    package_store=self.store,
                )


if __name__ == "__main__":
    unittest.main()
