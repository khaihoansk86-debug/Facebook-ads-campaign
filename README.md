# Facebook Ads Khải Hoàn

Tài liệu này là điểm bắt đầu chính thức để con người và AI agent hiểu toàn bộ workspace. Dự án là một công cụ nội bộ giúp đội Content và IT/Ads Operator biến nhiều bài viết có sẵn trên Facebook Page thành một kế hoạch quảng cáo có cấu trúc, duyệt kế hoạch và tạo Campaign → Ad set → Ad trên Meta bằng API.

> Trạng thái tài liệu: cập nhật ngày 04/08/2026 theo code hiện có. Công cụ đang trong giai đoạn vận hành nội bộ và hoàn thiện dần luồng Meta API. Không xem đây là hệ thống SaaS công khai.

## 1. Bài toán dự án giải quyết

Giao diện Ads Manager đi theo ba cấp và có nhiều lựa chọn kỹ thuật. Khi cần xử lý hàng chục hoặc hàng trăm bài, nhân viên Content khó thao tác nhanh và dễ tạo sai cấu trúc. Công cụ này gom nghiệp vụ thành một luồng dễ giao việc:

1. Chọn nguồn nội dung: tìm bài Page theo khoảng ngày/dán link Facebook, hoặc để GPT đọc một folder/view Notion rồi gửi từng bài vào Planner.
2. Xem nhanh creative: hình đại diện, nội dung và loại media.
3. Chọn một hoặc nhiều link rồi áp dụng cùng một “flow” quảng cáo.
4. Chọn mục tiêu, vị trí chuyển đổi, mục tiêu hiệu quả, tệp đối tượng, ngân sách, lịch và vị trí quảng cáo.
5. Dùng chiến dịch Meta có sẵn phù hợp hoặc tạo chiến dịch mới.
6. Gửi một snapshot bất biến để người duyệt kiểm tra cây Campaign → Ad set → Ads.
7. Chỉ sau khi duyệt, backend mới tạo tài sản Meta và luôn tạo ở trạng thái `PAUSED`.
8. Người thật kiểm tra lần cuối trong Ads Manager, sửa quảng cáo lỗi và chủ động bật chạy.

Giá trị chính không chỉ là “đăng quảng cáo nhanh”, mà là chuẩn hóa quyết định, gom đúng các ads cùng cấu hình vào cùng nhóm, tiết kiệm đặt tên, trình bày tất cả cấu hình (Pixel, Nguồn video, Tệp đối tượng) bằng **ngôn ngữ tự nhiên con người** và giữ con người ở bước kiểm soát rủi ro.

## 2. Người dùng và vai trò

| Vai trò | Trách nhiệm | Quyền chính |
|---|---|---|
| Content Marketing | Chuẩn bị bài, chọn link, cấu hình flow, gửi duyệt | Đọc catalog/preview, tạo kế hoạch và preset cục bộ |
| IT/Ads Operator | Kiểm tra cấu trúc, ngân sách, đối tượng, vị trí và lỗi Meta | Duyệt/từ chối trong phiên nội bộ, tạo tài sản Meta `PAUSED`, quét lỗi phân phối |
| Quản lý Marketing | Quyết định chiến lược phễu, ngân sách, quy tắc đặt tên và tiêu chuẩn duyệt | Xem kế hoạch và kết quả; phê chuẩn quy trình nghiệp vụ |
| Máy backend văn phòng | Giữ token và gọi Meta/Notion/Supabase | Là nơi duy nhất được giữ bí mật và thực hiện API ghi |

## 3. Nghiệp vụ phễu hiện tại

Định hướng mặc định cho Khải Hoàn:

