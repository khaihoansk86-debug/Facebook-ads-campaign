# Chuẩn Giao Diện & Nghiệp Vụ Meta Ads Manager (Bản Xác Minh Trực Tiếp 2026-12)

> Tài liệu chuẩn hóa từ phiên quét trực tiếp toàn bộ Trình quản lý quảng cáo Meta (`adsmanager.facebook.com`, tài khoản `act_1074944812208397 · TKQC US 1`, ngôn ngữ Tiếng Việt, ngày `2026-12-09`). Dùng làm nguồn chuẩn đối chiếu giữa **UI Ads Manager thật** và **API / Cockpit Khải Hoàn Ads**.

---

## 1. Cấu trúc điều hướng & Công cụ báo cáo trong Ads Manager

### Thanh công cụ trái (`navigation "công cụ"`)
- `Tổng quan về tài khoản` · `Chiến dịch` · `Báo cáo quảng cáo` · `Đối tượng` · `Cài đặt quảng cáo` · `Lập hóa đơn và thanh toán` · `Trình quản lý sự kiện` · `Tất cả công cụ` (mở `Cài đặt cho doanh nghiệp`, `Creative Hub`, `Mẫu phản hồi tức thì`, `Quy tắc tự động`, `Thư viện file phương tiện`, `Sự phù hợp và an toàn của thương hiệu`, `Giới hạn quảng cáo cho mỗi Trang`).

### Công cụ đọc số liệu trên bảng (`Chiến dịch` / `Nhóm quảng cáo` / `Quảng cáo`)
- **Bộ lọc xem nhanh:** `Tất cả quảng cáo`, `Quảng cáo đang hoạt động`, `Có phân phối`, `Tạo chế độ xem`.
- **`Cột` (17 bộ cột đặt sẵn):** `Hiệu quả`, `Phân phối`, `Hiệu quả và lượt click`, `Tuần hoàn số`, `Quảng cáo ứng dụng`, `Lưu lượng truy cập`, `Lượt tương tác`, `Lượt tương tác với video`, `Lượt tương tác với ứng dụng`, `Lượt tương tác với thẻ quay vòng`, `Lượt tương tác qua tin nhắn`, `Nhóm Facebook`, `Lượt chuyển đổi nhắn tin`, `Doanh số`, `Thiết lập`, `Lượt chuyển đổi offline`, `Quy trình chuyển đổi`. Có thêm `So sánh cài đặt ghi nhận`, `Chuẩn đối sánh về hiệu quả`, `Định dạng có điều kiện`.
- **`Số liệu chia nhỏ` (Breakdowns):**
  - Phổ biến: `Vị trí quảng cáo`, `Nền tảng`, `Ngày`, `Quốc gia`, `Độ tuổi`.
  - Theo nhóm: `Thời gian`, `Thông tin nhân khẩu học`, `Địa lý`, `Phân phối`, `Hành động`, `Nội dung`, `Ghi nhận`, `Quy tắc giá trị` (chỉ ở cấp Nhóm & Quảng cáo).
- **`Nhóm theo` (Group by):** `Mục tiêu`, `Giai đoạn trong phễu`, `Phân phối`, `Cách mua`, `Chiến dịch dài hạn`, `Chiến lược giá thầu`, `Chiến lược ngân sách`, `Đã thay đổi mới đây`, `Hạng mục quảng cáo đặc biệt`.
- **Khoảng ngày:** `Hôm nay`, `Hôm qua`, `7 ngày qua`, `14 ngày qua`, `28 ngày qua`, `30 ngày qua`, `Tuần này/trước`, `Tháng này/trước`, `Quý trước`, `Tùy chỉnh` (lưu ý múi giờ hiển thị của TKQC — TKQC US 1 dùng `Giờ Thái Bình Dương / PST`).

---

## 2. Tạo Chiến dịch (`+ Tạo`): Cách mua & 6 Mục tiêu chuẩn ODAX

