import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

# unittest discovery does not load pytest's conftest.py. Keep the same
# isolation invariant for both supported test runners before loading catalog.
os.environ["PLANNER_USER_BUNDLES_PATH"] = "disabled"

from ads_core.planner_catalog import load_planner_bundles


class RuntimeStateIsolationTests(unittest.TestCase):
    def test_default_runtime_overlay_cannot_change_the_test_catalog(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            fake_overlay = Path(temp_dir) / "planner_user_bundles.json"
            fake_overlay.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "presets": {
                            "audiencePresets": {"upserts": [], "deleted_codes": []},
                            "datasetPresets": {"upserts": [], "deleted_codes": []},
                            "budgetPresets": {
                                "upserts": [],
                                "deleted_codes": ["BUD_DAILY_800_PHP"],
                            },
                            "placementPresets": {
                                "upserts": [],
                                "deleted_codes": ["PLC_FB_MSG_MOBILE"],
                            },
                        },
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            with patch(
                "ads_core.planner_catalog.DEFAULT_USER_BUNDLES_PATH",
                fake_overlay,
            ):
                catalog = load_planner_bundles()

        self.assertEqual(os.environ.get("PLANNER_USER_BUNDLES_PATH"), "disabled")
        self.assertIn(
            "BUD_DAILY_800_PHP",
            {item["code"] for item in catalog["budgetPresets"]},
        )
        self.assertIn(
            "PLC_FB_MSG_MOBILE",
            {item["code"] for item in catalog["placementPresets"]},
        )


if __name__ == "__main__":
    unittest.main()
