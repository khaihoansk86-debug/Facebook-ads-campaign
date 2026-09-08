# Bộ kiến thức Meta Ads Khải Hoàn

Nguồn kiến thức chuẩn cho ChatGPT/Codex qua MCP và người sử dụng nằm trong kỹ năng:

- [`SKILL.md`](../../Notion-facebook-ads-Khai-Hoan-1.1.0/skills/khai-hoan-meta-ads-planning/SKILL.md)
- [`references/`](../../Notion-facebook-ads-Khai-Hoan-1.1.0/skills/khai-hoan-meta-ads-planning/references/)
- [`assets/`](../../Notion-facebook-ads-Khai-Hoan-1.1.0/skills/khai-hoan-meta-ads-planning/assets/)
- [`meta_ads_business_rules.json`](../../Notion-facebook-ads-Khai-Hoan-1.1.0/config/meta_ads_business_rules.json)

Markdown là nguồn diễn giải cho con người và AI. JSON chứa quy tắc ổn định để backend đưa vào ngữ cảnh. Hình ảnh chỉ minh họa và phải có bản ghi chữ tương ứng.

Nội dung này chỉ đào tạo kiến thức Meta Ads cho người dùng và AI qua MCP. Frontend không còn khung **Kiến thức nhanh** riêng; quy trình kỹ thuật của công cụ như xác thực, lưu trạng thái hay cơ chế xuất bản được giữ trong tài liệu vận hành và không trộn vào nội dung đào tạo Meta.

Mỗi thay đổi nghiệp vụ cần cập nhật phiên bản, ngày duyệt, ví dụ quyết định và tests nạp kiến thức trước khi phát hành cho AI qua MCP.

## Tài liệu ngân sách hiện tại

- [Ngân sách, giá thầu và kiểm soát tần suất](../../Notion-facebook-ads-Khai-Hoan-1.1.0/skills/khai-hoan-meta-ads-planning/references/budget-and-bidding.md)
- [Sơ đồ ngân sách và giá thầu](../../Notion-facebook-ads-Khai-Hoan-1.1.0/skills/khai-hoan-meta-ads-planning/assets/04-budget-and-bidding.png)
- [Sơ đồ kiểm soát tần suất chiến dịch](../../Notion-facebook-ads-Khai-Hoan-1.1.0/skills/khai-hoan-meta-ads-planning/assets/05-campaign-frequency-control.png)
- [Vị trí quảng cáo và thiết bị](../../Notion-facebook-ads-Khai-Hoan-1.1.0/skills/khai-hoan-meta-ads-planning/references/placement-planning.md)
- [Sơ đồ vị trí quảng cáo](../../Notion-facebook-ads-Khai-Hoan-1.1.0/skills/khai-hoan-meta-ads-planning/assets/06-placement-planning.png)
- [Sơ đồ cấu trúc quảng cáo và trạng thái phân phối Meta](../../Notion-facebook-ads-Khai-Hoan-1.1.0/skills/khai-hoan-meta-ads-planning/assets/07-review-delivery-workflow.png)

Kiểm soát tần suất là thiết lập cấp Campaign tách biệt với số tiền ngân sách và chiến lược giá thầu. Tool hiện đưa nội dung này vào ngữ cảnh tư vấn của AI và note bàn giao; chưa tự publish thiết lập tần suất lên Meta.

API tương thích có thể đọc `config/meta_ads_quick_guides.json`; phiên bản file này bắt buộc phải trùng `meta_ads_business_rules.json`. Hình được phục vụ qua backend theo danh sách cho phép, không mở quyền đọc file tùy ý trong source.
