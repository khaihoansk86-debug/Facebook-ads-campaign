# Cơ chế Cập nhật & Đồng bộ Thay đổi Giao diện Meta Ads

## 1. Khi nào cần chạy lại quét UI Meta?
Không cần quét lại mỗi phiên làm việc. AI mặc định đọc [meta-ads-manager-ui-standard.md](meta-ads-manager-ui-standard.md) và [meta-ui-baseline.json](meta-ui-baseline.json). Chỉ chạy lại quét khi gặp một trong 4 dấu hiệu:
1. API trả lỗi `#100` / `#2654` / field mới hoặc bị khai tử (như vụ `adspaymentcycle` hoặc Video Audience gộp 3 mức).
2. Meta đổi nhãn nút tiếng Việt/Anh khiến Extension `content_runner.js` báo `Không tìm thấy nút/mục UI`.
3. Người dùng thấy mục mới trên Ads Manager (như tùy chọn chia sẻ 20% ngân sách ABO, vị trí Threads/Reels overlay) chưa có trong baseline.
4. Định kỳ ~1–2 tháng/lần kiểm tra drift nếu cần.

## 2. Quy trình 3 bước phát hiện & cập nhật thay đổi (Drift Sync)
1. **Chụp mới:**
   - Cách A (Edge đã login sẵn): dùng `Khải Hoàn Ads Companion` → `Quét DOM bước hiện tại` hoặc Edge Debug (`scripts/crawl_ads_manager_ui.py`).
   - Cách B (Browser tool đã đăng nhập): mở `adsmanager.facebook.com`, quét bước thay đổi.
2. **So sánh tự động với `meta-ui-baseline.json`:**
   - Chạy `python scripts/crawl_ads_manager_ui.py --diff` (so sánh `scratch/ads_ui_crawl/ads_manager_ui_map.json` với `references/meta-ui-baseline.json`) để chỉ ra đúng các mục `[ADDED]` / `[REMOVED]`.
3. **Cập nhật 3 chỗ đồng bộ (kèm tỉa gọn chống phình):**
   - Thay thế/gộp nhãn mới vào `meta-ads-manager-ui-standard.md`, `meta-ui-baseline.json`, và bản tóm tắt `khai-hoan-meta-ads-ops/SKILL.md` (**xóa ngay rule cũ hết hiệu lực**, giữ `SKILL.md` dưới 45 dòng).
   - Ghi 1 dòng ngày + nội dung thay đổi vào bảng lịch sử bên dưới (chỉ giữ tối đa 12 dòng gần nhất).
   - Nếu là nhãn tương tác trên trình duyệt (như nút Custom Audience), đồng bộ lại mảng label trong `D:\tool ads\chrome_audience_extension\content_runner.js`.

## 3. Lịch sử thay đổi UI Meta đã ghi nhận (`Changelog`)

| Ngày kiểm chứng | Nguồn / TKQC | Thay đổi quan sát trực tiếp từ Meta | Ảnh hưởng thao tác |
| :--- | :--- | :--- | :--- |
| `2026-12-13` | `act_1074944812208397` / Graph `v25.0` | App Dev Mode chặn tạo Dark Post mới + lỗi `#3`/`1487891` khi gắn `MESSAGE_PAGE` qua API; album Before/After mụn dễ dính `DISAPPROVED` | Đội Content phải gắn sẵn nút `MESSAGE_PAGE` từ Page; tránh ảnh Before/After lộ; Watchdog tự PAUSE bài lỗi |
| `2026-12-09` | `act_1074944812208397` (UI Tiếng Việt) | Video Custom Audience gộp mốc `%` cũ còn 3 mức (`3s`, `Đã tương tác`, `Mức độ tương tác cao`) | Dùng mức 3 thay thế cho tệp xem sâu 75%+; tối ưu chạy video dùng `ThruPlay` |
| `2026-12-09` | `act_1074944812208397` | Đối tượng tách 2 khối: `Kiểm soát đối tượng` (chốt cứng Loại trừ/Vị trí/Tuổi min) vs `Đối tượng Advantage+` (gợi ý) | Nhóm T3 ấm phải bấm `Chuyển sang lựa chọn đối tượng ban đầu` hoặc khóa `advantage_audience=0` |
| `2026-12-09` | `act_1074944812208397` | Vị trí quảng cáo có `Bảng feed Threads`, `Thông báo trên Facebook`, `Facebook reel in-stream/overlay`; ABO có checkbox chia sẻ 20% ngân sách | Kiểm tra `facebook_positions` & `publisher_platforms` khi lên camp thủ công |
| `2026-12-09` | Graph API v25.0 | `adspaymentcycle`, `adtrust_dsl`, `next_bill_date` báo `#100 nonexisting field`; `video_thruplay_watched_actions` và `video_p75_watched_actions` đọc tốt ở `/insights` | Không ảo hóa đọc ngưỡng từ API; lấy ThruPlay & xem 75% qua `/insights` |