| Tầng | Đối tượng | Mục tiêu thường dùng | Quy tắc loại trừ |
|---|---|---|---|
| Tầng 1 — lạnh | Người ở Phan Thiết, chủ yếu nữ; chưa tương tác | Video ưu tiên ThruPlay; ảnh/nội dung ưu tiên tương tác hoặc nhận biết | Loại tệp ấm và nóng để giảm chồng lấn |
| Tầng 2 — ấm | Người đã tương tác Page/bài viết hoặc đã thích bài | Chủ yếu tin nhắn | Loại người đã thuộc tầng chốt/remarketing |
| Tầng 3A — cân nhắc | Người đã nhắn tin nhưng còn phân vân | Tin nhắn/chốt tư vấn | Tách khỏi khách cũ khi cần thông điệp khác |
| Tầng 3B — khách cũ | Khách đã sử dụng dịch vụ | Remarketing, chăm sóc, upsell | Không trộn mặc định với người mới nhắn |

Không dùng một tệp gộp “đã tương tác + đã nhắn tin” làm tệp sản xuất mặc định vì sẽ khó đo lường và dễ chồng lấn giữa các tầng.

## 4. Kiến trúc workspace

```text
facebook ads khaihoan/
├─ README.md                         # Điểm vào tổng thể (tệp này)
├─ AGENTS.md                         # Quy tắc bắt buộc cho AI agent
├─ docs/
│  ├─ DEVELOPMENT_GUIDE.md           # Hướng dẫn phát triển và kiểm thử
│  ├─ PROJECT_FEATURE_NOTE.md        # Bảng thuyết minh dự án/tính năng
│  └─ meta-adset-copy-scheduling.md  # Ghi chú giới hạn Meta khi sao chép ad set
├─ Notion-facebook-ads-Khai-Hoan-1.1.0/
│  ├─ web_app.py                     # HTTP server và API Dispatcher
│  ├─ web_ui/                        # Frontend SPA HTML/CSS/JavaScript
│  ├─ ads_core/                      # Nghiệp vụ Planner, review, Meta API, preset
│  ├─ ai_core/                       # Backend Gemini tương thích; không còn Copilot trong frontend
│  ├─ config/planner_bundles.json    # Catalog nghiệp vụ tĩnh
│  ├─ .web_state/                    # Dữ liệu runtime (reviews, bundle người dùng, ledger, cache)
│  ├─ tests/                         # Unit/API/UI-contract và Playwright
│  ├─ scripts/                       # Các kịch bản tiện ích và test regression
│  ├─ gui_app.py                     # GUI Windows cũ/đường dự phòng
│  └─ bulk_ads_tool.py               # Notion và CSV tương thích hệ thống cũ
└─ ads-dashboard/                    # Dashboard Next.js/Supabase tách biệt
```

Workspace có hai sản phẩm:

- `Notion-facebook-ads-Khai-Hoan-1.1.0/` là ứng dụng vận hành chính. Planner web, Meta API và ChatGPT/Codex qua MCP là đường vận hành chính. Gemini chỉ còn là backend tương thích; Copilot nội tuyến đã được bỏ khỏi frontend. GUI/Notion/CSV vẫn là đường dự phòng.
- `ads-dashboard/` là dashboard theo dõi dùng Next.js và Supabase. Nó không sở hữu logic Planner và không được chứa token Meta.

## 5. Các module quan trọng

