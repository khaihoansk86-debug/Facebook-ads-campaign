import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from ads_core import cockpit_service
from ads_core.ai_activity_service import (
    compact_ai_playbook,
    list_ai_playbook_items,
    record_ai_playbook_item,
    update_ai_playbook_status,
)
from ads_core.content_hub_bridge import list_content_hub_feedback
from ads_core.learning_loop_service import (
    due_digest_slot,
    execute_quick_repairs,
    get_learning_digest_state,
    run_inbox_and_content_digest,
    score_ad_effectiveness,
)
from ads_core.meta_service import MetaConfig


def _cfg() -> MetaConfig:
    return MetaConfig(
        access_token="SECRET",
        api_version="v25.0",
        ad_account_id="act_1",
        page_id="pg_1",
        adset_template_map={},
        default_adset_template_id="",
        allow_default_template=False,
        test_mode=False,
    )


class LearningLoopServiceTests(unittest.TestCase):
    def test_due_digest_slot_respects_vn_morning_and_evening_schedules(self):
        with tempfile.TemporaryDirectory() as td:
            dig_dir = Path(td)
            # 09:00 VN == 02:00 UTC (too early for 09:30)
            self.assertIsNone(due_digest_slot(datetime(2026, 12, 13, 2, 0, tzinfo=timezone.utc), digest_dir=dig_dir))
            # 09:35 VN == 02:35 UTC -> morning
            self.assertEqual(due_digest_slot(datetime(2026, 12, 13, 2, 35, tzinfo=timezone.utc), digest_dir=dig_dir), "morning")
            # 20:45 VN == 13:45 UTC -> evening
            self.assertEqual(due_digest_slot(datetime(2026, 12, 13, 13, 45, tzinfo=timezone.utc), digest_dir=dig_dir), "evening")

    def test_score_ad_effectiveness_classifies_winner_loser_and_disapproved(self):
        tier_w, _ = score_ad_effectiveness({
            "status": "ACTIVE",
            "spend_vnd": 300000,
            "started": 10,
            "replied_7d": 7,
            "depth_2": 5,
            "inbox_booked_or_phone": 1,
            "reply_rate_pct": 70.0,
            "cost_per_replied_vnd": 42857,
        })
        self.assertEqual(tier_w, "WINNER_SCALE")

        tier_l, _ = score_ad_effectiveness({
            "status": "ACTIVE",
            "spend_vnd": 95000,
            "started": 0,
            "replied_7d": 0,
            "reply_rate_pct": 0.0,
        })
        self.assertEqual(tier_l, "KILL_OR_REFRESH")

        tier_d, _ = score_ad_effectiveness({"status": "DISAPPROVED", "spend_vnd": 0})
        self.assertEqual(tier_d, "KILL_OR_REFRESH")

    def test_digest_distills_playbook_dedups_content_hub_and_repairs(self):
        class FakeClient:
            def __init__(self):
                self.posted = []

            def get(self, path, **params):
                return {"id": path, "name": "Ad", "status": "PAUSED", "effective_status": "PAUSED"}

            def post(self, path, **params):
                self.posted.append((path, params))
                return {"success": True}

        fake_report = {
            "summary": {"meta_started": 12, "meta_replied": 8, "meta_depth_2": 5, "inbox_booked_or_phone": 2, "inbox_needs_reply": 1, "inbox_sla_10m": 0},
            "campaign_rows": [
                {
                    "campaign_id": "c1",
                    "campaign_name": "Camp T2",
                    "currency": "USD",
                    "spend": 20.0,
                    "spend_vnd": 508000,
                    "started": 12,
                    "replied_7d": 8,
                    "reply_rate_pct": 66.7,
                    "depth_2": 5,
                    "inbox_booked_or_phone": 2,
                    "cost_per_replied_vnd": 63500,
                }
            ],
            "ad_funnel_rows": [
                {
                    "ad_id": "ad_win",
                    "ad_name": "So peel 0 bong",
                    "campaign_id": "c1",
                    "campaign_name": "Camp T2",
                    "status": "ACTIVE",
                    "currency": "USD",
                    "spend": 15.0,
                    "spend_vnd": 381000,
                    "started": 12,
                    "replied_7d": 8,
                    "depth_2": 5,
                    "inbox_booked_or_phone": 2,
                    "leads": 0,
                    "reply_rate_pct": 66.7,
                    "cost_per_replied": 1.88,
                    "cost_per_replied_vnd": 47625,
                },
                {
                    "ad_id": "ad_bad",
                    "ad_name": "Bai dot tien 0 tin",
                    "campaign_id": "c1",
                    "campaign_name": "Camp T2",
                    "status": "ACTIVE",
                    "currency": "USD",
                    "spend": 4.0,
                    "spend_vnd": 101600,
                    "started": 0,
                    "replied_7d": 0,
                    "depth_2": 0,
                    "inbox_booked_or_phone": 0,
                    "leads": 0,
                    "reply_rate_pct": 0.0,
                    "cost_per_replied": None,
                    "cost_per_replied_vnd": None,
                },
            ],
            "ads_options": [{"ad_id": "ad_win", "post_url": "https://www.facebook.com/pg_1_111"}],
        }

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            dig_dir = root / "digests"
            act_store = root / "activity.json"
            fb_store = root / "feedback.json"
            wd_store = root / "wd.json"
            pol_store = root / "pol.json"
            aud_store = root / "audits.json"
            fake_client = FakeClient()

            with patch("ads_core.learning_loop_service.sync_page_inbox_conversations", return_value={"synced": 10}), \
                 patch("ads_core.learning_loop_service.run_camp_watchdog_check", return_value={"alerts": [{"severity": "HIGH", "code": "AD_DISAPPROVED", "object_id": "ad_dis", "object_type": "ad", "ad_name": "P47", "title": "Tu choi", "detail": "Vi pham"}]}), \
                 patch("ads_core.learning_loop_service.get_messenger_attribution_report", return_value=fake_report):
                res = run_inbox_and_content_digest(
                    _cfg(),
                    slot_label="morning",
                    now_utc=datetime(2026, 12, 13, 3, 0, tzinfo=timezone.utc),
                    client=fake_client,
                    digest_dir=dig_dir,
                    activity_store=act_store,
                    feedback_ledger_path=fb_store,
                    watchdog_path=wd_store,
                    policy_path=pol_store,
                    audits_path=aud_store,
                    auto_fix_disapproved=True,
                )

            latest = res["latest_digest"]
            self.assertEqual(latest["slot"], "morning")
            self.assertEqual(res["schedule_state"]["last_morning_date"], "2026-12-13")
            self.assertEqual(len(latest["winners"]), 1)
            self.assertEqual(len(latest["losers"]), 1)
            self.assertEqual(len(latest["quick_repairs"]), 2)
            # Auto-fixed DISAPPROVED ad
            self.assertEqual(fake_client.posted[0], ("ad_dis", {"status": "PAUSED"}))

            # Playbook distilled 1 RULE + 1 CHECKPOINT
            pb = list_ai_playbook_items(store_path=act_store)
            self.assertEqual(pb["active_rules_count"], 1)
            self.assertEqual(pb["open_checkpoints_count"], 1)

            # Content Hub received 2 non-duplicated records
            self.assertEqual(list_content_hub_feedback(ledger_path=fb_store)["total"], 2)

            # Running evening scan updates comparisons and does NOT duplicate Playbook/Content Hub
            fake_report["summary"]["meta_replied"] = 11
            with patch("ads_core.learning_loop_service.sync_page_inbox_conversations", return_value={"synced": 5}), \
                 patch("ads_core.learning_loop_service.run_camp_watchdog_check", return_value={"alerts": []}), \
                 patch("ads_core.learning_loop_service.get_messenger_attribution_report", return_value=fake_report):
                res2 = run_inbox_and_content_digest(
                    _cfg(),
                    slot_label="evening",
                    now_utc=datetime(2026, 12, 13, 13, 35, tzinfo=timezone.utc),
                    client=fake_client,
                    digest_dir=dig_dir,
                    activity_store=act_store,
                    feedback_ledger_path=fb_store,
                    watchdog_path=wd_store,
                    policy_path=pol_store,
                    audits_path=aud_store,
                )
            self.assertTrue(any("+3" in c for c in res2["latest_digest"]["comparisons"]))
            self.assertEqual(list_ai_playbook_items(store_path=act_store)["total"], 2)
            self.assertEqual(list_content_hub_feedback(ledger_path=fb_store)["total"], 2)
            self.assertIsNone(due_digest_slot(datetime(2026, 12, 13, 14, 0, tzinfo=timezone.utc), digest_dir=dig_dir))

            # Quick repair on demand pauses remaining bad ad
            rep = execute_quick_repairs(_cfg(), object_ids=["ad_bad"], client=fake_client, digest_dir=dig_dir, activity_store=act_store)
            self.assertEqual(rep["repaired_count"], 1)
            self.assertTrue(get_learning_digest_state(digest_dir=dig_dir)["latest_digest"])

    def test_compact_ai_playbook_dedups_rules_and_caps_history(self):
        with tempfile.TemporaryDirectory() as td:
            act_store = Path(td) / "activity.json"
            # Same title twice -> keeps newest rule only
            r1 = record_ai_playbook_item(
                kind="RULE",
                title="Quy tắc: Trùng tên cần gộp",
                content="Bản cũ",
                store_path=act_store,
            )
            r2 = record_ai_playbook_item(
                kind="RULE",
                title="Quy tắc: Trùng tên cần gộp",
                content="Bản mới",
                store_path=act_store,
            )
            for idx in range(12):
                record_ai_playbook_item(
                    kind="RULE",
                    title=f"Rule {idx}",
                    content=f"Rule summary {idx}",
                    store_path=act_store,
                )
            for idx in range(18):
                cp = record_ai_playbook_item(
                    kind="CHECKPOINT",
                    title=f"Checkpoint done {idx}",
                    content=f"Done {idx}",
                    store_path=act_store,
                )
                update_ai_playbook_status(cp["id"], "DONE", store_path=act_store)

            res = compact_ai_playbook(
                max_active_rules=10,
                max_done_history=15,
                stale_days=14,
                store_path=act_store,
            )
            self.assertEqual(res["active_rules"], 10)
            self.assertGreaterEqual(res["archived_duplicates"], 1)
            self.assertGreaterEqual(res["archived_excess"], 2)
            self.assertLessEqual(res["history_kept"], 15)

            active_rules = [
                it
                for it in list_ai_playbook_items(limit=50, store_path=act_store)["items"]
                if it.get("kind") == "RULE" and it.get("status") == "ACTIVE"
            ]
            self.assertEqual(len(active_rules), 10)
            ids = {it["id"] for it in active_rules}
            self.assertNotIn(r1["id"], ids)
            self.assertTrue(r2["id"])

    def test_watchdog_emits_inbox_sla_overdue_and_respects_spent_pct(self):
        import json
        from datetime import timedelta

        class MinimalWatchClient:
            def get(self, path, **params):
                if path == "me":
                    return {"id": "1", "name": "Worker"}
                if path == "me/permissions":
                    return {"data": [{"permission": "ads_management", "status": "granted"}]}
                if path == "me/adaccounts":
                    return {"data": [{"id": "act_1", "name": "TKQC 1", "account_status": 1, "currency": "USD", "timezone_name": "UTC"}]}
                if path == "me/accounts":
                    return {"data": [{"id": "pg_1", "name": "Page 1"}]}
                if path == "act_1/campaigns":
                    return {"data": []}
                if path == "act_1/ads":
                    return {"data": []}
                return {"data": []}

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            wd_path = root / "wd.json"
            pol_path = root / "pol.json"
            act_path = root / "act.json"
            inbox_path = root / "inbox.json"
            stale_iso = (datetime.now(timezone.utc) - timedelta(minutes=25)).isoformat()
            inbox_path.write_text(
                json.dumps(
                    {
                        "conversations": {
                            "c_sla_1": {
                                "conversation_id": "c_sla_1",
                                "page_id": "pg_1",
                                "psid": "psid_1",
                                "sender_name": "Khach Cho Lau",
                                "needs_reply": True,
                                "updated_time": stale_iso,
                            },
                            "c_old_2025": {
                                "conversation_id": "c_old_2025",
                                "page_id": "pg_1",
                                "psid": "psid_old",
                                "sender_name": "Khach Cu 2025",
                                "needs_reply": True,
                                "updated_time": "2025-05-01T08:00:00+00:00",
                            },
                        }
                    }
                ),
                encoding="utf-8",
            )

            doc = cockpit_service.run_camp_watchdog_check(
                _cfg(),
                client=MinimalWatchClient(),
                watchdog_path=wd_path,
                policy_path=pol_path,
                activity_store=act_path,
                inbox_store=inbox_path,
            )
            self.assertEqual(doc["summary"]["inbox_sla_10m"], 1)
            sla_alerts = [a for a in doc["alerts"] if a.get("code") == "INBOX_SLA_OVERDUE"]
            self.assertEqual(len(sla_alerts), 1)
            self.assertEqual(sla_alerts[0]["severity"], "HIGH")
            self.assertEqual(sla_alerts[0]["object_type"], "inbox")

    def test_distill_project_ads_skill_and_dual_self_learning_in_connect_ai(self):
        import json
        from ads_core.learning_loop_service import distill_project_ads_skill, run_dual_self_learning_cycle

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            proj_path = root / "projects.json"
            inbox_path = root / "inbox.json"
            act_path = root / "act.json"
            kb_dir = root / "project_knowledge"
            kb_idx = root / "kb_idx.json"
            skills_idx = root / "skills.json"

            proj_path.write_text(
                json.dumps(
                    {
                        "projects": [
                            {
                                "project_id": "khai-hoan-skincare",
                                "name": "Khải Hoàn Skincare (Spa)",
                                "model": "SPA_MESSAGING",
                                "page_ids": ["pg_1"],
                                "pixel_ids": [],
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            inbox_path.write_text(
                json.dumps(
                    {
                        "conversations": {
                            "c_good": {
                                "conv_id": "c_good",
                                "page_id": "pg_1",
                                "page_turns": 2,
                                "quality_stage": "BOOKED_OR_PHONE",
                                "messages": [
                                    {"sender_role": "customer", "text": "Peel 550K con khong em? 0912345678", "created_time": "2026-12-13T09:00:00+00:00"},
                                    {"sender_role": "page", "text": "Da ben minh van giu uu dai Peel 550K nha ban, de ben minh hen lich cho ban nha.", "created_time": "2026-12-13T09:05:00+00:00"},
                                ],
                            }
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            an_data = {
                "currency": "USD",
                "project_id": "khai-hoan-skincare",
                "summary": {"spend_vnd": 600000, "messages": 10, "leads": 1, "purchases": 0, "cpm_vnd": 45000, "ctr": 2.1},
                "placement_breakdown": [
                    {"key": "facebook_reels", "label": "Facebook Reels", "spend": 12.0, "spend_vnd": 300000, "messages": 8, "leads": 0, "ctr": 2.8},
                    {"key": "audience_network", "label": "Audience Network", "spend": 4.0, "spend_vnd": 100000, "messages": 0, "leads": 0, "ctr": 0.4},
                ],
                "demo_breakdown": [
                    {"key": "female:25-34", "label": "Nữ 25-34", "spend": 10.0, "spend_vnd": 250000, "messages": 7, "leads": 0},
                    {"key": "female:45-54", "label": "Nữ 45-54", "spend": 3.0, "spend_vnd": 75000, "messages": 0, "leads": 0},
                ],
                "region_breakdown": [
                    {"region": "Bình Thuận", "spend": 10.0, "spend_share_pct": 52.0, "impressions": 4000, "reach": 3000, "messages": 6},
                    {"region": "Hồ Chí Minh", "spend": 4.0, "spend_share_pct": 20.0, "impressions": 2000, "reach": 1800, "messages": 1},
                    {"region": "Đồng Nai", "spend": 3.0, "spend_share_pct": 15.0, "impressions": 1500, "reach": 1200, "messages": 1},
                    {"region": "Lâm Đồng", "spend": 2.0, "spend_share_pct": 13.0, "impressions": 1000, "reach": 900, "messages": 0},
                ],
                "ads": [],
                "purpose_breakdown": [],
            }
            rep_data = {
                "campaign_rows": [
                    {"campaign_id": "c_eff", "campaign_name": "Camp T2 Peel", "project_id": "khai-hoan-skincare", "verdict_code": "EFFECTIVE", "inbox_potential": 5, "inbox_booked_or_phone": 2, "inbox_junk": 0, "inbox_matched": 5},
                    {"campaign_id": "c_sp", "campaign_name": "Camp Rac", "project_id": "khai-hoan-skincare", "verdict_code": "SPAM_HEAVY", "inbox_potential": 0, "inbox_booked_or_phone": 0, "inbox_junk": 4, "inbox_matched": 4, "junk_rate_pct": 100.0},
                ],
                "ad_funnel_rows": [
                    {"ad_id": "a1", "ad_name": "P03 Peel 0 bong", "project_id": "khai-hoan-skincare", "started": 8, "depth_2": 5, "inbox_booked_or_phone": 2, "spend_vnd": 250000},
                ],
            }

            sk = distill_project_ads_skill(
                "khai-hoan-skincare",
                analytics_data=an_data,
                messenger_report=rep_data,
                projects_path=proj_path,
                activity_store=act_path,
                knowledge_dir=kb_dir,
                skills_path=skills_idx,
            )
            self.assertTrue(Path(sk["markdown_path"]).is_file())
            codes = {r["code"] for r in sk["rules"]}
            self.assertIn("PLACEMENT_WIN", codes)
            self.assertIn("PLACEMENT_WASTE", codes)
            self.assertIn("DEMO_WIN", codes)
            self.assertIn("DEMO_WASTE", codes)
            self.assertIn("GEO_LEAK", codes)
            self.assertIn("CAMP_EFFECTIVE", codes)
            self.assertIn("CAMP_SPAM", codes)

            with patch("ads_core.learning_loop_service.distill_project_ads_skill", return_value=sk):
                dual = run_dual_self_learning_cycle(
                    project_id="khai-hoan-skincare",
                    store_path=inbox_path,
                    projects_path=proj_path,
                    activity_store=act_path,
                    knowledge_dir=kb_dir,
                    knowledge_index_path=kb_idx,
                    ads_skills_path=skills_idx,
                    auto_distill_playbook=True,
                    use_llm=False,
                )
            self.assertEqual(len(dual["project_voices"]), 1)
            self.assertEqual(len(dual["project_skills"]), 1)
            self.assertGreaterEqual(len(dual["distilled_playbook_titles"]), 1)

            md_connect = cockpit_service.build_ai_connect_markdown(
                an_data,
                learning_digest={
                    "latest_digest": {
                        "learned_ads_skills": [sk],
                        "learned_project_voices": [{"project_id": "khai-hoan-skincare", "project_name": "Khải Hoàn Skincare (Spa)", "filename": "khai-hoan-skincare.md", "learned_conversations_count": 1, "tone_profile": dual["project_voices"][0]["tone_profile"]}],
                    }
                },
            )
            self.assertIn("SKILL TỰ HỌC PHÂN TÍCH", md_connect)
            self.assertIn("GEO_LEAK", md_connect)
            self.assertIn("khai-hoan-skincare.md", md_connect)

    def test_daily_learning_schedule_runs_once_per_day_at_configured_time(self):
        from ads_core.learning_loop_service import (
            get_daily_learning_schedule,
            is_daily_learning_due,
            run_scheduled_daily_learning,
            save_daily_learning_schedule,
        )

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            sched_path = root / "learning_schedule.json"
            act_path = root / "ai_activity.json"

            # Default is 21:00 VN (14:00 UTC)
            sched = get_daily_learning_schedule(schedule_path=sched_path)
            self.assertTrue(sched["enabled"])
            self.assertEqual(sched["run_time"], "21:00")

            # Change fixed daily run time to 21:30 VN (14:30 UTC)
            saved = save_daily_learning_schedule({"run_time": "21:30", "enabled": True}, schedule_path=sched_path)
            self.assertEqual(saved["run_time"], "21:30")

            # 21:15 VN (14:15 UTC) -> not due yet
            self.assertFalse(is_daily_learning_due(datetime(2026, 12, 14, 14, 15, tzinfo=timezone.utc), schedule_path=sched_path))
            # 21:35 VN (14:35 UTC) -> due!
            due_dt = datetime(2026, 12, 14, 14, 35, tzinfo=timezone.utc)
            self.assertTrue(is_daily_learning_due(due_dt, schedule_path=sched_path))

            with patch(
                "ads_core.learning_loop_service.run_dual_self_learning_cycle",
                return_value={"ok": True, "project_voices": [{"project_id": "p1"}], "project_skills": [{"project_id": "p1"}], "distilled_playbook_titles": ["R1"]},
            ) as learn_mock:
                first = run_scheduled_daily_learning(
                    now_utc=due_dt,
                    sync_inbox=False,
                    use_llm=False,
                    schedule_path=sched_path,
                    activity_store=act_path,
                )
                self.assertTrue(first["ran"])
                self.assertEqual(first["schedule"]["last_run_date"], "2026-12-14")
                learn_mock.assert_called_once()

                # Same day later (22:15 VN = 15:15 UTC) -> skips because already ran once today
                second = run_scheduled_daily_learning(
                    now_utc=datetime(2026, 12, 14, 15, 15, tzinfo=timezone.utc),
                    sync_inbox=False,
                    use_llm=False,
                    schedule_path=sched_path,
                    activity_store=act_path,
                )
                self.assertFalse(second["ran"])
                self.assertEqual(second["skipped_reason"], "not_due")
                learn_mock.assert_called_once()

                # Next day at 21:30 VN (14:30 UTC) -> due again!
                self.assertTrue(is_daily_learning_due(datetime(2026, 12, 15, 14, 30, tzinfo=timezone.utc), schedule_path=sched_path))