### Bước 1: Chọn cách mua (`Buying Type`)
| Cách mua | Mô tả chuẩn Meta | Khi nào dùng |
| :--- | :--- | :--- |
| **`Đấu giá`** | Mua theo thời gian thực bằng đặt giá thầu hợp lý | Mặc định cho 99% chiến dịch Spa/Clinic (`T1/T2/T3`) |
| **`Đặt trước`** | Mua trước để đạt kết quả dự đoán hơn (Reach & Frequency) | Chỉ dùng cho chiến dịch branding ngân sách lớn |

### Bước 2: 6 Mục tiêu chiến dịch & Nhánh `Phù hợp với:`
1. **`Mức độ nhận biết` (`OUTCOME_AWARENESS`):** `Số người tiếp cận`, `Mức độ nhận biết thương hiệu`, `Lượt xem video` (dùng cho tầng **T1 ThruPlay / Phủ thương hiệu**).
2. **`Lưu lượng truy cập` (`OUTCOME_TRAFFIC`):** `Lượt click vào liên kết`, `Lượt xem trang đích`, `Lượt truy cập Trang Facebook`, `Lượt truy cập vào trang cá nhân Instagram`, `Messenger, Instagram và WhatsApp`, `Cuộc gọi`.
3. **`Lượt tương tác` (`OUTCOME_ENGAGEMENT`):** `Messenger, Instagram và WhatsApp`, `Lượt xem video`, `Số lượt truy cập trang cá nhân`, `Lượt tương tác`, `Lượt chuyển đổi`, `Cuộc gọi` (mục tiêu chính cho **T2 Thu hút tin nhắn** và **T3 Chốt ấm**).
4. **`Khách hàng tiềm năng` (`OUTCOME_LEADS`):** `Trang web và mẫu phản hồi tức thì`, `Mẫu phản hồi tức thì` (Instant Form), `Messenger, Instagram và WhatsApp`, `Lượt chuyển đổi`, `Cuộc gọi`.
5. **`Quảng cáo ứng dụng` (`OUTCOME_APP_PROMOTION`):** `Lượt cài đặt ứng dụng`, `Sự kiện trong ứng dụng`.
6. **`Doanh số` (`OUTCOME_SALES`):** `Lượt chuyển đổi` (Web/Pixel), `Doanh số theo danh mục` (Product Catalog), `Messenger, Instagram và WhatsApp`, `Cuộc gọi`.

### Bước 3: Chọn cách thiết lập (ví dụ với `Lượt tương tác`)
- **`Các mục cài đặt được đề xuất` (`Tinh giản` / `Cách làm tốt nhất`):** Meta ép sẵn Advantage+ Audience, Advantage+ Placements.
- **`Chiến dịch lượt tương tác thủ công`:** Bắt buộc chọn chế độ **Thủ công** khi cần khóa cứng tệp ấm (`T3`), loại trừ tệp `Đã nhắn tin`, hoặc ghim chính xác Phan Thiết + Reels/Stories.

---

## 3. Cấp 1 — Trường cấu hình Chiến dịch (`Campaign`)

