# Bảng giới thiệu dự án và tính năng

Tài liệu này giúp quản lý, nhân viên Content, IT/Ads Operator hoặc người mới hình dung sản phẩm mà không cần đọc code.

## 1. Thuyết minh ngắn

**Facebook Ads Khải Hoàn** là bàn lập kế hoạch và kiểm duyệt quảng cáo nội bộ. Thay vì nhân viên phải tự đi qua ba tầng phức tạp của Ads Manager cho từng bài, họ đưa các bài Facebook có sẵn vào một màn hình, chọn nhiều bài cho cùng một cách chạy, xây dựng các nhánh phễu và gửi toàn bộ cây kế hoạch cho người duyệt. Sau khi duyệt, backend gọi Meta Marketing API để tạo cấu trúc quảng cáo ở trạng thái tạm dừng. Con người vẫn là người kiểm tra và bật chạy cuối cùng.

## 1.1. Triết lý thiết kế: Ngôn ngữ tự nhiên con người & Đơn giản hóa giao tiếp nội bộ

- **Không tạo clone Facebook Ads Manager**: Hệ thống Meta quá phức tạp với nhiều mã ID kỹ thuật khô khan. Tool sinh ra để đơn giản hóa giao tiếp giữa nhân viên Content, Ads Thợ và Quản lý.
- **Tiết kiệm đặt tên & sắp xếp phễu**: Tự động hóa quy chuẩn đặt tên campaign/adset/ad và tự động sắp xếp các bài viết vào từng nhánh phễu/bundle nghiệp vụ.
- **Ngôn ngữ tự nhiên con người (Human-Readable UI)**:
  - Tất cả các trường dữ liệu như Pixel/Dataset, nguồn Video, tệp đối tượng tương tác Page/tin nhắn, vị trí hiển thị... đều được chuyển đổi thành tiếng Việt tự nhiên dễ hiểu (VD: *"Pixel Mua hàng Website Khải Hoàn"*, *"Tệp người đã nhắn tin Page 365 ngày"*).
  - Quản lý và Content nhìn vào kế hoạch là hiểu ngay ý đồ chạy mà không cần phiên dịch thuật ngữ Meta kỹ thuật.

## 2. Bức tranh sản phẩm

| Thành phần | Mô tả dễ hình dung | Giá trị mang lại |
|---|---|---|
| Kho bài Page | Lọc bài theo từ ngày–đến ngày hoặc dán link thủ công | Không cần tìm/copy từng bài qua nhiều tab |
| Thẻ creative | Hiện hình, nội dung rút gọn, loại media ngay cạnh link | Biết đang chọn bài nào, giảm nhầm creative |
| Bộ chọn nhiều bài | Chọn một hoặc nhiều link trước khi cấu hình | Một thao tác áp dụng cho cả nhóm bài |
| Flow quảng cáo | Một “công thức chạy” gồm mục tiêu, ad set, audience, budget, placement | Chuẩn hóa quyết định và tái sử dụng nghiệp vụ |
| Nhiều flow | Một bài có thể được chạy ở nhiều tầng/cách khác nhau | Hỗ trợ test phễu mà không nhập bài lại |
| Gom nhóm | Các ads cùng cấu hình nằm chung campaign/ad set | Cấu trúc gọn, dễ xem ngân sách và tối ưu |
| Campaign đích | Chọn tạo mới hoặc chiến dịch Meta có sẵn phù hợp | Không tạo tràn lan campaign, tận dụng cấu trúc đang dùng |
| Thư viện đối tượng | Broad, Custom, Lookalike; kiểm soát, gợi ý, loại trừ | Nhân viên chọn theo giao diện gần Meta nhưng dễ hiểu hơn |
| Tệp Meta | Preset cũ có ID vẫn dùng lại; Custom Audience mới chọn nguồn Meta rồi ghi note bàn giao | Content chọn đúng loại nguồn và nói rõ ý định, Ads thủ quyết định cách cấu hình chính xác trên Meta |
| Thư viện preset | Tìm theo tên/mã/mô tả; lọc nguồn mẫu tool/Meta/người dùng; chi tiết đang mở không bị mất khi lọc | Dễ quét khi số preset tăng mà không sửa dữ liệu hoặc quyết định thay người dùng |
| Thư viện placement | Thiết bị, nền tảng, feed/reels/search theo preset; note Android/iOS tùy chọn bàn giao cho Ads thủ | Giảm sai vị trí quảng cáo và thao tác lặp; để trống note nghĩa là không giới hạn riêng hệ điều hành |
| Ngân sách/lịch | Bundle bắt buộc chọn cấp Campaign/Ad set, ngày/trọn đời, số tiền, tiền tệ TKQC, thời gian, giá thầu và các lựa chọn chia sẻ/tần suất liên quan | Chỉ hiện ô tiền áp dụng; kiểm soát tần suất là gợi ý để Ads thủ xác nhận khả năng hỗ trợ trên Meta |
| Cây duyệt | Campaign → Ad set → Ads giống tư duy Ads Manager | IT nhìn tổng thể trước khi đẩy lên Meta |
| Publish an toàn | Chỉ người duyệt được tạo; mọi tài sản là `PAUSED` | Không có quảng cáo tự chạy ngoài ý muốn |
| Mở lô Ads | Sau khi tạo, mở toàn bộ Ads thành công trong một tab Ads Manager | Kiểm tra và bật cả lô, không phải mở từng Ads |
| Retry/ledger | Nhớ ID đã tạo và tiếp tục từ phần lỗi | Không nhân đôi campaign/ad set/ad khi mạng lỗi |
| Bảng xử lý lỗi | Gom ads lỗi, chờ duyệt, tạm dừng; đồng thời gắn ghi chú lỗi ngay dưới đúng nhóm quảng cáo và link mở Ads Manager | Ads thủ biết chính xác nhóm nào, nguyên nhân gì và cần sửa gì |
| ChatGPT/Codex qua MCP | AI đọc live context, creative, catalog và kiến thức đã duyệt để đề xuất hoặc tạo phiếu giao việc | Tăng tốc độ chuẩn bị camp mà không chiếm một khung chat trong giao diện |

