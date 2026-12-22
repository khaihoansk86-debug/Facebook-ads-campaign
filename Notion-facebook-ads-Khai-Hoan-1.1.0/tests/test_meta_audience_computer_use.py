import unittest

from scripts import meta_audience_computer_use as mod


class MetaAudienceComputerUseTests(unittest.TestCase):
    def test_plan_missing_audiences_skips_case_insensitive_matches(self):
        existing = [{"id": "120251809208960549", "name": "khsk - da nhan tin 365d"}]
        missing = mod.plan_missing_audiences(existing, mod.DEFAULT_SPECS)
        names = [spec.name for spec in missing]
        self.assertNotIn("KHSK - Da nhan tin 365d", names)
        self.assertEqual(
            names,
            [
                "KHSK - Tuong tac Page 365d",
                "KHSK - Tuong tac Page 90d",
                "KHSK - Xem video 50% 365d",
            ],
        )

    def test_audiences_url_strips_act_prefix(self):
        self.assertEqual(
            mod.audiences_url("act_1074944812208397"),
            "https://adsmanager.facebook.com/adsmanager/audiences?act=1074944812208397",
        )

    def test_default_specs_have_valid_sources_and_event_labels(self):
        for spec in mod.DEFAULT_SPECS:
            self.assertIn(spec.source, ("page", "video"))
            self.assertIn(spec.event, mod.EVENT_LABELS)
            self.assertGreaterEqual(spec.retention_days, 1)
            self.assertLessEqual(spec.retention_days, 365)

    def test_build_specs_from_custom_cli_flags(self):
        args = mod.parse_args(["--name", "KHSK - Xem video 30d", "--event", "video_50", "--days", "30"])
        specs = mod.build_specs_from_args(args)
        self.assertEqual(len(specs), 1)
        self.assertEqual(specs[0].name, "KHSK - Xem video 30d")
        self.assertEqual(specs[0].source, "video")
        self.assertEqual(specs[0].retention_days, 30)
