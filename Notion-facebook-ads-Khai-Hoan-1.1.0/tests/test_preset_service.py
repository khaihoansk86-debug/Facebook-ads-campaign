import tempfile
import unittest
from pathlib import Path

from ads_core.planner_catalog import save_planner_bundles
from ads_core.meta_service import _audience_targeting
from ads_core.preset_service import (
    create_audience_preset_from_meta,
    PresetValidationError,
    create_preset,
    delete_preset,
    list_presets,
    update_preset,
)


class PresetServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = Path(self.temp_dir.name) / "planner.json"
        save_planner_bundles({"audiencePresets": [], "placementPresets": [], "budgetPresets": []}, self.path)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_create_and_update_audience(self):
        created = create_preset(
            "audiences",
            {
                "code": "aud_new",
                "name": "Khách mới",
                "summary": "Tệp rộng",
                "notionValues": {"Tuổi min": 18, "Trống": ""},
            },
            self.path,
        )
        self.assertEqual(created["code"], "AUD_NEW")
        self.assertEqual(created["funnelStage"], "unknown")
        self.assertEqual(len(list_presets("audiences", self.path)), 1)

        updated = update_preset(
            "audiences",
            "AUD_NEW",
            {**created, "name": "Khách mới đã sửa", "notionValues": {"Tuổi min": 21}},
            self.path,
        )
        self.assertEqual(updated["name"], "Khách mới đã sửa")
        self.assertEqual(updated["notionValues"]["Tuổi min"], 21)

        deleted = delete_preset("audiences", "AUD_NEW", self.path)
        self.assertEqual(deleted["code"], "AUD_NEW")
        self.assertEqual(list_presets("audiences", self.path), [])

        with self.assertRaisesRegex(PresetValidationError, "Không tìm thấy"):
            delete_preset("audiences", "AUD_NEW", self.path)

    def test_preserves_valid_funnel_stage_and_normalizes_invalid_value(self):
        warm = create_preset(
            "audiences",
            {"code": "AUD_WARM", "name": "Tệp ấm", "funnelStage": "warm", "notionValues": {}},
            self.path,
        )
        invalid = create_preset(
            "audiences",
            {"code": "AUD_OTHER", "name": "Chưa rõ", "funnelStage": "other", "notionValues": {}},
            self.path,
        )
        self.assertEqual(warm["funnelStage"], "warm")
        self.assertEqual(invalid["funnelStage"], "unknown")

    def test_update_preserves_changes_and_normalizes_funnel_stage(self):
        created = create_preset(
            "audiences",
            {"code": "AUD_STAGE", "name": "Tệp tầng", "funnelStage": "warm", "notionValues": {}},
            self.path,
        )
        preserved = update_preset(
            "audiences",
            "AUD_STAGE",
            {"code": "AUD_STAGE", "name": "Đổi tên", "notionValues": {}},
            self.path,
        )
        changed = update_preset(
            "audiences",
            "AUD_STAGE",
            {**preserved, "funnelStage": "hot"},
            self.path,
        )
        invalid = update_preset(
            "audiences",
            "AUD_STAGE",
            {**changed, "funnelStage": "LUNG TUNG"},
            self.path,
        )
        self.assertEqual(created["funnelStage"], "warm")
        self.assertEqual(preserved["funnelStage"], "warm")
        self.assertEqual(changed["funnelStage"], "hot")
        self.assertEqual(invalid["funnelStage"], "unknown")

    def test_rejects_duplicate_and_invalid_kind(self):
        payload = {"code": "AUD_NEW", "name": "Khách mới", "notionValues": {}}
        create_preset("audiences", payload, self.path)
        with self.assertRaises(PresetValidationError):
            create_preset("audiences", payload, self.path)
        with self.assertRaises(PresetValidationError):
            list_presets("unknown", self.path)

    def test_list_marks_custom_path_presets_as_user_created(self):
        create_preset(
            "audiences",
            {"code": "AUD_USER_SOURCE", "name": "Tệp tự tạo", "notionValues": {}},
            self.path,
        )

        listed = list_presets("audiences", self.path)

        self.assertEqual(listed[0]["origin"], "user")
        self.assertEqual(listed[0]["originLabel"], "Người dùng tạo")

    def test_meta_system_audience_is_decorated_and_cannot_be_deleted(self):
        save_planner_bundles(
            {
                "audiencePresets": [
                    {
                        "code": "AUD_ENGAGED_PAGE_365D",
                        "name": "Người tương tác Trang 365 ngày",
                        "notionValues": {},
                    }
                ],
                "placementPresets": [],
                "budgetPresets": [],
            },
            self.path,
        )

        listed = list_presets("audiences", self.path)

        self.assertEqual(listed[0]["origin"], "system")
        self.assertEqual(listed[0]["originLabel"], "Đồng bộ từ Meta")
        with self.assertRaisesRegex(PresetValidationError, "chỉ đọc"):
            update_preset(
                "audiences",
                "AUD_ENGAGED_PAGE_365D",
                {
                    "code": "AUD_ENGAGED_PAGE_365D",
                    "name": "Không được đổi",
                    "notionValues": {},
                },
                self.path,
            )
        with self.assertRaisesRegex(PresetValidationError, "chỉ đọc"):
            delete_preset("audiences", "AUD_ENGAGED_PAGE_365D", self.path)
        self.assertEqual(len(list_presets("audiences", self.path)), 1)

    def test_rejects_audience_handoff_note_over_limit(self):
        with self.assertRaisesRegex(PresetValidationError, "Ghi chú đối tượng"):
            create_preset(
                "audiences",
                {
                    "code": "AUD_NOTE_TOO_LONG",
                    "name": "Bàn giao Ads thủ",
                    "notionValues": {"Ghi chú đối tượng": "x" * 2001},
                },
                self.path,
            )

    def test_accepts_supported_audience_source_and_rejects_unknown_source(self):
        created = create_preset(
            "audiences",
            {
                "code": "AUD_PAGE_SOURCE",
                "name": "Tương tác Trang",
                "notionValues": {
                    "Nguồn đối tượng": "Trang Facebook",
                    "Ghi chú đối tượng": "Người đã nhắn tin trong 365 ngày.",
                },
            },
            self.path,
        )
        self.assertEqual(created["notionValues"]["Nguồn đối tượng"], "Trang Facebook")

        with self.assertRaisesRegex(PresetValidationError, "Nguồn đối tượng"):
            create_preset(
                "audiences",
                {
                    "code": "AUD_UNKNOWN_SOURCE",
                    "name": "Nguồn không hợp lệ",
                    "notionValues": {"Nguồn đối tượng": "Nguồn tự nhập"},
                },
                self.path,
            )

    def test_website_audience_requires_authoritative_meta_pixel_in_strict_mode(self):
        payload = {
            "code": "AUD_WEBSITE_180D",
            "name": "Website 180 ngày",
            "notionValues": {
                "Loại tệp đối tượng": "Đối tượng tùy chỉnh",
                "Vị trí địa lý": "Phan Thiết",
                "Nguồn đối tượng": "Trang web",
                "Ghi chú đối tượng": "Tất cả khách truy cập website trong 180 ngày.",
            },
        }
        with self.assertRaisesRegex(PresetValidationError, "Pixel/Dataset Meta"):
            create_preset("audiences", payload, self.path, strict=True)

        payload["notionValues"]["Pixel/Dataset Meta"] = "123456789:Khải Hoàn Pixel"
        created = create_preset("audiences", payload, self.path, strict=True)
        self.assertEqual(
            created["notionValues"]["Pixel/Dataset Meta"],
            "123456789:Khải Hoàn Pixel",
        )

    def test_rejects_device_handoff_note_over_limit(self):
        with self.assertRaisesRegex(PresetValidationError, "Ghi chú thiết bị"):
            create_preset(
                "placements",
                {
                    "code": "PLC_DEVICE_NOTE_LONG",
                    "name": "Thiết bị có note dài",
                    "notionValues": {"Ghi chú thiết bị": "x" * 1001},
                },
                self.path,
            )

    def test_strict_placement_summary_comes_from_selected_details(self):
        created = create_preset(
            "placements",
            {
                "code": "PLC_SUMMARY_TEST",
                "name": "Tóm tắt vị trí",
                "summary": "Mô tả AI không đáng tin",
                "notionValues": {
                    "Nền tảng quảng cáo": "Facebook",
                    "Thiết bị": "Di động",
                    "Vị trí Facebook": "feed, facebook_reels, search",
                    "Ghi chú thiết bị": "iOS 18",
                },
            },
            self.path,
            strict=True,
        )
        self.assertEqual(
            created["summary"],
            "Facebook · Di động · Bảng feed, Facebook Reels, Kết quả tìm kiếm · iOS 18",
        )

    def test_strict_budget_summary_comes_from_selected_details(self):
        created = create_preset(
            "budgets",
            {
                "code": "BUD_ADSET_DAILY_50",
                "name": "Nhóm quảng cáo 50 mỗi ngày",
                "summary": "Mô tả AI không được dùng",
                "notionValues": {
                    "Cấp ngân sách": "Ad set",
                    "Loại ngân sách": "Daily",
                    "Ngân sách/ngày": 50,
                    "Ngân sách trọn đời": 9999,
                    "Đơn vị tiền tệ": "Theo tiền tệ tài khoản",
                    "Số ngày chạy": 30,
                    "Chiến lược giá thầu": "Mức cao nhất (Highest volume)",
                    "Chia sẻ ngân sách nhóm": "Không bật",
                    "Kiểm soát tần suất": "Lượt tương tác",
                    "Chế độ tần suất": "Cap",
                    "Số lượt hiển thị": 2,
                    "Khoảng ngày tần suất": 7,
                    "Ghi chú ngân sách": "Dùng tiền tệ của TKQC; Ads thủ kiểm tra lịch.",
                },
            },
            self.path,
            strict=True,
        )

        self.assertNotIn("Ngân sách trọn đời", created["notionValues"])
        self.assertEqual(created["notionValues"]["Kiểm soát tần suất"], "Không áp dụng")
        self.assertNotIn("Chế độ tần suất", created["notionValues"])
        self.assertEqual(
            created["summary"],
            "Ngân sách nhóm quảng cáo · Mỗi ngày: 50 · 30 ngày · "
            "Mức cao nhất (Highest volume) · Chia sẻ nhóm: Không bật · "
            "Ghi chú: Dùng tiền tệ của TKQC; Ads thủ kiểm tra lịch.",
        )

    def test_strict_budget_rejects_missing_required_details(self):
        with self.assertRaisesRegex(PresetValidationError, "Cấp ngân sách"):
            create_preset(
                "budgets",
                {
                    "code": "BUD_INCOMPLETE",
                    "name": "Ngân sách thiếu",
                    "notionValues": {
                        "Loại ngân sách": "Daily",
                        "Ngân sách/ngày": 50,
                    },
                },
                self.path,
                strict=True,
            )

    def test_strict_budget_accepts_four_core_decisions_without_currency_or_duration(self):
        created = create_preset(
            "budgets",
            {
                "code": "BUD_MINIMAL_DAILY",
                "name": "Ngân sách ngày tối giản",
                "notionValues": {
                    "Cấp ngân sách": "Ad set",
                    "Loại ngân sách": "Daily",
                    "Ngân sách/ngày": 50,
                    "Chiến lược giá thầu": "Mức cao nhất (Highest volume)",
                },
            },
            self.path,
            strict=True,
        )

        self.assertEqual(created["notionValues"]["Ngân sách/ngày"], 50)
        self.assertNotIn("Đơn vị tiền tệ", created["notionValues"])
        self.assertNotIn("Số ngày chạy", created["notionValues"])

    def test_updating_legacy_budget_without_currency_field_preserves_existing_keys(self):
        legacy = create_preset(
            "budgets",
            {
                "code": "BUD_LEGACY_CURRENCY",
                "name": "Ngân sách cũ",
                "notionValues": {
                    "Cấp ngân sách": "Ad set",
                    "Loại ngân sách": "Daily",
                    "Ngân sách/ngày": 50,
                    "Đơn vị tiền tệ": "Theo tiền tệ tài khoản",
                    "Số ngày chạy": 30,
                    "Chiến lược giá thầu": "Mức cao nhất (Highest volume)",
                    "Ghi chú ngân sách": "Khóa cũ phải còn nguyên.",
                },
            },
            self.path,
        )

        updated = update_preset(
            "budgets",
            legacy["code"],
            {
                "code": legacy["code"],
                "name": "Ngân sách cũ đã sửa tên",
                "notionValues": {
                    "Cấp ngân sách": "Ad set",
                    "Loại ngân sách": "Daily",
                    "Ngân sách/ngày": 60,
                    "Chiến lược giá thầu": "Mức cao nhất (Highest volume)",
                },
            },
            self.path,
            strict=True,
        )

        self.assertEqual(updated["notionValues"]["Đơn vị tiền tệ"], "Theo tiền tệ tài khoản")
        self.assertEqual(updated["notionValues"]["Số ngày chạy"], 30)
        self.assertEqual(updated["notionValues"]["Ghi chú ngân sách"], "Khóa cũ phải còn nguyên.")
        self.assertEqual(updated["notionValues"]["Ngân sách/ngày"], 60)

    def test_budget_list_rebuilds_legacy_summary_from_real_details(self):
        create_preset(
            "budgets",
            {
                "code": "BUD_LEGACY_INCOMPLETE",
                "name": "Ngân sách cũ chưa đủ",
                "summary": "Tóm tắt cũ ghi lụi",
                "notionValues": {"Loại ngân sách": "Lifetime"},
            },
            self.path,
        )

        listed = list_presets("budgets", self.path)[0]
        self.assertNotEqual(listed["summary"], "Tóm tắt cũ ghi lụi")
        self.assertIn("Chưa chọn cấp", listed["summary"])
        self.assertIn("chưa nhập", listed["summary"])
        self.assertNotIn("tiền tệ", listed["summary"])
        self.assertNotIn("Tần suất", listed["summary"])

    def test_meta_audience_is_saved_with_authoritative_id_and_type(self):
        preset = create_audience_preset_from_meta(
            {
                "code": "AUD_MESSAGE_365D",
                "name": "Đã nhắn tin 365 ngày",
                "summary": "Tầng 3",
                "notionValues": {
                    "Loại tệp đối tượng": "Đối tượng tương tự",
                    "Đối tượng tương tự": "999:Không được giữ",
                    "Vị trí địa lý": "Phan Thiết",
                },
            },
            {"id": "12345678901234567", "name": "Meta · Đã nhắn tin 365 ngày"},
            self.path,
        )

        values = preset["notionValues"]
        self.assertEqual(values["Loại tệp đối tượng"], "Đối tượng tùy chỉnh")
        self.assertEqual(
            values["Đối tượng tuỳ chỉnh"],
            "12345678901234567:Meta · Đã nhắn tin 365 ngày",
        )
        self.assertNotIn("Đối tượng tương tự", values)
        self.assertEqual(values["Vị trí địa lý"], "Phan Thiết")
        self.assertEqual(
            _audience_targeting(values)["custom_audiences"],
            [{"id": "12345678901234567"}],
        )


if __name__ == "__main__":
    unittest.main()
