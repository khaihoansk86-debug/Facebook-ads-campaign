import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ads_core import cockpit_service, messenger_attribution_service, meta_service


def _cfg():
    return meta_service.MetaConfig(
        access_token="SECRET_SYS_TOKEN",
        api_version="v25.0",
        ad_account_id="act_1074944812208397",
        page_id="492651163923601",
        adset_template_map={},
        default_adset_template_id="",
        allow_default_template=False,
        test_mode=False,
    )


class _MessengerFakeClient:
    def get(self, path, **params):
        if path == "me":
            return {"id": "123", "name": "khai hoan worker"}
        if path == "me/permissions":
            return {
                "data": [
                    {"permission": "ads_read", "status": "granted"},
                    {"permission": "pages_messaging", "status": "granted"},
                    {"permission": "pages_read_engagement", "status": "granted"},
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
                    }
                ]
            }
        if path == "me/accounts":
            return {
                "data": [
                    {
                        "id": "492651163923601",
                        "name": "Khai Hoan Skincare",
                        "tasks": ["MANAGE", "MESSAGING"],
                        "access_token": "SECRET_PAGE_TOKEN",
                    }
                ]
            }
        if path == "492651163923601/conversations":
            return {
                "data": [
                    {
                        "id": "t_booked",
                        "link": "/inbox/t_booked",
                        "updated_time": "2026-12-11T08:00:00+0000",
                        "message_count": 3,
                        "unread_count": 0,
                        "snippet": "0912345678 em dat lich chieu nay",
                        "participants": {"data": [{"id": "psid_1", "name": "Ngoc Anh"}, {"id": "492651163923601", "name": "Khai Hoan Skincare"}]},
                        "messages": {
                            "data": [
                                {"id": "m1", "message": "Em bi mun an peel da co bong troc khong chi?", "from": {"id": "psid_1", "name": "Ngoc Anh"}, "created_time": "2026-12-11T07:50:00+0000"},
                                {"id": "m2", "message": "Peel ben chi khong bong troc em nhe.", "from": {"id": "492651163923601", "name": "Khai Hoan Skincare"}, "created_time": "2026-12-11T07:55:00+0000"},
                                {"id": "m3", "message": "0912345678 em dat lich 15h chieu nay nha", "from": {"id": "psid_1", "name": "Ngoc Anh"}, "created_time": "2026-12-11T08:00:00+0000"},
                            ]
                        },
                    },
                    {
                        "id": "t_deep",
                        "link": "/inbox/t_deep",
                        "updated_time": "2026-12-11T07:30:00+0000",
                        "message_count": 4,
                        "unread_count": 1,
                        "snippet": "lieu trinh meso cang bong lam may buoi a",
                        "participants": {"data": [{"id": "psid_2", "name": "Minh Thu"}, {"id": "492651163923601", "name": "Khai Hoan Skincare"}]},
                        "messages": {
                            "data": [
                                {"id": "m4", "message": "Em muon hoi lieu trinh meso cang bong", "from": {"id": "psid_2", "name": "Minh Thu"}, "created_time": "2026-12-11T07:10:00+0000"},
                                {"id": "m5", "message": "Da em kho thi lam may buoi a?", "from": {"id": "psid_2", "name": "Minh Thu"}, "created_time": "2026-12-11T07:20:00+0000"},
                                {"id": "m6", "message": "Chi tu van giup em tinh trang da kho voi", "from": {"id": "psid_2", "name": "Minh Thu"}, "created_time": "2026-12-11T07:30:00+0000"},
                            ]
                        },
                    },
                    {
                        "id": "t_generic",
                        "link": "/inbox/t_generic",
                        "updated_time": "2026-12-11T06:00:00+0000",
                        "message_count": 1,
                        "unread_count": 1,
                        "snippet": "Gia dich vu cham soc da la bao nhieu?",
                        "participants": {"data": [{"id": "psid_generic", "name": "Thu Ha"}, {"id": "492651163923601", "name": "Khai Hoan Skincare"}]},
                        "messages": {
                            "data": [
                                {"id": "m7", "message": "Gia dich vu cham soc da la bao nhieu?", "from": {"id": "psid_generic", "name": "Thu Ha"}, "created_time": "2026-12-11T06:00:00+0000"},
                            ]
                        },
                    },
                ]
            }
        if path == "act_1074944812208397/campaigns":
            return {
                "data": [
                    {
                        "id": "camp_1",
                        "name": "Camp T2 Tin Nhan",
                        "objective": "OUTCOME_ENGAGEMENT",
                        "effective_status": "ACTIVE",
                        "adsets": {
                            "data": [
                                {
                                    "id": "adset_1",
                                    "name": "T2 Phan Thiet",
                                    "effective_status": "ACTIVE",
                                    "optimization_goal": "CONVERSATIONS",
                                    "ads": {
                                        "data": [
                                            {"id": "ad_peel", "name": "Peel da mun an khong bong troc", "effective_status": "ACTIVE", "creative": {"id": "cr_1"}},
                                            {"id": "ad_meso", "name": "Meso cang bong da kho", "effective_status": "ACTIVE", "creative": {"id": "cr_2"}},
                                        ]
                                    },
                                }
                            ]
                        },
                    }
                ]
            }
        if path == "act_1074944812208397/insights" and params.get("level") == "ad":
            return {
                "data": [
                    {
                        "campaign_id": "camp_1",
                        "campaign_name": "Camp T2 Tin Nhan",
                        "adset_id": "adset_1",
                        "adset_name": "T2 Phan Thiet",
                        "ad_id": "ad_peel",
                        "ad_name": "Peel da mun an khong bong troc",
                        "spend": "8.00",
                        "impressions": "1500",
                        "reach": "1200",
                        "frequency": "1.25",
                        "cpm": "5.33",
                        "ctr": "2.4",
                        "actions": [
                            {"action_type": "onsite_conversion.messaging_welcome_message_view", "value": "12"},
                            {"action_type": "onsite_conversion.messaging_conversation_started_7d", "value": "6"},
                            {"action_type": "onsite_conversion.messaging_conversation_replied_7d", "value": "4"},
                            {"action_type": "onsite_conversion.messaging_user_depth_2_message_send", "value": "3"},
                            {"action_type": "onsite_conversion.messaging_user_depth_3_message_send", "value": "2"},
                            {"action_type": "onsite_conversion.messaging_block", "value": "0"},
                            {"action_type": "onsite_conversion.lead", "value": "1"},
                        ],
                    },
                    {
                        "campaign_id": "camp_1",
                        "campaign_name": "Camp T2 Tin Nhan",
                        "adset_id": "adset_1",
                        "adset_name": "T2 Phan Thiet",
                        "ad_id": "ad_meso",
                        "ad_name": "Meso cang bong da kho",
                        "spend": "4.00",
                        "impressions": "900",
                        "reach": "780",
                        "frequency": "1.15",
                        "cpm": "4.44",
                        "ctr": "1.9",
                        "actions": [
                            {"action_type": "onsite_conversion.messaging_conversation_started_7d", "value": "3"},
                            {"action_type": "onsite_conversion.messaging_conversation_replied_7d", "value": "2"},
                            {"action_type": "onsite_conversion.messaging_user_depth_2_message_send", "value": "1"},
                        ],
                    },
                ]
            }
        return {"data": []}