## 3. Hành trình của một kế hoạch

| Bước | Người thao tác | Việc nhìn thấy/làm | Kết quả |
|---:|---|---|---|
| 1 | Content | Chọn khoảng ngày hoặc dán nhiều link | Danh sách bài cần quảng cáo |
| 2 | Content | Xem preview và tick các bài cùng cách chạy | Tập creative của flow hiện tại |
| 3 | Content | Chọn mục tiêu → vị trí chuyển đổi → mục tiêu hiệu quả | Khung campaign/ad set đúng nghiệp vụ |
| 4 | Content | Chọn audience, budget, lịch, placement | Flow hoàn chỉnh |
| 5 | Content | Lặp lại nếu cần cách chạy/tầng phễu khác | Một plan có nhiều flow rõ ràng |
| 6 | Content | Xem preview cây và gửi phiếu | Snapshot bàn giao không đổi |
| 7 | Ads thủ | Đọc cây, ghi chú và các thiết lập chính | Brief triển khai rõ ràng |
| 8 | Ads thủ | Chủ động dựng/sửa trong Ads Manager | Tự quyết định các chi tiết vận hành |
| 9 | Ads thủ | Mở bảng vấn đề trong tool | Đối chiếu ads lỗi và dữ liệu đang chạy |
| 10 | Người có quyền | Chủ động bật quảng cáo đạt yêu cầu | Chiến dịch bắt đầu phân phối |

## 4. Ví dụ nghiệp vụ nhiều bài

Giả sử có ba bài A, B, C:

| Flow | Bài được chọn | Cấu hình | Cách gom mong đợi |
|---|---|---|---|
| F1 — lạnh/video | A, B | Awareness/Engagement, ThruPlay, nữ Phan Thiết, mobile Facebook Reels/Feed | 1 campaign + 1 ad set + 2 ads |
| F2 — ấm/tin nhắn | A, B, C | Messages, người tương tác Page, loại người đã nhắn | 1 campaign + 1 ad set + 3 ads |
| F3 — remarketing | C | Messages/Sales phù hợp, khách đã nhắn còn phân vân | 1 campaign + 1 ad set + 1 ad |

Bài A và B không cần nhập lại khi chuyển từ F1 sang F2. Tool chỉ tạo flow mới và giữ cấu trúc trực quan.

## 5. Điều hệ thống tự động và không tự động