| Module | Trách nhiệm |
|---|---|
| `web_app.py` | Route HTTP Dispatcher, phục vụ static UI, session người duyệt, CSRF token |
| `ads_core/planner_service.py` | Chuẩn hóa/validate payload, gom flow, dựng preview kế hoạch |
| `ads_core/planner_catalog.py` | Đọc catalog tĩnh và hợp nhất bundle người dùng từ `.web_state/` |
| `ads_core/creative_preview_service.py` | Lấy và cache nội dung/thumbnail/type của bài Facebook |
| `ads_core/preset_service.py` | CRUD preset đối tượng, ngân sách và vị trí; kết nối tệp Meta vào preset Planner |
| `ads_core/review_service.py` | Snapshot, trạng thái duyệt, publish và ledger chống tạo trùng |
| `ads_core/meta_service.py` | Meta Graph API: Page post, campaign, audience, preview và tạo tài sản quảng cáo |
| `ads_core/meta_delivery_service.py` | Quét ads, phân loại lỗi/chờ duyệt/tạm dừng và tạo link xử lý trong Ads Manager |
| `ads_core/meta_audience_workflow.py` | Điều phối validate preset → tạo Custom Audience Meta → lưu ID thật vào Planner |
| `ads_core/meta_publish_workflow.py` | Cổng publish review duy nhất, khóa chế độ `PAUSED` và giữ nguyên chế độ khi retry partial |
| `ads_core/chatgpt_package_service.py` | Đóng gói creative/media và metadata vận chuyển cho ChatGPT Web |
| `ai_core/ai_client.py` | Kết nối Gemini API, phân tích hình ảnh/media creative, tính toán Token & chi phí |
| `ai_core/orchestrator.py` | Định hướng System Prompt và phân giải Intent lệnh người dùng |
| `ai_core/ai_creative_service.py` | Đóng gói logic phân tích hình ảnh AI cho danh sách bài viết |
| `ai_core/ai_ledger_service.py` | Quản lý sổ cái chi phí AI tích lũy tại `.web_state/ai_usage_ledger.json` |
| `web_ui/app.js` | Trạng thái Planner SPA, preview creative, phiếu bàn giao và live context cho GPT/MCP |

## 6. Luồng dữ liệu chính

```text
Facebook Page links / Page posts     Folder/view nội dung Notion
             │                                  │
             ▼                                  ▼
 Creative preview qua backend       Link nguồn + tầng + phạm vi bàn giao
             └──────────────┬───────────────────┘
                            ▼
              Content cấu hình một flow
                  │
                  ▼
 planner_service validate và dựng cây kế hoạch
                  │
                  ▼
 review_service lưu snapshot bàn giao
                  │
                  ▼
 Ads thủ đọc phiếu, chủ động dựng/sửa trong Ads Manager
```

Một flow có thể áp dụng cho nhiều link. Các link cùng mục tiêu, campaign đích, đối tượng, vị trí chuyển đổi, mục tiêu hiệu quả, ngân sách/lịch và placement có thể nằm chung một ad set. Tool không ép mỗi ad thành một ad set riêng.

Planner web chỉ nhập **Bài Facebook** đã đăng và vẫn giữ nút lấy bài từ Page. Với nội dung Notion đã tổ chức theo tầng, GPT dùng Notion connector đọc folder/database/view, đưa link từng bài vào `content_refs`, preview rồi tạo thẳng phiếu **Mới giao** sau khi người dùng đồng ý. Tool không gọi Meta creative resolver cho URL Notion và không đặt chúng vào hàng chờ Planner.

## 7. Phiếu bàn giao và dữ liệu publish cũ

Luồng giao diện hiện tại kết thúc ở phiếu bàn giao cho Ads thủ. Backend vẫn giữ các trạng thái review/publish và ledger cũ để đọc dữ liệu lịch sử, nhưng MCP không quảng bá tool publish và frontend không dùng chúng làm luồng vận hành chính.

- Snapshot bàn giao không thay đổi theo bản nháp trên trình duyệt sau khi gửi.
- Từ cây duyệt có thể loại một bài để mở bản chỉnh sửa mới trong Planner; snapshot cũ vẫn được giữ làm lịch sử. Với kế hoạch `META_PARTIAL`, chỉ bài lỗi chưa tạo mới có thao tác này, không xóa ads đã tạo trên Meta.
- Có thể xóa toàn bộ một snapshot khỏi lịch sử nội bộ sau bước xác nhận. Thao tác này không xóa Campaign, Ad set, Ads hay bất kỳ tài sản nào trên Meta và bị khóa khi kế hoạch đang `PUBLISHING`.
- Endpoint publish tương thích cũ chỉ chấp nhận kế hoạch đã duyệt và vẫn nằm sau phiên web + CSRF.
- Ledger lưu ID ngay sau từng bước thành công; khi retry sẽ bỏ qua phần đã tạo.
- Một ad lỗi không làm mất các ad độc lập đã tạo thành công (`META_PARTIAL`). Lỗi compiler hoặc Meta được gắn ngay dưới đúng nhóm quảng cáo trong cây duyệt, kèm việc Ads thủ cần làm và link mở Campaign/Ad set đã tạo trên Meta.