class MessengerAttributionServiceTests(unittest.TestCase):
    def test_sync_classifies_phone_booking_deep_and_generic_honestly(self):
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            store = tdp / "inbox.json"
            attr_map = tdp / "attr.json"
            proj = tdp / "projects.json"
            act = tdp / "activity.json"

            sync_res = messenger_attribution_service.sync_page_inbox_conversations(
                _cfg(),
                client=_MessengerFakeClient(),
                store_path=store,
                attribution_path=attr_map,
                projects_path=proj,
                activity_store=act,
            )
            self.assertEqual(sync_res["synced_count"], 3)
            self.assertEqual(sync_res["pages_synced"], ["492651163923601"])
            saved_raw = store.read_text(encoding="utf-8")
            self.assertNotIn("SECRET_PAGE_TOKEN", saved_raw)
            self.assertNotIn("SECRET_SYS_TOKEN", saved_raw)

            report = messenger_attribution_service.get_messenger_attribution_report(
                _cfg(),
                client=_MessengerFakeClient(),
                store_path=store,
                attribution_path=attr_map,
                projects_path=proj,
            )
            self.assertEqual(report["summary"]["meta_started"], 9)
            self.assertEqual(report["summary"]["meta_replied"], 6)
            self.assertEqual(report["summary"]["meta_depth_2"], 4)
            self.assertEqual(report["summary"]["meta_depth_3"], 2)
            self.assertEqual(report["summary"]["meta_leads"], 1)
            self.assertEqual(report["summary"]["inbox_total"], 3)
            self.assertEqual(report["summary"]["inbox_booked_or_phone"], 1)
            self.assertEqual(report["summary"]["inbox_deep_engaged"], 1)
            self.assertEqual(report["summary"]["inbox_price_drop"], 1)
            self.assertEqual(report["summary"]["inbox_unattributed"], 1)

            convs = {c["conv_id"]: c for c in report["conversations"]}
            self.assertEqual(convs["t_booked"]["quality_stage"], "BOOKED_OR_PHONE")
            self.assertTrue(convs["t_booked"]["has_phone"])
            self.assertEqual(convs["t_booked"]["phone_masked"], "0912***678")
            self.assertEqual(convs["t_booked"]["attribution"]["source"], "CONTENT_MATCH")
            self.assertEqual(convs["t_booked"]["attribution"]["ad_id"], "ad_peel")

            self.assertEqual(convs["t_deep"]["quality_stage"], "DEEP_ENGAGED")
            self.assertEqual(convs["t_deep"]["attribution"]["source"], "CONTENT_MATCH")
            self.assertEqual(convs["t_deep"]["attribution"]["ad_id"], "ad_meso")

            self.assertEqual(convs["t_generic"]["quality_stage"], "PRICE_ONLY_OR_DROP")
            self.assertEqual(convs["t_generic"]["attribution"]["source"], "UNATTRIBUTED")
            self.assertTrue(convs["t_generic"]["needs_reply"])

    def test_webhook_referral_and_manual_override_with_revenue_rollup(self):
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            store = tdp / "inbox.json"
            attr_map = tdp / "attr.json"
            proj = tdp / "projects.json"
            act = tdp / "activity.json"

            messenger_attribution_service.sync_page_inbox_conversations(
                _cfg(),
                client=_MessengerFakeClient(),
                store_path=store,
                attribution_path=attr_map,
                projects_path=proj,
                activity_store=act,
            )

            wh_res = messenger_attribution_service.record_messenger_webhook_payload(
                {
                    "object": "page",
                    "entry": [
                        {
                            "id": "492651163923601",
                            "messaging": [
                                {
                                    "sender": {"id": "psid_generic"},
                                    "recipient": {"id": "492651163923601"},
                                    "timestamp": 1765410000000,
                                    "referral": {
                                        "ref": "ad_peel_ref",
                                        "source": "ADS",
                                        "type": "OPEN_THREAD",
                                        "ad_id": "ad_peel",
                                    },
                                }
                            ],
                        }
                    ],
                },
                store_path=store,
                attribution_path=attr_map,
                activity_store=act,
            )
            self.assertEqual(wh_res["recorded_count"], 1)

            rep1 = messenger_attribution_service.get_messenger_attribution_report(
                _cfg(),
                client=_MessengerFakeClient(),
                store_path=store,
                attribution_path=attr_map,
                projects_path=proj,
            )
            convs1 = {c["conv_id"]: c for c in rep1["conversations"]}
            self.assertEqual(convs1["t_generic"]["attribution"]["source"], "WEBHOOK")
            self.assertEqual(convs1["t_generic"]["attribution"]["confidence"], 100)
            self.assertEqual(convs1["t_generic"]["attribution"]["ad_id"], "ad_peel")
            self.assertEqual(rep1["summary"]["inbox_verified"], 1)

            upd = messenger_attribution_service.update_conversation_attribution_and_outcome(
                "t_generic",
                {
                    "ad_id": "ad_meso",
                    "manual_outcome": "BOOKED_OR_PHONE",
                    "revenue_vnd": 1500000,
                    "notes": "Khách đã chuyển khoản cọc Meso",
                },
                config=_cfg(),
                client=_MessengerFakeClient(),
                store_path=store,
                attribution_path=attr_map,
                activity_store=act,
            )
            self.assertEqual(upd["conversation"]["attribution"]["source"], "MANUAL")
            self.assertEqual(upd["conversation"]["attribution"]["confidence"], 100)
            self.assertEqual(upd["conversation"]["revenue_vnd"], 1500000)

            rep2 = messenger_attribution_service.get_messenger_attribution_report(
                _cfg(),
                client=_MessengerFakeClient(),
                store_path=store,
                attribution_path=attr_map,
                projects_path=proj,
            )
            self.assertEqual(rep2["summary"]["manual_revenue_vnd"], 1500000)
            self.assertEqual(rep2["campaign_rows"][0]["manual_revenue_vnd"], 1500000)
            ad_map = {r["ad_id"]: r for r in rep2["ad_funnel_rows"]}
            self.assertEqual(ad_map["ad_meso"]["manual_revenue_vnd"], 1500000)
            self.assertEqual(ad_map["ad_meso"]["inbox_verified"], 1)

    def test_cockpit_service_exposes_messenger_depth_metrics(self):
        analytics = cockpit_service.get_cockpit_analytics(
            _cfg(),
            date_preset="last_7d",
            client=_MessengerFakeClient(),
        )
        ads_by_id = {a["ad_id"]: a for a in analytics["ads"]}
        self.assertEqual(ads_by_id["ad_peel"]["msg_welcome_views"], 12)
        self.assertEqual(ads_by_id["ad_peel"]["msg_replied_7d"], 4)
        self.assertEqual(ads_by_id["ad_peel"]["msg_depth_2"], 3)
        self.assertEqual(ads_by_id["ad_peel"]["msg_depth_3"], 2)
        self.assertEqual(ads_by_id["ad_peel"]["cost_per_replied_msg"], 2.0)
        self.assertEqual(analytics["summary"]["msg_replied_7d"], 6)
        self.assertEqual(analytics["summary"]["msg_depth_2"], 4)
        self.assertEqual(analytics["summary"]["cost_per_replied_msg"], 2.0)

    def test_send_messenger_conversion_event_builds_capi_payload_and_persists_receipt(self):
        import hashlib

        class CapiClient(_MessengerFakeClient):
            def __init__(self):
                self.posts = []

            def post(self, path, **params):
                self.posts.append((path, params))
                return {"events_received": 1, "fbtrace_id": "FB_TRACE_777"}

        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            store = tdp / "inbox.json"
            attr_map = tdp / "attr.json"
            proj = tdp / "projects.json"
            act = tdp / "activity.json"
            capi_client = CapiClient()

            messenger_attribution_service.sync_page_inbox_conversations(
                _cfg(),
                client=capi_client,
                store_path=store,
                attribution_path=attr_map,
                projects_path=proj,
                activity_store=act,
            )

            res = messenger_attribution_service.send_messenger_conversion_event(
                "t_booked",
                {
                    "dataset_id": "974565651362402",
                    "event_name": "Purchase",
                    "value_vnd": 1500000,
                    "test_event_code": "TEST99",
                },
                config=_cfg(),
                client=capi_client,
                store_path=store,
                activity_store=act,
            )
            self.assertEqual(len(capi_client.posts), 1)
            post_path, post_params = capi_client.posts[0]
            self.assertEqual(post_path, "974565651362402/events")
            self.assertEqual(post_params["test_event_code"], "TEST99")
            ev = post_params["data"][0]
            self.assertEqual(ev["event_name"], "Purchase")
            self.assertEqual(ev["action_source"], "business_messaging")
            self.assertEqual(ev["messaging_channel"], "messenger")
            self.assertEqual(ev["user_data"]["page_id"], "492651163923601")
            self.assertEqual(ev["user_data"]["page_scoped_user_id"], "psid_1")
            expected_ph_hash = hashlib.sha256(b"84912345678").hexdigest()
            self.assertEqual(ev["user_data"]["ph"], [expected_ph_hash])
            self.assertEqual(ev["custom_data"]["currency"], "VND")
            self.assertEqual(ev["custom_data"]["value"], 1500000)

            self.assertEqual(res["receipt"]["events_received"], 1)
            self.assertEqual(res["conversation"]["revenue_vnd"], 1500000)

            # Re-sync must preserve CAPI receipts cleanly and report SLA 10m flag on old unanswered thread
            messenger_attribution_service.sync_page_inbox_conversations(
                _cfg(),
                client=capi_client,
                store_path=store,
                attribution_path=attr_map,
                projects_path=proj,
                activity_store=act,
            )
            rep = messenger_attribution_service.get_messenger_attribution_report(
                _cfg(),
                client=capi_client,
                store_path=store,
                attribution_path=attr_map,
                projects_path=proj,
            )
            self.assertEqual(rep["summary"]["capi_sent_count"], 1)
            self.assertGreaterEqual(rep["summary"]["inbox_sla_10m"], 1)
            convs = {c["conv_id"]: c for c in rep["conversations"]}
            self.assertEqual(len(convs["t_booked"]["capi_events"]), 1)
            self.assertTrue(convs["t_generic"]["needs_reply_sla_10m"])

    def test_shorthand_booking_detox_co2_and_active_message_priority(self):
        qual = messenger_attribution_service._classify_conversation_quality(
            [
                {"sender_role": "customer", "text": "z mai em đặt 9 h nha chị", "created_time": "2026-12-07T04:00:00+00:00"},
                {"sender_role": "customer", "text": "chị mai em qua nha", "created_time": "2026-12-07T04:10:00+00:00"},
            ],
            page_id="492651163923601",
        )
        self.assertTrue(qual["has_booking_signal"])
        self.assertEqual(qual["quality_stage"], "BOOKED_OR_PHONE")

        catalog = [
            {"ad_id": "ad_p41", "ad_name": "[T3] P41 - Peel không bong 550K hay 700K", "campaign_id": "c1", "campaign_name": "Camp", "adset_id": "s3", "adset_name": "T3", "status": "ACTIVE", "purpose_tag": "T3_RETARGET", "spend": 1.96, "messages": 0},
            {"ad_id": "ad_peel_main", "ad_name": "Sợ peel da bong tróc", "campaign_id": "c1", "campaign_name": "Camp", "adset_id": "s2", "adset_name": "T2", "status": "ACTIVE", "purpose_tag": "T2_MESSAGES", "spend": 26.66, "messages": 16},
            {"ad_id": "ad_mun", "ad_name": "Da mụn ẩn", "campaign_id": "c1", "campaign_name": "Camp", "adset_id": "s2", "adset_name": "T2", "status": "PAUSED", "purpose_tag": "T2_MESSAGES", "spend": 11.1, "messages": 5},
            {"ad_id": "ad_p07", "ad_name": "[T2-Test] P07 - Detox CO2 da mụn ẩn bít tắc", "campaign_id": "c1", "campaign_name": "Camp", "adset_id": "s2t", "adset_name": "T2-Test", "status": "ACTIVE", "purpose_tag": "T2_MESSAGES", "spend": 1.31, "messages": 1},
        ]
        res_peel = messenger_attribution_service._resolve_conversation_attribution(
            {"conv_id": "c_peel", "page_id": "492651163923601", "psid": "u1", "customer_summary_text": "Peel da không bong có hiệu quả không?"},
            ads_catalog=catalog,
            attributions={},
        )
        self.assertEqual(res_peel["ad_id"], "ad_peel_main")

        res_detox = messenger_attribution_service._resolve_conversation_attribution(
            {"conv_id": "c_detox", "page_id": "492651163923601", "psid": "u2", "customer_summary_text": "Detox co2 ah"},
            ads_catalog=catalog,
            attributions={},
        )
        self.assertEqual(res_detox["ad_id"], "ad_p07")

    def test_paused_zero_activity_ads_excluded_from_funnel_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = root / "inbox.json"
            attr_map = root / "attr.json"
            proj = root / "proj.json"

            class MixedAdsClient(_MessengerFakeClient):
                def get(self, path, **params):
                    data = super().get(path, **params)
                    if path == "act_1074944812208397/campaigns":
                        data["data"][0]["adsets"]["data"][0]["ads"]["data"].append(
                            {"id": "ad_paused_zero", "name": "[T2] Paused Junk", "effective_status": "PAUSED", "creative": {}}
                        )
                    return data

            rep = messenger_attribution_service.get_messenger_attribution_report(
                _cfg(),
                client=MixedAdsClient(),
                store_path=store,
                attribution_path=attr_map,
                projects_path=proj,
            )
            funnel_ids = {r["ad_id"] for r in rep["ad_funnel_rows"]}
            self.assertIn("ad_peel", funnel_ids)
            self.assertNotIn("ad_paused_zero", funnel_ids)

    def test_scripts_distillation_reply_ice_breakers_and_webhook_auto_reply(self):
        post_calls: list[tuple[str, dict]] = []

        class SendFakeClient(_MessengerFakeClient):
            def with_access_token(self, token):
                return self

            def post(self, path, **params):
                post_calls.append((path, params))
                if path.endswith("/messages"):
                    return {"recipient_id": "psid_generic", "message_id": "mid_test_1"}
                return {"result": "success"}

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = root / "inbox.json"
            attr_map = root / "attr.json"
            proj = root / "proj.json"
            act = root / "act.json"
            scripts_path = root / "scripts.json"

            # 1. Seed inbox & test distillation
            messenger_attribution_service.sync_page_inbox_conversations(
                _cfg(),
                client=SendFakeClient(),
                store_path=store,
                attribution_path=attr_map,
                projects_path=proj,
                activity_store=act,
            )
            rep = messenger_attribution_service.get_messenger_attribution_report(
                _cfg(),
                client=SendFakeClient(),
                store_path=store,
                attribution_path=attr_map,
                projects_path=proj,
            )
            dist = rep["distillation"]
            self.assertEqual(dist["funnel"]["inbox_total"], 3)
            self.assertGreaterEqual(len(dist["top_topics"]), 1)

            # 2. Save per-ad script & canned reply & delete canned reply
            saved = messenger_attribution_service.save_messenger_script(
                {
                    "kind": "ad_rule",
                    "ad_id": "ad_peel",
                    "ad_name": "P03 Peel 0 bong",
                    "auto_reply_enabled": True,
                    "greeting_text": "Chào chị, Peel không bong đi làm bình thường ạ!",
                    "quick_replies": [{"title": "Xem Combo 550K"}, {"title": "Đặt lịch"}],
                },
                scripts_path=scripts_path,
                activity_store=act,
            )
            self.assertTrue(saved["ad_rules"]["ad_peel"]["auto_reply_enabled"])
            c_saved = messenger_attribution_service.save_messenger_script(
                {"kind": "canned_reply", "title": "Test Mẫu", "category": "Test", "text": "Nội dung mẫu"},
                scripts_path=scripts_path,
                activity_store=act,
            )
            c_id = c_saved["saved"]["id"]
            c_del = messenger_attribution_service.delete_messenger_script(
                {"kind": "canned_reply", "id": c_id},
                scripts_path=scripts_path,
            )
            self.assertFalse(any(x["id"] == c_id for x in c_del["canned_replies"]))

            # 3. Direct reply updates local inbox & calls /{page_id}/messages
            rep_send = messenger_attribution_service.send_messenger_reply(
                "t_generic",
                "Dạ giá Combo Peel là 550K ạ!",
                config=_cfg(),
                client=SendFakeClient(),
                store_path=store,
                activity_store=act,
            )
            self.assertEqual(rep_send["message_id"], "mid_test_1")
            self.assertFalse(rep_send["conversation"]["needs_reply"])
            self.assertTrue(any(p == "492651163923601/messages" for p, _ in post_calls))

            # 4. Ice breakers push
            ib_res = messenger_attribution_service.sync_page_ice_breakers(
                "492651163923601",
                [{"question": "Giá Peel 550K?"}],
                config=_cfg(),
                client=SendFakeClient(),
                scripts_path=scripts_path,
                activity_store=act,
            )
            self.assertEqual(len(ib_res["ice_breakers"]["492651163923601"]), 1)
            self.assertTrue(any(p == "492651163923601/messenger_profile" for p, _ in post_calls))

            # 5. Webhook auto-reply dispatches once per 24h per (page, psid, ad_id)
            wh_payload = {
                "object": "page",
                "entry": [
                    {
                        "id": "492651163923601",
                        "messaging": [
                            {"sender": {"id": "psid_new_1"}, "recipient": {"id": "492651163923601"}, "referral": {"ad_id": "ad_peel"}}
                        ],
                    }
                ],
            }
            ar1 = messenger_attribution_service.dispatch_webhook_auto_replies(
                wh_payload,
                config=_cfg(),
                client=SendFakeClient(),
                scripts_path=scripts_path,
                activity_store=act,
            )
            ar2 = messenger_attribution_service.dispatch_webhook_auto_replies(
                wh_payload,
                config=_cfg(),
                client=SendFakeClient(),
                scripts_path=scripts_path,
                activity_store=act,
            )
            self.assertEqual(ar1["sent_count"], 1)
            self.assertEqual(ar2["sent_count"], 0)

    def test_spam_and_potential_screening_and_campaign_verdicts(self):
        class DualCampClient(_MessengerFakeClient):
            def get(self, path, **params):
                data = super().get(path, **params)
                if path == "492651163923601/conversations":
                    data["data"].extend([
                        {
                            "id": "t_spam_1",
                            "link": "/inbox/t_spam_1",
                            "updated_time": "2026-12-12T08:00:00+0000",
                            "message_count": 1,
                            "unread_count": 1,
                            "snippet": "Tuyen ctv ban hang thu nhap thu dong https://spam.example.com",
                            "participants": {"data": [{"id": "psid_spam_1", "name": "Spammer A"}, {"id": "492651163923601", "name": "Khai Hoan Skincare"}]},
                            "messages": {"data": [{"id": "ms1", "message": "Tuyen ctv kiem tien online https://spam.example.com", "from": {"id": "psid_spam_1", "name": "Spammer A"}, "created_time": "2026-12-12T08:00:00+0000"}]},
                        },
                        {
                            "id": "t_spam_2",
                            "link": "/inbox/t_spam_2",
                            "updated_time": "2026-12-12T08:05:00+0000",
                            "message_count": 1,
                            "unread_count": 1,
                            "snippet": ".",
                            "participants": {"data": [{"id": "psid_spam_2", "name": "Bot B"}, {"id": "492651163923601", "name": "Khai Hoan Skincare"}]},
                            "messages": {"data": [{"id": "ms2", "message": "👍", "from": {"id": "psid_spam_2", "name": "Bot B"}, "created_time": "2026-12-12T08:05:00+0000"}]},
                        },
                    ])
                if path == "act_1074944812208397/campaigns":
                    data["data"].append(
                        {
                            "id": "camp_spam",
                            "name": "Camp Chay Rong Toan Rac",
                            "objective": "OUTCOME_ENGAGEMENT",
                            "effective_status": "ACTIVE",
                            "adsets": {
                                "data": [
                                    {
                                        "id": "adset_spam",
                                        "name": "T2 Mo Rong",
                                        "effective_status": "ACTIVE",
                                        "optimization_goal": "CONVERSATIONS",
                                        "ads": {
                                            "data": [
                                                {"id": "ad_spam_reel", "name": "Ad Mo Rong Rac", "effective_status": "ACTIVE", "creative": {}},
                                            ]
                                        },
                                    }
                                ]
                            },
                        }
                    )
                if path == "act_1074944812208397/insights" and params.get("level") == "ad":
                    data["data"].append(
                        {
                            "campaign_id": "camp_spam",
                            "campaign_name": "Camp Chay Rong Toan Rac",
                            "adset_id": "adset_spam",
                            "adset_name": "T2 Mo Rong",
                            "ad_id": "ad_spam_reel",
                            "ad_name": "Ad Mo Rong Rac",
                            "spend": "6.00",
                            "impressions": "2000",
                            "reach": "1800",
                            "frequency": "1.1",
                            "cpm": "3.00",
                            "ctr": "1.5",
                            "actions": [
                                {"action_type": "onsite_conversion.messaging_conversation_started_7d", "value": "5"},
                                {"action_type": "onsite_conversion.messaging_conversation_replied_7d", "value": "2"},
                            ],
                        }
                    )
                return data

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = root / "inbox.json"
            attr_map = root / "attr.json"
            proj = root / "proj.json"
            act = root / "act.json"

            messenger_attribution_service.sync_page_inbox_conversations(
                _cfg(),
                client=DualCampClient(),
                store_path=store,
                attribution_path=attr_map,
                projects_path=proj,
                activity_store=act,
            )
            # Attribute the two spam conversations to camp_spam via webhook referrals
            messenger_attribution_service.record_messenger_webhook_payload(
                {
                    "object": "page",
                    "entry": [
                        {
                            "id": "492651163923601",
                            "messaging": [
                                {"sender": {"id": "psid_spam_1"}, "recipient": {"id": "492651163923601"}, "referral": {"ad_id": "ad_spam_reel"}},
                                {"sender": {"id": "psid_spam_2"}, "recipient": {"id": "492651163923601"}, "referral": {"ad_id": "ad_spam_reel"}},
                            ],
                        }
                    ],
                },
                attribution_path=attr_map,
                store_path=store,
                activity_store=act,
            )

            rep = messenger_attribution_service.get_messenger_attribution_report(
                _cfg(),
                client=DualCampClient(),
                store_path=store,
                attribution_path=attr_map,
                projects_path=proj,
            )
            self.assertEqual(rep["summary"]["inbox_junk"], 2)
            self.assertEqual(rep["summary"]["inbox_potential"], 2)
            self.assertEqual(rep["summary"]["effective_campaigns_count"], 1)
            self.assertEqual(rep["summary"]["spam_campaigns_count"], 1)

            camps = {c["campaign_id"]: c for c in rep["campaign_rows"]}
            self.assertEqual(camps["camp_1"]["verdict_code"], "EFFECTIVE")
            self.assertEqual(camps["camp_spam"]["verdict_code"], "SPAM_HEAVY")

            dist = rep["distillation"]
            spam_ids = {x["conv_id"] for x in dist["spam_users_to_block"]}
            pot_ids = {x["conv_id"] for x in dist["potential_leads"]}
            self.assertEqual(spam_ids, {"t_spam_1", "t_spam_2"})
            self.assertEqual(pot_ids, {"t_booked", "t_deep"})
            self.assertTrue(all(x["spam_reason"] for x in dist["spam_users_to_block"]))

    def test_auto_reply_pending_inbox_replies_fresh_faq_and_escalates_specialist(self):
        import json
        from datetime import datetime, timedelta, timezone

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = root / "inbox.json"
            scripts_path = root / "scripts.json"
            proj = root / "projects.json"
            kb_dir = root / "kb"
            kb_idx = root / "kb_idx.json"
            act = root / "act.json"
            kb_dir.mkdir(parents=True, exist_ok=True)

            proj.write_text(
                json.dumps({"projects": [{"project_id": "khai-hoan-skincare", "name": "Skincare", "model": "SPA_MESSAGING", "page_ids": ["pg_1"]}]}),
                encoding="utf-8",
            )
            kb_idx.write_text(
                json.dumps({
                    "projects": {
                        "khai-hoan-skincare": {
                            "project_id": "khai-hoan-skincare",
                            "auto_knowledge_reply_enabled": True,
                            "topic_faq": {"pricing": {"winning_reply": "Dạ Peel 0 bong bên mình 550k–700k đã gồm lấy nhân mụn ạ."}},
                        }
                    }
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            (kb_dir / "khai-hoan-skincare.md").write_text("# Knowledge\n- Peel 0 bong 550k-700k\n", encoding="utf-8")

            now = datetime.now(timezone.utc)
            fresh_iso = (now - timedelta(minutes=15)).isoformat(timespec="seconds")
            old_iso = (now - timedelta(days=5)).isoformat(timespec="seconds")
            store.write_text(
                json.dumps({
                    "conversations": {
                        "c_faq": {
                            "conv_id": "c_faq", "page_id": "pg_1", "psid": "u1", "customer_name": "Lan",
                            "needs_reply": True, "quality_stage": "PRICE_ONLY_OR_DROP", "updated_time": fresh_iso,
                            "messages": [{"sender_role": "customer", "text": "Peel gia bao nhieu vay chi?", "created_time": fresh_iso}],
                        },
                        "c_rx": {
                            "conv_id": "c_rx", "page_id": "pg_1", "psid": "u2", "customer_name": "Tuan",
                            "needs_reply": True, "quality_stage": "DEEP_ENGAGED", "updated_time": fresh_iso,
                            "messages": [{"sender_role": "customer", "text": "Thuoc uong oratane 10mg con khong shop?", "created_time": fresh_iso}],
                        },
                        "c_ack": {
                            "conv_id": "c_ack", "page_id": "pg_1", "psid": "u3", "customer_name": "Mai",
                            "needs_reply": True, "quality_stage": "DEEP_ENGAGED", "updated_time": fresh_iso,
                            "messages": [{"sender_role": "customer", "text": "Ok shop", "created_time": fresh_iso}],
                        },
                        "c_old": {
                            "conv_id": "c_old", "page_id": "pg_1", "psid": "u4", "customer_name": "Cu",
                            "needs_reply": True, "quality_stage": "DEEP_ENGAGED", "updated_time": old_iso,
                            "messages": [{"sender_role": "customer", "text": "Gia peel bao nhieu?", "created_time": old_iso}],
                        },
                    }
                }, ensure_ascii=False),
                encoding="utf-8",
            )

            sent_posts = []

            class PollingFakeClient(_MessengerFakeClient):
                def get(self, path, **params):
                    if path == "me/accounts":
                        return {"data": [{"id": "pg_1", "name": "Skincare", "tasks": ["MESSAGING"], "access_token": "PAGE_TOK"}]}
                    return super().get(path, **params)

                def post(self, path, **params):
                    sent_posts.append((path, params))
                    return {"message_id": "m_auto_1"}

            res = messenger_attribution_service.auto_reply_pending_inbox(
                _cfg(),
                max_age_minutes=120,
                client=PollingFakeClient(),
                store_path=store,
                scripts_path=scripts_path,
                knowledge_dir=kb_dir,
                knowledge_index_path=kb_idx,
                projects_path=proj,
                activity_store=act,
            )
            self.assertEqual(res["sent_count"], 1)
            self.assertEqual(res["sent"][0]["conv_id"], "c_faq")
            self.assertEqual(res["escalated_count"], 1)
            self.assertEqual(res["escalated"][0]["conv_id"], "c_rx")
            self.assertEqual(res["skipped_old_count"], 1)
            self.assertEqual(res["skipped_ack_or_junk_count"], 1)
            self.assertEqual(len(sent_posts), 1)

            # Second pass skips c_faq because it is now answered (and deduped)
            res2 = messenger_attribution_service.auto_reply_pending_inbox(
                _cfg(),
                max_age_minutes=120,
                client=PollingFakeClient(),
                store_path=store,
                scripts_path=scripts_path,
                knowledge_dir=kb_dir,
                knowledge_index_path=kb_idx,
                projects_path=proj,
                activity_store=act,
            )
            self.assertEqual(res2["sent_count"], 0)

    def test_capi_candidate_batch_and_24h_silent_lead_followup(self):
        import json
        from datetime import datetime, timedelta, timezone

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = root / "inbox.json"
            scripts_path = root / "scripts.json"
            proj = root / "projects.json"
            kb_dir = root / "kb"
            kb_idx = root / "kb_idx.json"
            act = root / "act.json"
            kb_dir.mkdir(parents=True, exist_ok=True)

            proj.write_text(
                json.dumps({
                    "projects": [{
                        "project_id": "khai-hoan-skincare",
                        "name": "Khải Hoàn Skincare",
                        "model": "SPA_MESSAGING",
                        "page_ids": ["pg_1"],
                        "pixel_ids": ["974565651362402"],
                    }]
                }),
                encoding="utf-8",
            )
            kb_idx.write_text(json.dumps({"projects": {"khai-hoan-skincare": {"project_id": "khai-hoan-skincare"}}}), encoding="utf-8")
            (kb_dir / "khai-hoan-skincare.md").write_text("# Khải Hoàn\n- Peel 700k\n", encoding="utf-8")

            now = datetime.now(timezone.utc)
            c_4h_cust = (now - timedelta(hours=5)).isoformat(timespec="seconds")
            c_4h_page = (now - timedelta(hours=4)).isoformat(timespec="seconds")
            c_26h_old = (now - timedelta(hours=26)).isoformat(timespec="seconds")
            c_recent = (now - timedelta(minutes=30)).isoformat(timespec="seconds")

            store.write_text(
                json.dumps({
                    "conversations": {
                        "c_order": {
                            "conv_id": "c_order", "page_id": "pg_1", "psid": "u_order", "customer_name": "Linh Order",
                            "updated_time": c_recent,
                            "messages": [
                                {"sender_role": "customer", "text": "Ship e 2 kcn nha", "created_time": c_recent},
                                {"sender_role": "page", "text": "Đơn của e 1 kem chống nắng 545k, Kcn treamax giảm còn 330k, tổng 875k freeship, cảm ơn e đã mua hàng", "created_time": c_recent},
                            ],
                        },
                        "c_haoto_transfer": {
                            "conv_id": "c_haoto_transfer", "page_id": "pg_1", "psid": "u_haoto", "customer_name": "Hào Tô Test",
                            "updated_time": c_recent,
                            "messages": [
                                {"sender_role": "page", "text": "Auto-label added: Order status marked as ordered.", "created_time": c_recent},
                                {"sender_role": "page", "text": "Đơn trên 400k freeship nha bạn", "created_time": c_recent},
                                {"sender_role": "customer", "text": "Mình chuyển khoản", "created_time": c_recent},
                                {"sender_role": "customer", "text": "Tổng 235k pk ạ", "created_time": c_recent},
                                {"sender_role": "page", "text": "Dạ đúng rồi ạ", "created_time": c_recent},
                                {"sender_role": "page", "text": "Dạ m nhận được rồi cảm ơn b nha", "created_time": c_recent},
                            ],
                        },
                        "c_cancelled": {
                            "conv_id": "c_cancelled", "page_id": "pg_1", "psid": "u_cancel", "customer_name": "Cancel Order",
                            "updated_time": c_recent,
                            "messages": [
                                {"sender_role": "customer", "text": "1 cái tổng 180k nha", "created_time": c_recent},
                                {"sender_role": "page", "text": "Auto-label added: Order status marked as ordered.", "created_time": c_recent},
                                {"sender_role": "page", "text": "shop check lại bên kho báo về mẫu này hết rồi ạ", "created_time": c_recent},
                            ],
                        },
                        "c_booked": {
                            "conv_id": "c_booked", "page_id": "pg_1", "psid": "u_book", "customer_name": "Trang Hen",
                            "updated_time": c_recent,
                            "messages": [
                                {"sender_role": "customer", "text": "Peel gia bao nhieu? 0912345678", "created_time": c_recent},
                                {"sender_role": "page", "text": "Dạ bên em 700k ạ", "created_time": c_recent},
                            ],
                        },
                        "c_silent_ok": {
                            "conv_id": "c_silent_ok", "page_id": "pg_1", "psid": "u_silent", "customer_name": "Tuyen Silent",
                            "updated_time": c_4h_page,
                            "messages": [
                                {"sender_role": "customer", "text": "Chăm sóc da giá sao vậy chị", "created_time": c_4h_cust},
                                {"sender_role": "page", "text": "Dạ bên em gói 550k–700k ạ", "created_time": c_4h_page},
                            ],
                        },
                        "c_silent_expired": {
                            "conv_id": "c_silent_expired", "page_id": "pg_1", "psid": "u_old", "customer_name": "Old Silent",
                            "updated_time": c_26h_old,
                            "messages": [
                                {"sender_role": "customer", "text": "Giá peel?", "created_time": c_26h_old},
                                {"sender_role": "page", "text": "Dạ 700k ạ", "created_time": c_26h_old},
                            ],
                        },
                        "c_ack_silent": {
                            "conv_id": "c_ack_silent", "page_id": "pg_1", "psid": "u_ack", "customer_name": "Ack Silent",
                            "updated_time": c_4h_page,
                            "messages": [
                                {"sender_role": "customer", "text": "Cảm ơn shop ạ", "created_time": c_4h_cust},
                                {"sender_role": "page", "text": "Dạ không có gì ạ", "created_time": c_4h_page},
                            ],
                        },
                    }
                }, ensure_ascii=False),
                encoding="utf-8",
            )

            posts: list[tuple[str, dict]] = []

            class FakeBatchClient(_MessengerFakeClient):
                def get(self, path, **params):
                    if path == "me/accounts":
                        return {"data": [{"id": "pg_1", "name": "Skincare", "tasks": ["MESSAGING"], "access_token": "PAGE_TOK"}]}
                    return super().get(path, **params)

                def post(self, path, **params):
                    posts.append((path, params))
                    if path.endswith("/events"):
                        return {"events_received": 1, "fbtrace_id": "fb_batch_1"}
                    return {"message_id": "mid_nudge_1"}

            # 1. Batch CAPI pushes Purchase 875,000 + Purchase 235,000 + LeadSubmitted, ignoring cancelled order
            capi_res = messenger_attribution_service.push_capi_candidates_batch(
                _cfg(),
                client=FakeBatchClient(),
                store_path=store,
                projects_path=proj,
                activity_store=act,
            )
            self.assertEqual(capi_res["sent_count"], 3)
            purchase_vals = sorted(x["value_vnd"] for x in capi_res["sent"] if x["event_name"] == "Purchase")
            self.assertEqual(purchase_vals, [235000, 875000])
            events_by_name = {x["event_name"]: x for x in capi_res["sent"]}
            self.assertEqual(events_by_name["LeadSubmitted"]["dataset_id"], "974565651362402")

            capi_res2 = messenger_attribution_service.push_capi_candidates_batch(
                _cfg(),
                client=FakeBatchClient(),
                store_path=store,
                projects_path=proj,
                activity_store=act,
            )
            self.assertEqual(capi_res2["sent_count"], 0)
            self.assertEqual(capi_res2["skipped_count"], 3)

            # 2. 24h silent follow-up nudges ONLY c_silent_ok (skips expired >24h, closing ack, and already ordered/booked)
            nudge_res = messenger_attribution_service.dispatch_silent_lead_followups(
                _cfg(),
                dry_run=False,
                use_llm=False,
                client=FakeBatchClient(),
                store_path=store,
                scripts_path=scripts_path,
                projects_path=proj,
                knowledge_dir=kb_dir,
                knowledge_index_path=kb_idx,
                activity_store=act,
            )
            self.assertEqual(nudge_res["sent_count"], 1)
            self.assertEqual(nudge_res["sent"][0]["conv_id"], "c_silent_ok")
            self.assertGreater(nudge_res["sent"][0]["window_remaining_hours"], 10.0)

            # Repeat nudge pass dedups already-nudged thread even if min_silence_hours=0
            nudge_res2 = messenger_attribution_service.dispatch_silent_lead_followups(
                _cfg(),
                min_silence_hours=0.0,
                dry_run=False,
                use_llm=False,
                client=FakeBatchClient(),
                store_path=store,
                scripts_path=scripts_path,
                projects_path=proj,
                knowledge_dir=kb_dir,
                knowledge_index_path=kb_idx,
                activity_store=act,
            )
            self.assertEqual(nudge_res2["sent_count"], 0)
            self.assertEqual(nudge_res2["skipped_count"], 1)

    def test_silent_followup_recency_auto_greeting_and_quiet_hours_guards(self):
        import json
        from datetime import datetime, timedelta, timezone

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = root / "inbox.json"
            scripts_path = root / "scripts.json"
            proj = root / "projects.json"
            kb_dir = root / "kb"
            kb_idx = root / "kb_idx.json"
            act = root / "act.json"
            kb_dir.mkdir(parents=True, exist_ok=True)
            proj.write_text(
                json.dumps({"projects": [{"project_id": "khai-hoan-skincare", "name": "Skincare", "model": "SPA_MESSAGING", "page_ids": ["pg_1"]}]}),
                encoding="utf-8",
            )

            # 14:00 VN = 07:00 UTC (inside 08:00-21:30 VN active window)
            now_day_utc = datetime(2026, 12, 24, 7, 0, 0, tzinfo=timezone.utc)
            # 23:00 VN = 16:00 UTC (outside active window)
            now_night_utc = datetime(2026, 12, 24, 16, 0, 0, tzinfo=timezone.utc)

            convs = [
                # Same-day 2.5h silence -> should say "vừa rồi", NOT "hôm qua"
                {
                    "conv_id": "c_same_day",
                    "page_id": "pg_1",
                    "psid": "psid_1",
                    "customer_name": "Duyên Duyên",
                    "updated_time": (now_day_utc - timedelta(hours=2, minutes=30)).isoformat(),
                    "quality_stage": "DEEP_ENGAGED",
                    "asked_price": True,
                    "needs_reply": False,
                    "messages": [
                        {"id": "m1", "sender_role": "customer", "text": "Peel giá sao shop?", "created_time": (now_day_utc - timedelta(hours=2, minutes=31)).isoformat()},
                        {"id": "m2", "sender_role": "page", "text": "Xin chào Duyên! Bạn có thắc mắc nào cần trao đổi thêm với chúng tôi không?", "created_time": (now_day_utc - timedelta(hours=2, minutes=31)).isoformat()},
                        {"id": "m3", "sender_role": "page", "text": "Dạ gói peel 550K không bong ạ", "created_time": (now_day_utc - timedelta(hours=2, minutes=30)).isoformat()},
                    ],
                },
                # Same-day 2.5h silence where ONLY Meta auto-greeting replied -> must NOT be nudged
                {
                    "conv_id": "c_only_auto_greeting",
                    "page_id": "pg_1",
                    "psid": "psid_2",
                    "customer_name": "Chờ Tư Vấn",
                    "updated_time": (now_day_utc - timedelta(hours=2, minutes=30)).isoformat(),
                    "quality_stage": "DEEP_ENGAGED",
                    "asked_price": True,
                    "needs_reply": False,
                    "messages": [
                        {"id": "g1", "sender_role": "customer", "text": "Peel giá sao ạ?", "created_time": (now_day_utc - timedelta(hours=2, minutes=31)).isoformat()},
                        {"id": "g2", "sender_role": "page", "text": "Xin chào! Bạn có thắc mắc nào cần trao đổi thêm với chúng tôi không?", "created_time": (now_day_utc - timedelta(hours=2, minutes=30)).isoformat()},
                    ],
                },
                # Page already sent a reminder -> must NOT double-nudge
                {
                    "conv_id": "c_already_reminded_text",
                    "page_id": "pg_1",
                    "psid": "psid_3",
                    "customer_name": "Đã Nhắc Rồi",
                    "updated_time": (now_day_utc - timedelta(hours=3)).isoformat(),
                    "quality_stage": "DEEP_ENGAGED",
                    "asked_price": True,
                    "needs_reply": False,
                    "messages": [
                        {"id": "r1", "sender_role": "customer", "text": "Nặn mụn bao nhiêu?", "created_time": (now_day_utc - timedelta(hours=5)).isoformat()},
                        {"id": "r2", "sender_role": "page", "text": "Dạ 300K ạ", "created_time": (now_day_utc - timedelta(hours=4, minutes=55)).isoformat()},
                        {"id": "r3", "sender_role": "page", "text": "Dạ chị ơi mình xem sao rồi ạ?", "created_time": (now_day_utc - timedelta(hours=3)).isoformat()},
                    ],
                },
            ]
            store.write_text(json.dumps({"conversations": {c["conv_id"]: c for c in convs}}), encoding="utf-8")

            cands = messenger_attribution_service.collect_silent_lead_candidates(
                convs,
                min_silence_hours=2.0,
                now_dt=now_day_utc,
                projects_path=proj,
                knowledge_dir=kb_dir,
                knowledge_index_path=kb_idx,
                use_llm=False,
            )
            pending_cids = [c["conv_id"] for c in cands if not c["already_nudged"]]
            self.assertEqual(pending_cids, ["c_same_day"])
            same_day_cand = next(c for c in cands if c["conv_id"] == "c_same_day")
            self.assertIn("vừa rồi", same_day_cand["suggested_nudge"])
            self.assertNotIn("hôm qua", same_day_cand["suggested_nudge"])
            reminded_cand = next((c for c in cands if c["conv_id"] == "c_already_reminded_text"), None)
            self.assertIsNotNone(reminded_cand)
            self.assertTrue(reminded_cand["already_nudged"])

            class FakePostClient:
                def __init__(self) -> None:
                    self.calls: list[tuple[str, dict]] = []

                def get(self, path: str, **params):
                    return {"id": "pg_1", "access_token": "tok_pg_1"}

                def post(self, path: str, **params):
                    self.calls.append((path, params))
                    return {"message_id": "mid_nudge_1"}

            # Quiet hours at 23:00 VN must skip automatic send
            night_client = FakePostClient()
            night_res = messenger_attribution_service.dispatch_silent_lead_followups(
                _cfg(),
                respect_active_hours=True,
                now_dt=now_night_utc,
                dry_run=False,
                use_llm=False,
                client=night_client,
                store_path=store,
                scripts_path=scripts_path,
                projects_path=proj,
                knowledge_dir=kb_dir,
                knowledge_index_path=kb_idx,
                activity_store=act,
            )
            self.assertTrue(night_res.get("quiet_hours_skipped"))
            self.assertEqual(night_res["sent_count"], 0)
            self.assertEqual(night_client.calls, [])

            # Daytime at 14:00 VN sends exactly c_same_day
            day_client = FakePostClient()
            day_res = messenger_attribution_service.dispatch_silent_lead_followups(
                _cfg(),
                respect_active_hours=True,
                max_per_cycle=3,
                now_dt=now_day_utc,
                dry_run=False,
                use_llm=False,
                client=day_client,
                store_path=store,
                scripts_path=scripts_path,
                projects_path=proj,
                knowledge_dir=kb_dir,
                knowledge_index_path=kb_idx,
                activity_store=act,
            )
            self.assertEqual(day_res["sent_count"], 1)
            self.assertEqual(day_res["sent"][0]["conv_id"], "c_same_day")
            self.assertEqual(len(day_client.calls), 1)

    def test_auto_reply_persists_meta_api_send_error_distinct_from_specialist_escalation(self):
        import json
        from datetime import datetime, timedelta, timezone

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = root / "inbox.json"
            scripts_path = root / "scripts.json"
            proj = root / "projects.json"
            kb_dir = root / "kb"
            kb_idx = root / "kb_idx.json"
            act = root / "act.json"
            kb_dir.mkdir(parents=True, exist_ok=True)

            proj.write_text(
                json.dumps({"projects": [{"project_id": "khai-hoan-skincare", "name": "Skincare", "model": "SPA_MESSAGING", "page_ids": ["pg_1"]}]}),
                encoding="utf-8",
            )
            kb_idx.write_text(
                json.dumps({
                    "projects": {
                        "khai-hoan-skincare": {
                            "project_id": "khai-hoan-skincare",
                            "auto_knowledge_reply_enabled": True,
                            "topic_faq": {"hidden_acne": {"sample_question": "Lay nhan mun gia bao nhieu?", "winning_reply": "Dạ lấy nhân mụn 300K ạ."}},
                        }
                    }
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            (kb_dir / "khai-hoan-skincare.md").write_text("# Knowledge\n- Lấy nhân mụn 300k\n", encoding="utf-8")

            fresh_iso = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat(timespec="seconds")
            store.write_text(
                json.dumps({
                    "conversations": {
                        "c_dev_err": {
                            "conv_id": "c_dev_err", "page_id": "pg_1", "psid": "u1", "customer_name": "Bé Nhẽo",
                            "needs_reply": True, "quality_stage": "PRICE_ONLY_OR_DROP", "updated_time": fresh_iso,
                            "messages": [{"sender_role": "customer", "text": "Lay nhan mun gia s", "created_time": fresh_iso}],
                        }
                    }
                }, ensure_ascii=False),
                encoding="utf-8",
            )

            class FailingSendClient(_MessengerFakeClient):
                def get(self, path, **params):
                    if path == "me/accounts":
                        return {"data": [{"id": "pg_1", "name": "Skincare", "tasks": ["MESSAGING"], "access_token": "PAGE_TOK"}]}
                    return super().get(path, **params)

                def post(self, path, **params):
                    raise messenger_attribution_service.MetaApiError("(#10) Development Mode blocked message", code=10)

            with patch.dict(os.environ, {"KH_DOM_REPLY_FALLBACK": "0"}):
                res = messenger_attribution_service.auto_reply_pending_inbox(
                    _cfg(),
                    max_age_minutes=120,
                    client=FailingSendClient(),
                    store_path=store,
                    scripts_path=scripts_path,
                    knowledge_dir=kb_dir,
                    knowledge_index_path=kb_idx,
                    projects_path=proj,
                    activity_store=act,
                )
            self.assertEqual(res["sent_count"], 0)
            self.assertEqual(res["escalated_count"], 1)
            self.assertTrue(res["escalated"][0]["is_send_error"])
            self.assertIn("Lỗi gửi Meta API", res["escalated"][0]["reason"])

            persisted = json.loads(store.read_text(encoding="utf-8"))
            self.assertIn("Lỗi gửi Meta API", persisted["conversations"]["c_dev_err"]["escalation_reason"])
            act_doc = json.loads(act.read_text(encoding="utf-8"))
            actions = [a.get("tool_name") for a in act_doc.get("activities", [])]
            self.assertIn("inbox_auto_reply_send_error", actions)
            self.assertNotIn("inbox_specialist_escalation", actions)

            # Verify SPA topic detection ignores fashion_lyia substring trap ('bảo hành') and maps unaccented 'lay nhan mun gia s'
            from ads_core.messenger_knowledge_service import _detect_topic_labels
            self.assertNotIn("fashion_lyia", _detect_topic_labels("bảo hành 3 ngày lấy nhân mụn", model_kind="SPA_MESSAGING"))
            spa_topics = _detect_topic_labels("Lay nhan mun gia s", model_kind="SPA_MESSAGING")
            self.assertIn("hidden_acne", spa_topics)
            self.assertIn("pricing", spa_topics)


if __name__ == "__main__":
    unittest.main()
