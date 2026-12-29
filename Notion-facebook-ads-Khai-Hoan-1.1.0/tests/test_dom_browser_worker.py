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

    def test_dom_worker_url_routing_and_strict_thread_mismatch_abort(self):
        self.assertEqual(
            dbw._build_inbox_url(
                thread_url="https://www.facebook.com/492651163923601/inbox/1586934594495247/?section=messages",
                page_id="492651163923601",
                conv_id="t_1347603236499721",
            ),
            "https://business.facebook.com/latest/inbox/messenger?asset_id=492651163923601",
        )

        class FakeComposer:
            def __init__(self) -> None:
                self.clicks = 0
                self.filled: list[str] = []

            @property
            def last(self):
                return self

            def wait_for(self, **kwargs):
                return None

            def click(self):
                self.clicks += 1

            def fill(self, val: str):
                self.filled.append(val)

        class FakeKeyboard:
            def __init__(self) -> None:
                self.pressed: list[str] = []

            def press(self, key: str):
                self.pressed.append(key)

        class FakePage:
            def __init__(self) -> None:
                self.url = "https://business.facebook.com/latest/inbox/messenger?asset_id=492651163923601"
                self.composer = FakeComposer()
                self.keyboard = FakeKeyboard()

            def goto(self, url: str, **kwargs):
                return None

            def wait_for_timeout(self, ms: int):
                return None

            def locator(self, sel: str):
                return self.composer

        fake_page = FakePage()

        def _run_ctx(fn, **kwargs):
            return fn(fake_page)

        with (
            mock.patch.object(dbw, "run_with_persistent_context", side_effect=_run_ctx),
            mock.patch.object(dbw, "_page_shows_login_form", return_value=False),
            mock.patch.object(dbw, "_active_thread_matches", return_value=False),
            mock.patch.object(dbw, "_select_thread_in_sidebar", return_value=False) as sel_mock,
            mock.patch.object(dbw, "_read_active_pane_headings", return_value=["Lê Cẩm Linh"]),
        ):
            with self.assertRaises(dbw.DomWorkerError) as ctx:
                dbw.send_messenger_reply_via_dom(
                    "Tin nhắn test",
                    page_id="492651163923601",
                    expected_customer_name="Diệu Diệu",
                )
            self.assertEqual(ctx.exception.code, "DOM_THREAD_MISMATCH")
            sel_mock.assert_called_once()
            self.assertEqual(fake_page.composer.clicks, 0)
            self.assertEqual(fake_page.composer.filled, [])
            self.assertEqual(fake_page.keyboard.pressed, [])




