import unittest
from copy import deepcopy

from ads_core.funnel_service import _ids, build_funnel_map, flow_page_gaps
from ads_core.planner_catalog import load_planner_bundles
from ads_core.planner_service import public_catalog


class FunnelServiceTests(unittest.TestCase):
    def catalog(self):
        return {
            "campaigns": [{"code": "AWARENESS_BASE", "objectiveCode": "AWARENESS"}, {"code": "ENG_BASE", "objectiveCode": "ENGAGEMENT"}],
            "adsets": [{"code": "AD_COLD", "funnelStage": "cold"}, {"code": "AD_WARM", "funnelStage": "warm"}, {"code": "AD_HOT", "funnelStage": "hot"}],
            "audiences": [
                {"code": "AUD_COLD", "funnelStage": "cold", "notionValues": {"Loại trừ đối tượng": "22000:Warm\n33000:Hot"}},
                {"code": "AUD_WARM", "funnelStage": "warm", "notionValues": {"Đối tượng tuỳ chỉnh": "22000:Warm", "Loại trừ đối tượng": "33000:Hot"}},
                {"code": "AUD_HOT", "funnelStage": "hot", "notionValues": {"Đối tượng tuỳ chỉnh": "33000:Hot"}},
            ],
        }

    def test_audience_stage_has_priority_and_complete_chain_has_no_overlap(self):
        flows = [
            {"id": "1", "campaign_code": "AWARENESS_BASE", "adset_code": "AD_COLD", "audience_codes": ["AUD_COLD"]},
            {"id": "2", "campaign_code": "ENG_BASE", "adset_code": "AD_WARM", "audience_codes": ["AUD_WARM"]},
            {"id": "3", "campaign_code": "ENG_BASE", "adset_code": "AD_HOT", "audience_codes": ["AUD_HOT"]},
        ]
        result = build_funnel_map(flows, self.catalog())
        self.assertEqual(result["counts"], {"cold": 1, "warm": 1, "hot": 1, "unknown": 0})
        self.assertEqual(result["overlaps"], [])

    def test_warns_when_only_cold_and_when_exclusion_chain_is_missing(self):
        catalog = self.catalog()
        catalog["audiences"][0]["notionValues"] = {}
        result = build_funnel_map(
            [{"campaign_code": "AWARENESS_BASE", "adset_code": "AD_COLD", "audience_codes": ["AUD_COLD"]}],
            catalog,
        )
        self.assertEqual(result["gaps"][0]["code"], "NO_HOT")

    def test_objective_fallback_is_marked_inferred(self):
        result = build_funnel_map(
            [{"campaign_code": "AWARENESS_BASE", "adset_code": "UNKNOWN", "audience_codes": []}],
            self.catalog(),
        )
        self.assertTrue(result["stages"]["cold"][0]["inferred"])

    def test_public_catalog_audience_stage_wins_end_to_end(self):
        catalog = deepcopy(load_planner_bundles())
        audience = catalog["audiencePresets"][0]
        adset = catalog["adSetBundles"][0]
        audience["funnelStage"] = "warm"
        adset["funnelStage"] = "cold"
        published = public_catalog(catalog)

        result = build_funnel_map(
            [{"campaign_code": "LEADS_BASE", "adset_code": adset["code"], "audience_codes": [audience["code"]]}],
            published,
        )

        item = result["stages"]["warm"][0]
        self.assertEqual(item["stage"], "warm")
        self.assertEqual(item["stage_basis"], "audience")
        self.assertFalse(item["inferred"])

    def test_ids_only_accept_meta_sized_numbers(self):
        self.assertEqual(_ids("Tệp 12345 thử nghiệm"), [])
        self.assertEqual(_ids("120241583371660657:X"), ["120241583371660657"])

    def test_overlap_reads_lookalike_audience_and_respects_exclusion(self):
        catalog = self.catalog()
        catalog["audiences"][1]["notionValues"] = {
            "Đối tượng tương tự": "120241583371660657:Lookalike"
        }
        flows = [
            {"campaign_code": "AWARENESS_BASE", "adset_code": "AD_COLD", "audience_codes": ["AUD_COLD"]},
            {"campaign_code": "ENG_BASE", "adset_code": "AD_WARM", "audience_codes": ["AUD_WARM"]},
        ]
        catalog["audiences"][0]["notionValues"] = {}
        missing = build_funnel_map(flows, catalog)
        self.assertEqual(len(missing["overlaps"]), 1)

        catalog["audiences"][0]["notionValues"] = {
            "Loại trừ đối tượng": "120241583371660657:Lookalike"
        }
        covered = build_funnel_map(flows, catalog)
        self.assertEqual(covered["overlaps"], [])

    def test_custom_audience_without_meta_id_is_a_high_severity_gap(self):
        catalog = self.catalog()
        catalog["audiences"][1]["notionValues"] = {
            "Loại tệp đối tượng": "Đối tượng tùy chỉnh",
            "Nguồn đối tượng": "Trang web",
            "Ghi chú đối tượng": "Ads thủ cần gắn tệp thật.",
        }

        result = build_funnel_map(
            [
                {
                    "campaign_code": "ENG_BASE",
                    "adset_code": "AD_WARM",
                    "audience_codes": ["AUD_WARM"],
                }
            ],
            catalog,
        )

        gap = next(item for item in result["gaps"] if item["code"] == "AUDIENCE_NO_META_ID")
        self.assertEqual(gap["severity"], "high")
        self.assertIn("ad set sẽ chạy tệp rộng", gap["message"])

    def test_mixed_page_flow_is_high_severity_and_split_flows_clear_it(self):
        links = ["https://facebook.com/a", "https://facebook.com/b"]
        metadata = {
            links[0]: {"page_id": "111", "page_name": "Page A"},
            links[1]: {"page_id": "222", "page_name": "Page B"},
        }

        mixed = flow_page_gaps([{"link_urls": links}], metadata, links)
        split = flow_page_gaps(
            [{"link_urls": [links[0]]}, {"link_urls": [links[1]]}],
            metadata,
            links,
        )

        self.assertEqual(mixed[0]["code"], "FLOW_MIXED_PAGES")
        self.assertEqual(mixed[0]["severity"], "high")
        self.assertEqual(split, [])


if __name__ == "__main__":
    unittest.main()
