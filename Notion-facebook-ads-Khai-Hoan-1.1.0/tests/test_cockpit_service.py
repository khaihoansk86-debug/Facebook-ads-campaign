import tempfile
import unittest
from pathlib import Path

from ads_core import cockpit_service, creative_preview_service, meta_service


def _cfg():
    return meta_service.MetaConfig(
        access_token="SECRET_TOKEN",
        api_version="v25.0",
        ad_account_id="act_1074944812208397",
        page_id="492651163923601",
        adset_template_map={},
        default_adset_template_id="",
        allow_default_template=False,
        test_mode=False,
    )


class CockpitServiceTests(unittest.TestCase):
    def test_cockpit_snapshot_detects_missing_perms_and_builds_tree(self):
        class FakeClient:
            def get(self, path, **params):
                if path == "me":
                    return {"id": "123", "name": "khai hoan worker"}
                if path == "me/permissions":
                    return {
                        "data": [
                            {"permission": "ads_management", "status": "granted"},
                            {"permission": "ads_read", "status": "granted"},
                        ]
                    }
                if path == "me/adaccounts":
                    return {
                        "data": [
                            {
                                "id": "act_1074944812208397",
                                "name": "TKQC US 1",
                                "account_status": 1,
                                "currency": "USD",
                                "business": {"id": "1165399262824769", "name": "BM Diem Trinh"},
                            }
                        ]
                    }
                if path == "me/accounts":
                    return {
                        "data": [
                            {
                                "id": "492651163923601",
                                "name": "Khai Hoan Skincare",
                                "tasks": ["ADVERTISE"],
                                "followers_count": 6999,
                                "business": {"id": "2433567016852932", "name": "BM Chinh"},
                            }
                        ]
                    }
                if path == "act_1074944812208397":
                    return {
                        "id": "act_1074944812208397",
                        "name": "TKQC US 1",
                        "account_status": 1,
                        "currency": "USD",
                        "amount_spent": "3245",
                        "business": {"id": "1165399262824769", "name": "BM Diem Trinh"},
                        "funding_source_details": {"display_string": "Mastercard *3857"},
                    }
                if path == "act_1074944812208397/customaudiences":
                    return {"data": [{"id": "999", "name": "KHSK - Da nhan tin 365d", "approximate_count_lower_bound": 1000}]}
                if path == "act_1074944812208397/campaigns":
                    return {
                        "data": [
                            {
                                "id": "111",
                                "name": "Camp Live",
                                "objective": "OUTCOME_ENGAGEMENT",
                                "status": "ACTIVE",
                                "effective_status": "ACTIVE",
                                "adsets": {
                                    "data": [
                                        {
                                            "id": "222",
                                            "name": "AdSet T2",
                                            "status": "ACTIVE",
                                            "effective_status": "ACTIVE",
                                            "daily_budget": "250",
                                            "budget_remaining": "200",
                                            "optimization_goal": "CONVERSATIONS",
                                            "targeting": {"age_min": 18, "age_max": 45, "genders": [2]},
                                            "ads": {
                                                "data": [
                                                    {"id": "333", "name": "Ad Rejected", "status": "ACTIVE", "effective_status": "DISAPPROVED"}
                                                ]
                                            },
                                        }
                                    ]
                                },
                            }
                        ]
                    }
                return {"data": []}

        snap = cockpit_service.get_cockpit_snapshot(_cfg(), client=FakeClient())
        self.assertFalse(snap["token"]["has_business_management"])
        self.assertFalse(snap["active_page"]["has_manage_task"])
        self.assertEqual(snap["active_account"]["amount_spent_display"], "$32.45")
        self.assertEqual(snap["active_account"]["business_name"], "BM Diem Trinh")
        self.assertEqual(snap["active_page"]["business_name"], "BM Chinh")
        self.assertEqual(snap["active_page"]["followers_count"], 6999)
        self.assertEqual(snap["pages_by_bm"][0]["business_name"], "BM Chinh")
        self.assertEqual(len(snap["pages_by_bm"][0]["pages"]), 1)
        self.assertEqual(snap["accounts"][0]["business_name"], "BM Diem Trinh")
        self.assertEqual(snap["campaigns"][0]["adsets"][0]["budget_display"], "$2.50")
        titles = " | ".join(h["title"] for h in snap["handoff_items"])
        self.assertIn("business_management", titles)
        self.assertIn("quyền một phần", titles)
        self.assertIn("Tương tác Page", titles)
        self.assertIn("Ad Rejected", titles)
        self.assertIn("AdSet T2", titles)

    def test_handoff_skips_exclusion_warning_when_excluded_audience_present(self):
        items = cockpit_service._build_handoff_items(
            token_info={"has_business_management": True},
            active_page={"name": "Page", "has_manage_task": True},
            active_account={"account_status": 1, "status_label": "Đang hoạt động"},
            audiences=[{"name": "KHSK - Tuong tac Page 365d"}],
            campaigns=[
                {
                    "adsets": [
                        {
                            "name": "AdSet With Exclusion",
                            "effective_status": "ACTIVE",
                            "targeting": {"excluded_audiences": [{"id": "999", "name": "KHSK - Da nhan tin 365d"}]},
                            "ads": [],
                        }
                    ]
                }
            ],
            ad_account_id="act_1074944812208397",
        )
        self.assertEqual(items, [])

    def test_select_cockpit_assets_preserves_unrelated_env_and_logs(self):
        with tempfile.TemporaryDirectory() as td:
            env = Path(td) / ".env"
            act_log = Path(td) / "ai.json"
            env.write_text("NOTION_TOKEN=abc\nMETA_AD_ACCOUNT_ID=act_1\nMETA_PAGE_ID=2\n", encoding="utf-8")
            updated = cockpit_service.select_cockpit_assets(
                {"ad_account_id": "1074944812208397", "page_id": "492651163923601"},
                env_path=env,
                activity_store=act_log,
            )
            self.assertEqual(updated["META_AD_ACCOUNT_ID"], "act_1074944812208397")
            self.assertEqual(updated["META_PAGE_ID"], "492651163923601")
            text = env.read_text(encoding="utf-8")
            self.assertIn("NOTION_TOKEN=abc", text)
            self.assertIn("META_AD_ACCOUNT_ID=act_1074944812208397", text)
            self.assertTrue(act_log.exists())

    def test_update_meta_object_control_converts_currency_and_rejects_ad_budget(self):
        calls = []

        class FakeClient:
            def get(self, path, **params):
                return {"id": path, "name": "Test", "status": "ACTIVE", "effective_status": "ACTIVE"}

            def post(self, path, **params):
                calls.append((path, params))
                return {"success": True}

        with tempfile.TemporaryDirectory() as td:
            log_path = Path(td) / "ai.json"
            cockpit_service.update_meta_object_control(
                {"object_id": "12345", "object_type": "adset", "daily_budget_major": 3.5, "currency": "USD"},
                _cfg(),
                client=FakeClient(),
                activity_store=log_path,
            )
            self.assertEqual(calls[0], ("12345", {"daily_budget": 350}))
            with self.assertRaises(meta_service.MetaValidationError):
                cockpit_service.update_meta_object_control(
                    {"object_id": "999", "object_type": "ad", "daily_budget_major": 5, "currency": "USD"},
                    _cfg(),
                    client=FakeClient(),
                    activity_store=log_path,
                )

    def test_creative_preview_marks_cta_ready_only_for_message_page(self):
        ready = creative_preview_service._ready_preview(
            "https://facebook.com/post/1",
            "1_1",
            {"id": "1_1", "call_to_action": {"type": "MESSAGE_PAGE"}},
        )
        missing = creative_preview_service._ready_preview(
            "https://facebook.com/post/2",
            "1_2",
            {"id": "1_2"},
        )
        self.assertTrue(ready["cta_ready"])
        self.assertEqual(ready["cta_type"], "MESSAGE_PAGE")
        self.assertFalse(missing["cta_ready"])

    def test_cockpit_ui_files_exist_and_declare_utf8(self):
        root = Path(__file__).resolve().parent.parent / "web_ui"
        html = (root / "cockpit.html").read_text(encoding="utf-8")
        self.assertIn('<meta charset="utf-8">', html)
        self.assertIn("1. Quản lý Tài nguyên", html)
        self.assertIn("2. Dự án &amp; Báo cáo", html)
        self.assertIn("3. Inbox &amp; Hiệu quả Tin nhắn", html)
        self.assertIn("4. Giám sát &amp; Nhật ký", html)
        for elem_id in (
            "copyTokenBtn", "topbarConnectAiBtn", "topbarCopyAiBtn",
            "statsAccountSelect", "statsPurposeTabs", "statsTreeContainer",
            "statsProjectBar", "statsProjectTabs", "globalProjectScope",
            "infraAssetsSection", "manageProjectsBtn", "projectDialog",
            "resourceProjectsList", "projectWorkspaceView",
            "workspaceCampaignsSec", "workspaceOverviewSec", "workspaceDetailSec",
            "opsSubTabs", "opsSubToday", "opsSubJournal", "tab4AlertsSection",
            "learningDigestSection", "jumpToTab4LearningBtn", "handoffRedList",
            "inboxProjectBadge", "watchdogProjectBadge",
            "statsClockBanner", "placementChartBox",
            "regionChartBox", "demoChartBox",
            "watchdogAlertsList", "runWatchdogBtn", "journalDateSelect", "pageLibrarySection",
            "wdAutoPauseToggle", "wdAutoResumeToggle", "wdSpikeRatio", "wdBurnUsd",
            "saveWatchdogPolicyBtn", "watchdogCooldownList",
            "dailyBriefSection", "generateDailyBriefBtn", "copyDailyBriefBtn",
        ):
            self.assertIn(elem_id, html)
        for removed_id in ("downloadAiConnectBtn", "copyAiConnectBtn", "projectFoldersView", "inboxProjectSelect", "inboxAutoSummarySec", "statsCampaignFilter"):
            self.assertNotIn(removed_id, html)
        self.assertIn('class="report-sec', html)
        self.assertIn('id="appSidebar"', html)
        self.assertIn('data-chart-group="tkqc"', html)
        self.assertIn('data-stats-view="tree"', html)

    def test_cockpit_analytics_aggregates_daily_funnel_and_video_p75(self):
        class FakeClient:
            def get(self, path, **params):
                if path == "act_1074944812208397":
                    return {"id": "act_1074944812208397", "currency": "USD"}
                if path == "act_1074944812208397/campaigns":
                    return {
                        "data": [
                            {
                                "id": "c1",
                                "effective_status": "ACTIVE",
                                "adsets": {"data": [{"id": "s1", "effective_status": "ACTIVE", "ads": {"data": [{"id": "a1", "effective_status": "ACTIVE"}]}}]},
                            },
                            {
                                "id": "c2",
                                "effective_status": "ACTIVE",
                                "adsets": {"data": [{"id": "s2", "effective_status": "ACTIVE", "ads": {"data": [{"id": "a2", "effective_status": "ACTIVE"}]}}]},
                            },
                        ]
                    }
                if path == "act_1074944812208397/insights" and params.get("time_increment") == 1:
                    return {
                        "data": [
                            {
                                "date_start": "2026-12-08",
                                "spend": "4.50",
                                "impressions": "1800",
                                "reach": "1200",
                                "frequency": "1.5",
                                "cpm": "2.50",
                                "ctr": "1.8",
                                "actions": [{"action_type": "onsite_conversion.messaging_conversation_started_7d", "value": "2"}],
                                "video_thruplay_watched_actions": [{"action_type": "video_view", "value": "300"}],
                                "video_p75_watched_actions": [{"action_type": "video_view", "value": "120"}],
                            }
                        ]
                    }
                if path == "act_1074944812208397/insights" and params.get("level") == "ad":
                    return {
                        "data": [
                            {
                                "campaign_id": "c1",
                                "campaign_name": "[T1] Nuôi tệp lạnh",
                                "adset_name": "[T1] ThruPlay",
                                "ad_id": "a1",
                                "ad_name": "[T1] P46",
                                "spend": "1.50",
                                "impressions": "1500",
                                "reach": "1400",
                                "frequency": "1.07",
                                "cpm": "1.00",
                                "cpc": "0.10",
                                "ctr": "1.2",
                                "inline_link_clicks": "18",
                                "actions": [],
                                "video_thruplay_watched_actions": [{"action_type": "video_view", "value": "300"}],
                                "video_p75_watched_actions": [{"action_type": "video_view", "value": "120"}],
                            },
                            {
                                "campaign_id": "c2",
                                "campaign_name": "Lượt tương tác mới T2 và T3",
                                "adset_name": "T2 Thu hút tin nhắn",
                                "ad_id": "a2",
                                "ad_name": "Sợ peel",
                                "spend": "3.00",
                                "impressions": "900",
                                "reach": "300",
                                "frequency": "3.00",
                                "cpm": "3.33",
                                "cpc": "0.20",
                                "ctr": "2.0",
                                "inline_link_clicks": "18",
                                "actions": [{"action_type": "onsite_conversion.messaging_conversation_started_7d", "value": "2"}],
                            },
                        ]
                    }
                return {"data": []}

        res = cockpit_service.get_cockpit_analytics(_cfg(), date_preset="last_7d", client=FakeClient())
        self.assertEqual(res["summary"]["spend"], 4.5)
        self.assertEqual(res["summary"]["messages"], 2)
        self.assertEqual(res["summary"]["thruplay"], 300)
        self.assertEqual(res["summary"]["video_p75"], 120)
        self.assertEqual(res["summary"]["max_frequency"], 3.0)
        self.assertEqual(len(res["daily_series"]), 1)
        self.assertEqual([f["funnel_tag"] for f in res["funnel_breakdown"]], ["T1", "T2"])
        self.assertEqual(res["ai_brief"]["best_message_ad"], "Sợ peel")
        self.assertTrue(any("Mỏi" in w or "2.5" in w for w in res["ai_brief"]["warnings"]))

    def test_multi_bm_profiles_save_activate_and_campaign_history(self):
        from ads_core import meta_runtime_credential_service as creds
        import json

        with tempfile.TemporaryDirectory() as td:
            cred_path = Path(td) / "cred.json"
            prof_path = Path(td) / "profiles.json"
            ledger_path = Path(td) / "ledger.json"
            ledger_path.write_text(
                json.dumps(
                    {
                        "operations": {
                            "op123456": {
                                "created_at": "2026-12-09T10:00:00",
                                "account_id": "act_1074944812208397",
                                "status": "completed",
                                "campaigns": {"new:T1": {"campaign_id": "999888"}},
                                "flows": {"1": {"campaign_name": "Camp Test", "ads": {"p1": {"ad_id": "a1"}}}},
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            fake_ident = lambda tok: {
                "identity": {"id": "su1" if tok == "TOK1" else "su2", "name": "Worker 1" if tok == "TOK1" else "Worker 2"},
                "bm_id": "bm1" if tok == "TOK1" else "bm2",
                "bm_name": "BM Chinh" if tok == "TOK1" else "BM 2",
                "account": {"id": "act_1" if tok == "TOK1" else "act_2"},
                "accounts": [{"id": "act_1"}],
                "account_count": 1,
                "default_page_id": "pg1" if tok == "TOK1" else "pg2",
                "pages": [{"id": "pg1"}],
            }
            protect = lambda raw: raw
            unprotect = lambda raw: raw
            r1 = creds.save_runtime_meta_profile("TOK1", label="BM 1", validate_func=fake_ident, path=cred_path, profiles_path=prof_path, protect_func=protect)
            r2 = creds.save_runtime_meta_profile("TOK2", label="BM 2", validate_func=fake_ident, path=cred_path, profiles_path=prof_path, protect_func=protect)
            self.assertEqual(r1["profile"]["bm_id"], "bm1")
            self.assertEqual(r2["profile"]["bm_id"], "bm2")
            listed = creds.list_runtime_meta_profiles(profiles_path=prof_path)
            self.assertEqual(len(listed["profiles"]), 2)
            act = creds.activate_runtime_meta_profile(r1["profile"]["profile_id"], path=cred_path, profiles_path=prof_path, protect_func=protect, unprotect_func=unprotect)
            self.assertTrue(act["activated"])
            self.assertEqual(creds.load_runtime_meta_access_token(path=cred_path, unprotect_func=unprotect), "TOK1")
            hist = cockpit_service.get_cockpit_campaign_history(ledger_path=ledger_path, active_account_id="act_1074944812208397")
            self.assertEqual(len(hist), 1)
            self.assertTrue(hist[0]["matches_active_account"])
            self.assertEqual(hist[0]["ad_count"], 1)

    def test_cockpit_analytics_multi_tkqc_and_purpose_diagnosis(self):
        class MultiClient:
            def get(self, path, **params):
                if path == "me/adaccounts":
                    return {
                        "data": [
                            {"id": "act_1", "name": "TKQC A", "account_status": 1, "currency": "USD", "business": {"id": "b1", "name": "BM A"}},
                            {"id": "act_2", "name": "TKQC B", "account_status": 1, "currency": "USD", "business": {"id": "b2", "name": "BM B"}},
                        ]
                    }
                if path in {"act_1", "act_2"}:
                    return {"id": path, "name": "TKQC A" if path == "act_1" else "TKQC B", "currency": "USD"}
                if path == "act_1/campaigns":
                    return {
                        "data": [
                            {
                                "id": "c1",
                                "objective": "OUTCOME_AWARENESS",
                                "effective_status": "ACTIVE",
                                "adsets": {
                                    "data": [
                                        {
                                            "id": "s1",
                                            "optimization_goal": "THRUPLAY",
                                            "effective_status": "ACTIVE",
                                            "targeting": {},
                                            "ads": {"data": [{"id": "a1", "effective_status": "ACTIVE"}]},
                                        }
                                    ]
                                },
                            }
                        ]
                    }
                if path == "act_2/campaigns":
                    return {
                        "data": [
                            {
                                "id": "c2",
                                "objective": "OUTCOME_ENGAGEMENT",
                                "effective_status": "ACTIVE",
                                "adsets": {
                                    "data": [
                                        {
                                            "id": "s2",
                                            "optimization_goal": "CONVERSATIONS",
                                            "destination_type": "MESSENGER",
                                            "effective_status": "ACTIVE",
                                            "targeting": {},  # Missing exclusion on T3!
                                            "ads": {"data": [{"id": "a2", "effective_status": "ACTIVE"}]},
                                        }
                                    ]
                                },
                            }
                        ]
                    }
                if path.endswith("/insights") and params.get("time_increment") == 1:
                    return {"data": [{"date_start": "2026-12-09", "spend": "4.00", "impressions": "1000", "reach": "800", "actions": []}]}
                if path == "act_1/insights" and params.get("level") == "ad":
                    return {
                        "data": [
                            {
                                "campaign_id": "c1",
                                "campaign_name": "[T1] Video",
                                "adset_id": "s1",
                                "adset_name": "[T1] Clip",
                                "ad_id": "a1",
                                "ad_name": "Clip 1",
                                "spend": "4.00",
                                "impressions": "2000",
                                "reach": "1800",
                                "frequency": "1.11",
                                "cpm": "2.00",
                                "ctr": "1.2",
                                "actions": [{"action_type": "video_view", "value": "500"}],
                                "video_thruplay_watched_actions": [{"action_type": "video_view", "value": "250"}],
                                "video_p75_watched_actions": [{"action_type": "video_view", "value": "90"}],
                            }
                        ]
                    }
                if path == "act_2/insights" and params.get("level") == "ad":
                    return {
                        "data": [
                            {
                                "campaign_id": "c2",
                                "campaign_name": "Chốt ấm",
                                "adset_id": "s2",
                                "adset_name": "[T3] Chốt ấm PT",
                                "ad_id": "a2",
                                "ad_name": "Bài T3",
                                "spend": "3.00",
                                "impressions": "600",
                                "reach": "500",
                                "frequency": "1.20",
                                "cpm": "5.00",
                                "ctr": "2.0",
                                "actions": [{"action_type": "onsite_conversion.messaging_conversation_started_7d", "value": "2"}],
                            }
                        ]
                    }
                return {"data": []}

        res = cockpit_service.get_cockpit_analytics(_cfg(), date_preset="last_7d", ad_account_id="ALL", client=MultiClient())
        self.assertEqual(res["scope_mode"], "ALL")
        self.assertEqual(res["account_id"], "ALL")
        self.assertEqual(len(res["account_breakdown"]), 2)
        self.assertEqual(res["summary"]["spend"], 7.0)
        by_id = {a["ad_id"]: a for a in res["ads"]}
        self.assertEqual(by_id["a1"]["purpose_tag"], "T1_VIDEO")
        self.assertEqual(by_id["a1"]["signal"], "KEEP_T1")
        self.assertEqual(by_id["a1"]["hook_rate_pct"], 25.0)
        self.assertEqual(by_id["a2"]["purpose_tag"], "T3_RETARGET")
        self.assertEqual(by_id["a2"]["signal"], "NO_EXCLUSION")
        self.assertEqual([p["purpose_tag"] for p in res["purpose_breakdown"]], ["T1_VIDEO", "T3_RETARGET"])

    def test_cockpit_targeting_breakdowns_and_ai_connect_markdown(self):
        tg = cockpit_service._summarize_targeting({
            "age_min": 22,
            "age_max": 40,
            "genders": [2],
            "geo_locations": {
                "cities": [{"name": "Phan Thiết", "radius": 20}],
                "location_types": ["home"],
            },
            "flexible_spec": [{
                "interests": [{"name": "Chăm sóc da"}, {"name": "Spa"}],
                "behaviors": [{"name": "Người mua sắm tương tác"}],
            }],
            "targeting_automation": {"advantage_audience": 0, "individual_setting": {"geo": 0}},
        })
        self.assertEqual(tg["location_type_label"], "Chỉ người đang sống tại vị trí (home)")
        self.assertEqual(tg["advantage_mode"], "locked")
        self.assertTrue(tg["geo_locked"])
        self.assertIn("Chăm sóc da", tg["interests"])
        self.assertIn("Người mua sắm tương tác", tg["behaviors"])

        class BreakdownClient:
            def get(self, path, **params):
                if path == "act_1074944812208397":
                    return {"id": path, "name": "TKQC US 1", "currency": "USD"}
                if path.endswith("/campaigns"):
                    return {
                        "data": [{
                            "id": "c1",
                            "name": "Camp T2",
                            "objective": "OUTCOME_ENGAGEMENT",
                            "effective_status": "ACTIVE",
                            "adsets": {
                                "data": [{
                                    "id": "s1",
                                    "name": "T2 Phan Thiet",
                                    "optimization_goal": "CONVERSATIONS",
                                    "effective_status": "ACTIVE",
                                    "targeting": {
                                        "age_min": 22,
                                        "age_max": 40,
                                        "genders": [2],
                                        "geo_locations": {"cities": [{"name": "Phan Thiết", "radius": 20}], "location_types": ["home"]},
                                        "flexible_spec": [{"interests": [{"name": "Mỹ phẩm"}]}],
                                        "targeting_automation": {"advantage_audience": 0},
                                    },
                                    "ads": {"data": [{"id": "a1", "effective_status": "ACTIVE"}]},
                                }]
                            },
                        }]
                    }
                if path.endswith("/insights") and params.get("breakdowns") == "region":
                    return {"data": [{"campaign_id": "c1", "adset_id": "s1", "region": "Binh Thuan Province", "spend": "2.40", "impressions": "900", "reach": "700", "actions": [{"action_type": "onsite_conversion.messaging_conversation_started_7d", "value": "2"}]}]}
                if path.endswith("/insights") and params.get("breakdowns") == "age,gender":
                    return {"data": [{"campaign_id": "c1", "adset_id": "s1", "age": "25-34", "gender": "female", "spend": "2.40", "impressions": "900", "reach": "700", "actions": [{"action_type": "onsite_conversion.messaging_conversation_started_7d", "value": "2"}]}]}
                if path.endswith("/insights") and params.get("level") == "ad":
                    return {"data": [{"campaign_id": "c1", "campaign_name": "Camp T2", "adset_id": "s1", "adset_name": "T2 Phan Thiet", "ad_id": "a1", "ad_name": "Ad 1", "spend": "2.40", "impressions": "900", "reach": "700", "frequency": "1.28", "cpm": "2.67", "ctr": "2.1", "actions": [{"action_type": "onsite_conversion.messaging_conversation_started_7d", "value": "2"}]}]}
                return {"data": []}

        analytics = cockpit_service.get_cockpit_analytics(_cfg(), date_preset="last_7d", client=BreakdownClient())
        self.assertEqual(analytics["region_breakdown"][0]["region"], "Binh Thuan Province")
        self.assertEqual(analytics["age_gender_breakdown"][0]["label"], "Nữ 25-34")
        self.assertIn("s1", analytics["adset_targets"])
        self.assertEqual(analytics["adset_targets"]["s1"]["targeting"]["interests"], ["Mỹ phẩm"])
        self.assertEqual(analytics["adset_targets"]["s1"]["delivery_regions"][0]["region"], "Binh Thuan Province")

        md = cockpit_service.build_ai_connect_markdown(analytics)
        self.assertIn("UNIVERSAL AI CONNECT PACK", md)
        self.assertIn("Gemini Web", md)
        self.assertIn("Binh Thuan Province", md)
        self.assertIn("Nữ 25-34", md)
        self.assertIn("Mỹ phẩm", md)
        self.assertNotIn("SECRET_TOKEN", md)

    def test_watchdog_and_daily_ops_journal_capture_alerts_and_deploy_entries(self):
        from datetime import datetime, timezone

        now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")

        class WatchClient:
            def get(self, path, **params):
                if path == "me":
                    return {"id": "1", "name": "Worker"}
                if path == "me/permissions":
                    return {"data": [{"permission": "ads_management", "status": "granted"}]}
                if path == "me/adaccounts":
                    return {"data": [{"id": "act_1074944812208397", "name": "TKQC US 1", "account_status": 1, "currency": "USD"}]}
                if path == "me/accounts":
                    return {"data": [{"id": "492651163923601", "name": "Khai Hoan Skincare", "tasks": ["MANAGE"]}]}
                if path == "act_1074944812208397":
                    return {"id": path, "name": "TKQC US 1", "account_status": 1, "currency": "USD"}
                if path == "act_1074944812208397/customaudiences":
                    return {"data": []}
                if path == "act_1074944812208397/campaigns":
                    return {
                        "data": [
                            {
                                "id": "c1",
                                "name": "Camp Watch",
                                "objective": "OUTCOME_ENGAGEMENT",
                                "effective_status": "ACTIVE",
                                "adsets": {
                                    "data": [
                                        {
                                            "id": "s1",
                                            "name": "[T3] Chốt ấm",
                                            "effective_status": "ACTIVE",
                                            "optimization_goal": "CONVERSATIONS",
                                            "targeting": {
                                                "geo_locations": {"cities": [{"name": "Phan Thiet", "radius": 20}], "location_types": ["home", "recent"]},
                                                "targeting_automation": {"advantage_audience": 0},
                                            },
                                            "ads": {"data": [{"id": "a1", "name": "Ad 1", "status": "ACTIVE", "effective_status": "ACTIVE"}]},
                                        }
                                    ]
                                },
                            }
                        ]
                    }
                if path == "act_1074944812208397/ads":
                    return {
                        "data": [
                            {
                                "id": "a1",
                                "name": "Ad Mới Hôm Nay",
                                "created_time": now_iso,
                                "effective_status": "ACTIVE",
                                "campaign": {"id": "c1", "name": "Camp Watch"},
                                "adset": {"id": "s1", "name": "[T3] Chốt ấm"},
                                "creative": {"effective_object_story_id": "492651163923601_999"},
                            }
                        ]
                    }
                return {"data": []}

        with tempfile.TemporaryDirectory() as td:
            wd_path = Path(td) / "wd.json"
            act_path = Path(td) / "act.json"
            doc = cockpit_service.run_camp_watchdog_check(_cfg(), client=WatchClient(), watchdog_path=wd_path, activity_store=act_path)
            self.assertEqual(doc["status"], "ALERT")
            codes = {a["code"] for a in doc["alerts"]}
            self.assertIn("GEO_EXPANSION_ON", codes)
            self.assertIn("GEO_RECENT_INCLUDED", codes)
            self.assertIn("T3_NO_EXCLUSION", codes)
            cached = cockpit_service.get_camp_watchdog_status(watchdog_path=wd_path)
            self.assertEqual(cached["status"], "ALERT")

            journal = cockpit_service.get_daily_ops_journal(_cfg(), date_filter="today", client=WatchClient(), ledger_path=Path(td) / "missing.json", activity_store=act_path)
            titles = " | ".join(e["title"] for e in journal["entries"])
            self.assertIn("Ad Mới Hôm Nay", titles)
            self.assertTrue(any(e["account_name"] == "TKQC US 1" and e["page_name"] == "Khai Hoan Skincare" for e in journal["entries"]))

    def test_watchdog_pacing_spike_autopause_resume_and_daily_brief(self):
        post_calls: list[tuple[str, dict]] = []

        class SpikeClient:
            def get(self, path, **params):
                if path == "me":
                    return {"id": "1", "name": "Worker"}
                if path == "me/permissions":
                    return {"data": [{"permission": "ads_management", "status": "granted"}]}
                if path == "me/adaccounts":
                    return {"data": [{"id": "act_1074944812208397", "name": "TKQC US 1", "account_status": 1, "currency": "USD", "timezone_name": "UTC"}]}
                if path == "me/accounts":
                    return {"data": [{"id": "492651163923601", "name": "Khai Hoan Skincare", "tasks": ["MANAGE"]}]}
                if path == "act_1074944812208397":
                    return {"id": path, "name": "TKQC US 1", "account_status": 1, "currency": "USD", "timezone_name": "UTC", "amount_spent": "1000"}
                if path == "act_1074944812208397/customaudiences":
                    return {"data": []}
                if path == "act_1074944812208397/campaigns":
                    return {
                        "data": [
                            {
                                "id": "111001",
                                "name": "Camp Msg",
                                "objective": "OUTCOME_ENGAGEMENT",
                                "effective_status": "ACTIVE",
                                "adsets": {
                                    "data": [
                                        {
                                            "id": "222001",
                                            "name": "[T2] Spike Adset",
                                            "effective_status": "ACTIVE",
                                            "optimization_goal": "CONVERSATIONS",
                                            "daily_budget": "200",
                                            "budget_remaining": "100",
                                            "targeting": {
                                                "geo_locations": {"cities": [{"name": "Phan Thiet", "radius": 20}], "location_types": ["home"]},
                                                "targeting_automation": {"advantage_audience": 0},
                                            },
                                            "ads": {
                                                "data": [
                                                    {"id": "333001", "name": "Ad Burn Fast", "status": "ACTIVE", "effective_status": "ACTIVE"}
                                                ]
                                            },
                                        }
                                    ]
                                },
                            }
                        ]
                    }
                if path == "act_1074944812208397/insights" and params.get("level") == "ad":
                    preset = params.get("date_preset")
                    if preset == "today":
                        return {
                            "data": [
                                {
                                    "campaign_id": "111001",
                                    "campaign_name": "Camp Msg",
                                    "adset_id": "222001",
                                    "adset_name": "[T2] Spike Adset",
                                    "ad_id": "333001",
                                    "ad_name": "Ad Burn Fast",
                                    "spend": "5.00",
                                    "impressions": "1800",
                                    "reach": "1500",
                                    "frequency": "1.20",
                                    "cpm": "2.78",
                                    "cpc": "0.25",
                                    "ctr": "1.1",
                                    "inline_link_clicks": "20",
                                    "actions": [],
                                }
                            ]
                        }
                    return {
                        "data": [
                            {
                                "campaign_id": "111001",
                                "campaign_name": "Camp Msg",
                                "adset_id": "222001",
                                "adset_name": "[T2] Spike Adset",
                                "ad_id": "333001",
                                "ad_name": "Ad Burn Fast",
                                "spend": "8.00",
                                "impressions": "2500",
                                "reach": "900",
                                "frequency": "2.78",
                                "cpm": "3.20",
                                "cpc": "0.25",
                                "ctr": "1.2",
                                "inline_link_clicks": "28",
                                "actions": [],
                            }
                        ]
                    }
                return {"data": []}

            def post(self, path, **params):
                post_calls.append((path, dict(params)))
                return {"success": True}

        with tempfile.TemporaryDirectory() as td:
            pol_path = Path(td) / "policy.json"
            wd_path = Path(td) / "wd.json"
            act_path = Path(td) / "act.json"
            brief_dir = Path(td) / "briefs"
            client = SpikeClient()

            # Default policy keeps auto_pause_on_spike False & auto_silent_followup True
            default_pol = cockpit_service.get_watchdog_policy(policy_path=pol_path)
            self.assertFalse(default_pol["auto_pause_on_spike"])
            self.assertTrue(default_pol["auto_silent_followup"])
            self.assertEqual(default_pol["silent_min_hours"], 2.0)

            # Enable auto_pause_on_spike & update silent follow-up via update_watchdog_policy
            updated = cockpit_service.update_watchdog_policy(
                {
                    "auto_pause_on_spike": True,
                    "auto_resume_on_cooldown": False,
                    "auto_silent_followup": False,
                    "silent_min_hours": 3.5,
                    "spike_ratio": 1.6,
                    "burn_no_result_usd": 3.5,
                    "cooldown_hours": 6,
                },
                policy_path=pol_path,
                activity_store=act_path,
            )
            self.assertTrue(updated["auto_pause_on_spike"])
            self.assertFalse(updated["auto_silent_followup"])
            self.assertEqual(updated["silent_min_hours"], 3.5)

            doc = cockpit_service.run_camp_watchdog_check(
                _cfg(),
                client=client,
                watchdog_path=wd_path,
                policy_path=pol_path,
                activity_store=act_path,
            )
            codes = {a["code"] for a in doc["alerts"]}
            self.assertIn("PACING_SPIKE", codes)
            self.assertIn("BURN_ZERO_RESULT", codes)
            self.assertTrue(any(p[0] in {"222001", "333001"} and p[1].get("status") == "PAUSED" for p in post_calls))
            cooling = [q for q in doc["cooldown_queue"] if q.get("status") == "COOLING"]
            self.assertTrue(len(cooling) >= 1)

            # Manual Hồi nhịp resume
            target_oid = cooling[0]["object_id"]
            resumed = cockpit_service.resume_watchdog_cooldown_item(
                _cfg(),
                target_oid,
                client=client,
                watchdog_path=wd_path,
                activity_store=act_path,
            )
            self.assertTrue(resumed["resumed"])
            self.assertTrue(any(p[0] == target_oid and p[1].get("status") == "ACTIVE" for p in post_calls))
            after_wd = cockpit_service.get_camp_watchdog_status(watchdog_path=wd_path)
            self.assertTrue(any(q.get("object_id") == target_oid and q.get("status") == "RESUMED" for q in after_wd["cooldown_queue"]))

            # Daily deep brief generation + retrieval
            brief = cockpit_service.generate_daily_deep_brief(_cfg(), client=client, brief_dir=brief_dir)
            self.assertIn("BÁO CÁO PHÂN TÍCH SÂU HẰNG NGÀY", brief["markdown"])
            self.assertIn("Ad Burn Fast", brief["markdown"])
            self.assertTrue(Path(brief["file_path"]).is_file())
            latest = cockpit_service.get_latest_daily_deep_brief(brief_dir=brief_dir)
            self.assertIsNotNone(latest)
            self.assertEqual(latest["date"], brief["date"])

    def test_cockpit_analytics_v2_purpose_filtering_placements_and_3d_rhythm(self):
        class RichClient:
            def get(self, path, **params):
                if path == "me/adaccounts":
                    return {"data": [{"id": "act_1074944812208397", "name": "TKQC US 1", "account_status": 1, "currency": "USD", "timezone_name": "UTC"}]}
                if path == "act_1074944812208397":
                    return {"id": path, "name": "TKQC US 1", "currency": "USD", "timezone_name": "UTC"}
                if path == "act_1074944812208397/campaigns":
                    return {
                        "data": [
                            {
                                "id": "c1",
                                "name": "Camp Msg",
                                "objective": "OUTCOME_ENGAGEMENT",
                                "effective_status": "ACTIVE",
                                "adsets": {
                                    "data": [
                                        {
                                            "id": "s_t2",
                                            "name": "T2 Tin nhắn",
                                            "effective_status": "ACTIVE",
                                            "optimization_goal": "CONVERSATIONS",
                                            "daily_budget": "200",
                                            "budget_remaining": "120",
                                            "targeting": {"geo_locations": {"cities": [{"name": "Phan Thiet", "radius": 20}], "location_types": ["home"]}, "targeting_automation": {"individual_setting": {"geo": 0}}},
                                            "ads": {
                                                "data": [
                                                    {"id": "a_t2", "name": "Peel", "effective_status": "ACTIVE", "creative": {"effective_object_story_id": "492651163923601_12345"}},
                                                    {"id": "a_zero", "name": "Zero Spend Paused", "effective_status": "PAUSED", "creative": {}},
                                                ]
                                            },
                                        }
                                    ]
                                },
                            },
                            {
                                "id": "c2",
                                "name": "[T1] Video",
                                "objective": "OUTCOME_AWARENESS",
                                "effective_status": "ACTIVE",
                                "adsets": {
                                    "data": [
                                        {
                                            "id": "s_t1",
                                            "name": "[T1] ThruPlay",
                                            "effective_status": "ACTIVE",
                                            "optimization_goal": "THRUPLAY",
                                            "daily_budget": "250",
                                            "budget_remaining": "180",
                                            "targeting": {},
                                            "ads": {"data": [{"id": "a_t1", "name": "[T1] P02", "effective_status": "ACTIVE", "creative": {}}]},
                                        }
                                    ]
                                },
                            },
                            {
                                "id": "c_old_paused",
                                "name": "Old Paused Pharma Camp",
                                "objective": "OUTCOME_ENGAGEMENT",
                                "effective_status": "PAUSED",
                                "adsets": {
                                    "data": [
                                        {
                                            "id": "s_old_dead",
                                            "name": "Old Dead Adset",
                                            "effective_status": "CAMPAIGN_PAUSED",
                                            "optimization_goal": "CONVERSATIONS",
                                            "targeting": {},
                                            "ads": {"data": [{"id": "a_old_dead", "name": "Old Zero Spend", "effective_status": "CAMPAIGN_PAUSED", "creative": {}}]},
                                        }
                                    ]
                                },
                            },
                        ]
                    }
                if path == "act_1074944812208397/insights":
                    lvl = params.get("level")
                    bd = params.get("breakdowns", "")
                    preset = params.get("date_preset")
                    if lvl == "adset" and bd == "age,gender":
                        return {
                            "data": [
                                {"campaign_id": "c1", "adset_id": "s_t2", "age": "18-24", "gender": "female", "spend": "3.00", "impressions": "1000", "reach": "800", "actions": [{"action_type": "onsite_conversion.messaging_conversation_started_7d", "value": "4"}]},
                                {"campaign_id": "c2", "adset_id": "s_t1", "age": "25-34", "gender": "female", "spend": "2.00", "impressions": "1200", "reach": "900", "video_thruplay_watched_actions": [{"action_type": "video_view", "value": "200"}], "video_p75_watched_actions": [{"action_type": "video_view", "value": "120"}]},
                            ]
                        }
                    if lvl == "adset" and bd == "publisher_platform,platform_position":
                        return {
                            "data": [
                                {"campaign_id": "c1", "adset_id": "s_t2", "publisher_platform": "facebook", "platform_position": "facebook_reels", "spend": "3.00", "impressions": "1000", "reach": "800", "actions": [{"action_type": "onsite_conversion.messaging_conversation_started_7d", "value": "4"}]}
                            ]
                        }
                    if lvl == "adset" and params.get("time_increment") == 1:
                        return {
                            "data": [
                                {"date_start": "2026-12-09", "campaign_id": "c1", "adset_id": "s_t2", "spend": "3.00", "impressions": "1000", "reach": "800", "actions": [{"action_type": "onsite_conversion.messaging_conversation_started_7d", "value": "4"}]},
                                {"date_start": "2026-12-09", "campaign_id": "c2", "adset_id": "s_t1", "spend": "2.00", "impressions": "1200", "reach": "900", "video_thruplay_watched_actions": [{"action_type": "video_view", "value": "200"}]},
                            ]
                        }
                    if lvl == "ad" and preset == "today":
                        return {"data": [{"ad_id": "a_t2", "adset_id": "s_t2", "spend": "1.20", "impressions": "400", "actions": [{"action_type": "onsite_conversion.messaging_conversation_started_7d", "value": "2"}]}]}
                    if lvl == "ad" and params.get("time_increment") == 1:
                        return {"data": [{"date_start": "2026-12-09", "ad_id": "a_t2", "spend": "1.80", "actions": [{"action_type": "onsite_conversion.messaging_conversation_started_7d", "value": "2"}]}]}
                    if lvl == "ad":
                        return {
                            "data": [
                                {"campaign_id": "c1", "campaign_name": "Camp Msg", "adset_id": "s_t2", "adset_name": "T2 Tin nhắn", "ad_id": "a_t2", "ad_name": "Peel", "spend": "3.00", "impressions": "1000", "reach": "800", "frequency": "1.25", "cpm": "3.0", "ctr": "2.1", "actions": [{"action_type": "onsite_conversion.messaging_conversation_started_7d", "value": "4"}]},
                                {"campaign_id": "c2", "campaign_name": "[T1] Video", "adset_id": "s_t1", "adset_name": "[T1] ThruPlay", "ad_id": "a_t1", "ad_name": "[T1] P02", "spend": "2.00", "impressions": "1200", "reach": "900", "frequency": "1.33", "cpm": "1.67", "ctr": "1.2", "video_thruplay_watched_actions": [{"action_type": "video_view", "value": "200"}], "video_p75_watched_actions": [{"action_type": "video_view", "value": "120"}]},
                            ]
                        }
                    if lvl == "account":
                        return {"data": [{"date_start": "2026-12-09", "spend": "5.00", "impressions": "2200", "reach": "1700", "actions": [{"action_type": "onsite_conversion.messaging_conversation_started_7d", "value": "4"}], "video_thruplay_watched_actions": [{"action_type": "video_view", "value": "200"}]}]}
                return {"data": []}

        res = cockpit_service.get_cockpit_analytics(_cfg(), date_preset="last_7d", client=RichClient())
        self.assertEqual(res["clock_pacing"]["today_spend"], 1.2)
        self.assertEqual(res["clock_pacing"]["today_messages"], 2)
        self.assertEqual(res["placement_breakdown"][0]["placement"], "Facebook Reels")
        self.assertEqual(len(res["age_gender_by_purpose"]["T2_MESSAGES"]), 1)
        self.assertEqual(res["age_gender_by_purpose"]["T1_VIDEO"][0]["thruplay"], 200)
        self.assertEqual(len(res["daily_series_by_purpose"]["T2_MESSAGES"]), 1)
        ads_by_id = {a["ad_id"]: a for a in res["ads"]}
        self.assertIn("a_zero", ads_by_id)
        self.assertNotIn("a_old_dead", ads_by_id)
        self.assertEqual(ads_by_id["a_t2"]["post_url"], "https://www.facebook.com/492651163923601_12345")
        self.assertEqual(len(ads_by_id["a_t2"]["recent_daily"]), 2)
        self.assertEqual(res["adset_targets"]["s_t2"]["budget_display"], "$2.00")

    def test_project_store_auto_mapping_pixel_funnel_and_vnd_rollup(self):
        class MultiProjectClient:
            def get(self, path, **params):
                if path == "me/adaccounts":
                    return {
                        "data": [
                            {"id": "act_us1", "name": "TKQC US 1", "account_status": 1, "currency": "USD", "timezone_name": "UTC"},
                            {"id": "act_vn1", "name": "Ads BM Chính", "account_status": 1, "currency": "VND", "timezone_name": "Asia/Ho_Chi_Minh"},
                        ]
                    }
                if path == "act_us1":
                    return {"id": path, "name": "TKQC US 1", "currency": "USD", "timezone_name": "UTC"}
                if path == "act_vn1":
                    return {"id": path, "name": "Ads BM Chính", "currency": "VND", "timezone_name": "Asia/Ho_Chi_Minh"}
                if path == "act_vn1/adspixels":
                    return {"data": [{"id": "px_999", "name": "Website Khải Hoàn Derma"}]}
                if path == "act_us1/campaigns":
                    return {
                        "data": [
                            {
                                "id": "c_spa",
                                "name": "KHSK Messages",
                                "objective": "OUTCOME_ENGAGEMENT",
                                "effective_status": "ACTIVE",
                                "adsets": {
                                    "data": [
                                        {
                                            "id": "s_spa",
                                            "name": "T2 Skincare",
                                            "effective_status": "ACTIVE",
                                            "optimization_goal": "CONVERSATIONS",
                                            "promoted_object": {"page_id": "492651163923601"},
                                            "ads": {"data": [{"id": "ad_spa", "name": "Peel", "effective_status": "ACTIVE", "creative": {"effective_object_story_id": "492651163923601_1"}}]},
                                        }
                                    ]
                                },
                            }
                        ]
                    }
                if path == "act_vn1/campaigns":
                    return {
                        "data": [
                            {
                                "id": "c_ecom",
                                "name": "Derma Web Sales",
                                "objective": "OUTCOME_SALES",
                                "effective_status": "ACTIVE",
                                "adsets": {
                                    "data": [
                                        {
                                            "id": "s_ecom",
                                            "name": "Conversion Pixel",
                                            "effective_status": "ACTIVE",
                                            "optimization_goal": "OFFSITE_CONVERSIONS",
                                            "promoted_object": {"pixel_id": "px_999", "custom_event_type": "PURCHASE"},
                                            "ads": {"data": [{"id": "ad_ecom", "name": "Serum Web", "effective_status": "ACTIVE", "creative": {}}]},
                                        }
                                    ]
                                },
                            }
                        ]
                    }
                if path == "act_us1/insights" and params.get("level") == "ad" and params.get("date_preset") == "last_7d" and not params.get("time_increment"):
                    return {
                        "data": [
                            {
                                "campaign_id": "c_spa",
                                "campaign_name": "KHSK Messages",
                                "adset_id": "s_spa",
                                "adset_name": "T2 Skincare",
                                "ad_id": "ad_spa",
                                "ad_name": "Peel",
                                "spend": "10.00",
                                "impressions": "2000",
                                "reach": "1500",
                                "frequency": "1.33",
                                "cpm": "5.00",
                                "ctr": "2.0",
                                "actions": [{"action_type": "onsite_conversion.messaging_conversation_started_7d", "value": "5"}],
                            }
                        ]
                    }
                if path == "act_vn1/insights" and params.get("level") == "ad" and params.get("date_preset") == "last_7d" and not params.get("time_increment"):
                    return {
                        "data": [
                            {
                                "campaign_id": "c_ecom",
                                "campaign_name": "Derma Web Sales",
                                "adset_id": "s_ecom",
                                "adset_name": "Conversion Pixel",
                                "ad_id": "ad_ecom",
                                "ad_name": "Serum Web",
                                "spend": "500000",
                                "impressions": "10000",
                                "reach": "8000",
                                "frequency": "1.25",
                                "cpm": "50000",
                                "ctr": "1.8",
                                "actions": [
                                    {"action_type": "offsite_conversion.fb_pixel_view_content", "value": "120"},
                                    {"action_type": "offsite_conversion.fb_pixel_add_to_cart", "value": "18"},
                                    {"action_type": "offsite_conversion.fb_pixel_purchase", "value": "4"},
                                ],
                                "action_values": [{"action_type": "offsite_conversion.fb_pixel_purchase", "value": "2000000"}],
                            }
                        ]
                    }
                return {"data": []}

        with tempfile.TemporaryDirectory() as td:
            proj_path = Path(td) / "projects.json"
            act_path = Path(td) / "act.json"
            projs = cockpit_service.list_meta_projects(projects_path=proj_path)
            self.assertEqual(len(projs), 3)
            # Attach pixel px_999 explicitly to khai-hoan-derma
            saved = cockpit_service.save_meta_project(
                {
                    "project_id": "khai-hoan-derma",
                    "name": "Nhà thuốc / Khải Hoàn Derma",
                    "model": "PIXEL_ECOM",
                    "monthly_budget_vnd": 10000000,
                    "page_ids": ["448549695017690", "111522715314869"],
                    "pixel_ids": ["px_999"],
                },
                projects_path=proj_path,
                activity_store=act_path,
            )
            self.assertEqual(saved["project"]["pixel_ids"], ["px_999"])

            # Cross-TKQC ALL scope computes mixed VNĐ rollup
            res_all = cockpit_service.get_cockpit_analytics(
                _cfg(),
                date_preset="last_7d",
                ad_account_id="ALL",
                projects_path=proj_path,
                client=MultiProjectClient(),
            )
            self.assertTrue(res_all["mixed_currency"])
            self.assertEqual(res_all["summary"]["spend_vnd"], 754000)  # $10 * 25400 + 500000 VND
            self.assertEqual(res_all["summary"]["purchases"], 4)
            self.assertEqual(res_all["summary"]["add_to_cart"], 18)
            self.assertEqual(res_all["available_pixels"][0]["id"], "px_999")

            # Filtering by Derma project isolates pixel campaign cleanly
            res_derma = cockpit_service.get_cockpit_analytics(
                _cfg(),
                date_preset="last_7d",
                project_id="khai-hoan-derma",
                projects_path=proj_path,
                client=MultiProjectClient(),
            )
            self.assertEqual(res_derma["project_id"], "khai-hoan-derma")
            self.assertEqual(len(res_derma["ads"]), 1)
            self.assertEqual(res_derma["ads"][0]["ad_name"], "Serum Web")
            self.assertEqual(res_derma["ads"][0]["roas"], 4.0)
            self.assertEqual(res_derma["summary"]["spend_vnd"], 500000)

            # Create & delete custom project
            created = cockpit_service.save_meta_project(
                {"name": "Test Brand X", "model": "SPA_MESSAGING", "monthly_budget_vnd": 5000000},
                projects_path=proj_path,
                activity_store=act_path,
            )
            self.assertEqual(created["project"]["project_id"], "test-brand-x")
            deleted = cockpit_service.delete_meta_project("test-brand-x", projects_path=proj_path, activity_store=act_path)
            self.assertTrue(deleted["deleted"])

    def test_cockpit_ui_includes_tab4_inbox_elements(self):
        ui_dir = Path(__file__).resolve().parents[1] / "web_ui"
        html = (ui_dir / "cockpit.html").read_text(encoding="utf-8")
        js = (ui_dir / "cockpit.js").read_text(encoding="utf-8")
        self.assertIn('data-tab="inbox"', html)
        self.assertIn('id="tab-inbox"', html)
        self.assertIn('tab-${valid}', js)
        for dom_id in (
            "inboxPageSelect",
            "inboxProjectBadge",
            "inboxRangeSelect",
            "syncInboxBtn",
            "inboxKpis",
            "inboxCampaignStrip",
            "inboxFunnelBody",
            "inboxConvList",
            "inboxDetailPane",
            "inboxVerifyToken",
        ):
            self.assertIn(dom_id, html)
            self.assertIn(dom_id, js)
        self.assertIn("/api/meta/messenger-report", js)
        self.assertIn("/api/meta/messenger-sync", js)
        self.assertIn("/api/meta/messenger-conversation", js)
        self.assertIn("/api/meta/messenger-capi", js)
        for capi_id in ("capiDatasetSelect", "capiEventSelect", "capiValueInput", "sendInboxCapiBtn"):
            self.assertIn(capi_id, js)

    def test_cockpit_snapshot_attaches_projects_across_multiple_accounts(self):
        class MultiSnapClient:
            def get(self, path, **params):
                if path == "me":
                    return {"id": "1", "name": "Worker"}
                if path == "me/permissions":
                    return {"data": [{"permission": "ads_management", "status": "granted"}, {"permission": "business_management", "status": "granted"}]}
                if path == "me/adaccounts":
                    return {
                        "data": [
                            {"id": "act_us", "name": "TKQC US", "account_status": 1, "currency": "USD"},
                            {"id": "act_vn", "name": "Ads BM Chinh", "account_status": 1, "currency": "VND"},
                        ]
                    }
                if path == "me/accounts":
                    return {
                        "data": [
                            {"id": "492651163923601", "name": "Khai Hoan Skincare", "tasks": ["MANAGE"]},
                            {"id": "448549695017690", "name": "Khai Hoan Derma", "tasks": ["MANAGE"]},
                        ]
                    }
                if path == "act_us":
                    return {"id": "act_us", "name": "TKQC US", "account_status": 1, "currency": "USD"}
                if path == "act_us/customaudiences":
                    return {"data": [{"id": "a1", "name": "KHSK - Tuong tac Page"}]}
                if path == "act_us/campaigns":
                    return {
                        "data": [{
                            "id": "camp_spa",
                            "name": "Camp Skincare",
                            "objective": "OUTCOME_ENGAGEMENT",
                            "effective_status": "ACTIVE",
                            "adsets": {"data": [{
                                "id": "s_spa",
                                "name": "T2 Skincare",
                                "effective_status": "ACTIVE",
                                "optimization_goal": "CONVERSATIONS",
                                "daily_budget": "200",
                                "budget_remaining": "150",
                                "promoted_object": {"page_id": "492651163923601"},
                                "ads": {"data": [{"id": "ad1", "name": "Peel", "effective_status": "ACTIVE"}]},
                            }]},
                        }]
                    }
                if path == "act_vn/campaigns":
                    return {
                        "data": [{
                            "id": "camp_derma",
                            "name": "Camp Derma",
                            "objective": "OUTCOME_SALES",
                            "effective_status": "ACTIVE",
                            "adsets": {"data": [{
                                "id": "s_derma",
                                "name": "Web Sales",
                                "effective_status": "ACTIVE",
                                "optimization_goal": "OFFSITE_CONVERSIONS",
                                "daily_budget": "200000",
                                "budget_remaining": "150000",
                                "promoted_object": {"page_id": "448549695017690"},
                                "ads": {"data": [{"id": "ad2", "name": "Serum", "effective_status": "ACTIVE"}]},
                            }]},
                        }]
                    }
                return {"data": []}

        cfg = meta_service.MetaConfig(
            access_token="SECRET",
            api_version="v25.0",
            ad_account_id="act_us",
            page_id="492651163923601",
            adset_template_map={},
            default_adset_template_id="",
            allow_default_template=False,
            test_mode=False,
        )
        with tempfile.TemporaryDirectory() as td:
            proj_path = Path(td) / "projects.json"
            snap = cockpit_service.get_cockpit_snapshot(cfg, client=MultiSnapClient(), projects_path=proj_path)
            self.assertEqual(len(snap["projects"]), 3)
            camps_by_id = {c["id"]: c for c in snap["campaigns"]}
            self.assertEqual(camps_by_id["camp_spa"]["project_id"], "khai-hoan-skincare")
            self.assertEqual(camps_by_id["camp_spa"]["currency"], "USD")
            self.assertEqual(camps_by_id["camp_derma"]["project_id"], "khai-hoan-derma")
            self.assertEqual(camps_by_id["camp_derma"]["currency"], "VND")
            self.assertEqual(camps_by_id["camp_derma"]["adsets"][0]["budget_display"], "200,000đ")

            wd_path = Path(td) / "wd.json"
            pol_path = Path(td) / "wd_pol.json"
            act_path = Path(td) / "act.json"
            wd_doc = cockpit_service.run_camp_watchdog_check(
                cfg,
                client=MultiSnapClient(),
                watchdog_path=wd_path,
                policy_path=pol_path,
                activity_store=act_path,
                projects_path=proj_path,
            )
            wd_alerts = {a["adset_name"]: a for a in wd_doc["alerts"]}
            self.assertEqual(wd_alerts["Web Sales"]["account_id"], "act_vn")
            self.assertEqual(wd_alerts["Web Sales"]["account_name"], "Ads BM Chinh")
            self.assertEqual(wd_alerts["Web Sales"]["project_id"], "khai-hoan-derma")

    def test_playbook_and_handover_pack_sync_rules_checkpoints_and_activities(self):
        from ads_core.ai_activity_service import (
            list_ai_activities,
            list_ai_playbook_items,
            record_ai_activity,
            record_ai_playbook_item,
            update_ai_playbook_status,
        )

        with tempfile.TemporaryDirectory() as td:
            store = Path(td) / "activity.json"
            rule = record_ai_playbook_item(
                title="Gop T1+T2 cho Phan Thiet",
                content="Vung nho <200k uu tien chay Video trong CONVERSATIONS.",
                kind="RULE",
                project_id="khai-hoan-skincare",
                actor="Danny",
                store_path=store,
            )
            cp = record_ai_playbook_item(
                title="Check 6 bai sau 48h",
                content="Bai nao >$3 ma 0 tin nhan thi pause.",
                kind="CHECKPOINT",
                project_id="khai-hoan-skincare",
                due_at="2026-12-15 12:00",
                actor="Agent Danny",
                store_path=store,
            )
            record_ai_activity(
                "pause_ad",
                actor="Agent Danny",
                summary="Tam dung [T3] P47 vi DISAPPROVED",
                access="write",
                page_id="492651163923601",
                store_path=store,
            )

            listed = list_ai_playbook_items(project_id="khai-hoan-skincare", store_path=store)
            self.assertEqual(listed["open_checkpoints_count"], 1)
            self.assertEqual(listed["active_rules_count"], 1)

            updated = update_ai_playbook_status(cp["id"], "DONE", note="Da tat 2 bai yeu", store_path=store)
            self.assertEqual(updated["status"], "DONE")
            self.assertEqual(list_ai_playbook_items(store_path=store)["open_checkpoints_count"], 0)

            # Re-open checkpoint to verify inclusion in Connect AI markdown
            update_ai_playbook_status(cp["id"], "OPEN", store_path=store)
            analytics = {
                "account_id": "act_1",
                "currency": "USD",
                "date_preset": "last_7d",
                "project_id": "khai-hoan-skincare",
                "active_project": {"name": "Khai Hoan Skincare"},
                "summary": {"spend": 10.0, "messages": 4},
                "purpose_breakdown": [],
                "region_breakdown": [],
                "age_gender_breakdown": [],
                "adset_targets": {},
                "ads": [
                    {
                        "funnel_tag": "T2",
                        "purpose_tag": "T2_MESSAGES",
                        "campaign_name": "Camp",
                        "adset_name": "T1+T2",
                        "ad_name": "Ad 1",
                        "ad_id": "ad_1",
                        "object_story_id": "pg_1_post_1",
                        "spend": 5.0,
                        "frequency": 1.2,
                        "cpm": 1.5,
                        "ctr": 1.8,
                        "hook_rate_pct": 25.0,
                        "thruplay": 50,
                        "video_p75": 40,
                        "messages": 3,
                        "cost_per_message": 1.67,
                        "signal_label": "OK",
                        "advice": "Giu",
                    }
                ],
                "alerts": [],
            }
            md = cockpit_service.build_ai_connect_markdown(
                analytics,
                playbook_items=list_ai_playbook_items(project_id="khai-hoan-skincare", store_path=store)["items"],
                recent_activities=list_ai_activities(limit=10, access="write", store_path=store)["activities"],
                creative_notes={"pg_1_post_1": "[video · score 83] So peel da bong troc"},
            )
            self.assertIn("1B. PLAYBOOK TEAM", md)
            self.assertIn(rule["title"], md)
            self.assertIn(cp["title"], md)
            self.assertIn("Tam dung [T3] P47 vi DISAPPROVED", md)
            self.assertIn("So peel da bong troc", md)
            self.assertIn("POST http://127.0.0.1:8897/api/ai/playbook", md)

    def test_diagnose_analytics_ad_pixel_atc_and_awareness_reach(self):
        sig_atc, lbl_atc, adv_atc = cockpit_service._diagnose_analytics_ad(
            spend=4.2,
            impressions=1200,
            frequency=1.4,
            cpm=3.5,
            ctr=1.9,
            messages=0,
            thruplay=0,
            video_p75=0,
            funnel_tag="Khác",
            status="ACTIVE",
            currency="USD",
            purpose_tag="LEAD_SALES",
            add_to_cart=3,
            view_content=18,
            pixel_id="px_1",
            campaign_objective="OUTCOME_SALES",
            optimization_goal="OFFSITE_CONVERSIONS",
        )
        self.assertEqual(sig_atc, "MONITOR")
        self.assertIn("ATC", lbl_atc)
        self.assertNotIn("0 tin", adv_atc)

        sig_aw, lbl_aw, adv_aw = cockpit_service._diagnose_analytics_ad(
            spend=5.0,
            impressions=4000,
            frequency=1.6,
            cpm=1.25,
            ctr=1.1,
            messages=0,
            thruplay=650,
            video_p75=310,
            funnel_tag="Khác",
            status="ACTIVE",
            currency="USD",
            purpose_tag="T1_VIDEO",
            campaign_objective="OUTCOME_AWARENESS",
            optimization_goal="THRUPLAY",
        )
        self.assertEqual(sig_aw, "KEEP_T1")
        self.assertIn("Video", lbl_aw)
        self.assertIn("650 ThruPlay", adv_aw)
