import io
import tempfile
import unittest
from socket import gaierror
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError

from ads_core.catalogue_service import (
    CatalogueStorageError,
    CatalogueValidationError,
    SupabaseCatalogueStorage,
    add_catalogue_media,
    approve_catalogue_review,
    archive_catalogue_media,
    catalogue_detail_view,
    create_catalogue_draft,
    get_meta_catalogue_detail,
    get_catalogue,
    submit_catalogue_review,
    sync_approved_catalogue,
    upsert_catalogue_product,
)


class FakeStorage:
    def __init__(self):
        self.uploads = 0

    def upload_catalogue_image(self, catalogue_id, sku, filename, content_type, content):
        self.uploads += 1
        return {
            "storage_path": f"catalogues/{catalogue_id}/{sku}/image.jpg",
            "public_url": f"https://demo.supabase.co/storage/v1/object/public/catalog-media/{catalogue_id}/{sku}/image.jpg",
            "sha256": "abc123",
            "content_type": content_type,
            "size": len(content),
        }


class FakeMetaClient:
    def __init__(self):
        self.posts = []
        self.products = []

    def get(self, path, **params):
        if path.endswith("/products"):
            return {"data": list(self.products)}
        if path.isdigit():
            return {"id": path, "name": "Catalogue Meta", "vertical": "commerce", "product_count": len(self.products)}
        raise AssertionError(path)

    def post(self, path, **params):
        self.posts.append((path, params))
        if path.endswith("/owned_product_catalogs"):
            return {"id": "70001"}
        if path.endswith("/products"):
            product_id = f"8000{len(self.products) + 1}"
            self.products.append({"id": product_id, **params})
            return {"id": product_id}
        if path.isdigit():
            for item in self.products:
                if item["id"] == path:
                    item.update(params)
                    return {"success": True}
        raise AssertionError(path)


class OptionalEdgesFailingMetaClient:
    def get(self, path, **params):
        if path == "123":
            return {
                "id": "123",
                "name": "Catalogue Meta",
                "vertical": "commerce",
                "product_count": 0,
                "business": {"id": "2524216234606163"},
            }
        if path == "123/products":
            return {"data": []}
        if path == "123/product_feeds":
            raise RuntimeError("token thiếu quyền đọc feed")
        if path == "123/product_sets":
            return {"data": []}
        raise AssertionError(path)


class CatalogueServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.store = Path(self.temp_dir.name) / "catalogues.json"

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_supabase_dns_error_names_configuration_cause(self):
        storage = SupabaseCatalogueStorage(
            base_url="https://dead-project.supabase.co",
            secret_key="service-role-test",
        )
        with patch(
            "ads_core.catalogue_service.urlopen",
            side_effect=URLError(gaierror(11001, "getaddrinfo failed")),
        ):
            with self.assertRaisesRegex(
                CatalogueStorageError,
                "Không thể phân giải tên miền Supabase.*SUPABASE_URL",
            ):
                storage.ensure_public_bucket()

    def test_supabase_secret_key_is_not_sent_as_bearer_jwt(self):
        storage = SupabaseCatalogueStorage(
            base_url="https://project.supabase.co",
            secret_key="sb_secret_current-key",
        )
        response = MagicMock()
        response.__enter__.return_value.status = 200
        response.__enter__.return_value.read.return_value = b"{}"
        with patch("ads_core.catalogue_service.urlopen", return_value=response) as mocked:
            storage._request("GET", "bucket/catalog-media")
        request = mocked.call_args.args[0]
        headers = {name.lower(): value for name, value in request.header_items()}
        self.assertEqual(headers["apikey"], "sb_secret_current-key")
        self.assertNotIn("authorization", headers)

    def test_supabase_bucket_missing_uses_body_status_and_creates_bucket(self):
        storage = SupabaseCatalogueStorage(
            base_url="https://project.supabase.co",
            secret_key="header.payload.signature",
        )
        missing = HTTPError(
            "https://project.supabase.co/storage/v1/bucket/catalog-media",
            400,
            "Bad Request",
            None,
            io.BytesIO(b'{"statusCode":"404","code":"NoSuchBucket"}'),
        )
        created = MagicMock()
        created.__enter__.return_value.status = 200
        created.__enter__.return_value.read.return_value = b"{}"
        with patch(
            "ads_core.catalogue_service.urlopen",
            side_effect=[missing, created],
        ) as mocked:
            storage.ensure_public_bucket()
        self.assertEqual(mocked.call_count, 2)
        self.assertEqual(mocked.call_args_list[1].args[0].get_method(), "POST")

    def create_ready_catalogue(self):
        catalogue = create_catalogue_draft(
            {
                "name": "Khải Hoàn Skincare · Việt Nam",
                "business_id": "2524216234606163",
                "ad_account_id": "act_1328593895341351",
                "vertical": "commerce",
                "currency": "VND",
                "note": "Catalogue nội bộ",
            },
            path=self.store,
        )
        media = add_catalogue_media(
            catalogue["id"],
            sku="KHSK-001",
            filename="serum.jpg",
            content_type="image/jpeg",
            content=b"\xff\xd8\xff\xe0fake-jpeg",
            path=self.store,
            storage=FakeStorage(),
        )
        catalogue = upsert_catalogue_product(
            catalogue["id"],
            {
                "sku": "KHSK-001",
                "name": "Serum phục hồi",
                "description": "Sản phẩm mẫu",
                "price": "350000",
                "currency": "VND",
                "availability": "in stock",
                "condition": "new",
                "url": "https://example.com/products/khsk-001",
                "brand": "Khải Hoàn",
                "image_asset_id": media["id"],
                "additional_image_asset_ids": [],
            },
            path=self.store,
        )
        return catalogue, media

    def test_media_in_use_cannot_be_archived(self):
        catalogue, media = self.create_ready_catalogue()
        with self.assertRaisesRegex(CatalogueValidationError, "đang được sử dụng"):
            archive_catalogue_media(catalogue["id"], media["id"], path=self.store)

    def test_missing_catalogue_does_not_leave_orphan_file_in_supabase(self):
        storage = FakeStorage()
        with self.assertRaisesRegex(CatalogueValidationError, "Không tìm thấy Catalogue"):
            add_catalogue_media(
                "missing-catalogue",
                sku="KHSK-001",
                filename="serum.jpg",
                content_type="image/jpeg",
                content=b"\xff\xd8\xff\xe0fake-jpeg",
                path=self.store,
                storage=storage,
            )
        self.assertEqual(storage.uploads, 0)

    def test_optional_meta_edges_do_not_block_adopting_a_catalogue(self):
        detail = get_meta_catalogue_detail(
            "123",
            SimpleNamespace(),
            client=OptionalEdgesFailingMetaClient(),
        )
        self.assertEqual(detail["feeds"], [])
        self.assertEqual(detail["product_sets"], [])
        self.assertIn("token thiếu quyền đọc feed", detail["warnings"][0])

    def test_edit_after_approval_invalidates_review_and_sync_is_idempotent(self):
        catalogue, _media = self.create_ready_catalogue()
        catalogue = submit_catalogue_review(catalogue["id"], submitted_by="Content", path=self.store)
        self.assertEqual(catalogue["status"], "PENDING_REVIEW")
        catalogue = approve_catalogue_review(catalogue["id"], reviewer="Ads thủ", path=self.store)
        self.assertEqual(catalogue["status"], "APPROVED")

        client = FakeMetaClient()
        catalogue = sync_approved_catalogue(catalogue["id"], path=self.store, client=client)
        self.assertEqual(catalogue["status"], "SYNCED")
        self.assertEqual(catalogue["meta_catalogue_id"], "70001")
        self.assertEqual(len([item for item in client.posts if item[0].endswith("/products")]), 1)
        self.assertFalse(catalogue_detail_view(catalogue["id"], path=self.store)["actions"]["can_submit"])

        catalogue = upsert_catalogue_product(
            catalogue["id"],
            {**catalogue["products"][0], "price": "360000"},
            path=self.store,
        )
        self.assertEqual(catalogue["status"], "CHANGES_PENDING")
        self.assertIsNone(catalogue["approved_revision"])
        catalogue = submit_catalogue_review(catalogue["id"], submitted_by="Content", path=self.store)
        catalogue = approve_catalogue_review(catalogue["id"], reviewer="Ads thủ", path=self.store)
        catalogue = sync_approved_catalogue(catalogue["id"], path=self.store, client=client)
        self.assertEqual(catalogue["status"], "SYNCED")
        self.assertEqual(len([item for item in client.posts if item[0] == "80001"]), 1)

        reloaded = get_catalogue(catalogue["id"], path=self.store)
        self.assertEqual(reloaded["products"][0]["price"], "360000")


if __name__ == "__main__":
    unittest.main()
