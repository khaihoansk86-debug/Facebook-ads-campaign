# Launcher guide

> Máy server chạy 24/7 dùng quy trình tại [server-deployment.md](server-deployment.md). Luôn chạy preflight trước; Scheduled Task dưới đây chỉ là phương án cho máy phát triển có người đăng nhập.

Khi pilot Windows Service đã cài thành công, `KhaiHoanAdsMcpTunnel` là đường chính. Scheduled Task `KhaiHoanAds-MCP-Tunnel` chỉ còn làm fallback tạm thời và sẽ không khởi động trùng khi thấy `tunnel-client` của service đang chạy.

## Đường vận hành chuẩn

Vận hành hằng ngày chỉ cần:

- `run_web_lan.bat`: mở Planner web trên LAN khi chưa có web server chạy nền.
- Scheduled Task `KhaiHoanAds-MCP-Tunnel`: giữ OpenAI tunnel-client luôn sẵn sàng sau khi đăng nhập Windows; không cần mở terminal. Task dùng `wscript.exe` để chạy ẩn và script bên dưới tự tránh khởi động trùng.

Các launcher kỹ thuật sau không phải thứ nhân viên cần bấm mỗi ngày:

- `run_mcp_server.bat`: MCP stdio; chỉ được tunnel-client gọi, không ghi chữ ra stdout.
- `start_chatgpt_mcp.bat`: chỉ dùng khi chẩn đoán hoặc cài đặt ban đầu để kiểm tra MCP rồi khởi động tunnel-client thủ công.
- `scripts/start_tunnel.ps1`: chỉ dùng khi chẩn đoán tunnel trực tiếp.
- `scripts/install_mcp_autostart.ps1`: chạy một lần để cài hoặc cập nhật Scheduled Task.

Nếu MCP đã kết nối, không chạy thêm `start_chatgpt_mcp.bat`; script có chống trùng nhưng việc mở thêm launcher chỉ làm người vận hành khó phân biệt trạng thái.

## Công cụ phát triển

- `build_exe.ps1`: build bản GUI đóng gói.
- `npm.cmd run test:e2e`: chạy kiểm thử trình duyệt.
- `python mcp_server.py --self-test`: kiểm tra MCP stdio và số tool.

## Launcher legacy

Các lệnh trùng hoặc đường LAN/no-auth cũ được gom vào `scripts/legacy/`. Chúng không được dùng làm đường kết nối ChatGPT mới; giữ lại để không phá thói quen vận hành và để rollback có kiểm soát:

`run_tool.*`, `run_web.bat`, `run_all_lan.bat`, `run_mcp_lan.bat`, `open_planner_audit.bat`, các wrapper firewall/Gemini và `cai_dat_mcp_tu_bat.bat`.

Không xóa `.env`, `.web_state` hoặc dữ liệu runtime khi dọn launcher.
