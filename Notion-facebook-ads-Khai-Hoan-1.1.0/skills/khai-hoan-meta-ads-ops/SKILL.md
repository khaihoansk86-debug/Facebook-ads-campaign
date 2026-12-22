---
name: khai-hoan-meta-ads-ops
description: Quy tắc vận hành Meta Ads 2026 tinh gọn cho Khải Hoàn (gộp T1+T2 vùng nhỏ, khóa geo=0, giới hạn API v25.0, vòng lặp tự học 24/24, cảnh báo Inbox SLA và quy tắc tự tỉa gọn Playbook/Skill). Kích hoạt mỗi khi làm việc với Meta Ads, đọc số liệu, tối ưu camp, hoặc nâng cấp Cockpit.
---

# Meta Ads Standard Ops (Compacted 2026-12-13)

> Bản tinh gọn đã loại bỏ phần trùng lặp. Luôn đối chiếu thêm [meta-ads-manager-ui-standard.md](skills/khai-hoan-meta-ads-planning/references/meta-ads-manager-ui-standard.md) khi cần tra nhãn UI chi tiết, và [meta-ui-update-protocol.md](skills/khai-hoan-meta-ads-planning/references/meta-ui-update-protocol.md) khi Meta đổi giao diện.

## 1. Quy tắc Phễu & Target địa phương (Verified)
- **Khóa vùng cứng:** Luôn truyền đủ cả 2 cờ `{"advantage_audience": 0, "individual_setting": {"geo": 0}}` + `geo_locations.location_types: ["home"]` (Awareness giữ `["home"]`, Engagement/Messenger lưu `["frequently_in", "home"]`).
- **Vùng nhỏ `<200k` (Phan Thiết ~162k–190k Nữ 18–45):** **Gộp T1+T2** chạy Video trong `OUTCOME_ENGAGEMENT -> CONVERSATIONS` bật đủ `feed + story + facebook_reels` (1 đồng tiền vừa kéo tin nhắn vừa tự nạp ThruPlay vào tệp ấm, không tách T1 ThruPlay rời).
- **Tầng T3 Chốt ấm (`<10k` người):** Giữ ngân sách `$1.00–$1.20/ngày`, **bắt buộc** loại trừ `Đã nhắn tin 365d`, chỉ dùng bài có ưu đãi/lý do nhắn tin rõ (tránh bài bảng giá khô `0` tin).

## 2. Creative, Tin nhắn tự động & Giới hạn Graph API v25.0
- **Bắt buộc CTA Messenger:** Dùng `object_story_id` + `call_to_action: {"type": "MESSAGE_PAGE"}` trên `adcreatives` khi nạp bài hữu cơ chưa có nút vào `CONVERSATIONS`. App ở `Development Mode` bị Meta chặn gửi reply ra user ngoài app qua API (`meta_code: 10`), dùng nháp Đa luồng để CSKH dán gửi qua Meta Business Suite.
- **Đa luồng & Học văn phong Dự án:** `POST /api/meta/ad-auto-script` & `ads_core/messenger_flow_router.py` định tuyến 6 luồng nghiệp vụ theo từng Dự án (`project_knowledge/<project_id>.md`), tuyệt đối không trộn rule giữa các dự án.
- **Né khóa bài (`DISAPPROVED`):** Tránh ảnh/album Before-After trị mụn quá lộ (như `P47`); bài bị từ chối phải `PAUSED` ngay.
- **Tối ưu & Audience:** Tối ưu video chỉ có `ThruPlay` và `2s`; Custom Audience Video UI có 3 mức (`3s`, `Đã tương tác`, `Tương tác cao`). App chưa Verify BM dính `#2654` khi tạo Custom Audience `ENGAGEMENT` qua API (tạo tay trên `/adsmanager/audiences`).

## 3. Vòng lặp Tự học Kép 24/24, Handover & Chống phình ngữ cảnh
- **Trước khi phân tích/chỉnh Camp:** Đọc `GET /api/ai/playbook`, `GET /api/ai/learning-digest` và `GET /api/meta/ads-skill-knowledge` (`project_knowledge/<project_id>_ads_skill.md` cho Skill phân tích/chỉnh Camp + `project_knowledge/<project_id>.md` cho Giọng văn Dự án).
- **Lịch chạy cố định 1 lần/ngày & thủ công:** Vòng tự học kép tự động chạy mỗi ngày 1 lần tại khung giờ cố định (mặc định `21:00` giờ VN — đổi giờ qua `POST /api/meta/ads-skill-knowledge/schedule`, quét Inbox+Content lúc `09:30`/`20:30` hoặc ép chạy ngay qua `POST /api/meta/ads-skill-knowledge/learn`).
- **Sau khi kết luận:** Chỉ lưu Rule/Checkpoint mới vào `POST /api/ai/playbook`, chạy `POST /api/ai/playbook/compact` (giữ `<=10` Rule active) để `Connect AI (.md)` luôn gọn nhẹ.
- **Bảo trì chính file Skill này:** Khi thêm kinh nghiệm mới đã kiểm chứng, **thay thế/gộp ngay dòng cũ lỗi thời**, giữ file này luôn `<45` dòng; tuyệt đối không chắp vá kéo dài.