| Hệ thống có thể làm | Hệ thống cố ý không tự làm |
|---|---|
| Đọc bài/creative khi Meta cho phép | Không lấy dữ liệu bằng cách điều khiển Chrome hoặc scraping đăng nhập cá nhân |
| Validate và nhóm plan | Không đoán silently khi thiếu cấu hình quan trọng |
| Đọc campaign/audience thuộc quyền token | Không truy cập BM/ad account/Page chưa được gán quyền |
| Đọc dữ liệu campaign/ad set/ad qua Meta API | Không để GPT/MCP tự publish hoặc bật chạy |
| Hiển thị các nhóm nguồn Custom Audience của Meta, lưu nguồn + note bàn giao, lấy Pixel/Dataset thật cho nguồn website và giữ tương thích preset ID cũ | Form preset không tạo tệp Meta; Ads thủ dùng brief để tự tạo/chọn đúng tệp trong Ads Manager |
| Báo lỗi từng ad và retry phần thiếu | Không tự xóa tài sản thật hoặc sửa lỗi chính sách |
| Đề xuất AI trong phiên bản tương lai | Không cho AI tự publish vượt bước người duyệt |

## 6. An toàn và trách nhiệm

| Rủi ro | Lớp bảo vệ |
|---|---|
| Lộ token Meta | Token chỉ ở backend `.env`, không gửi xuống browser |
| Nhân viên bấm nhầm publish | Publish yêu cầu phiên nội bộ có CSRF, kế hoạch đã duyệt và xác nhận thao tác |
| Quảng cáo chạy ngay | Tất cả object tạo ở `PAUSED` |
| Retry tạo trùng | Publish ledger lưu từng Meta ID |
| Một ad lỗi làm hỏng cả batch | Kết quả partial; tiếp tục các ad độc lập |
| Chọn campaign sai mục tiêu | Lọc ở UI và validate lại ở backend |
| Chồng lấn tệp phễu | Preset và quy tắc exclusion theo tầng |
| Mở tool công khai | Chỉ LAN tin cậy; muốn Internet phải có HTTPS + authentication/reverse proxy |

## 7. Trạng thái tính năng

| Trạng thái | Hạng mục |
|---|---|
| Đã có | Planner nhiều link/một flow; preview creative; import bài theo ngày; xóa link; nhiều flow |
| Đã có | Ghi chú chung; ghi chú Content/AI/Ads thủ; trạng thái bàn giao từng flow; lưu local draft và hiển thị trong preview/review |
| Đã có | Planner chọn campaign/ad set nghiệp vụ, sau đó chọn preset tệp đối tượng, vị trí và ngân sách đã chuẩn hóa; chi tiết nằm trong các tab bundle, Planner chỉ hiện tóm tắt bàn giao và lịch bắt đầu |
| Đã có | Chế độ Theo phễu có mẫu `FUNNEL_MSG_3T` dựng ba flow cold/warm/hot cho toàn bộ bài đang chọn và điền gợi ý chuỗi loại trừ vào Ghi chú Ads thủ; không đổi targeting/preset, không tự gửi duyệt hoặc Meta |
| Đã có | Bundle người dùng lưu riêng trong `.web_state`, hợp nhất với catalog mặc định chỉ đọc và không phụ thuộc quyền ghi thư mục `config` |
| Đã có | Cây phiếu bàn giao cho Ads thủ; backend review/publish cũ được giữ tương thích nhưng không còn là luồng frontend chính |
| Đã có | Meta Compiler v1 dịch Planner/AI thành IR có phiên bản; kiểm tra template thật và chặn sai Post Engagement/ThruPlay trước bước duyệt/publish |
| Đã có | Custom Audience chọn nguồn rồi ghi note bàn giao; website chọn Pixel/Dataset từ ad account; form không ghi trực tiếp Meta; preset cũ có ID Meta vẫn tương thích |
| Đã có | Bundle đối tượng, vị trí và ngân sách mở ở chế độ xem an toàn; chỉ mở khóa từng trường sau khi bấm Sửa bundle; hỗ trợ Lưu thay đổi/Hủy sửa; mẫu hệ thống/Meta luôn chỉ đọc |
| Đã có | Tệp đối tượng do người dùng tạo xuất hiện trong toàn bộ campaign bundle; Planner chặn mã tệp không tồn tại thay vì dùng whitelist ba tệp mẫu cũ |
| Đã có | Bảng ads lỗi/chờ duyệt/tạm dừng và link Ads Manager |
| Đã có | Workspace Catalogue theo luồng frontend: đọc Catalogue Meta, đưa vào tool hoặc tạo bản nháp, tải ảnh lên Supabase `catalog-media`, quản lý SKU/diff, khóa ảnh đang dùng, gửi duyệt theo revision và đồng bộ thay đổi lên Meta; không tự xóa sản phẩm/ảnh |
| Dự phòng | Notion draft và Facebook bulk CSV vẫn hoạt động để xử lý khi luồng Meta API chưa phù hợp; không phải đường publish chính |
| Đã có | Live context đồng bộ tab, bài đang chọn, ghi chú và flow hiện tại cho ChatGPT/Codex; frontend không còn Copilot hoặc thanh GPT/MCP riêng |
| Tương thích | API kiến thức nhanh và gói ZIP ChatGPT vẫn còn ở backend nhưng không hiển thị thành luồng frontend chính |
| Đã có | MCP dùng chung service và `.web_state` với web: Codex có thể đọc bài/catalog, tạo hoặc cập nhật bundle đối tượng–vị trí–ngân sách, preview và gửi kế hoạch `PENDING_REVIEW`; không có quyền duyệt/publish Meta |
| Đã có | MCP phát hành snapshot skill Meta Ads đã duyệt cùng references/assets và SHA-256 để ChatGPT app nhập bằng Scan Tools; cập nhật kiến thức vẫn phải được con người duyệt và quét lại |
| Đang hoàn thiện | Nền OAuth cho MCP HTTPS đã có metadata, scope đọc/ghi, JWT/JWKS và identity audit; còn thiếu tenant OAuth, domain HTTPS và test liên kết thật |
| Đang hoàn thiện | Mở rộng mapping ad set mẫu và regression trên nhiều objective/tài khoản |
| Chưa có | Tenant/mã mời nhân viên và triển khai Internet công khai đã domain verification/OpenAI review |

