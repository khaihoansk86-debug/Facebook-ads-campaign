import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ads_core.planner_catalog import (
    PLANNER_BUNDLES_PATH,
    load_planner_bundles,
    save_planner_bundles,
)


class PlannerCatalogRuntimeOverlayTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        root = Path(self.temp_dir.name)
        self.static_path = root / "config" / "planner_bundles.json"
        self.runtime_path = root / ".web_state" / "planner_user_bundles.json"
        self.static_path.parent.mkdir(parents=True)
        self.base_catalog = {
            "campaignBundles": [{"code": "CAMPAIGN_BASE", "name": "Campaign mặc định"}],
            "adSetBundles": [],
            "audiencePresets": [],
            "datasetPresets": [],
            "budgetPresets": [],
            "placementPresets": [
                {"code": "PLC_DEFAULT", "name": "Vị trí mặc định", "notionValues": {}}
            ],
        }
        self.static_path.write_text(
            json.dumps(self.base_catalog, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_user_changes_are_saved_to_runtime_without_mutating_static_catalog(self):
        original_static = self.static_path.read_bytes()
        target = load_planner_bundles(self.static_path)
        target["placementPresets"] = [
            {"code": "PLC_DEFAULT", "name": "Vị trí mặc định đã sửa", "notionValues": {}},
            {"code": "PLC_USER", "name": "Vị trí người dùng", "notionValues": {"Thiết bị": "Di động"}}
        ]

        written_path = save_planner_bundles(
            target,
            self.static_path,
            runtime_path=self.runtime_path,
        )

        self.assertEqual(written_path, self.runtime_path)
        self.assertEqual(self.static_path.read_bytes(), original_static)
        self.assertTrue(self.runtime_path.exists())
        merged = load_planner_bundles(self.static_path, runtime_path=self.runtime_path)
        self.assertEqual(merged["placementPresets"], target["placementPresets"])
        self.assertEqual(merged["campaignBundles"], self.base_catalog["campaignBundles"])

    def test_overlay_keeps_deletions_but_inherits_new_static_presets(self):
        target = load_planner_bundles(self.static_path)
        target["placementPresets"] = []
        save_planner_bundles(target, self.static_path, runtime_path=self.runtime_path)

        updated_base = json.loads(self.static_path.read_text(encoding="utf-8"))
        updated_base["placementPresets"].append(
            {"code": "PLC_NEW_DEFAULT", "name": "Mặc định thêm sau", "notionValues": {}}
        )
        self.static_path.write_text(
            json.dumps(updated_base, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        merged = load_planner_bundles(self.static_path, runtime_path=self.runtime_path)

        self.assertEqual(
            [item["code"] for item in merged["placementPresets"]],
            ["PLC_NEW_DEFAULT"],
        )

    def test_custom_test_path_without_overlay_keeps_legacy_direct_write_behavior(self):
        target = {**self.base_catalog, "placementPresets": []}

        written_path = save_planner_bundles(target, self.static_path)

        self.assertEqual(written_path, self.static_path)
        self.assertEqual(load_planner_bundles(self.static_path), target)
        self.assertFalse(self.runtime_path.exists())

    def test_disabled_environment_ignores_default_runtime_overlay(self):
        static_catalog = json.loads(PLANNER_BUNDLES_PATH.read_text(encoding="utf-8"))

        with patch.dict("os.environ", {"PLANNER_USER_BUNDLES_PATH": "disabled"}):
            loaded = load_planner_bundles()

        self.assertEqual(loaded, static_catalog)


if __name__ == "__main__":
    unittest.main()