- **`Tên chiến dịch`:** Có thể dùng `Tạo mẫu` tên tự động.
- **`Hạng mục quảng cáo đặc biệt` (4 hạng mục bắt buộc khai báo nếu liên quan):** `Sản phẩm và dịch vụ tài chính`, `Việc làm`, `Nhà ở`, `Vấn đề xã hội, bầu cử hoặc chính trị`. *(Ngành Spa/Skincare để trống).*
- **`Chi tiết chiến dịch`:** `Cách mua`, `Mục tiêu chiến dịch`, `Giới hạn chi tiêu cho chiến dịch` (tùy chọn).
- **`Ngân sách`:**
  - **`Ngân sách chiến dịch` (CBO / Advantage+ Campaign Budget):**
    - Chế độ: `Ngân sách hàng ngày` hoặc `Ngân sách trọn đời` (bật được lên lịch theo giờ / dayparting).
    - Checkbox phụ: `Lên lịch tăng ngân sách`.
    - **`Chiến lược giá thầu cho chiến dịch` (3 lựa chọn):**
      1. `Mức cao nhất` (Highest Volume — mặc định).
      2. `Mục tiêu chi phí trên mỗi kết quả` (Cost per result goal).
      3. `Lựa chọn khác` → `Giới hạn giá thầu` (Bid cap).
  - **`Ngân sách nhóm quảng cáo` (ABO):** Chia ngân sách cứng từng nhóm (có tùy chọn checkbox mới: `Chia sẻ lên đến 20% ngân sách với các nhóm quảng cáo khác`). Phù hợp khi tách rõ tiền `T2` vs `T3` trong cùng 1 Campaign.
- **`Kiểm soát tần suất chiến dịch`** (Switch) & **`Thử nghiệm A/B`** (Switch).

---

## 4. Cấp 2 — Trường cấu hình Nhóm quảng cáo (`Ad Set`)

### A. Lượt chuyển đổi (`Conversion Location` & `Performance Goal`)
Dưới mục tiêu `Lượt tương tác` có **7 vị trí chuyển đổi**:
1. `Video trực tiếp trên Instagram`
2. **`Đích đến của tin nhắn` (`Khuyên dùng` — dùng cho T2/T3 Inbox):**
   - Chọn **`Trang Facebook`** (ví dụ `Nhà thuốc Khải Hoàn Skincare...`).
   - **`Đích đến của tin nhắn`:** `Đích đến tự động (khuyên dùng)` | `Đích đến thủ công` (`Messenger`, `Instagram`, `WhatsApp`).
   - **`Mục tiêu hiệu quả` (4 tùy chọn):**
     - Nhóm Lượt tương tác: `Tăng tối đa số cuộc trò chuyện qua tin nhắn` *(chuẩn cho T2/T3)*, `Tăng tối đa số khách hàng tiềm năng qua tin nhắn`, `Tăng tối đa số lượt mua qua tin nhắn`.
     - Nhóm Khác: `Tăng tối đa số lượt click vào liên kết`.
   - `Loại phân phối`: `Tiêu chuẩn`.
3. **`Trên quảng cáo của bạn` (dùng cho T1 ThruPlay / Tương tác bài):**
   - Chọn **`Loại tương tác`:** `Lượt tương tác` | `Lượt phát video` | `Lượt phản hồi sự kiện` | `Lượt đặt lời nhắc`.
   - Khi chọn `Lượt phát video`, **`Mục tiêu hiệu quả`** có:
     - `Tối đa hóa số lượt xem ThruPlay` *(chuẩn cho T1 nuôi tệp video)* + checkbox `Kiểm soát tần suất`
     - `Tối đa hóa số lượt phát video liên tục trong tối thiểu 2 giây`
   - Khi chọn `Lượt tương tác`: `Tăng tối đa lượt tương tác`.
4. `Cuộc gọi`
5. **`Trang web` (dùng cho Web Pixel):**
   - Bắt buộc chọn `* Tập dữ liệu` (Pixel, ví dụ `Webiste Khải Hoàn Derma`) + `* Sự kiện chuyển đổi` + `Mô hình ghi nhận` (`Tiêu chuẩn`).
   - **`Mục tiêu hiệu quả`:** `Tối đa hóa số lượt chuyển đổi`, `Tăng tối đa số lượt xem trang đích`, `Tăng tối đa số lượt click vào liên kết`, `Tối đa hóa số người tiếp cận hàng ngày`, `Tối đa hóa số lượt hiển thị`.
6. `Ứng dụng`
7. `Instagram hoặc Facebook`

