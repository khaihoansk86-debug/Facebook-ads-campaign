import unittest
from unittest.mock import Mock

from ads_core.meta_audience_workflow import create_and_save_meta_audience
from ads_core.meta_service import MetaValidationError
from ads_core.preset_service import PresetValidationError


class MetaAudienceWorkflowTests(unittest.TestCase):
    def test_page_audience_is_validated_created_then_saved(self):
        events = []
        preset = {"code": "AUD_PAGE_TEST", "name": "Tệp Page", "notionValues": {}}
        payload = {"source_type": "page", "preset": preset}
        audience = {"id": "123456789", "name": "Tệp Meta"}
        saved = {"code": "AUD_PAGE_TEST", "name": "Tệp Page"}

        def validate(kind, received):
            events.append(("validate", kind, received))

        def create(received, config):
            events.append(("create", received, config))
            return audience

        def save(received, created):
            events.append(("save", received, created))
            return saved

        result = create_and_save_meta_audience(
            payload,
            "meta-config",
            validate_preset=validate,
            create_page_audience=create,
            create_website_audience=Mock(),
            save_preset=save,
        )

        self.assertEqual(
            events,
            [
                ("validate", "audiences", preset),
                ("create", payload, "meta-config"),
                ("save", preset, audience),
            ],
        )
        self.assertEqual(
            result,
            {"audience": audience, "preset": saved, "saved": True},
        )

    def test_invalid_local_preset_blocks_remote_meta_write(self):
        create_page = Mock()

        def reject_preset(_kind, _preset):
            raise PresetValidationError("Preset không hợp lệ.")

        with self.assertRaisesRegex(PresetValidationError, "không hợp lệ"):
            create_and_save_meta_audience(
                {"source_type": "page", "preset": {"code": "AUD_BAD"}},
                "meta-config",
                validate_preset=reject_preset,
                create_page_audience=create_page,
            )

        create_page.assert_not_called()

    def test_website_source_uses_only_the_website_creator(self):
        create_page = Mock()
        create_website = Mock(return_value={"id": "987654321", "name": "Website 180 ngày"})
        save_preset = Mock(return_value={"code": "AUD_WEBSITE_TEST"})
        payload = {
            "source_type": "website",
            "preset": {"code": "AUD_WEBSITE_TEST", "name": "Website 180 ngày"},
        }

        result = create_and_save_meta_audience(
            payload,
            "meta-config",
            validate_preset=Mock(),
            create_page_audience=create_page,
            create_website_audience=create_website,
            save_preset=save_preset,
        )

        create_page.assert_not_called()
        create_website.assert_called_once_with(payload, "meta-config")
        self.assertEqual(result["audience"]["id"], "987654321")

    def test_unsupported_source_never_writes_meta_or_local_preset(self):
        create_page = Mock()
        create_website = Mock()
        save_preset = Mock()

        with self.assertRaisesRegex(MetaValidationError, "chưa tạo tự động"):
            create_and_save_meta_audience(
                {"source_type": "video", "preset": {"code": "AUD_VIDEO_TEST"}},
                "meta-config",
                validate_preset=Mock(),
                create_page_audience=create_page,
                create_website_audience=create_website,
                save_preset=save_preset,
            )

        create_page.assert_not_called()
        create_website.assert_not_called()
        save_preset.assert_not_called()


if __name__ == "__main__":
    unittest.main()
