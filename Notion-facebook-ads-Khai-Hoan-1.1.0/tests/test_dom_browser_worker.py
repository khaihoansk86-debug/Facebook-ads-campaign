import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from ads_core import dom_browser_worker as dbw
from ads_core import messenger_attribution_service as mas
from ads_core.meta_service import MetaApiError, MetaConfig


class DomBrowserWorkerAndFallbackTests(unittest.TestCase):
    def _cfg(self) -> MetaConfig:
        return MetaConfig(
            access_token="TEST_TOKEN",
            api_version="v25.0",
            ad_account_id="act_123",
            page_id="492651163923601",
            adset_template_map={},
            default_adset_template_id="",
            allow_default_template=False,
            test_mode=False,
        )

    def test_automated_meta_greeting_does_not_mask_needs_reply(self):
        msgs = [
            {
                "id": "m1",
                "sender_role": "page",
                "sender_name": "Page",
                "text": "Chào Huỳnh! Chúng tôi có thể giúp gì cho bạn?",
                "created_time": "2026-12-21T14:31:58+0000",
            },
            {
                "id": "m2",
                "sender_role": "customer",
                "sender_name": "DiệuThu Huỳnh",
                "text": "lấy nhận mụn bn tiền v ạ",
                "created_time": "2026-12-21T14:31:59+0000",
            },
            {
                "id": "m3",
                "sender_role": "page",
                "sender_name": "Page",
                "text": "Xin chào Huỳnh! Bạn có thắc mắc nào cần trao đổi thêm với chúng tôi không?",
                "created_time": "2026-12-21T14:31:59+0000",
            },
        ]
        qual = mas._classify_conversation_quality(msgs, page_id="492651163923601")
        self.assertTrue(qual["needs_reply"])
        self.assertTrue(qual["asked_price"])

    def test_specialist_escalation_catches_order_cancel_and_medicine_usage_burst(self):
        self.assertTrue(
            mas.detect_specialist_escalation("E chưa nhận đc hàng Mà sao trạng thái để đã hủy vậy ạ")
        )
        self.assertTrue(
            mas.detect_specialist_escalation("E nhận được thuốc rồi nha c Sử dụng thế nào thì được vậy c")
        )

    def test_send_messenger_reply_falls_back_to_dom_on_permission_denied(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            store_path = root / "messenger_inbox.json"
            act_path = root / "ai_activity_log.json"
            conv_id = "t_1001"
            mas.upsert_page_conversations(
                store_path,
                "492651163923601",
                {
                    conv_id: {
                        "conv_id": conv_id,
                        "page_id": "492651163923601",
                        "page_name": "Khải Hoàn Skincare",
                        "psid": "999888777",
                        "customer_name": "Mỹ Tiên",
                        "link": "https://www.facebook.com/492651163923601/inbox/1577548535433853/?section=messages",
                        "updated_time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                        "needs_reply": True,
                        "messages": [
                            {"id": "m1", "sender_role": "customer", "text": "Giá sao", "created_time": "2026-12-22T01:00:00+00:00"}
                        ],
                    }
                },
            )

            class FakePageApi:
                def post(self, path, **kwargs):
                    raise MetaApiError(
                        "Cannot message users who are not admins until pages_messaging is reviewed",
                        code=10,
                    )

            with (
                mock.patch.dict(os.environ, {"KH_DOM_REPLY_FALLBACK": "1"}),
                mock.patch.object(mas, "_build_page_client", return_value=FakePageApi()),
                mock.patch.object(
                    dbw,
                    "get_dom_worker_status",
                    return_value={"playwright_installed": True, "profile_initialized": True, "needs_login": False},
                ),
                mock.patch.object(
                    dbw,
                    "send_messenger_reply_via_dom",
                    return_value={"ok": True, "channel": "DOM_BUSINESS_SUITE", "message_id": "dom_12345"},
                ) as mock_dom,
            ):
                res = mas.send_messenger_reply(
                    conv_id,
                    "Dạ gói peel 700k ạ",
                    config=self._cfg(),
                    store_path=store_path,
                    activity_store=act_path,
                )

            self.assertEqual(res["channel"], "DOM_BUSINESS_SUITE")
            self.assertEqual(res["message_id"], "dom_12345")
            self.assertFalse(res["conversation"]["needs_reply"])
            self.assertEqual(res["conversation"]["last_reply_channel"], "DOM_BUSINESS_SUITE")
            mock_dom.assert_called_once()

    def test_dom_worker_status_reads_state_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            prof = root / "profile"
            prof.mkdir()
            (prof / "Cookies").write_text("x", encoding="utf-8")
            st_path = root / "state.json"
            dbw._write_dom_state({"needs_login": False, "sent_count": 4, "last_login_ok_at": "2026-12-22T02:00:00+00:00"}, state_path=st_path)
            st = dbw.get_dom_worker_status(profile_dir=prof, state_path=st_path)
            self.assertTrue(st["ok"])
            self.assertTrue(st["profile_initialized"])
            self.assertFalse(st["needs_login"])
            self.assertEqual(st["sent_count"], 4)


if __name__ == "__main__":
    unittest.main()