### B. Ngân sách & Lịch chạy (khi dùng ABO)
- `Ngân sách hàng ngày` hoặc `Ngân sách trọn đời` (theo đơn vị tiền TKQC — TKQC US 1 là USD, múi giờ `PST`).
- `Ngày bắt đầu`, checkbox `Đặt ngày kết thúc`, và `Lên lịch cho quảng cáo` (chỉ mở khi chọn ngân sách trọn đời).

### C. Đối tượng: Tách rõ `Kiểm soát đối tượng` (Khóa cứng) vs `Đối tượng Advantage+` (Gợi ý)
> **Quy tắc cực kỳ quan trọng trên UI Meta mới:**
- **`Kiểm soát đối tượng` (Hard Controls — Meta BẮT BUỘC tuân theo):**
  - `Vị trí` (`Bao gồm vị trí:` Tỉnh/Thành phố + bán kính km, ví dụ `Phan Thiết +20km`). Để khóa không cho Meta đề xuất/mở rộng ra người ngoài khu vực có mối quan tâm, **BẮT BUỘC set `targeting_automation.individual_setting.geo = 0`** kèm `targeting_automation.advantage_audience = 0`. Để loại khách du lịch/mới ghé (`recent`), gửi `geo_locations.location_types = ["home"]` (Awareness giữ `["home"]`, Engagement/Messenger lưu `["frequently_in", "home"]` và bỏ `recent`).
  - `Độ tuổi tối thiểu` (dưới `Hiển thị thêm lựa chọn`).
  - **`Loại trừ các đối tượng tùy chỉnh sau`** (ví dụ loại trừ `KHSK - Da nhan tin 365d` để tránh đốt tiền vào người vừa inbox).
  - `Ngôn ngữ`.
- **`Đối tượng Advantage+` (AI Targeting Suggestions — mặc định mở rộng):**
  - `Bao gồm những đối tượng tùy chỉnh này` (`Tạo mới` hoặc `Tìm kiếm đối tượng hiện có`), `Độ tuổi` (`18 - 65+`), `Giới tính`, `Nhắm mục tiêu chi tiết`.
  - Khi cần **KHÓA CỨNG** độ tuổi/giới tính/tệp ấm (như `T3` chỉ bắn đúng tệp `Tương tác Page 365d` + `Xem video 365d`, nữ `20–45`), phải bấm **`Chuyển sang lựa chọn đối tượng ban đầu`** (Original Audience Options) hoặc xác minh trong cấu trúc API không bật `advantage_audience=1`.

### D. Vị trí quảng cáo (`Placements` — 22 vị trí dưới 5 nhóm)
- Mặc định: `Vị trí quảng cáo Advantage+ (Khuyên dùng)`.
- Bấm `Chỉnh sửa` → `Vị trí quảng cáo thủ công`:
  - `Thiết bị`: `Tất cả thiết bị` (hoặc chọn `Chỉ khi được kết nối Wi-Fi`).
  - `Nền tảng`: `Facebook`, `Instagram`, `Audience Network`, `WhatsApp` (bị khóa nếu chỉ chạy Messenger), `Threads`.
  - **5 nhóm vị trí chi tiết:**
    1. `Bảng feed` (10): `Bảng feed Facebook`, `Bảng feed trang cá nhân Facebook`, `Bảng feed Instagram`, `Bảng feed trang cá nhân trên Instagram`, `Facebook Marketplace`, `Cột bên phải trên Facebook`, `Trang chủ Khám phá Instagram`, `Khám phá doanh nghiệp trên Facebook`, `Bảng feed Threads`, `Thông báo trên Facebook`.
    2. `Tin, Trạng thái, Reels` (5): `Instagram Stories`, `Facebook Stories`, `Instagram Reels`, `Facebook Reels`, `Trạng thái WhatsApp`.
    3. `Trong luồng` (2): `Facebook reel in-stream`, `Facebook reel overlay`.
    4. `Kết quả tìm kiếm` (2): `Kết quả tìm kiếm trên Facebook`, `Kết quả tìm kiếm trên Instagram`.
    5. `Ứng dụng và trang web` (2): `Quảng cáo tự nhiên, biểu ngữ và chèn giữa trên Audience Network`, `Video kèm phần thưởng trên Audience Network`.
  - `An toàn và sự phù hợp của thương hiệu`: `Bộ lọc danh sách cung ứng` (`Mở rộng`), `Danh sách chặn`, `Loại trừ loại nội dung / chủ đề`.