## 8. Các API chính

Đây là bản đồ định hướng, không thay thế code trong `web_app.py`:

| Nhóm | Endpoint tiêu biểu | Mục đích |
|---|---|---|
| Hệ thống | `GET /api/health`, `GET /api/config/status` | Kiểm tra server và trạng thái cấu hình không lộ secret |
| Planner | `GET /api/planner/catalog`, `POST /api/planner/preview` | Catalog và preview đã validate |
| Bài viết | `GET /api/meta/page-posts`, `POST /api/meta/creative-previews` | Tìm bài theo ngày và hiển thị creative |
| API tương thích | `POST /api/ai-chat`, `POST /api/ai/analyze-creative`, `/api/chatgpt/*`, `/api/knowledge/*` | Giữ tương thích dữ liệu/tích hợp cũ; không hiển thị thành luồng chính trên frontend |
| Meta đọc | `GET /api/meta/status`, `/campaigns`, `/audiences`, `/pixels` | Kiểm tra kết nối và tải campaign, tệp, Pixel/Dataset có thể chọn |
| Preset | `GET/POST /api/presets/{kind}`, `PUT /api/presets/{kind}/{code}` | Quản lý preset Planner |
| Review | `POST /api/reviews`, `GET/DELETE /api/reviews/{id}` | Gửi, đọc hoặc xóa snapshot khỏi lịch sử nội bộ; DELETE không tác động Meta |
| Phiên duyệt nội bộ | `GET /api/auth/me`, `DELETE /api/auth/session` | Tự cấp/đọc/xóa cookie ký số và CSRF; không có form tên/khóa |
| Quyết định | `POST /api/reviews/{id}/approve|reject|publish` | Duyệt, từ chối và publish |
| Meta ghi | `POST /api/meta/audiences/create`, `POST /api/reviews/{id}/publish` | Tạo tệp hoặc publish đúng snapshot đã duyệt; yêu cầu phiên người duyệt và CSRF |
| Chẩn đoán | `GET /api/meta/delivery-issues` | Nội bộ được đọc ads lỗi/chờ duyệt/tạm dừng không cần phiên người duyệt; endpoint không tự sửa hoặc xóa |
| Dự phòng | `/api/planner/drafts`, `/api/export`, `/api/export/candidates` | Notion draft và CSV cũ |

Không có endpoint ghi Meta trực tiếp từ payload mới của trình duyệt. Tài sản Campaign → Ad set → Ad chỉ được tạo từ snapshot review đã `APPROVED` và luôn ở trạng thái `PAUSED`. Prompt AI chuẩn nằm trong source; runtime không cung cấp API sửa prompt hoặc đặt lại sổ chi phí.

## 9. Tính năng hiện có

