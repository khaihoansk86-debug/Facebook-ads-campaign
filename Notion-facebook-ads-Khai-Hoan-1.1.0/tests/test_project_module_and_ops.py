import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from ads_core import alert_notifier_service as ans
from ads_core import cockpit_service as cs
from ads_core import dom_browser_worker as dbw
from ads_core import messenger_attribution_service as mas
from ads_core import messenger_flow_router as mfr
from ads_core import messenger_knowledge_service as mks
from ads_core import project_module_service as pms
from ads_core.meta_service import MetaConfig


class ProjectModuleAndOpsTests(unittest.TestCase):
    def test_create_module_writes_four_files_and_preserves_manual_knowledge(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            pdir = base / "projects"
            kdir = base / "project_knowledge"
            mp = base / "meta_projects.json"
            act = base / "activity.json"

            res1 = pms.create_or_update_project_module(
                {
                    "name": "Nha Khoa Smile",
                    "model": "LOCAL_SERVICE",
                    "ad_account_ids": ["act_555"],
                    "page_ids": ["999000111"],
                    "dataset_id": "777888999",
                    "knowledge_manual_md": "# Bảng giá Nha khoa\n- Cạo vôi răng: 200.000đ",
                },
                projects_dir=pdir,
                knowledge_dir=kdir,
                meta_projects_path=mp,
                activity_store=act,
            )
            self.assertTrue(res1["ok"])
            mod = res1["module"]
            self.assertEqual(mod["project_id"], "nha-khoa-smile")
            self.assertEqual(mod["geo_mode"], "locked_radius")
            self.assertTrue(all(mod["files"].values()))

            # Updating manifest without passing knowledge_manual_md must NEVER overwrite human file
            res2 = pms.create_or_update_project_module(
                {
                    "project_id": "nha-khoa-smile",
                    "name": "Nha Khoa Smile Pro",
                    "model": "LOCAL_SERVICE",
                    "monthly_budget_vnd": 15000000,
                },
                projects_dir=pdir,
                knowledge_dir=kdir,
                meta_projects_path=mp,
                activity_store=act,
            )
            self.assertIn("Cạo vôi răng: 200.000đ", res2["module"]["knowledge_manual_md"])
            tgt = pms.resolve_project_ad_targets("nha-khoa-smile", projects_dir=pdir, meta_projects_path=mp)
            self.assertEqual(tgt["ad_account_id"], "act_555")
            self.assertEqual(tgt["dataset_id"], "777888999")

    def test_flow_router_does_not_leak_spa_terms_to_ecom_or_local_project(self):
        with tempfile.TemporaryDirectory() as td:
            mp = Path(td) / "meta_projects.json"
            mp.write_text(
                json.dumps(
                    {
                        "projects": [
                            {
                                "project_id": "fashion-brand",
                                "name": "Fashion Brand",
                                "model": "PIXEL_ECOM",
                                "geo_mode": "nationwide",
                                "page_ids": ["888111222"],
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            conv = {
                "conv_id": "c1",
                "page_id": "888111222",
                "project_id": "fashion-brand",
                "asked_price": True,
                "messages": [{"sender_role": "customer", "text": "Áo sơ mi giá bao nhiêu vậy shop?"}],
            }
            flow = mfr.classify_conversation_flow(conv, projects_path=mp)
            draft_low = flow["suggested_staff_reply"].lower()
            qr_titles = " ".join(q["title"].lower() for q in (flow.get("flow_quick_replies") or []))
            for forbidden in ("peel", "soi da", "nặn mụn", "triệt lông", "300k"):
                self.assertNotIn(forbidden, draft_low)
                self.assertNotIn(forbidden, qr_titles)

    def test_knowledge_manual_works_on_day_zero_without_prior_chat_history(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            pdir = base / "projects"
            mp = base / "meta_projects.json"
            kdir = base / "project_knowledge"
            idx = base / "knowledge_index.json"
            sp = base / "scripts.json"
            act = base / "activity.json"

            pms.create_or_update_project_module(
                {
                    "project_id": "dental-new",
                    "name": "Nha Khoa Mới",
                    "model": "LOCAL_SERVICE",
                    "page_ids": ["777111222"],
                    "knowledge_manual_md": "# Bảng giá\n- Cạo vôi đánh bóng: 250.000đ",
                },
                projects_dir=pdir,
                knowledge_dir=kdir,
                meta_projects_path=mp,
                activity_store=act,
            )

            captured_prompt = []

            def _fake_gemini(prompt: str, **kwargs):
                captured_prompt.append(prompt)
                return json.dumps({"reply": "Dạ cạo vôi đánh bóng bên em là 250k ạ, mình định ghé khung giờ nào nè?", "confident": True, "skip_reply": False})

            with (
                mock.patch.object(pms, "DEFAULT_PROJECTS_DIR", pdir),
                mock.patch.object(mks, "_call_gemini_text", side_effect=_fake_gemini),
            ):
                res = mks.answer_customer_message_from_knowledge(
                    "Cạo vôi giá sao em",
                    page_id="777111222",
                    projects_path=mp,
                    knowledge_dir=None,
                    index_path=idx,
                    scripts_path=sp,
                )
            self.assertIsNotNone(res)
            self.assertIn("250k", res["reply_text"])
            self.assertTrue(captured_prompt and "Cạo vôi đánh bóng: 250.000đ" in captured_prompt[0])

    def test_watchdog_skips_geo_alerts_for_nationwide_projects(self):
        cfg = MetaConfig(
            access_token="TEST_TOK",
            api_version="v25.0",
            ad_account_id="act_1",
            page_id="111",
            adset_template_map={},
            default_adset_template_id="",
            allow_default_template=False,
            test_mode=False,
        )
        fake_snap = {
            "active_account": {"id": "act_1", "name": "ACC1", "currency": "USD", "timezone_name": "UTC", "account_status": 1},
            "projects": [{"project_id": "lyia-house", "name": "LYIA House", "model": "PIXEL_ECOM", "geo_mode": "nationwide"}],
            "campaigns": [
                {
                    "id": "camp1",
                    "name": "LYIA Sales",
                    "effective_status": "ACTIVE",
                    "account_id": "act_1",
                    "account_name": "ACC1",
                    "currency": "USD",
                    "project_id": "lyia-house",
                    "project_name": "LYIA House",
                    "adsets": [
                        {
                            "id": "as1",
                            "name": "Nationwide Women",
                            "effective_status": "ACTIVE",
                            "daily_budget": 10.0,
                            "funnel_tag": "T2",
                            "targeting": {"geo_locked": False, "location_types": ["home", "recent"], "excluded_audiences": []},
                            "ads": [{"id": "ad1", "name": "Dress Reel", "status": "ACTIVE", "effective_status": "ACTIVE"}],
                        }
                    ],
                }
            ],
        }
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            wd_path = base / "wd.json"
            pol_path = base / "pol.json"
            act_path = base / "act.json"
            with (
                mock.patch.object(cs, "get_cockpit_snapshot", return_value=fake_snap),
                mock.patch.object(cs, "get_cockpit_analytics", return_value={"ads": [], "summary": {}, "currency": "USD"}),
            ):
                doc = cs.run_camp_watchdog_check(cfg, watchdog_path=wd_path, policy_path=pol_path, activity_store=act_path)
            codes = [a["code"] for a in doc.get("alerts") or []]
            self.assertNotIn("GEO_EXPANSION_ON", codes)
            self.assertNotIn("GEO_RECENT_INCLUDED", codes)

    def test_inbox_sync_only_logs_activity_when_conversations_change(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            store = base / "inbox.json"
            attr = base / "attr.json"
            act = base / "act.json"
            cfg = MetaConfig(access_token="TOK", api_version="v25.0", ad_account_id="act_1", page_id="492651163923601", adset_template_map={}, default_adset_template_id="", allow_default_template=False, test_mode=False)

            class FakeClient:
                def get(self, path, **kwargs):
                    if path == "me/accounts":
                        return {"data": [{"id": "492651163923601", "name": "Page 1", "access_token": "PTOK"}]}
                    if path.endswith("/conversations"):
                        return {
                            "data": [
                                {
                                    "id": "t_1",
                                    "updated_time": "2026-12-27T01:00:00+0000",
                                    "message_count": 1,
                                    "participants": {"data": [{"id": "u_1", "name": "Lan"}]},
                                    "messages": {"data": [{"id": "m_1", "message": "Hi", "created_time": "2026-12-27T01:00:00+0000", "from": {"id": "u_1", "name": "Lan"}}]},
                                }
                            ]
                        }
                    if path.endswith("/ads"):
                        return {"data": []}
                    return {}

            r1 = mas.sync_page_inbox_conversations(cfg, page_id="492651163923601", store_path=store, attribution_path=attr, activity_store=act, client=FakeClient())
            r2 = mas.sync_page_inbox_conversations(cfg, page_id="492651163923601", store_path=store, attribution_path=attr, activity_store=act, client=FakeClient())

            self.assertEqual(r1["changed_count"], 1)
            self.assertEqual(r2["changed_count"], 0)
            act_doc = json.loads(act.read_text(encoding="utf-8"))
            self.assertEqual(len(act_doc.get("activities") or []), 1)

    def test_telegram_alerts_dedup_and_dom_cache_prune_preserves_cookies(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            st_path = base / "alert_state.json"
            sent_msgs = []
            wd = {"alerts": [{"severity": "HIGH", "code": "PACING_SPIKE", "title": "Spike 3x", "detail": "Test", "object_id": "as1", "project_name": "Spa"}]}
            t0 = datetime(2026, 12, 27, 10, 0, tzinfo=timezone.utc)
            r1 = ans.dispatch_watchdog_and_ops_alerts(
                wd,
                dom_status={"needs_login": True},
                state_path=st_path,
                cooldown_hours=6.0,
                now_utc=t0,
                sender=lambda msg: sent_msgs.append(msg) or {"ok": True},
            )
            r2 = ans.dispatch_watchdog_and_ops_alerts(
                wd,
                dom_status={"needs_login": True},
                state_path=st_path,
                cooldown_hours=6.0,
                now_utc=t0 + timedelta(minutes=30),
                sender=lambda msg: sent_msgs.append(msg) or {"ok": True},
            )
            self.assertEqual(r1["sent_count"], 2)
            self.assertEqual(r2["sent_count"], 0)
            self.assertEqual(len(sent_msgs), 1)

            # Prune DOM cache keeps Cookies intact
            prof = base / "dom_profile"
            (prof / "Default" / "Cache").mkdir(parents=True)
            (prof / "Default" / "Cache" / "blob.bin").write_bytes(b"123456")
            (prof / "Default" / "Network").mkdir(parents=True)
            cookies_f = prof / "Default" / "Network" / "Cookies"
            cookies_f.write_bytes(b"SESSION_OK")
            pr = dbw.prune_dom_browser_cache(profile_dir=prof)
            self.assertTrue(pr["ok"])
            self.assertGreater(pr["pruned_bytes"], 0)
            self.assertTrue(cookies_f.is_file())


    def test_human_grace_cooldown_prevents_instant_hijack_and_recovers_after_grace(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            store = base / "inbox.json"
            scripts_path = base / "scripts.json"
            proj = base / "projects.json"
            kb_dir = base / "kb"
            kb_idx = base / "kb_idx.json"
            act = base / "act.json"
            kb_dir.mkdir(parents=True, exist_ok=True)
            proj.write_text(
                json.dumps({"projects": [{"project_id": "khai-hoan-skincare", "name": "Skincare", "model": "SPA_MESSAGING", "page_ids": ["pg_1"]}]}),
                encoding="utf-8",
            )
            kb_idx.write_text(
                json.dumps({"projects": {"khai-hoan-skincare": {"project_id": "khai-hoan-skincare", "topic_faq": {"pricing": {"winning_reply": "Dạ Peel 0 bong 550k-700k ạ. Chị rảnh khung nào để em giữ lịch ạ?"}}}}}, ensure_ascii=False),
                encoding="utf-8",
            )

            now = datetime.now(timezone.utc)
            human_2m = (now - timedelta(minutes=2)).isoformat(timespec="seconds")
            cust_1m = (now - timedelta(minutes=1)).isoformat(timespec="seconds")
            cust_6m = (now - timedelta(minutes=6)).isoformat(timespec="seconds")
            human_8m = (now - timedelta(minutes=8)).isoformat(timespec="seconds")

            store.write_text(
                json.dumps({
                    "conversations": {
                        "c_staff_active": {
                            "conv_id": "c_staff_active",
                            "page_id": "pg_1",
                            "psid": "u_staff",
                            "customer_name": "Đang Chat NV",
                            "needs_reply": True,
                            "quality_stage": "DEEP_ENGAGED",
                            "updated_time": cust_1m,
                            "messages": [
                                {"id": "h1", "sender_role": "page", "text": "Dạ gói 300 là mụn cơ bản ạ", "created_time": human_2m},
                                {"id": "c1", "sender_role": "customer", "text": "Peel giá sao vậy ạ", "created_time": cust_1m},
                            ],
                        },
                        "c_staff_idle": {
                            "conv_id": "c_staff_idle",
                            "page_id": "pg_1",
                            "psid": "u_idle",
                            "customer_name": "Chờ 6 Phút",
                            "needs_reply": True,
                            "quality_stage": "PRICE_ONLY_OR_DROP",
                            "updated_time": cust_6m,
                            "messages": [
                                {"id": "h2", "sender_role": "page", "text": "Dạ chào chị", "created_time": human_8m},
                                {"id": "c2", "sender_role": "customer", "text": "Peel giá sao vậy chị?", "created_time": cust_6m},
                            ],
                        },
                    }
                }, ensure_ascii=False),
                encoding="utf-8",
            )

            posts = []

            class FakeClient:
                def get(self, path, **kwargs):
                    if path == "me/accounts":
                        return {"data": [{"id": "pg_1", "name": "Skincare", "access_token": "PTOK"}]}
                    return {}

                def post(self, path, **kwargs):
                    posts.append((path, kwargs))
                    return {"message_id": "mid_grace_1"}

            cfg = MetaConfig(access_token="TOK", api_version="v25.0", ad_account_id="act_1", page_id="pg_1", adset_template_map={}, default_adset_template_id="", allow_default_template=False, test_mode=False)
            res = mas.auto_reply_pending_inbox(
                cfg,
                max_age_minutes=120,
                human_grace_minutes=4,
                client=FakeClient(),
                store_path=store,
                scripts_path=scripts_path,
                knowledge_dir=kb_dir,
                knowledge_index_path=kb_idx,
                projects_path=proj,
                activity_store=act,
            )
            self.assertEqual(res["skipped_human_grace_count"], 1)
            self.assertEqual(res["sent_count"], 1)
            self.assertEqual(res["sent"][0]["conv_id"], "c_staff_idle")
            self.assertEqual(len(posts), 1)

    def test_closing_gap_analyzer_and_multi_project_closing_rescue(self):
        from ads_core.messenger_knowledge_service import analyze_conversation_closing_gap

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            store = base / "inbox.json"
            scripts_path = base / "scripts.json"
            proj = base / "projects.json"
            kb_dir = base / "kb"
            kb_idx = base / "kb_idx.json"
            act = base / "act.json"
            kb_dir.mkdir(parents=True, exist_ok=True)
            proj.write_text(
                json.dumps({
                    "projects": [
                        {"project_id": "khai-hoan-skincare", "name": "Khải Hoàn Skincare", "model": "SPA_MESSAGING", "page_ids": ["pg_spa"]},
                        {"project_id": "lyia-house", "name": "LYIA House", "model": "PIXEL_ECOM", "page_ids": ["pg_ecom"]},
                    ]
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            kb_idx.write_text(json.dumps({"projects": {}}), encoding="utf-8")

            # 14:00 VN = 07:00 UTC
            now_dt = datetime(2026, 12, 27, 7, 0, 0, tzinfo=timezone.utc)
            t_cust = (now_dt - timedelta(minutes=26)).isoformat(timespec="seconds")
            t_page = (now_dt - timedelta(minutes=25)).isoformat(timespec="seconds")

            convs = {
                "c_nhim": {
                    "conv_id": "c_nhim",
                    "page_id": "pg_spa",
                    "psid": "u_nhim",
                    "customer_name": "Nhím Chip",
                    "updated_time": t_page,
                    "quality_stage": "DEEP_ENGAGED",
                    "needs_reply": False,
                    "messages": [
                        {"id": "m1", "sender_role": "customer", "text": "Mình xem gói 300-550k ạ", "created_time": t_cust},
                        {"id": "m2", "sender_role": "page", "text": "Dạ gói 300 là cơ bản, gói 550 có điện di ạ", "created_time": t_cust},
                        {"id": "m3", "sender_role": "customer", "text": "1 lần hả shop", "created_time": t_cust},
                        {"id": "m4", "sender_role": "page", "text": "Dạ 1 lần ạ", "created_time": t_page},
                    ],
                },
                "c_anh_nguyen": {
                    "conv_id": "c_anh_nguyen",
                    "page_id": "pg_spa",
                    "psid": "u_anh",
                    "customer_name": "Ánh Nguyên",
                    "updated_time": t_page,
                    "quality_stage": "PRICE_ONLY_OR_DROP",
                    "needs_reply": False,
                    "messages": [
                        {"id": "a1", "sender_role": "customer", "text": "Giá nặn mụn bnh ạ", "created_time": t_cust},
                        {"id": "a2", "sender_role": "page", "text": "Dạ bên mình có các gói nặn mụn: 300k, 350k, 400k, 550k tuỳ theo tình trạng da của bạn sẽ được tư vấn gói phù hợp ạ", "created_time": t_page},
                    ],
                },
                "c_already_closed_hook": {
                    "conv_id": "c_already_closed_hook",
                    "page_id": "pg_spa",
                    "psid": "u_ok",
                    "customer_name": "Đã Hỏi Khung Giờ",
                    "updated_time": t_page,
                    "quality_stage": "DEEP_ENGAGED",
                    "needs_reply": False,
                    "messages": [
                        {"id": "k1", "sender_role": "customer", "text": "Peel giá sao ạ", "created_time": t_cust},
                        {"id": "k2", "sender_role": "page", "text": "Dạ peel không bong 700k ạ. Chị rảnh khung giờ nào để em giữ lịch soi da miễn phí trước cho chị nha?", "created_time": t_page},
                    ],
                },
                "c_staff_promise": {
                    "conv_id": "c_staff_promise",
                    "page_id": "pg_spa",
                    "psid": "u_kent",
                    "customer_name": "Kent Nguyễn",
                    "updated_time": t_page,
                    "quality_stage": "DEEP_ENGAGED",
                    "needs_reply": False,
                    "messages": [
                        {"id": "p1", "sender_role": "customer", "text": "Còn k em ơi", "created_time": t_cust},
                        {"id": "p2", "sender_role": "page", "text": "Dạ cty chưa trả lời ạ", "created_time": t_page},
                        {"id": "p3", "sender_role": "page", "text": "Cty trả lời em sẽ báo lại với mình nha", "created_time": t_page},
                    ],
                },
                "c_lyia_missing": {
                    "conv_id": "c_lyia_missing",
                    "page_id": "pg_ecom",
                    "psid": "u_lyia",
                    "customer_name": "Khách LYIA",
                    "updated_time": t_page,
                    "quality_stage": "PRICE_ONLY_OR_DROP",
                    "needs_reply": False,
                    "messages": [
                        {"id": "l1", "sender_role": "customer", "text": "Đầm midi giá bao nhiêu ạ", "created_time": t_cust},
                        {"id": "l2", "sender_role": "page", "text": "Dạ đầm midi 420k ạ", "created_time": t_page},
                    ],
                },
            }
            store.write_text(json.dumps({"conversations": convs}, ensure_ascii=False), encoding="utf-8")

            gap_nhim = analyze_conversation_closing_gap(convs["c_nhim"], projects_path=proj)
            gap_anh = analyze_conversation_closing_gap(convs["c_anh_nguyen"], projects_path=proj)
            gap_ok = analyze_conversation_closing_gap(convs["c_already_closed_hook"], projects_path=proj)
            self.assertTrue(gap_nhim["needs_closing"])
            self.assertEqual(gap_nhim["gap_code"], "BARE_SHORT_REPLY")
            self.assertTrue(gap_anh["needs_closing"])
            self.assertEqual(gap_anh["gap_code"], "PASSIVE_WEAK_CTA")
            gap_promise = analyze_conversation_closing_gap(convs["c_staff_promise"], projects_path=proj)
            self.assertFalse(gap_promise["needs_closing"])
            self.assertTrue(gap_promise.get("suppress_followup"))
            self.assertEqual(gap_promise["gap_code"], "STAFF_PENDING_PROMISE")
            self.assertFalse(gap_ok["needs_closing"])
            self.assertEqual(gap_ok["gap_code"], "HAS_CLOSING_HOOK")

            sent_posts = []

            class FakePostClient:
                def get(self, path, **kwargs):
                    if path == "me/accounts":
                        return {"data": [
                            {"id": "pg_spa", "name": "Skincare", "access_token": "TOK1"},
                            {"id": "pg_ecom", "name": "LYIA", "access_token": "TOK2"},
                        ]}
                    return {}

                def post(self, path, **kwargs):
                    sent_posts.append((path, kwargs))
                    return {"message_id": f"mid_{len(sent_posts)}"}

            cfg = MetaConfig(access_token="TOK", api_version="v25.0", ad_account_id="act_1", page_id="pg_spa", adset_template_map={}, default_adset_template_id="", allow_default_template=False, test_mode=False)
            res = mas.dispatch_silent_lead_followups(
                cfg,
                min_silence_hours=2.0,
                min_missing_close_minutes=20.0,
                respect_active_hours=True,
                now_dt=now_dt,
                dry_run=False,
                use_llm=False,
                client=FakePostClient(),
                store_path=store,
                scripts_path=scripts_path,
                projects_path=proj,
                knowledge_dir=kb_dir,
                knowledge_index_path=kb_idx,
                activity_store=act,
            )
            sent_cids = {s["conv_id"] for s in res["sent"]}
            self.assertEqual(sent_cids, {"c_nhim", "c_anh_nguyen", "c_lyia_missing"})
            self.assertNotIn("c_already_closed_hook", sent_cids)
            lyia_msg = next(s["nudge_text"] for s in res["sent"] if s["conv_id"] == "c_lyia_missing")
            self.assertIn("size", lyia_msg.lower())
            self.assertNotIn("soi da", lyia_msg.lower())
            for item in res["sent"]:
                self.assertEqual(item["rescue_mode"], "closing_rescue")
                self.assertTrue(item["nudge_text"].endswith("?") or item["nudge_text"].endswith("ạ?") or item["nudge_text"].endswith("nha?"))


    def test_project_module_voice_edit_history_and_rollback(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            pdir = base / "projects"
            kdir = base / "kb"
            mp = base / "meta_projects.json"
            act = base / "act.json"

            r1 = pms.create_or_update_project_module(
                {
                    "name": "Nha Khoa Demo",
                    "model": "LOCAL_SERVICE",
                    "page_ids": ["pg_nk"],
                    "knowledge_manual_md": "# Giá v1\n- Cạo vôi: 200k",
                    "voice_learned_md": "# Giọng v1\n- Dạ chào anh chị",
                    "ads_playbook_md": "# Ads v1\n- Test $2/ngày",
                },
                projects_dir=pdir,
                knowledge_dir=kdir,
                meta_projects_path=mp,
                activity_store=act,
            )
            self.assertTrue(r1["ok"])
            pid = r1["module"]["project_id"]

            r2 = pms.create_or_update_project_module(
                {
                    "project_id": pid,
                    "name": "Nha Khoa Demo",
                    "model": "LOCAL_SERVICE",
                    "page_ids": ["pg_nk"],
                    "knowledge_manual_md": "# Giá v2\n- Cạo vôi: 999k (nhầm)",
                    "voice_learned_md": "# Giọng v2 (nhầm)",
                    "ads_playbook_md": "# Ads v2 (nhầm)",
                    "actor": "Nhân viên A",
                },
                projects_dir=pdir,
                knowledge_dir=kdir,
                meta_projects_path=mp,
                activity_store=act,
            )
            hist = r2["module"].get("history") or []
            self.assertEqual(len(hist), 1)
            snap_id = hist[0]["snapshot_id"]
            self.assertIn("200k", open(pdir / pid / ".history" / f"{snap_id}.json", encoding="utf-8").read())

            rb = pms.rollback_project_module(
                pid,
                snap_id,
                actor="Nhân viên A",
                projects_dir=pdir,
                knowledge_dir=kdir,
                meta_projects_path=mp,
                activity_store=act,
            )
            self.assertTrue(rb["ok"])
            self.assertIn("200k", rb["module"]["knowledge_manual_md"])
            self.assertIn("Giọng v1", rb["module"]["voice_learned_md"])
            self.assertIn("Ads v1", rb["module"]["ads_playbook_md"])

    def test_staff_vs_admin_role_tiers_and_lan_staff_portal_permissions(self):
        import os
        import threading
        import os
        import urllib.error
        import urllib.request
        from http.server import ThreadingHTTPServer
        from unittest.mock import patch
        import web_app

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            pdir = base / "projects"
            kdir = base / "kb"
            mp = base / "meta_projects.json"
            act = base / "act.json"
            kidx = base / "kb_idx.json"
            kdir.mkdir(parents=True, exist_ok=True)
            kidx.write_text("{}", encoding="utf-8")

            server = ThreadingHTTPServer(("127.0.0.1", 0), web_app.ApiHandler)
            port = server.server_address[1]
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            base_url = f"http://127.0.0.1:{port}"

            def req(path, body=None, headers=None, method=None):
                m = method or ("POST" if body is not None else "GET")
                data = json.dumps(body).encode("utf-8") if body is not None else None
                hdrs = dict(headers or {})
                if body is not None:
                    hdrs.setdefault("Content-Type", "application/json")
                r = urllib.request.Request(base_url + path, data=data, headers=hdrs, method=m)
                try:
                    with urllib.request.urlopen(r, timeout=5) as resp:
                        return resp.status, json.loads(resp.read().decode("utf-8")), resp.headers.get("Set-Cookie", "")
                except urllib.error.HTTPError as err:
                    return err.code, json.loads(err.read().decode("utf-8")), ""

            try:
                # 0. portproxy check: calling 127.0.0.1 with Host=adsfacebook.kh MUST be treated as LAN staff
                st_pp, me_pp, _ = req("/api/auth/me", headers={"Host": "adsfacebook.kh"})
                self.assertEqual(st_pp, 200)
                self.assertFalse(me_pp["is_loopback"])
                self.assertEqual(me_pp["access_tier"], "staff")

                # 1. Start session, then simulate LAN non-loopback Staff session via admin-lock
                test_env = base / ".env"
                test_env.write_text("KH_ADMIN_PIN=246810\n", encoding="utf-8")
                with patch.object(web_app, "ENV_PATH", test_env), patch.dict(os.environ, {"KH_ADMIN_PIN": "246810"}):
                    st, me, ck = req("/api/auth/me")
                    self.assertEqual(st, 200)
                    self.assertEqual(me["role"], "approver")
                    self.assertEqual(me["access_tier"], "admin")
                    cookie = ck.split(";", 1)[0]
                    csrf = me["csrf_token"]

                    st_lock, res_lock, ck2 = req("/api/auth/admin-lock", {}, headers={"Cookie": cookie, "X-CSRF-Token": csrf})
                    self.assertEqual(st_lock, 200)
                    self.assertEqual(res_lock["access_tier"], "staff")
                    staff_cookie = ck2.split(";", 1)[0]
                    staff_csrf = res_lock["csrf_token"]
                    staff_hdrs = {"Cookie": staff_cookie, "X-CSRF-Token": staff_csrf}

                    # Mock non-loopback IP to verify LAN Staff works cleanly on Staff routes and is blocked on Admin routes
                    r_inst = urllib.request.Request(base_url + "/api/system/staff-link-installer", method="GET")
                    with urllib.request.urlopen(r_inst, timeout=4) as resp_inst:
                        self.assertEqual(resp_inst.status, 200)
                        body_inst = resp_inst.read().decode("ascii")
                        self.assertIn("adsfacebook.kh", body_inst)
                        self.assertIn("HttpAllowlist", body_inst)

                    with patch.object(web_app, "_is_loopback_request", return_value=False):
                        st_arch, res_arch, _ = req("/api/system/architecture", headers={"Cookie": staff_cookie})
                        self.assertEqual(st_arch, 200)
                        self.assertEqual(res_arch["access_tier"], "staff")

                        # Staff CAN create/edit project module + run Q&A sandbox test
                        with patch.object(
                            web_app,
                            "create_or_update_project_module",
                            side_effect=lambda pl: pms.create_or_update_project_module(
                                pl, projects_dir=pdir, knowledge_dir=kdir, meta_projects_path=mp, activity_store=act
                            ),
                        ):
                            st_mod, res_mod, _ = req(
                                "/api/meta/projects/module",
                                {"name": "Spa Staff Added", "model": "SPA_MESSAGING", "page_ids": ["pg_staff"], "knowledge_manual_md": "# Bảng giá\n- Peel 700k"},
                                headers=staff_hdrs,
                            )
                        self.assertEqual(st_mod, 200)
                        self.assertEqual(res_mod["module"]["project_id"], "spa-staff-added")

                        with patch.object(
                            web_app,
                            "answer_customer_message_from_knowledge",
                            return_value={"reply_text": "Dạ Peel 700k ạ. Chị rảnh khung giờ nào ạ?", "source": "gemini_project_knowledge", "closing_stage": "STAGE_2_PRICE_TRUST", "topic_key": "peel", "project_id": "spa-staff-added"},
                        ):
                            st_tst, res_tst, _ = req(
                                "/api/meta/messenger-test-reply",
                                {"project_id": "spa-staff-added", "page_id": "pg_staff", "question": "Peel giá sao?"},
                                headers=staff_hdrs,
                            )
                        self.assertEqual(st_tst, 200)
                        self.assertTrue(res_tst["dry_run"])
                        self.assertTrue(res_tst["answered"])
                        self.assertIn("700k", res_tst["reply_text"])

                        # Staff is STRICTLY BLOCKED (403) from Dev/System/Meta-destructive routes
                        for blocked_path, blocked_body in [
                            ("/api/meta/object-control", {"object_id": "c1", "status": "PAUSED"}),
                            ("/api/meta/projects/delete", {"project_id": "spa-staff-added"}),
                            ("/api/meta/watchdog/policy", {"auto_pause_on_spike": True}),
                            ("/api/meta/dom-worker/prune-cache", {}),
                        ]:
                            st_blk, res_blk, _ = req(blocked_path, blocked_body, headers=staff_hdrs)
                            self.assertEqual(st_blk, 403, f"Expected 403 for {blocked_path}, got {st_blk}: {res_blk}")

                        # Staff CANNOT download Admin Connect AI (?tier=admin -> 403),
                        # CAN download scoped Staff Connect AI (?tier=staff -> 200 with X-Staff-Key only)
                        st_cp_blk, _, _ = req("/api/meta/ai-connect-pack?format=json&tier=admin", headers={"Cookie": staff_cookie})
                        self.assertEqual(st_cp_blk, 403)
                        from ads_core.operator_key_service import get_or_create_operator_key, get_or_create_staff_key
                        admin_key = get_or_create_operator_key()
                        staff_key = get_or_create_staff_key()
                        with patch.object(web_app, "get_cockpit_snapshot", return_value={}), patch.object(web_app, "get_cockpit_analytics", return_value={"account_id": "act_1", "scope_mode": "SINGLE", "currency": "USD", "date_preset": "last_7d", "summary": {}, "purpose_breakdown": [], "region_breakdown": [], "age_gender_breakdown": [], "adset_targets": {}, "ads": [], "alerts": []}):
                            st_cp_staff, res_cp_staff, _ = req("/api/meta/ai-connect-pack?format=json", headers={"Cookie": staff_cookie})
                        self.assertEqual(st_cp_staff, 200)
                        self.assertEqual(res_cp_staff["pack_tier"], "staff")
                        self.assertIn(staff_key, res_cp_staff["markdown"])
                        self.assertIn("X-Staff-Key", res_cp_staff["markdown"])
                        self.assertNotIn(admin_key, res_cp_staff["markdown"])

                        # Headless Antigravity carrying X-Staff-Key: Staff tool API allowed, Admin routes blocked 403
                        with patch.object(web_app, "create_or_update_project_module", side_effect=lambda pl: pms.create_or_update_project_module(pl, projects_dir=pdir, knowledge_dir=kdir, meta_projects_path=mp, activity_store=act)):
                            st_sk_mod, res_sk_mod, _ = req(
                                "/api/meta/projects/module",
                                {"name": "Staff Key Project", "model": "HYBRID", "page_ids": ["pg_sk"]},
                                headers={"X-Staff-Key": staff_key},
                            )
                        self.assertEqual(st_sk_mod, 200)
                        st_sk_blk, _, _ = req(
                            "/api/meta/object-control",
                            {"object_id": "c1", "status": "PAUSED"},
                            headers={"X-Staff-Key": staff_key},
                        )
                        self.assertEqual(st_sk_blk, 403)

                        # Wrong PIN rejected; correct PIN unlocks Admin
                        st_bad, _, _ = req("/api/auth/admin-unlock", {"pin": "000000"}, headers=staff_hdrs)
                        self.assertEqual(st_bad, 403)

                        st_ok, res_ok, ck3 = req("/api/auth/admin-unlock", {"pin": "246810"}, headers=staff_hdrs)
                        self.assertEqual(st_ok, 200)
                        self.assertEqual(res_ok["access_tier"], "admin")
                        admin_hdrs = {"Cookie": ck3.split(";", 1)[0], "X-CSRF-Token": res_ok["csrf_token"]}

                        with patch.object(web_app, "prune_dom_browser_cache", return_value={"ok": True, "pruned_bytes": 128}):
                            st_adm, res_adm, _ = req("/api/meta/dom-worker/prune-cache", {}, headers=admin_hdrs)
                        self.assertEqual(st_adm, 200)
                        self.assertTrue(res_adm["ok"])
            finally:
                server.shutdown()
                server.server_close()



    def test_sync_learned_files_preserves_manual_notes_and_blocks(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            pdir = base / "projects"
            kdir = base / "knowledge"
            kdir.mkdir(parents=True, exist_ok=True)
            mod_dir = pdir / "demo-spa"
            mod_dir.mkdir(parents=True, exist_ok=True)

            # Staff wrote custom notes at the top of both files without markers
            (mod_dir / "voice_learned.md").write_text(
                "# Ghi chú nhân viên tự viết\n- Luôn chào thân thiện bằng tên khách.\n",
                encoding="utf-8",
            )
            (mod_dir / "ads_playbook.md").write_text(
                "# Luật tay Admin\n- Không chạy sau 23h đêm.\n",
                encoding="utf-8",
            )
            (kdir / "demo-spa.md").write_text(
                "# Văn phong & Tri thức Dự án — Demo Spa\n- Tổng hợp 12 hội thoại tốt.\n",
                encoding="utf-8",
            )
            (kdir / "demo-spa_ads_skill.md").write_text(
                "# Skill Tự học Phân tích & Chỉnh Camp — Demo Spa\n- [CREATIVE_BOOKING_WIN] Reel 1 thắng\n",
                encoding="utf-8",
            )

            pms.sync_learned_files_to_module("demo-spa", projects_dir=pdir, knowledge_dir=kdir)

            v_after_1 = (mod_dir / "voice_learned.md").read_text(encoding="utf-8")
            p_after_1 = (mod_dir / "ads_playbook.md").read_text(encoding="utf-8")
            self.assertIn("Ghi chú nhân viên tự viết", v_after_1)
            self.assertIn("Tổng hợp 12 hội thoại tốt.", v_after_1)
            self.assertIn(pms.AUTO_LEARNED_START, v_after_1)
            self.assertIn("Luật tay Admin", p_after_1)
            self.assertIn("CREATIVE_BOOKING_WIN", p_after_1)

            # Second sync updates ONLY inside AUTO-LEARNED markers and keeps manual notes intact
            (kdir / "demo-spa_ads_skill.md").write_text(
                "# Skill Tự học Phân tích & Chỉnh Camp — Demo Spa\n- [CLOSING_GAP] 4 ca thiếu chốt\n",
                encoding="utf-8",
            )
            pms.sync_learned_files_to_module("demo-spa", projects_dir=pdir, knowledge_dir=kdir)
            p_after_2 = (mod_dir / "ads_playbook.md").read_text(encoding="utf-8")
            self.assertIn("Luật tay Admin", p_after_2)
            self.assertIn("CLOSING_GAP", p_after_2)
            self.assertNotIn("CREATIVE_BOOKING_WIN", p_after_2)

    def test_closing_gap_and_booked_rate_distilled_into_ads_skill_rules(self):
        from ads_core import learning_loop_service as lls

        proj = {"project_id": "proj-x", "name": "Dự án X", "model": "SPA_MESSAGING", "page_ids": ["pg_x"]}
        rep = {
            "campaign_rows": [
                {"project_id": "proj-x", "campaign_name": "Camp A", "verdict_code": "EFFECTIVE", "inbox_potential": 5, "inbox_booked_or_phone": 2, "inbox_junk": 0, "inbox_matched": 6},
            ],
            "ad_funnel_rows": [
                {"project_id": "proj-x", "ad_name": "Ad Reel Win", "started": 8, "depth_2": 5, "inbox_booked_or_phone": 3, "inbox_matched": 6, "spend_vnd": 150000},
            ],
        }
        convs = [
            {"conv_id": "c1", "project_id": "proj-x", "messages": [{"sender_role": "customer", "text": "Giá nhiêu?"}, {"sender_role": "page", "text": "Dạ 500k ạ, chị cứ tham khảo thêm tùy tình trạng nha."}]},
            {"conv_id": "c2", "project_id": "proj-x", "messages": [{"sender_role": "customer", "text": "Mấy giờ đóng cửa?"}, {"sender_role": "page", "text": "Dạ bên em làm tới 20h ạ"}]},
        ]
        benchmarks, rules, _ = lls._extract_ads_skill_rules(
            proj, analytics_data={"summary": {"spend_vnd": 200000, "messages": 8}}, messenger_report=rep, conversations=convs
        )
        codes = {r["code"] for r in rules}
        self.assertEqual(benchmarks["booked_or_phone"], 3)
        self.assertEqual(benchmarks["closing_conversion_pct"], 50.0)
        self.assertEqual(benchmarks["missing_close_count"], 2)
        self.assertIn("CREATIVE_BOOKING_WIN", codes)
        self.assertIn("CLOSING_GAP", codes)

    def test_welcome_fallback_and_canned_replies_respect_non_spa_project(self):
        from ads_core import messenger_attribution_service as mas

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            pdir = base / "projects"
            mp = base / "meta_projects.json"
            kdir = base / "knowledge"
            idx = base / "idx.json"
            sp = base / "scripts.json"
            act = base / "act.json"

            with mock.patch.object(pms, "DEFAULT_PROJECTS_DIR", pdir):
                pms.create_or_update_project_module(
                    {
                        "project_id": "dental-pro",
                        "name": "Nha Khoa Pro",
                        "model": "LOCAL_SERVICE",
                        "page_ids": ["pg_dental"],
                        "knowledge_manual_md": "# Dịch vụ\n- Cạo vôi 200k",
                    },
                    projects_dir=pdir,
                    knowledge_dir=kdir,
                    meta_projects_path=mp,
                    activity_store=act,
                )
                with mock.patch.object(
                    mks,
                    "read_ad_creative_context",
                    return_value={
                        "ad_id": "ad_999",
                        "ad_name": "Bọc răng sứ",
                        "page_id": "pg_dental",
                        "caption": "",
                        "video_transcript": "",
                        "ocr_text": "",
                        "detected_topics": ["general"],
                        "price_mentions": [],
                    },
                ):
                    res = mks.generate_ad_welcome_script_from_creative(
                        ad_id="ad_999",
                        page_id="pg_dental",
                        project_id="dental-pro",
                        save_to_scripts=False,
                        projects_path=mp,
                        knowledge_dir=kdir,
                        index_path=idx,
                        scripts_path=sp,
                        activity_store=act,
                    )
            fu_low = res["script"]["follow_up_canned"].lower()
            self.assertNotIn("soi da", fu_low)
            self.assertNotIn("300k", fu_low)

            default_canned = mas._default_canned_replies(project_id="dental-pro", model_kind="LOCAL_SERVICE")
            canned_blob = " ".join(c["text"].lower() for c in default_canned)
            self.assertNotIn("soi da", canned_blob)
            self.assertNotIn("phan thiết", canned_blob)

    def test_watchdog_flags_secondary_account_issue_and_database_candidate_filtering(self):
        from ads_core import cockpit_service as cs, database_registry_service as drs

        cfg = MetaConfig(
            access_token="tok",
            api_version="v25.0",
            ad_account_id="act_1",
            page_id="pg_1",
            adset_template_map={},
            default_adset_template_id="",
            allow_default_template=False,
            test_mode=False,
        )
        snap = {
            "active_account": {"id": "act_1", "name": "TKQC 1", "account_status": 1, "currency": "USD", "timezone_name": "Asia/Ho_Chi_Minh"},
            "ad_accounts": [
                {"id": "act_1", "name": "TKQC 1", "account_status": 1, "currency": "USD", "timezone_name": "Asia/Ho_Chi_Minh"},
                {"id": "act_2", "name": "TKQC 2", "account_status": 3, "status_label": "UNSETTLED", "funding_source": "Visa **1234", "currency": "VND", "timezone_name": "Asia/Ho_Chi_Minh"},
            ],
            "projects": [],
            "campaigns": [],
        }
        with tempfile.TemporaryDirectory() as td:
            wd_path = Path(td) / "wd.json"
            pol_path = Path(td) / "pol.json"
            act_path = Path(td) / "act.json"
            with (
                mock.patch.object(cs, "get_cockpit_snapshot", return_value=snap),
                mock.patch.object(cs, "get_cockpit_analytics", return_value={"ads": [], "summary": {}}),
            ):
                wd = cs.run_camp_watchdog_check(cfg, watchdog_path=wd_path, policy_path=pol_path, activity_store=act_path)
            codes_by_acc = {(a["code"], a["account_id"]) for a in wd["alerts"]}
            self.assertIn(("ACCOUNT_ISSUE", "act_2"), codes_by_acc)

            # Verify DB candidate filtering skips 0-byte stubs & browser history/cookie dbs
            hub_dir = Path(td) / "khaihoan-content-hub" / "data"
            hub_dir.mkdir(parents=True)
            (hub_dir / "content_hub.db").write_bytes(b"")  # 0-byte stub -> skip
            (hub_dir / "content_hub.sqlite").write_bytes(b"SQLite format 3\x00")
            (Path(td) / "chrome_hist.db").write_bytes(b"SQLite format 3\x00")
            cands = drs.discover_local_database_candidates(search_roots=[Path(td)])
            cand_names = [c["name"] for c in cands]
            self.assertIn("Khải Hoàn Content Hub (khaihoanderma)", cand_names)
            self.assertFalse(any("chrome_hist" in n or "content_hub.db" in n for n in cand_names))


    def test_web_app_allows_khaihoanderma_hub_iframe(self):
        import http.client
        import threading
        import web_app

        server = web_app.ExclusiveThreadingHTTPServer(("127.0.0.1", 0), web_app.ApiHandler)
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", "/api/health")
            resp = conn.getresponse()
            hdrs = {k.lower(): v for k, v in resp.getheaders()}
            resp.read()
            conn.close()
            self.assertEqual(resp.status, 200)
            self.assertNotIn("x-frame-options", hdrs)
            self.assertIn("https://hub.khaihoanderma.com", hdrs.get("content-security-policy", ""))
        finally:
            server.shutdown()
            server.server_close()


    def test_niacinamide_poison_faq_and_active_drug_thread_guards(self):
        from ads_core import messenger_attribution_service as mas

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            pdir = base / "projects"
            mp = base / "meta_projects.json"
            kdir = base / "kb"
            idx = base / "kb_idx.json"
            sp = base / "scripts.json"
            act = base / "act.json"
            store = base / "inbox.json"

            pms.create_or_update_project_module(
                {
                    "project_id": "khai-hoan-skincare",
                    "name": "Khải Hoàn Skincare",
                    "model": "SPA_MESSAGING",
                    "page_ids": ["pg_sk"],
                    "knowledge_manual_md": "# Dịch vụ\n- Peel không bong 550k-700k\n- Lấy nhân mụn 300k",
                },
                projects_dir=pdir,
                knowledge_dir=kdir,
                meta_projects_path=mp,
                activity_store=act,
            )

            # Inbox has one-off order confirmation & customer-name vocative that must NEVER enter topic_faq
            store.write_text(
                json.dumps({
                    "conversations": {
                        "c_order": {
                            "conv_id": "c_order",
                            "page_id": "pg_sk",
                            "customer_name": "Linh",
                            "quality_stage": "BOOKED_OR_PHONE",
                            "page_turns": 2,
                            "updated_time": "2026-12-20T01:00:00+00:00",
                            "messages": [
                                {"sender_role": "customer", "text": "Dạ gửi E serum thôi nha c", "created_time": "2026-12-20T01:00:00+00:00"},
                                {"sender_role": "page", "text": "Đơn của e 1 serum delia niacinamide  425k freeship, cảm ơn e đã mua hàng nha", "created_time": "2026-12-20T01:05:00+00:00"},
                            ],
                        },
                        "c_named": {
                            "conv_id": "c_named",
                            "page_id": "pg_sk",
                            "customer_name": "Tiên Trần",
                            "quality_stage": "BOOKED_OR_PHONE",
                            "page_turns": 2,
                            "updated_time": "2026-12-20T02:00:00+00:00",
                            "messages": [
                                {"sender_role": "customer", "text": "Dạ bên mk có trống giường phục hồi ko ạ", "created_time": "2026-12-20T02:00:00+00:00"},
                                {"sender_role": "page", "text": "Dạ bên chị đang còn giường nha Tiên Trần ơi, em ghé làm phục hồi nha", "created_time": "2026-12-20T02:05:00+00:00"},
                            ],
                        },
                    }
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            syn = mks.synthesize_project_reply_knowledge(
                "khai-hoan-skincare",
                store_path=store,
                projects_path=mp,
                knowledge_dir=kdir,
                index_path=idx,
                activity_store=act,
                use_llm=False,
            )
            tfaq = syn.get("topic_faq") or {}
            self.assertNotIn("general", tfaq)
            faq_blob = json.dumps(tfaq, ensure_ascii=False).lower()
            self.assertNotIn("niacinamide", faq_blob)
            self.assertNotIn("tiên trần", faq_blob)

            # Even if LLM fails AND topic_faq has a clinic entry, ongoing multi-turn or product inquiry must return None (escalate), never leak FAQ
            idx.write_text(
                json.dumps({
                    "projects": {
                        "khai-hoan-skincare": {
                            "project_id": "khai-hoan-skincare",
                            "auto_knowledge_reply_enabled": True,
                            "topic_faq": {"pricing": {"winning_reply": "E chăm sóc da hay lấy mụn e ha"}},
                        }
                    }
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            with (
                mock.patch.object(pms, "DEFAULT_PROJECTS_DIR", pdir),
                mock.patch.object(mks, "_call_gemini_text", return_value=""),
            ):
                ans_ongoing = mks.answer_customer_message_from_knowledge(
                    "dạ tháng này tháng thứ4 rồi á",
                    page_id="pg_sk",
                    history_messages=[
                        {"sender_role": "page", "text": "Thuốc e uống được mấy tháng rồi e ha"},
                        {"sender_role": "customer", "text": "dạ tháng này tháng thứ4 rồi á"},
                    ],
                    projects_path=mp,
                    knowledge_dir=kdir,
                    index_path=idx,
                    scripts_path=sp,
                )
                ans_box = mks.answer_customer_message_from_knowledge(
                    "lấy mình hộp đó nha b 2 hộp",
                    page_id="pg_sk",
                    history_messages=[
                        {"sender_role": "customer", "text": "lấy mình hộp đó nha b 2 hộp"},
                    ],
                    projects_path=mp,
                    knowledge_dir=kdir,
                    index_path=idx,
                    scripts_path=sp,
                )
            self.assertIsNone(ans_ongoing)
            self.assertIsNone(ans_box)


    def test_full_conversation_history_skill_data_and_hub_products_injected(self):
        import sqlite3

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            pdir = base / "projects"
            mp = base / "meta_projects.json"
            kdir = base / "kb"
            idx = base / "kb_idx.json"
            sp = base / "scripts.json"
            act = base / "act.json"
            hub_db = base / "content_hub.sqlite"

            conn = sqlite3.connect(hub_db)
            conn.execute(
                "CREATE TABLE ops_products (ref_code TEXT, name TEXT, channel TEXT, category TEXT, price_vnd INTEGER, in_stock INTEGER, short_desc TEXT)"
            )
            conn.execute(
                "INSERT INTO ops_products VALUES ('WD-100', 'Kem Chống Nắng Canova SPF 50+ 50ml', 'web_derma', 'Chống Nắng', 545000, 1, 'Chống nắng phổ rộng không nhờn rít')"
            )
            conn.commit()
            conn.close()

            pms.create_or_update_project_module(
                {
                    "project_id": "khai-hoan-derma",
                    "name": "Khải Hoàn Derma",
                    "model": "HYBRID",
                    "page_ids": ["pg_derma"],
                    "knowledge_manual_md": "# Bảng giá Derma\n- Giao COD toàn quốc.",
                    "ads_playbook_md": "# Skill Ads Derma\n- [CLOSING_GAP] Nhớ hỏi địa chỉ ship hoặc ghé quầy.",
                    "hub_database": {"sqlite_path": str(hub_db), "channels": ["web_derma"]},
                },
                projects_dir=pdir,
                knowledge_dir=kdir,
                meta_projects_path=mp,
                activity_store=act,
            )
            sp.write_text(
                json.dumps({
                    "ad_rules": {
                        "ad_kcn": {
                            "ad_id": "ad_kcn",
                            "ad_name": "KCN Canova chuẩn Ý",
                            "project_id": "khai-hoan-derma",
                            "greeting_text": "Chào mình nha, Canova bên em sẵn kho.",
                            "follow_up_canned": "Canova giá 545K freeship ạ.",
                        }
                    }
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            idx.write_text(
                json.dumps({
                    "projects": {
                        "khai-hoan-derma": {
                            "project_id": "khai-hoan-derma",
                            "auto_knowledge_reply_enabled": True,
                            "topic_faq": {"pricing": {"winning_reply": "Dạ bên em báo giá chuẩn nha."}},
                            "tone_profile": {"brand_self_ref": "bên em", "customer_address": "chị"},
                        }
                    }
                }, ensure_ascii=False),
                encoding="utf-8",
            )

            # 16 history turns including early mention (beyond old 8-msg limit!) + attachment + staff pronoun 'em'
            hist = [
                {"sender_role": "customer", "text": "Mình da dầu dễ bí lắm"},
                {"sender_role": "page", "text": "Da dầu dùng kem chống nắng mỏng nhẹ hợp lắm nha em"},
            ] + [
                {"sender_role": "customer" if i % 2 == 0 else "page", "text": f"Trao đổi nhịp {i}"}
                for i in range(12)
            ] + [
                {"sender_role": "customer", "text": ""},  # image/attachment turn must remain visible
                {"sender_role": "customer", "text": "Kem chống nắng Canova này giá sao?"},
            ]

            captured_prompts = []

            def _cap(prompt: str, **kwargs):
                captured_prompts.append(prompt)
                return json.dumps({"reply": "Dạ Canova 545k còn sẵn nha em, em muốn giao tận nơi hay ghé quầy lấy ạ?", "confident": True, "skip_reply": False})

            with (
                mock.patch.object(pms, "DEFAULT_PROJECTS_DIR", pdir),
                mock.patch.object(mks, "_call_gemini_text", side_effect=_cap),
            ):
                ans = mks.answer_customer_message_from_knowledge(
                    "Kem chống nắng Canova này giá sao?",
                    page_id="pg_derma",
                    ad_id="ad_kcn",
                    history_messages=hist,
                    conv_context={"notes": "Khách ưu tiên giao sáng", "campaign_name": "Camp Derma KCN"},
                    projects_path=mp,
                    knowledge_dir=None,
                    index_path=idx,
                    scripts_path=sp,
                )

            self.assertIsNotNone(ans)
            self.assertEqual(len(captured_prompts), 1)
            p_txt = captured_prompts[0]
            # Early turn (>10 messages ago) + attachment turn + Skill/Ads Playbook + Ad Rule + Conv Context + Hub Product ALL present!
            self.assertIn("Mình da dầu dễ bí lắm", p_txt)
            self.assertIn("[Gửi ảnh / tệp đính kèm]", p_txt)
            self.assertIn("Skill Ads Derma", p_txt)
            self.assertIn("Canova giá 545K freeship", p_txt)
            self.assertIn("Khách ưu tiên giao sáng", p_txt)
            self.assertIn("WD-100", p_txt)
            self.assertIn("545,000đ", p_txt)
            # Pronoun continuity preserved from Page's 'nha em'
            self.assertEqual(mks._infer_customer_pronouns([{"sender_role": "page", "text": "Thuốc e uống mấy tháng rồi e ha"}], "Dạ tháng thứ 4"), ("chị", "em"))

    def test_build_hub_intelligence_packet_strict_project_isolation_and_routing(self):
        import ads_core.project_module_service as pms
        from ads_core.content_hub_bridge import push_ads_intelligence_to_content_hub
        from ads_core.learning_loop_service import build_hub_intelligence_packet

        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            pdir = td / "projects"
            kdir = td / "knowledge"
            mp = td / "meta_projects.json"
            act = td / "ai_activity_log.json"
            store = td / "messenger_inbox.json"
            digest_dir = td / "learning_digests"
            wd = td / "camp_watchdog.json"
            skills_p = td / "ads_skills.json"
            digest_dir.mkdir(parents=True, exist_ok=True)

            pms.create_or_update_project_module(
                {
                    "project_id": "khai-hoan-skincare",
                    "name": "Khải Hoàn Skincare",
                    "model": "HYBRID",
                    "page_ids": ["pg_sk"],
                    "ads_playbook_md": "# Playbook Skincare\n- Giữ camp Mụn Tết.",
                    "hub_database": {"channels": ["ch_fb_khsk_pt"]},
                },
                projects_dir=pdir,
                knowledge_dir=kdir,
                meta_projects_path=mp,
                activity_store=act,
            )
            pms.create_or_update_project_module(
                {
                    "project_id": "khai-hoan-derma",
                    "name": "Khải Hoàn Derma",
                    "model": "COD",
                    "page_ids": ["pg_derma"],
                    "ads_playbook_md": "# Playbook Derma\n- Ship COD Canova.",
                    "hub_database": {"channels": ["ch_fb_derma"]},
                },
                projects_dir=pdir,
                knowledge_dir=kdir,
                meta_projects_path=mp,
                activity_store=act,
            )

            store.write_text(
                json.dumps(
                    {
                        "conversations": {
                            "c_sk_1": {
                                "conversation_id": "c_sk_1",
                                "page_id": "pg_sk",
                                "customer_name": "Bé Mụn SK",
                                "ad_id": "ad_sk",
                                "ad_name": "Don mun Tet SK",
                                "messages": [
                                    {"sender_role": "customer", "text": "Nặn mụn bao nhiêu?"},
                                    {"sender_role": "page", "text": "Dạ bên em tư vấn chi tiết ạ"},
                                ],
                                "updated_time": "2026-12-30T09:00:00+07:00",
                            },
                            "c_dr_1": {
                                "conversation_id": "c_dr_1",
                                "page_id": "pg_derma",
                                "customer_name": "Chị Da Derma",
                                "quality_stage": "BOOKED_OR_PHONE",
                                "ad_id": "ad_dr",
                                "ad_name": "KCN Canova Derma",
                                "messages": [
                                    {"sender_role": "customer", "text": "Chị đặt Canova ship về 0912345678 nha"},
                                ],
                                "updated_time": "2026-12-30T09:05:00+07:00",
                            },
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            (digest_dir / "latest.json").write_text(
                json.dumps(
                    {
                        "latest_digest": {
                            "campaign_rows": [
                                {"campaign_id": "camp_sk", "campaign_name": "Camp SK", "project_id": "khai-hoan-skincare", "spend": 120000, "messages": 6},
                                {"campaign_id": "camp_dr", "campaign_name": "Camp Derma", "project_id": "khai-hoan-derma", "spend": 85000, "messages": 4},
                            ],
                            "winners": [{"ad_name": "Ad Win SK", "project_id": "khai-hoan-skincare"}],
                            "losers": [{"ad_name": "Ad Lose Derma", "project_id": "khai-hoan-derma"}],
                            "watching": [],
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            from ads_core.ai_activity_service import record_ai_playbook_item

            record_ai_playbook_item(
                title="Rule Skincare",
                content="Rule rieng Skincare",
                kind="RULE",
                project_id="khai-hoan-skincare",
                store_path=act,
            )
            record_ai_playbook_item(
                title="Rule Derma",
                content="Rule rieng Derma",
                kind="RULE",
                project_id="khai-hoan-derma",
                store_path=act,
            )
            wd.write_text(
                json.dumps(
                    {
                        "alerts": [
                            {"project_id": "khai-hoan-skincare", "title": "Camp SK", "detail": "High CPL SK", "severity": "WARN"},
                            {"project_id": "khai-hoan-derma", "title": "Camp Derma", "detail": "Watch Derma", "severity": "WARN"},
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            with mock.patch.object(pms, "DEFAULT_PROJECTS_DIR", pdir):
                pkt_derma = build_hub_intelligence_packet(
                    project_id="khai-hoan-derma",
                    digest_dir=digest_dir,
                    store_path=store,
                    projects_path=mp,
                    activity_store=act,
                    watchdog_path=wd,
                    ads_skills_path=skills_p,
                )
                pkt_by_ch = build_hub_intelligence_packet(
                    channel_id="ch_fb_khsk_pt",
                    digest_dir=digest_dir,
                    store_path=store,
                    projects_path=mp,
                    activity_store=act,
                    watchdog_path=wd,
                    ads_skills_path=skills_p,
                )

            self.assertEqual([p["project_id"] for p in pkt_derma["projects"]], ["khai-hoan-derma"])
            d_proj = pkt_derma["projects"][0]
            self.assertEqual(d_proj["page_ids"], ["pg_derma"])
            self.assertEqual(len(d_proj["campaigns"]), 1)
            self.assertEqual(d_proj["campaigns"][0]["campaign_name"], "Camp Derma")
            self.assertEqual(d_proj["metrics_7d"]["booked_or_phone"], 1)
            self.assertEqual(d_proj["losers"][0]["ad_name"], "Ad Lose Derma")
            self.assertEqual(len(d_proj["winners"]), 0)
            self.assertEqual([r["content"] for r in d_proj["playbook_rules"]], ["Rule rieng Derma"])
            self.assertEqual([a["title"] for a in d_proj["watchdog_alerts"]], ["Camp Derma"])
            self.assertIn("Ship COD Canova", d_proj["ads_playbook_excerpt"])
            self.assertNotIn("Giữ camp Mụn Tết", d_proj["ads_playbook_excerpt"])

            # Routing by Hub channel_id lands strictly on Skincare
            self.assertEqual([p["project_id"] for p in pkt_by_ch["projects"]], ["khai-hoan-skincare"])
            sk_proj = pkt_by_ch["projects"][0]
            self.assertEqual(sk_proj["campaigns"][0]["campaign_name"], "Camp SK")
            self.assertGreaterEqual(sk_proj["metrics_7d"]["missing_close_count"], 1)

            # Push bridge payload + auth header check
            captured = {}

            def _fake_http(method, url, payload=None, headers=None, timeout=6.0):
                captured.update({"method": method, "url": url, "payload": payload, "headers": headers})
                return 200, {"ok": True, "upserted": 1}

            res = push_ads_intelligence_to_content_hub(
                pkt_derma,
                base_url="http://hub.local:8896",
                api_token="ch_mcp_secret",
                http_client=_fake_http,
            )
            self.assertTrue(res["delivered_to_hub"])
            self.assertEqual(captured["method"], "POST")
            self.assertEqual(captured["url"], "http://hub.local:8896/api/ads-intelligence")
            self.assertEqual(captured["headers"]["Authorization"], "Bearer ch_mcp_secret")

    def test_http_hub_intelligence_bearer_auth_and_push(self):
        import os
        import urllib.error
        import urllib.request
        from http.server import ThreadingHTTPServer
        import threading
        import web_app

        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            env_f = td / ".env"
            env_f.write_text("CONTENT_HUB_API_TOKEN=ch_mcp_secret\n", encoding="utf-8")
            prev_env = web_app.ENV_PATH
            prev_tok = os.environ.get('CONTENT_HUB_API_TOKEN')
            web_app.ENV_PATH = env_f
            srv = ThreadingHTTPServer(("127.0.0.1", 0), web_app.ApiHandler)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                fake_pkt = {"ok": True, "summary": {"projects_count": 1}, "projects": [{"project_id": "khai-hoan-skincare"}]}
                with (
                    mock.patch.object(web_app, "_is_loopback_request", return_value=False),
                    mock.patch.object(web_app, "build_hub_intelligence_packet", return_value=fake_pkt),
                    mock.patch.object(web_app, "push_ads_intelligence_to_content_hub", return_value={"ok": True, "delivered_to_hub": True}),
                ):
                    with self.assertRaises(urllib.error.HTTPError) as ctx:
                        urllib.request.urlopen(f"http://127.0.0.1:{port}/api/system/hub-intelligence")
                    self.assertEqual(ctx.exception.code, 403)

                    req = urllib.request.Request(
                        f"http://127.0.0.1:{port}/api/system/hub-intelligence?project_id=khai-hoan-skincare",
                        headers={"Authorization": "Bearer ch_mcp_secret"},
                    )
                    with urllib.request.urlopen(req) as resp:
                        self.assertEqual(resp.status, 200)
                        body = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(body["ok"])
                    self.assertEqual(body["projects"][0]["project_id"], "khai-hoan-skincare")

                    preq = urllib.request.Request(
                        f"http://127.0.0.1:{port}/api/system/hub-intelligence/push",
                        data=json.dumps({"project_id": "khai-hoan-skincare"}).encode("utf-8"),
                        headers={"Authorization": "Bearer ch_mcp_secret", "Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(preq) as presp:
                        self.assertEqual(presp.status, 200)
                        pbody = json.loads(presp.read().decode("utf-8"))
                    self.assertTrue(pbody["sync"]["delivered_to_hub"])
            finally:
                srv.shutdown()
                srv.server_close()
                web_app.ENV_PATH = prev_env
                if prev_tok is None:
                    os.environ.pop('CONTENT_HUB_API_TOKEN', None)
                else:
                    os.environ['CONTENT_HUB_API_TOKEN'] = prev_tok

    def test_warm_chat_10_minute_closing_rescue_and_full_context_analysis(self):
        from datetime import datetime, timedelta, timezone
        import ads_core.messenger_attribution_service as mas
        import ads_core.messenger_knowledge_service as mks
        from ads_core.meta_service import MetaConfig

        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            store = td / "inbox.json"
            scripts_path = td / "scripts.json"
            proj = td / "projects.json"
            kb_dir = td / "kb"
            kb_idx = td / "kb_idx.json"
            act = td / "act.json"
            kb_dir.mkdir(parents=True, exist_ok=True)
            proj.write_text(
                json.dumps({"projects": [{"project_id": "khai-hoan-skincare", "name": "Skincare", "model": "SPA_MESSAGING", "page_ids": ["pg_spa"]}]}),
                encoding="utf-8",
            )
            kb_idx.write_text(json.dumps({"projects": {"khai-hoan-skincare": {"markdown": "# Bảng giá\n- Dọn mụn 300k, Peel 700k."}}}), encoding="utf-8")

            # 07:35 VN = 00:35 UTC (inside early warm_closing window 07:00-22:00 VN)
            now_dt = datetime(2026, 12, 31, 0, 35, 0, tzinfo=timezone.utc)
            t11 = (now_dt - timedelta(minutes=11)).isoformat()
            t12 = (now_dt - timedelta(minutes=12)).isoformat()
            t5 = (now_dt - timedelta(minutes=5)).isoformat()
            t6 = (now_dt - timedelta(minutes=6)).isoformat()

            # 10-turn warm conversation ending with a non-closing discovery question
            warm_msgs = [
                {"id": "w0", "sender_role": "customer", "text": "Mình da nhạy cảm dễ đỏ vùng má lắm", "created_time": (now_dt - timedelta(minutes=25)).isoformat()},
                {"id": "w1", "sender_role": "page", "text": "Dạ da nhạy cảm bên em làm nhẹ nhàng lắm ạ", "created_time": (now_dt - timedelta(minutes=24)).isoformat()},
            ] + [
                {"id": f"w{i+2}", "sender_role": "customer" if i % 2 == 0 else "page", "text": f"Trao đổi nhịp {i}", "created_time": (now_dt - timedelta(minutes=22 - i)).isoformat()}
                for i in range(6)
            ] + [
                {"id": "w8", "sender_role": "customer", "text": "Peel không bong bên em bao nhiêu vậy?", "created_time": t12},
                {"id": "w9", "sender_role": "page", "text": "Dạ mụn ẩn lâu năm xử lý nhẹ nhàng lắm, da mình bị khoảng bao lâu rồi ạ?", "created_time": t11},
            ]

            convs = {
                "c_warm_11m": {
                    "conv_id": "c_warm_11m",
                    "page_id": "pg_spa",
                    "psid": "u_warm_11m",
                    "customer_name": "Chị Ấm 11 Phút",
                    "updated_time": t11,
                    "quality_stage": "DEEP_ENGAGED",
                    "asked_price": True,
                    "needs_reply": False,
                    "messages": warm_msgs,
                },
                "c_warm_5m_wait": {
                    "conv_id": "c_warm_5m_wait",
                    "page_id": "pg_spa",
                    "psid": "u_warm_5m",
                    "customer_name": "Chị Ấm 5 Phút",
                    "updated_time": t5,
                    "quality_stage": "DEEP_ENGAGED",
                    "asked_price": True,
                    "needs_reply": False,
                    "messages": [
                        {"id": "m1", "sender_role": "customer", "text": "Lấy mụn giá sao ạ", "created_time": t6},
                        {"id": "m2", "sender_role": "customer", "text": "Có đau không shop?", "created_time": t6},
                        {"id": "m3", "sender_role": "page", "text": "Dạ bên em làm êm lắm, không sưng đỏ đâu ạ", "created_time": t5},
                    ],
                },
                "c_warm_already_closed": {
                    "conv_id": "c_warm_already_closed",
                    "page_id": "pg_spa",
                    "psid": "u_closed",
                    "customer_name": "Đã Có Câu Chốt",
                    "updated_time": t11,
                    "quality_stage": "DEEP_ENGAGED",
                    "needs_reply": False,
                    "messages": [
                        {"id": "a1", "sender_role": "customer", "text": "Peel giá sao?", "created_time": t12},
                        {"id": "a2", "sender_role": "customer", "text": "Mình hay rảnh cuối tuần", "created_time": t12},
                        {"id": "a3", "sender_role": "page", "text": "Dạ 700k ạ, chiều nay hay cuối tuần chị ghé khung giờ nào để em giữ lịch trước cho chị nha?", "created_time": t11},
                    ],
                },
            }
            store.write_text(json.dumps({"conversations": convs}, ensure_ascii=False), encoding="utf-8")

            gap_warm = mks.analyze_conversation_closing_gap(convs["c_warm_11m"], projects_path=proj)
            self.assertTrue(gap_warm["needs_closing"])
            self.assertTrue(gap_warm["is_warm"])
            self.assertEqual(gap_warm["gap_code"], "WARM_NO_CLOSING_CTA")

            gap_closed = mks.analyze_conversation_closing_gap(convs["c_warm_already_closed"], projects_path=proj)
            self.assertFalse(gap_closed["needs_closing"])
            self.assertEqual(gap_closed["gap_code"], "HAS_CLOSING_HOOK")

            prompts = []
            sent_posts = []

            def _fake_llm(prompt: str, **kwargs):
                prompts.append(prompt)
                return json.dumps({
                    "analysis": "Khách da nhạy cảm hỏi giá peel 700k nhưng Page hỏi dò chưa chốt lịch.",
                    "nudge": "Dạ gói peel 700k không bong cực êm cho da nhạy cảm đó ạ, chiều nay tầm 15h hay 17h chị ghé em giữ lịch soi da nha?",
                    "should_send": True,
                })

            class FakePostClient:
                def get(self, path, **kwargs):
                    return {"data": [{"id": "pg_spa", "name": "Skincare", "access_token": "TOK1"}]} if path == "me/accounts" else {}

                def post(self, path, **kwargs):
                    sent_posts.append((path, kwargs))
                    return {"message_id": "mid_warm_1"}

            cfg = MetaConfig(access_token="TOK", api_version="v25.0", ad_account_id="act_1", page_id="pg_spa", adset_template_map={}, default_adset_template_id="", allow_default_template=False, test_mode=False)
            with mock.patch.object(mks, "_call_gemini_text", side_effect=_fake_llm):
                res = mas.dispatch_silent_lead_followups(
                    cfg,
                    respect_active_hours=True,
                    now_dt=now_dt,
                    dry_run=False,
                    use_llm=True,
                    client=FakePostClient(),
                    store_path=store,
                    scripts_path=scripts_path,
                    projects_path=proj,
                    knowledge_dir=kb_dir,
                    knowledge_index_path=kb_idx,
                    activity_store=act,
                )

            self.assertEqual([s["conv_id"] for s in res["sent"]], ["c_warm_11m"])
            self.assertEqual(len(prompts), 1)
            self.assertIn("da nhạy cảm dễ đỏ vùng má", prompts[0])
            self.assertIn("15h hay 17h", res["sent"][0]["nudge_text"])
            self.assertIn("Khách da nhạy cảm", res["sent"][0]["closing_analysis"])
            self.assertEqual(len(sent_posts), 1)

    def test_level1_passive_content_plan_reader_and_no_auto_hub_push(self):
        import os
        import threading
        import urllib.request
        from http.server import ThreadingHTTPServer
        import web_app
        from ads_core.content_hub_bridge import fetch_content_hub_content_plan

        captured = {}

        def _fake_http(method, url, payload=None, headers=None, timeout=8.0):
            captured.update({"method": method, "url": url, "headers": headers})
            return 200, {
                "ok": True,
                "summary": {"planned_count": 1, "recent_posted_count": 1},
                "upcoming_planned_posts": [
                    {"id": "p_jan_1", "title": "Peel Tet 0 bong", "scheduled_date": "2027-01-03", "status": "approved"}
                ],
                "recent_posted_posts": [
                    {"id": "p_fb_1", "title": "Don mun truoc Tet", "views": 12000, "source": "meta_live_post"}
                ],
            }

        plan = fetch_content_hub_content_plan(
            project_id="khai-hoan-skincare",
            platform="fb",
            days_ahead=31,
            base_url="http://hub.local:8896",
            api_token="ch_mcp_secret",
            http_client=_fake_http,
        )
        self.assertTrue(plan["connected"])
        self.assertEqual(captured["method"], "GET")
        self.assertIn("/api/analytics/content-plan", captured["url"])
        self.assertIn("project_id=khai-hoan-skincare", captured["url"])
        self.assertEqual(captured["headers"]["Authorization"], "Bearer ch_mcp_secret")
        self.assertEqual(plan["upcoming_planned_posts"][0]["id"], "p_jan_1")

        # Verify GET /api/content-hub/plan route on Cockpit
        with tempfile.TemporaryDirectory() as td_s:
            env_f = Path(td_s) / ".env"
            env_f.write_text("CONTENT_HUB_URL=http://hub.local:8896\nCONTENT_HUB_API_TOKEN=ch_mcp_secret\n", encoding="utf-8")
            prev_env = web_app.ENV_PATH
            prev_tok = os.environ.get("CONTENT_HUB_API_TOKEN")
            prev_url = os.environ.get("CONTENT_HUB_URL")
            web_app.ENV_PATH = env_f
            srv = ThreadingHTTPServer(("127.0.0.1", 0), web_app.ApiHandler)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                with mock.patch.object(web_app, "fetch_content_hub_content_plan", return_value={"connected": True, "upcoming_planned_posts": [{"id": "p_jan_1"}], "recent_posted_posts": []}):
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/content-hub/plan?project_id=khai-hoan-skincare&platform=fb") as resp:
                        self.assertEqual(resp.status, 200)
                        body = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(body["ok"])
                    self.assertEqual(body["upcoming_planned_posts"][0]["id"], "p_jan_1")
            finally:
                srv.shutdown()
                srv.server_close()
                web_app.ENV_PATH = prev_env
                for k, v in (("CONTENT_HUB_API_TOKEN", prev_tok), ("CONTENT_HUB_URL", prev_url)):
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v


if __name__ == "__main__":
    unittest.main()