## 8. Chỉ số nên theo dõi

| Nhóm chỉ số | Gợi ý đo |
|---|---|
| Tốc độ vận hành | Thời gian từ nhập 10 bài đến gửi duyệt; số click/bài |
| Chất lượng plan | Tỷ lệ plan bị từ chối; lý do từ chối phổ biến |
| Chất lượng publish | Tỷ lệ `META_CREATED`/`META_PARTIAL`; lỗi theo objective/adset bundle |
| Chống trùng | Số retry và số object được ledger bỏ qua đúng |
| Chất lượng creative | Kết quả theo media type, tầng phễu và creative |
| Hiệu quả AI tương lai | Tỷ lệ đề xuất được chấp nhận/sửa; chi phí API/plan; uplift so với baseline |

## 9. Lộ trình đề xuất

| Ưu tiên | Hạng mục | Điều kiện hoàn thành |
|---:|---|---|
| P0 | Regression Meta end-to-end với các bundle thật | Mỗi bundle có template đã kiểm chứng; tạo thử `PAUSED`; retry không trùng |
| P0 | Hoàn thiện báo lỗi cho người duyệt | Lỗi có cấp Campaign/Ad set/Ad, nguyên nhân dễ hiểu và link xử lý |
| P1 | Authentication nhân viên + audit | Biết ai tạo/sửa/gửi plan; quyền Content/Approver tách biệt |
| P1 | HTTPS/reverse proxy và vận hành server ổn định | Không mở port backend trực tiếp; backup `.web_state`; tự khởi động/restart |
| P1 | Bộ preset phễu chuẩn | Tầng 1/2/3 tách rõ, có exclusions và tài liệu dùng |
| P2 | AI creative assistant | Structured output, catalog validation, cache, cost limit, feedback/evals |
| P2 | Báo cáo hiệu quả nối với plan | Truy ngược performance về creative, flow, audience và tầng phễu |
| P3 | Cân nhắc hợp nhất dashboard | Chỉ sau khi auth, API và dữ liệu vận hành ổn định |

## 10. Một câu mô tả để giới thiệu

> Facebook Ads Khải Hoàn là công cụ nội bộ giúp đội Content gom nhiều bài Facebook thành các flow quảng cáo theo phễu, để IT duyệt cây Campaign–Ad set–Ad và tạo hàng loạt lên Meta ở trạng thái tạm dừng, nhanh hơn nhưng vẫn kiểm soát được cấu trúc, đối tượng, ngân sách và lỗi.