- Lấy bài Page theo khoảng ngày và nhập tất cả vào Planner.
- Planner web nhập bài Facebook; nguồn Notion do GPT đọc, phân tích và gửi thẳng thành phiếu bàn giao qua MCP, vẫn giữ link từng bài và link nguồn cha để Ads thủ đối chiếu.
- ChatGPT/Codex qua MCP đọc ngữ cảnh Planner, creative, catalog, phễu và kiến thức đã duyệt để đề xuất hoặc lập phiếu giao việc.
- Backend Gemini vẫn còn để tương thích với API cũ và phân tích creative khi được gọi từ tích hợp cũ; frontend không còn khung Copilot Gemini.
- MCP Planner dùng chung service và `.web_state` với web; cung cấp 26 tool để đọc dữ liệu, quản lý preset, dry-run, gửi phiếu, gắn Campaign ID theo flow, đọc hiệu quả Campaign và đồng bộ sổ Campaign. MCP không publish, duyệt, bật hoặc xóa quảng cáo Meta.
- MCP có transport static cho LAN và nền OAuth cho HTTPS/ChatGPT app; bộ skill Meta Ads đã duyệt được phát hành qua MCP với SHA-256 để ChatGPT nhập thành snapshot đồng bộ.
- Dán nhiều link, chọn tất cả/chọn từng bài, xóa link và tự sửa các flow liên quan.
- Preview creative gồm Page, nội dung rút gọn, thumbnail và loại media.
- Một flow áp dụng đồng thời cho nhiều link; duplicate/edit/delete flow.
- Ghi chú chung cấp kế hoạch, ghi chú Content/AI/Ads thủ và trạng thái bàn giao riêng cho từng flow; tất cả đi theo preview và snapshot duyệt nhưng không làm thay đổi cấu hình Meta.
- Live context giúp ChatGPT/Codex thấy tab, bài và flow người dùng đang thao tác qua MCP mà không cần khung Copilot hoặc thanh hướng dẫn riêng trong Planner.
- Tạo campaign mới hoặc reuse campaign Meta cùng ad account, objective và trạng thái hợp lệ.
- Ở Planner, người dùng chọn preset tệp đối tượng, vị trí quảng cáo và ngân sách đã lưu; chi tiết cấu hình nằm ở các tab bundle riêng, Planner chỉ hiện tóm tắt bàn giao và lịch bắt đầu để Ads thủ kiểm tra nhanh.
- Thư viện preset đối tượng, ngân sách, dataset và placement có thể tạo, sửa hoặc xóa có xác nhận. Ba tab preset có tìm kiếm theo tên/mã/mô tả và lọc nhanh theo nguồn **Mẫu chuẩn của tool**, **Đồng bộ từ Meta**, **Người dùng tạo**; bộ lọc chỉ đổi danh sách hiển thị, không đổi dữ liệu hay chi tiết đang mở. Bundle đã lưu luôn mở ở chế độ xem an toàn; người dùng phải bấm **Sửa bundle** mới có thể thay đổi từng thành phần, sau đó chọn **Lưu thay đổi** hoặc **Hủy sửa**. Nút xóa chỉ hiện trong màn hình chi tiết để danh sách dễ quét; mẫu chỉ đọc vẫn không thể sửa/xóa. Placement bắt buộc có thiết bị, nền tảng và vị trí; ghi chú Android/iOS là tùy chọn, để trống nghĩa là không giới hạn riêng hệ điều hành. Ngân sách chỉ hiện ô tiền đúng với loại ngày/trọn đời và luôn hiển thị tiền tệ của tài khoản quảng cáo. Tóm tắt placement/ngân sách luôn được dựng từ thông tin chi tiết, không dùng mô tả AI làm nguồn chuẩn.
- Custom Audience cho Content chọn một nguồn trong hai nhóm `Nguồn của bạn` / `Nguồn trên Meta`, rồi viết note bàn giao bằng ngôn ngữ tự nhiên. Riêng nguồn **Trang web**, Pixel/Dataset bắt buộc lấy trực tiếp từ đúng ad account. Form preset không ghi trực tiếp lên Meta; Ads thủ chủ động tạo/chọn Custom Audience theo brief. Preset cũ đã gắn ID Meta vẫn dùng lại được.
- Cây phiếu bàn giao Campaign → Ad set → Ads.
- Mỗi flow được ghi thành một dòng công việc bền vững; Notion lỗi không làm mất phiếu. Sau khi Ads thủ tạo Campaign, tool chỉ GET Meta để kiểm tra tài khoản, Page, objective, trạng thái và số liệu rồi cập nhật lại Notion.
- Trình biên dịch Meta có phiên bản nằm giữa Planner/AI và lớp ghi Meta: dịch ngôn ngữ tool thành IR, đối chiếu objective, performance goal, optimization goal, billing event, destination và template thật. Review chỉ mở nút duyệt/publish khi compiler đạt; lỗi dịch không phát sinh lệnh ghi Meta.
- Publish an toàn `PAUSED`, ledger chống trùng và báo kết quả từng ad.
- Sau khi publish, mở toàn bộ Ads thành công trong một tab Ads Manager để kiểm tra và bật theo lô.
- Bảng ads cần xử lý: lỗi, chờ duyệt, tạm dừng; ẩn ads đang hoạt động khỏe.

