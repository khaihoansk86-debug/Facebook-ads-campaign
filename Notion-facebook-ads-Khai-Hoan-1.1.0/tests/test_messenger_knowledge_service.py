import json
import tempfile
import unittest
from pathlib import Path

from ads_core import messenger_attribution_service, messenger_knowledge_service, meta_service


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


class MessengerKnowledgeServiceTests(unittest.TestCase):
    def test_synthesize_knowledge_reads_creative_video_and_powers_webhook_reply(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj_path = root / "projects.json"
            store_path = root / "inbox.json"
            scripts_path = root / "scripts.json"
            kb_dir = root / "project_knowledge"
            kb_idx = root / "kb_index.json"
            audits_path = root / "page_audits.json"
            act_path = root / "activity.json"

            proj_path.write_text(
                json.dumps(
                    {
                        "projects": [
                            {
                                "project_id": "khai-hoan-skincare",
                                "name": "Khải Hoàn Skincare (Spa)",
                                "model": "SPA_MESSAGING",
                                "page_ids": ["492651163923601"],
                                "pixel_ids": [],
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            store_path.write_text(
                json.dumps(
                    {
                        "last_synced_at": "2026-12-14T08:00:00+00:00",
                        "conversations": {
                            "t_win_1": {
                                "conv_id": "t_win_1",
                                "page_id": "492651163923601",
                                "page_turns": 2,
                                "quality_stage": "BOOKED_OR_PHONE",
                                "updated_time": "2026-12-13T10:00:00+00:00",
                                "messages": [
                                    {"sender_role": "customer", "text": "Peel da ben em co bi bong troc do mat khong chi? SDT 0912345678", "created_time": "2026-12-13T09:50:00+00:00"},
                                    {"sender_role": "page", "text": "Da chao chi, ben em lam Peel sinh hoc 550K khong bong mang lon, chi di lam binh thuong a! De ben em giu lich soi da cho chi nha.", "created_time": "2026-12-13T09:55:00+00:00"},
                                ],
                            },
                            "t_spam_ignore": {
                                "conv_id": "t_spam_ignore",
                                "page_id": "492651163923601",
                                "page_turns": 1,
                                "quality_stage": "JUNK",
                                "updated_time": "2026-12-13T11:00:00+00:00",
                                "messages": [
                                    {"sender_role": "customer", "text": "Tuyen ctv ban hang https://spam.example", "created_time": "2026-12-13T11:00:00+00:00"},
                                    {"sender_role": "page", "text": "Khong co nhu cau ban oi", "created_time": "2026-12-13T11:01:00+00:00"},
                                ],
                            },
                        },
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            # Pre-cached video audit with Whisper speech transcript
            audits_path.write_text(
                json.dumps(
                    {
                        "audits": [
                            {
                                "id": "scan_1",
                                "posts": [
                                    {
                                        "post_id": "492651163923601_999",
                                        "video_id": "vid_999",
                                        "caption": "Detox CO2 sach sau bit tac da mun an Phan Thiet",
                                        "video_transcript": "Chi oi neu da bi mun an lau nam lam thu lieu trinh Detox CO2 ben em nhe",
                                        "ocr_text": "DETOX CO2 300K KHONG SUNG",
                                        "storyboard_url": "/api/storyboards/vid_999.jpg",
                                    }
                                ],
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            # 1. Build Project Knowledge .md file (PII must be masked)
            rec = messenger_knowledge_service.synthesize_project_reply_knowledge(
                "khai-hoan-skincare",
                store_path=store_path,
                projects_path=proj_path,
                knowledge_dir=kb_dir,
                index_path=kb_idx,
                activity_store=act_path,
                use_llm=False,
            )
            md_path = Path(rec["markdown_path"])
            self.assertTrue(md_path.is_file())
            md_txt = md_path.read_text(encoding="utf-8")
            self.assertIn("bên em", md_txt)
            self.assertIn("550K", md_txt)
            self.assertNotIn("0912345678", md_txt)
            self.assertNotIn("spam.example", md_txt)

            # 2. Generate Ad Auto-Script reading Ad Creative + Cached Video Transcript + Project Knowledge
            post_calls: list[tuple[str, dict]] = []

            class FakeCreativeClient:
                def with_access_token(self, token):
                    return self

                def get(self, path, **params):
                    if path == "ad_detox_1":
                        return {
                            "id": "ad_detox_1",
                            "name": "[T2] P07 Detox CO2",
                            "creative": {"id": "cr_999", "object_story_id": "492651163923601_999"},
                        }
                    if path == "492651163923601_999":
                        return {
                            "id": "492651163923601_999",
                            "message": "Detox CO2 sach sau bit tac da mun an chi 300K",
                            "attachments": {"data": [{"media_type": "video", "target": {"id": "vid_999"}}]},
                        }
                    if path == "me/accounts":
                        return {"data": [{"id": "492651163923601", "name": "Khai Hoan", "access_token": "PAGE_TOK"}]}
                    return {"data": []}

                def post(self, path, **params):
                    post_calls.append((path, params))
                    return {"recipient_id": params.get("recipient", {}).get("id", "u1"), "message_id": "mid_1"}

            gen = messenger_knowledge_service.generate_ad_welcome_script_from_creative(
                ad_id="ad_detox_1",
                config=_cfg(),
                client=FakeCreativeClient(),
                store_path=store_path,
                projects_path=proj_path,
                knowledge_dir=kb_dir,
                index_path=kb_idx,
                scripts_path=scripts_path,
                audits_path=audits_path,
                activity_store=act_path,
                analyze_video=True,
            )
            self.assertTrue(gen["ok"])
            self.assertEqual(gen["project_id"], "khai-hoan-skincare")
            self.assertIn("đọc thoại clip", gen["source_summary"])
            self.assertIn("Detox CO2", gen["script"]["greeting_text"])
            self.assertEqual(len(gen["script"]["quick_replies"]), 3)
            saved_scripts = messenger_attribution_service.list_messenger_scripts(scripts_path=scripts_path)
            self.assertTrue(saved_scripts["ad_rules"]["ad_detox_1"]["auto_reply_enabled"])

            # 3. Incoming customer text question auto-replies using Project Knowledge .md (skips JUNK!)
            wh_msg = {
                "object": "page",
                "entry": [
                    {
                        "id": "492651163923601",
                        "messaging": [
                            {"sender": {"id": "psid_real_q"}, "recipient": {"id": "492651163923601"}, "message": {"text": "Peel da ben minh co bong troc do khong shop?"}},
                            {"sender": {"id": "psid_spammer"}, "recipient": {"id": "492651163923601"}, "message": {"text": "Tuyen ctv kiem tien online https://scam.example"}},
                        ],
                    }
                ],
            }
            ar = messenger_attribution_service.dispatch_webhook_auto_replies(
                wh_msg,
                config=_cfg(),
                client=FakeCreativeClient(),
                scripts_path=scripts_path,
                knowledge_dir=kb_dir,
                knowledge_index_path=kb_idx,
                projects_path=proj_path,
                activity_store=act_path,
            )
            self.assertEqual(ar["sent_count"], 1)
            self.assertEqual(ar["sent"][0]["psid"], "psid_real_q")
            self.assertIn("Peel sinh hoc 550K", post_calls[0][1]["message"]["text"])

    def test_noise_filter_extracts_winning_dialogues_and_closing_stages(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj_path = root / "projects.json"
            store_path = root / "inbox.json"
            kb_dir = root / "project_knowledge"
            kb_idx = root / "kb_index.json"
            act_path = root / "activity.json"

            proj_path.write_text(
                json.dumps(
                    {
                        "projects": [
                            {
                                "project_id": "khai-hoan-skincare",
                                "name": "Khải Hoàn Skincare",
                                "model": "SPA_MESSAGING",
                                "page_ids": ["pg_1"],
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            store_path.write_text(
                json.dumps(
                    {
                        "conversations": {
                            "c_booked": {
                                "conv_id": "c_booked",
                                "page_id": "pg_1",
                                "page_turns": 4,
                                "quality_stage": "BOOKED_OR_PHONE",
                                "updated_time": "2026-12-15T10:00:00+00:00",
                                "messages": [
                                    {"sender_role": "customer", "text": "Giá meso bao nhiêu ạ", "created_time": "2026-12-15T09:00:00+00:00"},
                                    {"sender_role": "page", "text": "Hãy gọi ngay để được phục vụ nhanh hơn.", "created_time": "2026-12-15T09:00:05+00:00"},
                                    {"sender_role": "page", "text": "Dạ bên em meso 3.5tr 1 lần lẻ nha em", "created_time": "2026-12-15T09:02:00+00:00"},
                                    {"sender_role": "customer", "text": "Tầm 2h chiều mai em ghé được không chị?", "created_time": "2026-12-15T09:04:00+00:00"},
                                    {"sender_role": "page", "text": "Uh c hẹn e ghé 2h chiều nha", "created_time": "2026-12-15T09:05:00+00:00"},
                                ],
                            }
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            rec = messenger_knowledge_service.synthesize_project_reply_knowledge(
                "khai-hoan-skincare",
                store_path=store_path,
                projects_path=proj_path,
                knowledge_dir=kb_dir,
                index_path=kb_idx,
                activity_store=act_path,
                use_llm=False,
            )
            md_txt = Path(rec["markdown_path"]).read_text(encoding="utf-8")
            self.assertNotIn("Hãy gọi ngay để được phục vụ nhanh hơn", md_txt)
            self.assertIn("Dạ bên em meso 3.5tr 1 lần lẻ nha em", md_txt)
            self.assertIn("Mạch hội thoại thực tế đã Chốt lịch", md_txt)
            self.assertNotEqual(
                (rec["topic_faq"].get("booking_address") or {}).get("winning_reply"),
                "Uh c hẹn e ghé 2h chiều nha",
            )

            # Pronoun mirroring + closing stage advancement
            self.assertEqual(
                messenger_knowledge_service._infer_customer_pronouns([], "Cho em hỏi giá peel với chị"),
                ("chị", "em"),
            )
            stage3, _ = messenger_knowledge_service._detect_closing_stage(
                [{"sender_role": "page", "text": "Dạ bên em peel không bong 550k ạ"}],
                "Peel xong có sưng đỏ không chị?",
            )
            self.assertEqual(stage3, "STAGE_3_BOOKING_PUSH")

            stage4_reply = messenger_knowledge_service.answer_customer_message_from_knowledge(
                "Tầm 2h chiều mai em ghé được không chị?",
                page_id="pg_1",
                history_messages=[
                    {"sender_role": "customer", "text": "Peel giá sao ạ"},
                    {"sender_role": "page", "text": "Dạ bên em peel 550k ạ"},
                ],
                projects_path=proj_path,
                knowledge_dir=kb_dir,
                index_path=kb_idx,
            )
            self.assertIsNotNone(stage4_reply)
            self.assertEqual(stage4_reply["closing_stage"], "STAGE_4_CONFIRM_BOOKING")
            self.assertIn("em", stage4_reply["reply_text"].lower())

    def test_confident_false_and_inventory_date_questions_escalate_cleanly(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj_path = root / "projects.json"
            kb_dir = root / "project_knowledge"
            kb_idx = root / "kb_index.json"
            kb_dir.mkdir(parents=True, exist_ok=True)
            proj_path.write_text(
                json.dumps({"projects": [{"project_id": "khai-hoan-skincare", "name": "Skincare", "page_ids": ["pg_1"]}]}),
                encoding="utf-8",
            )
            kb_idx.write_text(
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
            (kb_dir / "khai-hoan-skincare.md").write_text("# Khải Hoàn\n- Peel 700k\n", encoding="utf-8")

            with patch.object(
                messenger_knowledge_service,
                "_call_gemini_text",
                return_value='{"reply": "", "confident": false, "stage": "STAGE_3_BOOKING_PUSH"}',
            ):
                ans = messenger_knowledge_service.answer_customer_message_from_knowledge(
                    "Cho mình xin giá sản phẩm này",
                    page_id="pg_1",
                    history_messages=[{"sender_role": "customer", "text": "Cho mình xin giá"}],
                    projects_path=proj_path,
                    knowledge_dir=kb_dir,
                    index_path=kb_idx,
                )
            self.assertIsNone(ans)
            self.assertIn("Date", messenger_attribution_service.detect_specialist_escalation("Này date dài kh bn"))

    def test_multi_project_rule_isolation_and_custom_sales_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj_path = root / "projects.json"
            kb_dir = root / "kb"
            kb_idx = root / "kb_idx.json"
            kb_dir.mkdir(parents=True, exist_ok=True)

            custom_proj = {
                "project_id": "new-dental-sg",
                "name": "Nha Khoa Sài Gòn",
                "model": "SPA_MESSAGING",
                "page_ids": ["pg_dental"],
                "sales_profile": {
                    "address": "123 Lê Lợi, Quận 1",
                    "closing_cta": "ghé chụp phim & khám răng miễn phí",
                    "trust_anchor": "bác sĩ chuyên khoa trực tiếp làm",
                    "booking_noun": "giữ ghế khám",
                },
            }
            derma_proj = {
                "project_id": "khai-hoan-derma",
                "name": "Nhà thuốc / Khải Hoàn Derma",
                "model": "HYBRID",
                "page_ids": ["pg_derma"],
            }
            proj_path.write_text(json.dumps({"projects": [custom_proj, derma_proj]}, ensure_ascii=False), encoding="utf-8")
            kb_idx.write_text(
                json.dumps({"projects": {"new-dental-sg": {"project_id": "new-dental-sg"}, "khai-hoan-derma": {"project_id": "khai-hoan-derma"}}}),
                encoding="utf-8",
            )

            # 1. Custom new-dental-sg must use its own address/CTA and NEVER leak Khải Hoàn Phan Thiết
            dental_pb = messenger_knowledge_service.build_sales_closing_playbook("SPA_MESSAGING", project_obj=custom_proj)
            dental_blob = " ".join(x["script"] for x in dental_pb)
            self.assertIn("123 Lê Lợi, Quận 1", dental_blob)
            self.assertIn("ghé chụp phim & khám răng miễn phí", dental_blob)
            self.assertNotIn("Phan Thiết", dental_blob)
            self.assertNotIn("soi da", dental_blob)

            # 2. HYBRID derma project must NOT leak Spa soi da or 300K/550K skincare bundles
            derma_pb = messenger_knowledge_service.build_sales_closing_playbook("HYBRID", project_obj=derma_proj)
            derma_blob = " ".join(x["script"] for x in derma_pb)
            self.assertIn("giao tận nơi", derma_blob)
            self.assertNotIn("soi da", derma_blob)
            self.assertNotIn("300K", derma_blob)
            self.assertNotIn("Vạn Thủy Tú", derma_blob)

            # 3. Silent follow-up & Stage 4 obey isolated project profile
            nudge_derma = messenger_knowledge_service.craft_silent_followup_message(
                {"page_id": "pg_derma", "project_id": "khai-hoan-derma", "messages": [{"sender_role": "customer", "text": "Thuốc này còn ko shop"}]},
                projects_path=proj_path,
                knowledge_dir=kb_dir,
                index_path=kb_idx,
                use_llm=False,
            )
            self.assertNotIn("soi da", nudge_derma["nudge_text"].lower())

            dental_stage4 = messenger_knowledge_service.answer_customer_message_from_knowledge(
                "Mai 3h chiều chị ghé được không em",
                page_id="pg_dental",
                projects_path=proj_path,
                knowledge_dir=kb_dir,
                index_path=kb_idx,
            )
            self.assertIsNotNone(dental_stage4)
            self.assertIn("123 Lê Lợi, Quận 1", dental_stage4["reply_text"])
            self.assertNotIn("Vạn Thủy Tú", dental_stage4["reply_text"])

    def test_anti_cringe_context_closing_ack_and_model_default(self):
        from ads_core import page_audit_service

        self.assertEqual(page_audit_service._resolve_gemini_model(), "gemini-3.1-flash-lite")
        self.assertTrue(messenger_attribution_service._is_closing_ack_message("Cám ơn shop có gì m đặt lịch sau"))
        self.assertTrue(messenger_attribution_service._is_closing_ack_message("E kb r á"))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj_path = root / "projects.json"
            kb_dir = root / "kb"
            kb_idx = root / "kb_idx.json"
            kb_dir.mkdir(parents=True, exist_ok=True)
            proj_path.write_text(
                json.dumps({"projects": [{"project_id": "khai-hoan-skincare", "name": "Skincare", "model": "SPA_MESSAGING", "page_ids": ["pg_1"]}]}),
                encoding="utf-8",
            )
            kb_idx.write_text(json.dumps({"projects": {"khai-hoan-skincare": {"project_id": "khai-hoan-skincare"}}}), encoding="utf-8")

            # Retail tube question must not suggest "soi da miễn phí"
            nudge_tube = messenger_knowledge_service.craft_silent_followup_message(
                {
                    "page_id": "pg_1",
                    "project_id": "khai-hoan-skincare",
                    "asked_price": True,
                    "messages": [
                        {"sender_role": "customer", "text": "Cho e hỏi bnhiu 1 tuýp ạ", "created_time": "2026-12-26T08:09:51+00:00"},
                        {"sender_role": "page", "text": "dạ 130k ạ", "created_time": "2026-12-26T08:10:38+00:00"},
                    ],
                },
                projects_path=proj_path,
                knowledge_dir=kb_dir,
                index_path=kb_idx,
                use_llm=False,
            )
            self.assertNotIn("soi da", nudge_tube["nudge_text"].lower())

            # Already-invited skin check must not repeat "soi da miễn phí"
            nudge_repeat = messenger_knowledge_service.craft_silent_followup_message(
                {
                    "page_id": "pg_1",
                    "project_id": "khai-hoan-skincare",
                    "asked_price": True,
                    "messages": [
                        {"sender_role": "customer", "text": "Giá lấy nhân mụn bao nhiêu ạ?", "created_time": "2026-12-26T09:23:43+00:00"},
                        {"sender_role": "page", "text": "Dạ 300k đến 550k, bạn ghé tiệm soi da miễn phí nha", "created_time": "2026-12-26T09:26:57+00:00"},
                    ],
                },
                projects_path=proj_path,
                knowledge_dir=kb_dir,
                index_path=kb_idx,
                use_llm=False,
            )
            self.assertNotIn("soi da", nudge_repeat["nudge_text"].lower())


if __name__ == "__main__":
    unittest.main()