class DomAttachCtaTests(unittest.TestCase):
    def test_extract_short_post_id_variants(self):
        self.assertEqual(dbw._extract_short_post_id("492651163923601_122202614312616632"), "122202614312616632")
        self.assertEqual(dbw._extract_short_post_id("https://www.facebook.com/reel/1868125354519613/"), "1868125354519613")
        self.assertEqual(dbw._extract_short_post_id("122202614312616632"), "122202614312616632")
        with self.assertRaises(dbw.DomWorkerError):
            dbw._extract_short_post_id("")

    def test_attach_post_cta_via_dom_updates_cta_and_cleans_draft(self):
        with tempfile.TemporaryDirectory() as td:
            state_path = Path(td) / "dom_state.json"

            class _FakeLoc:
                def __init__(self, text="", *, visible=True, checked=False, count_val=1):
                    self._text = text
                    self._visible = visible
                    self._checked = checked
                    self._count = count_val
                    self.clicked = 0
                    self.filled = []
                    self.pressed = []

                @property
                def first(self):
                    return self

                @property
                def last(self):
                    return self

                def filter(self, **kwargs):
                    return self

                def count(self):
                    return self._count

                def is_visible(self):
                    return self._visible

                def is_checked(self):
                    return self._checked

                def wait_for(self, **kwargs):
                    return None

                def scroll_into_view_if_needed(self):
                    return None

                def click(self, **kwargs):
                    self.clicked += 1

                def check(self):
                    self._checked = True

                def fill(self, val: str):
                    self.filled.append(val)

                def press(self, key: str):
                    self.pressed.append(key)

                def get_by_role(self, role: str, **kwargs):
                    return self

                def inner_text(self):
                    return self._text

            cta_loc = _FakeLoc("Không có nút")
            upd_btn = _FakeLoc("Cập nhật bài viết")
            del_item = _FakeLoc("Xóa")
            msg_opt = _FakeLoc("Gửi tin nhắn")

            class _FakeDialog:
                def __init__(self):
                    self.tb = _FakeLoc()
                    self.row = _FakeLoc("122202614312616632")
                    self.rem = _FakeLoc("Gỡ", visible=False, count_val=0)

                @property
                def first(self):
                    return self

                @property
                def last(self):
                    return self

                def count(self):
                    return 0

                def wait_for(self, **kwargs):
                    return None

                def get_by_role(self, role: str, **kwargs):
                    name = str(kwargs.get("name") or "")
                    if role == "textbox":
                        return self.tb
                    if role == "row":
                        return self.row
                    if role == "checkbox":
                        return _FakeLoc()
                    if "Cập nhật" in name or "Update" in name:
                        return upd_btn
                    if "Gỡ" in name or "Remove" in name:
                        return self.rem
                    return _FakeLoc()

            dlg = _FakeDialog()

            class _FakeMouse:
                def move(self, x, y):
                    return None

                def wheel(self, dx, dy):
                    return None

            class _FakeKeyboard:
                def press(self, key: str):
                    return None

            class _FakePage:
                def __init__(self):
                    self.url = "https://adsmanager.facebook.com/adsmanager/manage/ads/edit/standalone?selected_ad_ids=999"
                    self.mouse = _FakeMouse()
                    self.keyboard = _FakeKeyboard()

                def goto(self, url, **kwargs):
                    return None

                def wait_for_timeout(self, ms):
                    return None

                def wait_for_url(self, pat, **kwargs):
                    return None

                def screenshot(self, **kwargs):
                    return None

                def locator(self, sel):
                    return _FakeLoc(count_val=0)

                def get_by_role(self, role: str, **kwargs):
                    name = str(kwargs.get("name") or "")
                    if role == "dialog":
                        return dlg
                    if role == "switch":
                        return _FakeLoc(checked=False)
                    if role == "combobox" and ("CTA" in name or "cta" in name.lower()):
                        return cta_loc
                    if role == "option" and "Gửi tin nhắn" in name:
                        return msg_opt
                    if role == "menuitem" and ("Xóa" in name or "Delete" in name):
                        return del_item
                    return _FakeLoc()

            fake_page = _FakePage()
            with (
                mock.patch.object(dbw, "run_with_persistent_context", side_effect=lambda fn, **kw: fn(fake_page)),
                mock.patch.object(dbw, "_page_shows_login_form", return_value=False),
            ):
                res = dbw.attach_post_cta_via_dom(
                    "492651163923601_122202614312616632",
                    ad_account_id="act_1074944812208397",
                    adset_id="120252010907800549",
                    state_path=state_path,
                )
            self.assertTrue(res["ok"])
            self.assertEqual(res["short_id"], "122202614312616632")
            self.assertEqual(res["cta_type"], "MESSAGE_PAGE")
            self.assertFalse(res["already_ready"])
            self.assertTrue(res["draft_cleaned"])
            self.assertGreaterEqual(upd_btn.clicked, 1)
            self.assertGreaterEqual(del_item.clicked, 1)
            st = dbw.get_dom_worker_status(state_path=state_path)
            self.assertEqual(st["cta_attached_count"], 1)

    def test_attach_post_cta_via_dom_login_required_fails_fast(self):
        with tempfile.TemporaryDirectory() as td:
            state_path = Path(td) / "dom_state.json"

            class _FakePage:
                url = "https://www.facebook.com/login/"

                def goto(self, url, **kwargs):
                    return None

                def wait_for_timeout(self, ms):
                    return None

                def screenshot(self, **kwargs):
                    return None

            with (
                mock.patch.object(dbw, "run_with_persistent_context", side_effect=lambda fn, **kw: fn(_FakePage())),
                mock.patch.object(dbw, "_page_shows_login_form", return_value=True),
            ):
                with self.assertRaises(dbw.DomWorkerError) as ctx:
                    dbw.attach_post_cta_via_dom(
                        "492651163923601_122202614312616632",
                        ad_account_id="act_1074944812208397",
                        adset_id="120252010907800549",
                        state_path=state_path,
                    )
            self.assertEqual(ctx.exception.code, "DOM_LOGIN_REQUIRED")
            self.assertTrue(ctx.exception.needs_login)


if __name__ == "__main__":
    unittest.main()
