# Cài đặt trên máy khác

## Đường vận hành khuyến nghị

Đội vận hành dùng **Planner web** (`run_web_lan.bat`) để chọn bài, ghi chú
và bàn giao kế hoạch. ChatGPT/Codex kết nối qua MCP nền bằng Scheduled Task
`KhaiHoanAds-MCP-Tunnel`, vì vậy không cần mở thêm cửa sổ terminal. Xem
[`docs/launcher-guide.md`](docs/launcher-guide.md) để cài hoặc chẩn đoán.

Luồng GUI desktop và CSV bên dưới là đường tương thích/khẩn cấp; không phải
đường tạo campaign Meta chính.

1. Giải nén toàn bộ gói phát hành hoặc sao chép thư mục dự án.
2. Nếu dùng bản EXE, mở `NotionFacebookAdsTool.exe`. Nếu dùng mã nguồn web, chạy `run_web_lan.bat` (hoặc `python web_app.py`). GUI desktop cũ được giữ trong `scripts/legacy/run_tool.bat`.
3. Sao chép `.env.example` thành `.env`.
4. Điền `NOTION_TOKEN` và `NOTION_DATA_SOURCE_ID` của database cần dùng.
5. File CSV mẫu mặc định là `sample/facebook_ads_template.csv`.
6. Với desktop GUI, có thể vào `Cấu hình` và bấm `Lưu cấu hình`.

Lưu ý:

- Bản EXE tạo bằng `build_exe.ps1` đã đóng gói assets, catalog và CSV mẫu. Khi chạy từ mã nguồn, không đổi tên hoặc xoá các thư mục `assets`, `config`, `sample` và `web_ui`. Danh sách launcher chuẩn và các launcher legacy nằm trong `docs/launcher-guide.md`.
- Không gửi file `.env` cho người ngoài nếu trong đó có token.
- File xuất sẽ nằm trong thư mục `exports`.
- Với 10 bài chung một nhóm quảng cáo, hãy chọn cùng `Tên chiến dịch`, `Tên nhóm QC` và `Mẫu đối tượng` trong Notion; file CSV sẽ tạo 10 quảng cáo nằm cùng Campaign/Ad Set.
- Link bài dạng `/posts/pfbid...` sẽ được xuất bằng đúng `Permalink` và tool tự xoá creative cũ của dòng mẫu để tránh import nhầm bài.