## 10. Lưu ý quan trọng & Ranh giới an toàn

- Công cụ không tự bật, tắt hay xóa quảng cáo thật. Việc thay đổi phân phối cuối cùng do người có quyền thực hiện trong Meta.
- AI Assistant đưa ra đề xuất có cấu trúc và chỉ điền bản nháp; việc lưu preset, gửi duyệt và đăng quảng cáo bắt buộc qua con người.
- Backend HTTP hiện phù hợp localhost/LAN tin cậy. Không public trực tiếp ra Internet khi chưa có lớp xác thực nhân viên, HTTPS và reverse proxy.

## 11. Cài đặt và chạy

Yêu cầu:

- Windows server/văn phòng chạy Python 3.11 trở lên.
- Node.js chỉ cần khi chạy Playwright E2E.
- Meta System User token lâu dài có đúng quyền với ad account và Page.

```powershell
Set-Location 'D:\code facebook ads khaihoan\Notion-facebook-ads-Khai-Hoan-1.1.0'
Copy-Item .env.example .env
pip install -r requirements.txt
```

Điền `.env` trên máy backend. Không dán token vào chat, tài liệu, frontend hoặc git.

Chạy chỉ trên máy hiện tại:

```powershell
.\run_web_lan.bat
```

Chạy trong mạng LAN văn phòng:

```powershell
.\run_web_lan.bat
```

Launcher kiểm tra kết nối Gemini qua HTTPS/443 trước khi khởi động, chỉ dừng backend Khải Hoàn cũ đang chiếm cổng 8000 và mở server bằng tiến trình Windows của người vận hành. Nếu Gemini bị chặn, launcher chỉ cảnh báo và vẫn mở backend để Planner cùng các tính năng Meta tiếp tục hoạt động. Nên bấm trực tiếp file này từ File Explorer; không khởi động backend từ môi trường agent bị giới hạn mạng.

Máy nhân viên truy cập `http://IP-MAY-SERVER:8000`. Windows Firewall phải cho phép TCP 8000 trong profile mạng nội bộ. Khi truy cập ngoài LAN, cần HTTPS và lớp xác thực; không mở thẳng port này ra Internet.

## 12. Biến môi trường quan trọng

| Biến | Ý nghĩa | Nơi được phép |
|---|---|---|
| `META_ACCESS_TOKEN` | System User token gọi Marketing API | Chỉ trong backend `.env` |
| `META_AD_ACCOUNT_ID` | Tài khoản quảng cáo dạng `act_...` | Backend |
| `META_PAGE_ID` | Page chứa bài viết có sẵn | Backend |
| `META_PAGE_ACCESS_TOKEN` | Token đọc bài/media của Page khi Page nằm ngoài BM quảng cáo; không dùng để ghi quảng cáo | Chỉ trong backend `.env` |
| `META_API_VERSION` | Phiên bản Graph API | Backend |
| `META_TEST_MODE` | Chế độ bảo vệ/test của tích hợp Meta | Backend |
| `META_ADSET_TEMPLATE_MAP` | Ánh xạ bundle Planner → ad set mẫu đã kiểm chứng | Backend |
| `PLANNER_INTERNAL_REVIEWER_NAME` | Tên hiển thị trong lịch sử duyệt nội bộ | Backend; mặc định `Người duyệt nội bộ` |
| `PLANNER_SESSION_SECRET` | Ký cookie phiên duyệt nội bộ | Backend; nên là chuỗi ngẫu nhiên dài |
| `OPENAI_API_KEY` | Dành cho AI creative trong tương lai | Backend; hiện chưa bắt buộc |
| `NOTION_*`, `SUPABASE_*`, `TELEGRAM_*` | Tích hợp cũ/dự phòng | Backend hoặc desktop theo cấu hình |

