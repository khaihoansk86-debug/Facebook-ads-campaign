# Triển khai MCP ổn định trên Windows Server

Mục tiêu vận hành là giữ đường `ChatGPT → OpenAI Secure MCP Tunnel → mcp_server.py` luôn sẵn sàng mà không cần người dùng đăng nhập Windows hoặc mở terminal. Việc triển khai được chia thành hai pha để không biến lỗi cấu hình hiện tại thành một Windows Service khó chẩn đoán.

## Pha 1 — kiểm tra máy chủ, chưa cài service

Mở PowerShell trong thư mục ứng dụng và chạy:

```powershell
powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File .\scripts\server_preflight.ps1
```

Script này chỉ đọc. Nó không cài service, không khởi động tunnel, không sửa `.env`, không ghi `.web_state` và không in giá trị token/secret. Các nhóm được kiểm tra:

- Windows và quyền Administrator cần cho bước cài service sau này;
- Python 3.11+, `pywin32`, `mcp_server.py --self-test`, tên tool không trùng và đủ các tool nghiệp vụ bắt buộc. Preflight không khóa tổng số tool để tránh lỗi giả khi bộ MCP được mở rộng có kiểm soát;
- `tunnel-client`, profile `khai-hoan-ads` và trạng thái poll OpenAI nếu tunnel đang chạy;
- sự tồn tại của các đường dẫn ứng dụng, `.env`, `.web_state` và quyền ghi theo ACL;
- chỉ trạng thái `CÓ/KHÔNG` của cấu hình Meta và Supabase;
- xung đột cổng 8080/8000;
- kết nối HTTPS ra `api.openai.com` và `graph.facebook.com` bằng request GET không gửi token.

Kết quả dùng ba mức:

- `SẴN SÀNG`: kiểm tra đạt;
- `THIẾU`: phải xử lý trước khi cài service;
- `CẢNH BÁO`: không chặn toàn bộ MCP nhưng một tính năng hoặc bước xác minh chưa đầy đủ.

Exit code là `0` khi không có mục `THIẾU`, và `2` khi còn ít nhất một mục `THIẾU`. Hệ thống giám sát có thể lấy JSON an toàn bằng:

```powershell
powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File .\scripts\server_preflight.ps1 -Json
```

Chỉ khi preflight không còn mục `THIẾU` mới chuyển sang pha 2.

## Pha 2 — Windows Service

Pha này cài service `KhaiHoanAdsMcpTunnel`, tự khởi động trễ cùng Windows, chạy ẩn và tự restart khi tunnel lỗi. Chạy PowerShell bằng **Run as administrator**:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\install_mcp_windows_service.ps1
```

Bộ cài thực hiện theo thứ tự: chạy preflight, lưu bản sao profile và runtime key dưới `C:\ProgramData\KhaiHoanAds\mcp-tunnel-service`, giới hạn ACL cho SYSTEM/Administrators, đăng ký service, cấu hình ba lần restart qua Windows SCM, dừng tunnel theo user đang giữ cổng 8080 rồi khởi động service. Key nằm trong file riêng và không xuất hiện trong command line hoặc output.

Scheduled Task cũ được giữ nguyên trong giai đoạn pilot. Task thấy tiến trình `tunnel-client` của service thì thoát ngay, nên không tạo bản thứ hai. Chỉ gỡ đường cũ sau khi đã kiểm tra plugin ChatGPT thật và thử phục hồi service.

Kiểm tra trạng thái:

```powershell
Get-Service KhaiHoanAdsMcpTunnel
& "$env:LOCALAPPDATA\KhaiHoanAds\tunnel-client\v0.0.10\tunnel-client.exe" health `
  --port 8080 --require-control-plane-poll --json
```

Khôi phục về Scheduled Task nếu pilot có vấn đề:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\uninstall_mcp_windows_service.ps1
```

Script gỡ không xóa thư mục ProgramData hoặc `.web_state`, để dữ liệu và cấu hình còn phục hồi được.

Trước khi cài phải quyết định tài khoản chạy service. Không dùng `LocalSystem` với cấu hình hiện nằm trong hồ sơ người dùng `Admin`, vì `LocalSystem` không thấy User Environment và tunnel profile đó. Cấu hình vận hành khuyến nghị:

1. Tạo tài khoản Windows chuyên dụng cho Khải Hoàn Ads MCP.
2. Đăng nhập hoặc cấu hình profile tunnel `khai-hoan-ads` cho chính tài khoản đó.
3. Lưu `CONTROL_PLANE_API_KEY` ở User scope của tài khoản service hoặc secret file có ACL chỉ tài khoản đó đọc được.
4. Cấp quyền đọc source và quyền đọc/ghi `.web_state`; không cấp rộng hơn.
5. Cài service ở chế độ `Automatic (Delayed Start)`, restart khi thất bại và không hiện cửa sổ terminal.
6. Chạy lại preflight dưới đúng danh tính service, sau đó kiểm chứng bằng một lệnh MCP thật từ ChatGPT.

Không đặt Runtime API key, Meta token, Supabase secret hoặc mật khẩu Windows trong command line của service, source, log hay cuộc trò chuyện.

## Bằng chứng cuối cùng sau triển khai

`healthz`, `readyz` và control-plane poll chỉ chứng minh đường tunnel đang sống. Bằng chứng đầu-cuối bắt buộc là gọi app trong ChatGPT:

```text
Dùng Khải Hoàn Ads Planner, gọi get_planner_catalog và cho tôi biết có bao nhiêu mẫu chiến dịch.
```

Kết quả hiện tại phải trả 5 mẫu chiến dịch. Nếu local health đạt mà lệnh này thất bại, cần kiểm tra liên kết app/tunnel trong ChatGPT thay vì khởi động thêm một tiến trình MCP khác.
