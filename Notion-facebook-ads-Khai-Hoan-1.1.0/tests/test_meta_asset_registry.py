import json
import tempfile
import unittest
from pathlib import Path

from ads_core.meta_asset_registry import MetaAssetRegistryError, resolve_template_map


class MetaAssetRegistryTests(unittest.TestCase):
    def test_exact_account_runtime_binding_overrides_environment_mapping(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "registry.json"
            path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "accounts": {
                            "act_1": {"adset_templates": {"ENG_POST_COLD": "123456789"}},
                            "act_2": {"adset_templates": {"ENG_POST_COLD": "987654321"}},
                        },
                    }
                ),
                encoding="utf-8",
            )
            result = resolve_template_map(
                "act_1",
                {"ENG_POST_COLD": "111111111", "ENG_VIDEO_COLD": "222222222"},
                path,
            )
        self.assertEqual(result["ENG_POST_COLD"], "123456789")
        self.assertEqual(result["ENG_VIDEO_COLD"], "222222222")

    def test_other_account_does_not_receive_runtime_binding(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "registry.json"
            path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "accounts": {"act_1": {"adset_templates": {"ENG_POST_COLD": "123456789"}}},
                    }
                ),
                encoding="utf-8",
            )
            result = resolve_template_map("act_9", {"ENG_POST_COLD": "999999999"}, path)
        self.assertEqual(result["ENG_POST_COLD"], "999999999")

    def test_invalid_asset_id_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "registry.json"
            path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "accounts": {"act_1": {"adset_templates": {"ENG_POST_COLD": "not-an-id"}}},
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(MetaAssetRegistryError, "ID không hợp lệ"):
                resolve_template_map("act_1", {}, path)


if __name__ == "__main__":
    unittest.main()