---

## 5. Cấp 3 — Trường cấu hình Quảng cáo (`Ad`)

- **`Quảng cáo hợp tác`:** Switch (`Tắt`).
- **`Danh tính`:** `Trang Facebook`, `Tài khoản Instagram` (`nhathuockhaihoanskincare19`), `Trang cá nhân Threads`.
- **`Thiết lập quảng cáo` (3 chế độ):**
  1. `Tạo quảng cáo` (Dark post — hỗ trợ `Một hình ảnh/video` hoặc `Quay vòng` tối đa 10 thẻ, + `Quảng cáo đa bên`).
  2. **`Dùng bài viết hiện có`** (`Chọn bài viết` / `Tạo bài viết` / `Nhập ID bài viết`) — *lưu ý qua API: bài hữu cơ chạy Inbox bắt buộc sẵn `call_to_action = MESSAGE_PAGE` (`cta_ready`) mới tránh lỗi `#3`*.
  3. `Dùng mẫu mô phỏng trên Creative Hub`.
- **`Nội dung quảng cáo`:** `File phương tiện` (`Chỉnh sửa vị trí quảng cáo` riêng Feed/Reels/Stories, checkbox `AI disclosure`), `Văn bản chính`, `Thử nghiệm nội dung` (so sánh tới **7 phiên bản** creative).
- **`Nút kêu gọi hành động` (CTA — 14 lựa chọn đầy đủ):** `Đăng ký`, `Đăng ký dài hạn`, `Xem khuyến mãi`, `Đăng ký ngay`, `Đặt ngay`, `Liên hệ với chúng tôi`, `Nhận báo giá`, `Hỏi ngay`, `Xem chi tiết`, `Tìm hiểu thêm`, `Gửi tin nhắn`, `Đặt hàng ngay`, `Nhận thông tin mới`, `Mua ngay`.
- **`Cuộc trò chuyện` (Message Template cho Inbox):**
  - Chọn từ `Mẫu gợi ý` hoặc `Mẫu đã lưu`.
  - Bấm `Tạo mẫu`: `Bắt đầu cuộc trò chuyện` (Lời chào + FAQ 3–5 câu), `Chat tự động`, hoặc `Nâng cao → JSON`.
- **`Theo dõi`:** `Sự kiện trên trang web` (chọn Pixel `Webiste Khải Hoàn Derma · 1344537754427061`), `Sự kiện trong ứng dụng`, `Sự kiện offline`, `Thông số URL` (`key1=value1&key2=value2`), `Báo cáo của bên thứ ba`.

---

## 6. Giao diện Đối tượng tùy chỉnh (`adsmanager/audiences`)

### 13 nguồn Custom Audience
- **Nguồn của bạn (5):** `Trang web` (Pixel), `Hoạt động trong ứng dụng`, `Danh mục`, `Danh sách khách hàng`, `Hoạt động offline`.
- **Nguồn trên Meta (8):** `Video`, `Mẫu tìm kiếm khách hàng tiềm năng`, `Trải nghiệm tức thì`, `Mua sắm`, `Trang cá nhân Instagram`, `Sự kiện`, `Trang Facebook`, `Bài niêm yết trên Facebook`.

