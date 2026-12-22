import json
import tempfile
import unittest
from pathlib import Path

from ads_core import inbox_shard_store, messenger_knowledge_service, project_router


class ScaleRoutingAndShardingTests(unittest.TestCase):
    def test_cursor_pagination_and_round_robin_30_pages(self):
        # Simulate 35 pages returned across 3 Meta cursor pages
        all_pages = [{"id": f"pg_{i:02d}", "name": f"Page {i:02d}", "access_token": f"tok_{i:02d}"} for i in range(1, 36)]

        class PaginatedClient:
            def get(self, path, **params):
                self.calls = getattr(self, "calls", 0) + 1
                after = params.get("after") or ""
                if after == "":
                    return {"data": all_pages[:15], "paging": {"cursors": {"after": "cur_2"}}}
                if after == "cur_2":
                    return {"data": all_pages[15:30], "paging": {"cursors": {"after": "cur_3"}}}
                return {"data": all_pages[30:], "paging": {}}

        cli = PaginatedClient()
        pages = project_router.fetch_all_managed_pages(cli, limit_per_page=15)
        self.assertEqual(len(pages), 35)
        self.assertEqual(pages[-1]["id"], "pg_35")

        with tempfile.TemporaryDirectory() as tmp:
            cur_path = Path(tmp) / "sync_cursor.json"
            seen = set()
            for expected_len in (12, 12, 12):
                batch, meta = project_router.select_round_robin_page_batch(pages, batch_size=12, cursor_path=cur_path)
                self.assertEqual(len(batch), expected_len)
                self.assertEqual(meta["total_pages"], 35)
                seen.update(p["id"] for p in batch)
            self.assertEqual(len(seen), 35)

    def test_branch_page_overrides_and_mute_inside_multi_page_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj_path = root / "projects.json"
            kb_dir = root / "kb"
            kb_idx = root / "kb_idx.json"
            kb_dir.mkdir(parents=True, exist_ok=True)

            page_ids = [f"pg_{i:02d}" for i in range(1, 13)]
            proj_path.write_text(
                json.dumps(
                    {
                        "projects": [
                            {
                                "project_id": "brand-group",
                                "name": "Brand Group",
                                "model": "SPA_MESSAGING",
                                "page_ids": page_ids,
                                "pixel_ids": ["1111111"],
                                "sales_profile": {"address": "Trụ sở chính Q1", "booking_noun": "giữ lịch"},
                                "page_overrides": {
                                    "pg_02": {"branch_name": "CN Thủ Đức", "address": "Chi nhánh Thủ Đức", "dataset_id": "2222222"},
                                    "pg_03": {"auto_reply_enabled": False},
                                },
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            kb_idx.write_text(
                json.dumps({"projects": {"brand-group": {"project_id": "brand-group", "auto_knowledge_reply_enabled": True}}}),
                encoding="utf-8",
            )

            r2 = project_router.resolve_page_route("pg_02", projects_path=proj_path)
            self.assertEqual(r2["project_id"], "brand-group")
            self.assertEqual(r2["dataset_id"], "2222222")

            ans_pg2 = messenger_knowledge_service.answer_customer_message_from_knowledge(
                "Mai 2h chiều em ghé được không ạ",
                page_id="pg_02",
                projects_path=proj_path,
                knowledge_dir=kb_dir,
                index_path=kb_idx,
            )
            self.assertIsNotNone(ans_pg2)
            self.assertIn("Chi nhánh Thủ Đức", ans_pg2["reply_text"])

            # pg_03 is muted via branch override while sibling pages stay active
            ans_pg3 = messenger_knowledge_service.answer_customer_message_from_knowledge(
                "Mai 2h chiều em ghé được không ạ",
                page_id="pg_03",
                projects_path=proj_path,
                knowledge_dir=kb_dir,
                index_path=kb_idx,
            )
            self.assertIsNone(ans_pg3)

    def test_sharded_inbox_migration_scoped_read_and_single_conv_mutation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store_path = root / "messenger_inbox.json"
            sdir = root / "inbox_shards"

            # Legacy monolithic store across 20 pages
            convs = {}
            for i in range(1, 21):
                pg = f"pg_{i:02d}"
                cid = f"t_{i:02d}"
                convs[cid] = {
                    "conv_id": cid,
                    "page_id": pg,
                    "psid": f"u_{i:02d}",
                    "customer_name": f"Khách {i:02d}",
                    "needs_reply": (i in (2, 7)),
                    "updated_time": "2026-12-17T01:00:00+00:00",
                    "messages": [{"sender_role": "customer", "text": "Tư vấn", "created_time": "2026-12-17T01:00:00+00:00"}],
                }
            store_path.write_text(json.dumps({"last_synced_at": "2026-12-17T01:00:00+00:00", "conversations": convs}), encoding="utf-8")

            # Enabling shard dir triggers automatic 1-time migration
            sdir.mkdir()
            active = inbox_shard_store.get_active_page_ids_needing_reply(store_path)
            self.assertEqual(set(active), {"pg_02", "pg_07"})
            self.assertTrue((sdir / "_manifest.json").is_file())
            self.assertTrue((sdir / "pg_02.json").is_file())

            # Scoped read only loads requested project's pages
            scoped = inbox_shard_store.read_inbox_view(store_path, page_ids={"pg_01", "pg_02"})
            self.assertEqual(set(scoped["conversations"].keys()), {"t_01", "t_02"})

            # Single conversation mutation updates only owning page shard + manifest stats
            upd = inbox_shard_store.update_single_conversation(
                store_path,
                "t_02",
                lambda c: {**c, "needs_reply": False, "revenue_vnd": 550000},
            )
            self.assertEqual(upd["revenue_vnd"], 550000)
            active_after = inbox_shard_store.get_active_page_ids_needing_reply(store_path)
            self.assertEqual(active_after, ["pg_07"])

    def test_closing_ack_clears_needs_reply_and_recruitment_is_screened(self):
        from ads_core.messenger_attribution_service import _classify_conversation_quality, detect_specialist_escalation

        thank_you = _classify_conversation_quality(
            [
                {"sender_role": "customer", "text": "Tổng 235k pk ạ"},
                {"sender_role": "page", "text": "Dạ m nhận được rồi cảm ơn b nha. Khoảng 2-3 ngày b nhận được hàng ạ"},
                {"sender_role": "customer", "text": "Mình cảm ơn shop"},
            ],
            page_id="pg_1",
        )
        self.assertEqual(thank_you["quality_stage"], "BOOKED_OR_PHONE")
        self.assertEqual(thank_you["detected_order_vnd"], 235000)
        self.assertFalse(thank_you["needs_reply"])

        ktv = _classify_conversation_quality(
            [{"sender_role": "customer", "text": "Dạ cho e hỏi bên mình còn tuyển ktv ko ạ"}],
            page_id="pg_1",
        )
        self.assertEqual(ktv["quality_stage"], "JUNK")

        esc = detect_specialist_escalation("Da zậy peed dc k ạ", has_attachment=True)
        self.assertIn("chuyên viên", esc.lower())

    def test_brand_voice_sanitizer_and_peel_prep_fallback(self):
        from ads_core.messenger_knowledge_service import (
            _sanitize_brand_voice_reply,
            answer_customer_message_from_knowledge,
        )

        cleaned = _sanitize_brand_voice_reply(
            "Chăm sóc da bên chúng tôi rất hân hạnh đón quý khách",
            brand_self="bên mình",
            cust_addr="bạn",
        )
        self.assertNotIn("chúng tôi", cleaned.lower())
        self.assertNotIn("quý khách", cleaned.lower())
        self.assertIn("bên mình", cleaned.lower())

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj_path = root / "projects.json"
            proj_path.write_text(
                json.dumps({"projects": [{"project_id": "p1", "name": "Spa", "model": "SPA_MESSAGING", "page_ids": ["pg_1"]}]}),
                encoding="utf-8",
            )
            idx_path = root / "knowledge.json"
            idx_path.write_text(
                json.dumps({"projects": {"p1": {"auto_knowledge_reply_enabled": True, "tone_profile": {"brand_self_ref": "bên mình", "customer_address": "bạn"}, "topic_faq": {}}}}),
                encoding="utf-8",
            )
            ans = answer_customer_message_from_knowledge(
                "Tôi cần chuẩn bị gì trước khi peel da?",
                page_id="pg_1",
                projects_path=proj_path,
                knowledge_dir=root,
                index_path=idx_path,
                scripts_path=root / "scripts.json",
            )
            self.assertIsNotNone(ans)
            self.assertEqual(ans["source"], "peel_prep_knowledge")
            self.assertIn("3–5 ngày", ans["reply_text"])

    def test_multi_flow_router_covers_all_6_flows_and_breakdown(self):
        from ads_core.messenger_flow_router import classify_conversation_flow, summarize_flow_breakdown

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj_path = root / "projects.json"
            proj_path.write_text(
                json.dumps({
                    "projects": [
                        {"project_id": "khai-hoan-skincare", "name": "Khải Hoàn Skincare", "model": "SPA_MESSAGING", "page_ids": ["pg_spa"]},
                        {"project_id": "lyia-house", "name": "LYIA House", "model": "PIXEL_ECOM", "page_ids": ["pg_ecom"]},
                    ]
                }),
                encoding="utf-8",
            )
            samples = [
                ({"page_id": "pg_spa", "quality_stage": "JUNK", "messages": [{"sender_role": "customer", "text": "Bên mình còn tuyển ktv ko ạ"}]}, "FLOW_NON_CUSTOMER"),
                ({"page_id": "pg_spa", "quality_stage": "DEEP_ENGAGED", "messages": [{"sender_role": "customer", "text": ""}, {"sender_role": "customer", "text": "Da zậy peed dc k ạ"}]}, "FLOW_ESCALATE_SPECIALIST"),
                ({"page_id": "pg_spa", "quality_stage": "PRICE_ONLY_OR_DROP", "messages": [{"sender_role": "customer", "text": "Tôi cần chuẩn bị gì trước khi peel da?"}]}, "FLOW_CLINIC_PROCEDURE"),
                ({"page_id": "pg_spa", "quality_stage": "PRICE_ONLY_OR_DROP", "asked_price": True, "messages": [{"sender_role": "customer", "text": "Giá dịch vụ chăm sóc da là bao nhiêu?"}]}, "FLOW_PRICE_OBJECTION"),
                ({"page_id": "pg_ecom", "quality_stage": "BOOKED_OR_PHONE", "has_booking_signal": True, "messages": [{"sender_role": "customer", "text": "Chốt cho chị 1 cái gửi về địa chỉ này nha"}]}, "FLOW_BOOKING_CLOSE"),
                ({"page_id": "pg_spa", "quality_stage": "PRICE_ONLY_OR_DROP", "referral_ad_id": "ad_triet", "messages": [{"sender_role": "customer", "text": "Tư vấn triệt lông giúp em"}]}, "FLOW_AD_DISCOVERY"),
            ]
            scripts_doc = {"ad_rules": {"ad_triet": {"greeting_text": "Dạ chào e, triệt lông bảo hành 2 năm ạ", "quick_replies": [{"title": "Triệt nách", "payload": "QR_1"}]}}}
            enriched = []
            for idx, (conv, expected_flow) in enumerate(samples):
                res = classify_conversation_flow(conv, scripts_doc=scripts_doc, projects_path=proj_path)
                self.assertEqual(res["flow_id"], expected_flow, msg=f"Sample {idx} expected {expected_flow}, got {res}")
                if expected_flow != "FLOW_NON_CUSTOMER":
                    self.assertTrue(res["suggested_staff_reply"])
                enriched.append({**conv, **res, "needs_reply": idx in (1, 2)})

            breakdown = summarize_flow_breakdown(enriched)
            self.assertEqual(len(breakdown), 6)
            self.assertEqual(breakdown[0]["needs_reply_count"], 1)

    def test_operator_key_and_master_connect_pack_pruning(self):
        from ads_core import cockpit_service, operator_key_service

        with tempfile.TemporaryDirectory() as tmp:
            key_path = Path(tmp) / "op_key.txt"
            k1 = operator_key_service.get_or_create_operator_key(key_path=key_path)
            k2 = operator_key_service.get_or_create_operator_key(key_path=key_path)
            self.assertTrue(k1.startswith("khop_"))
            self.assertEqual(k1, k2)
            self.assertTrue(operator_key_service.verify_operator_key(k1, key_path=key_path))
            self.assertFalse(operator_key_service.verify_operator_key("wrong_key", key_path=key_path))

            adset_targets = {
                "as_active": {
                    "campaign_name": "Camp Live",
                    "adset_name": "Active Group",
                    "status": "ACTIVE",
                    "optimization_goal": "CONVERSATIONS",
                    "targeting": {"geo_summary": "Phan Thiet +30km", "geo_lock_label": "Khóa cứng", "advantage_label": "Khóa"},
                    "delivery_regions": [{"region": "Binh Thuan", "spend_share_pct": 100}],
                    "delivery_demographics": [],
                },
            }
            for i in range(1, 7):
                adset_targets[f"as_dead_{i}"] = {
                    "campaign_name": "Old Camp",
                    "adset_name": f"Dead T10 #{i}",
                    "status": "PAUSED",
                    "optimization_goal": "PAGE_LIKES",
                    "targeting": {"geo_summary": "Phan Thiet +40km"},
                    "delivery_regions": [],
                    "delivery_demographics": [],
                }
            analytics = {
                "account_id": "act_1",
                "scope_mode": "ALL",
                "currency": "USD",
                "date_preset": "last_7d",
                "summary": {"spend": 10.0, "messages": 4, "cost_per_message": 2.5},
                "purpose_breakdown": [],
                "region_breakdown": [],
                "age_gender_breakdown": [],
                "adset_targets": adset_targets,
                "ads": [],
                "alerts": [],
            }
            md = cockpit_service.build_ai_connect_markdown(
                analytics,
                base_url="http://192.168.1.88:8897",
                lan_url="http://192.168.1.88:8897",
                operator_key=k1,
                watchdog_doc={"last_checked_at": "2026-12-18T00:33:42+00:00", "status": "ALERT", "summary": {"spend_today": 3.12, "messages_today": 1, "inbox_sla_10m": 1}, "alerts": [{"severity": "HIGH", "title": "Chờ rep", "detail": "Lê Xuyên"}]},
                routing_overview={"project_count": 3, "routed_pages_count": 6, "sync_batch_size": 15, "projects": [{"project_id": "khai-hoan-skincare", "model": "SPA_MESSAGING", "page_count": 2, "page_ids": ["492651163923601"], "pixel_ids": ["974565651362402"]}]},
            )
            self.assertIn("CHÌA KHÓA KẾT NỐI NHANH", md)
            self.assertIn(k1, md)
            self.assertIn("http://192.168.1.88:8897", md)
            self.assertIn("TRẠNG THÁI LIVE: WATCHDOG SLA", md)
            self.assertIn("Lê Xuyên", md)
            self.assertIn("Active Group", md)
            self.assertNotIn("Dead T10 #1", md)
            self.assertIn("Đã ẩn `6` nhóm cũ", md)


if __name__ == "__main__":
    unittest.main()