Đọc `.env.example` trong ứng dụng để có danh sách đầy đủ. Không đưa giá trị thật vào tài liệu.

## 13. Bảo mật và quy tắc bất biến

- Secret chỉ ở backend `.env`; không log, screenshot, commit hoặc trả về frontend.
- Phiên người duyệt dùng cookie `HttpOnly`, `SameSite=Strict`; thao tác nhạy cảm dùng CSRF token.
- Mọi lệnh ghi Meta phải đi qua quyền người duyệt.
- Campaign, ad set và ad do tool tạo luôn là `PAUSED`.
- Endpoint tạo Custom Audience cũ vẫn yêu cầu approver, CSRF và xác nhận điều khoản; giao diện nghiệp vụ chính không tự gọi endpoint này khi Content tạo note bàn giao.
- Campaign có sẵn phải thuộc ad account đã chọn, cùng objective và ở trạng thái `ACTIVE`/`PAUSED`.
- Không tự động xóa hay kích hoạt tài sản Meta thật.
- Không chạy test live có ghi Meta nếu chưa được chủ dự án xác nhận rõ phạm vi.

## 14. Kiểm thử

Từ thư mục ứng dụng:

```powershell
python -m unittest discover -s tests -p 'test_*.py'
node --check web_ui/app.js
node --check tests/e2e/planner.spec.js
npm install
npm run test:e2e
```

E2E live Meta được khóa bằng biến môi trường và chỉ chạy khi có phê duyệt:

```powershell
$env:LIVE_META_TEST='1'
node node_modules/@playwright/test/cli.js test tests/e2e/planner.live.spec.js --project='máy tính'
```

Luồng ghi chú/bàn giao, MCP live context, runtime bundle overlay, phễu, không tràn ngang và chẩn đoán phân phối đều nằm trong bộ hồi quy. Nghiệp vụ Catalogue đã được loại khỏi phạm vi sản phẩm vì Khải Hoàn không triển khai bán hàng qua Facebook.

## 15. Dữ liệu runtime và xử lý sự cố

- Review, publish ledger và bundle người dùng mặc định nằm trong `.web_state/`; đây là dữ liệu runtime, không chỉnh tay khi server đang chạy.
- `config/planner_bundles.json` là catalog mặc định chỉ đọc. Tạo/sửa/xóa preset được lưu dưới dạng overlay tại `.web_state/planner_user_bundles.json`, nên cập nhật code không ghi đè dữ liệu vận hành.
- Draft Planner chưa gửi duyệt được giữ trong `localStorage` của trình duyệt.
- Nếu đổi `.env` hoặc code backend, phải restart server Python.
- Nếu creative không hiện: kiểm tra Page permission, Page token, link có thuộc Page cấu hình và endpoint `/api/meta/status?verify=true`.
- Nếu máy khác trong LAN không vào được: kiểm tra server bind `0.0.0.0`, IP nội bộ, cùng mạng và Windows Firewall.
- Nếu Meta báo lỗi: giữ nguyên tài sản thành công, đọc lỗi từng ad, sửa cấu hình và retry; ledger sẽ bỏ qua phần đã tạo.
- Sandbox của agent có thể chặn kết nối Graph API với `WinError 10013`; hãy xác nhận lại trên phiên Windows backend bình thường trước khi kết luận token/code hỏng.

## 16. Tài liệu tiếp theo

- [Hướng dẫn phát triển](docs/DEVELOPMENT_GUIDE.md)
- [Bảng giới thiệu dự án và tính năng](docs/PROJECT_FEATURE_NOTE.md)
- [Quy tắc cho AI agent](AGENTS.md)
- [Cấu trúc lịch sử của workspace](PROJECT_STRUCTURE.md)
- [Giới hạn copy/schedule ad set của Meta](docs/meta-adset-copy-scheduling.md)
