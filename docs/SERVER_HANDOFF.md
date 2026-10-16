# Bàn giao triển khai server — 2026-10-16

Đọc AGENTS.md và quy tắc dự án trước khi thao tác. Ứng dụng chính ở
`Notion-facebook-ads-Khai-Hoan-1.1.0/`, không phải `ads-dashboard/`.

## Phạm vi

- Chạy web/backend nội bộ trên cùng server; chưa triển khai Vercel.
- Planner Facebook và phiếu Notion qua GPT/MCP; Notion không còn hàng chờ trên UI.
- Theo dõi Campaign và số liệu qua MCP; Ads thủ triển khai quảng cáo trong Ads Manager.
- **Chưa có cơ chế tự tạm dừng Campaign mới. Không tuyên bố server đang bảo vệ BM.**

## Trình tự cho Anti

1. Kiểm tra hệ điều hành, quyền chạy service và bản Git. Sao lưu dữ liệu server nếu đã có;
   không reset worktree hoặc ghi đè `.env`/`.web_state` để kéo code.
2. Cài dependency theo README ứng dụng. Cấu hình secret riêng trên server, không qua Git/chat/log.
   Chuyển `.web_state` bằng kênh riêng nếu cần giữ phiếu và liên kết Campaign; không commit dữ liệu đó.
   Token mã hóa trên máy cũ có thể không giải mã được trên server: nhập lại qua cơ chế cấu hình hỗ trợ.
3. Đọc `docs/server-deployment.md` trong ứng dụng, chạy preflight chỉ đọc. Đối chiếu kết quả
   bằng HTTP health và trạng thái service thật: máy local từng có preflight báo cổng trống
   trong khi HTTP 200 và service Running. Không tạo tiến trình trùng chỉ dựa vào thông báo đó.
4. Chỉ cấu hình Windows Service trên Windows. Dùng đường dẫn Python/profile của server,
   không sao chép đường dẫn `C:\Users\Admin` của máy phát triển. Không chạy đồng thời hai
   tunnel local/server dùng cùng profile khi chưa có kế hoạch chuyển giao.
5. Giữ web trong LAN/VPN; không mở cổng 8000 công khai. Chỉnh public base URL để nhân viên
   mở link phiếu từ Notion. Kiểm tra backup, tự khởi động và phục hồi sau reboot có kiểm soát.
6. Kiểm tra `/api/health`, Page, catalog; chạy pytest, MCP self-test và E2E cách ly.
   Xác nhận từ ChatGPT thật gọi được `get_meta_campaign_performance` và `get_meta_ads_analysis`.
   Không dùng test live ghi Meta/Notion khi chưa được xác nhận cụ thể.

## Bằng chứng local gần nhất (không thay thế kiểm thử server)

- 416 tests passed, 26 subtests passed.
- 10 E2E chọn lọc desktop/mobile passed; Notion/Meta trong luồng bàn giao được giả lập.
- MCP self-test: 26 tool; tunnel health/ready và control-plane poll đạt.
- Service local: Running / Automatic. Chưa thử reboot và chưa xác nhận schema từ ChatGPT.

## Nghiệp vụ bảo vệ BM đã thảo luận, CHƯA triển khai

Chủ dự án muốn chỉ áp dụng Campaign mới sau mốc kích hoạt, miễn trừ Campaign cũ;
Campaign mới chưa được admin xác nhận sẽ bị PAUSED. Cần nhiệm vụ triển khai riêng,
quyền admin thực, baseline bền vững, audit, xử lý lỗi và kiểm thử trước khi bật thật.
Không tự bật tính năng này lúc cài server. Campaign cũ và ads mới trong Campaign cũ
nằm ngoài phạm vi bảo vệ đã yêu cầu. Không cam kết ngăn chi tiêu trước lần quét.