### Các trường chi tiết trong 3 nguồn cốt lõi
1. **`Trang Facebook` (7 sự kiện):**
   - `Những người đang thích hoặc theo dõi Trang của bạn`
   - `Những người tương tác với Trang của bạn` *(dùng cho `KHSK - Tuong tac Page 365d`)*
   - `Những người truy cập vào Trang của bạn`
   - `Những người đã tương tác với bài viết hoặc quảng cáo bất kỳ`
   - `Những người đã nhấp vào nút kêu gọi hành động bất kỳ`
   - `Những người đã gửi tin nhắn cho Trang của bạn` *(dùng cho `KHSK - Da nhan tin 365d`)*
   - `Những người đã lưu Trang của bạn hoặc bài viết bất kỳ`
   - Giữ chân tối đa: **`365 ngày`**, hỗ trợ `Thêm nhiều người hơn`, `Đối tượng loại trừ`, `Tên đối tượng (0/50)`, `Mô tả (0/100)`.
2. **`Video` (UI mới đã gộp còn 3 mức — không còn mốc % cũ):**
   - `Tất cả người xem video` (tối thiểu 3 giây)
   - `Người xem video đã tương tác` (xem một phần đáng kể)
   - `Người xem video có mức độ tương tác cao` (xem gần hết/toàn bộ — giảm quy mô)
   - Chọn video theo từng Trang/Reels + giữ chân tối đa **`365 ngày`**.
3. **`Trang web` (qua Pixel `Webiste Khải Hoàn Derma`):**
   - Sự kiện chuẩn: `Tất cả khách truy cập trang web`, `Những người đã truy cập các trang web cụ thể`, `Khách truy cập theo thời gian sử dụng`.
   - Sự kiện Pixel có sẵn: `PageView`, `ViewContent`, `AddToCart`, `InitiateCheckout`.
   - Giữ chân mặc định `30 ngày` (tối đa tới **`730 ngày`** cho sự kiện mua hàng).

---

## 7. Mapping nhanh UI Meta ↔ Công cụ AI / API Khải Hoàn

| Thao tác / Trường UI trên Ads Manager | Tình trạng qua Marketing API v25.0 (App hiện tại) | Cách xử lý chuẩn trong quy trình AI-First |
| :--- | :--- | :--- |
| Tạo Chiến dịch / Nhóm / Quảng cáo / Target / Bật-Tắt / Sửa Ngân sách | **Làm full 100%** qua Cockpit & MCP | AI dựng cấu trúc & điều chỉnh trực tiếp theo `Insights` |
| Đọc Bài Page, Video, CTA, Pixel sẵn có, Custom Audience ID | **Làm full 100%** (`cta_ready`, `/adspixels`, `/customaudiences`) | Lọc bài `cta_ready=True` trước khi đưa vào T2/T3 Inbox |
| Tạo mới Custom Audience nguồn `ENGAGEMENT` (Page / Inbox / Video) | **Bị Meta khóa `#2654 / 1713151`** ở App Dev chưa Verify | Tạo tay 1 lần trên UI `/adsmanager/audiences` (hoặc dùng Edge Companion), rồi đưa ID cho AI gắn |
| Đổi `Đối tượng Advantage+` ↔ `Đối tượng ban đầu` & đặt `Loại trừ` | API truyền qua `targeting.excluded_custom_audiences` & `targeting_automation` | Kiểm tra thẻ `Loại trừ:` và cảnh báo ở Tab 1 Cockpit |
| Sửa `Mẫu tin nhắn` FAQ / `Chat tự động` | Chủ yếu dựng trên UI hoặc truyền payload mẫu lúc tạo Ad | Chỉnh câu hỏi gợi ý mẫu 1 lần trên Ads Manager UI rồi nhân bản Ad |
| Xem `Ngưỡng lập hóa đơn` & `Hạn mức tạo TKQC tối đa của BM` | Graph API v25.0 **không trả 2 số này** (`#100 nonexisting field`) | Xem trực tiếp ở `Lập hóa đơn và thanh toán` & `Cài đặt doanh nghiệp` |
