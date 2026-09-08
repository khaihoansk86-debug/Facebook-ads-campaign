# Cấu trúc đối tượng trong Meta Ads

## 1. Màn hình tạo đối tượng mới

Ở cấp nhóm quảng cáo, màn hình **Tạo đối tượng mới** là một cấu hình thống nhất, gồm:

- Đối tượng tùy chỉnh hiện có để bao gồm.
- Điều kiện loại trừ đối tượng tùy chỉnh.
- Vị trí.
- Độ tuổi.
- Giới tính.
- Nhắm mục tiêu chi tiết Advantage+ như nhân khẩu học, sở thích hoặc hành vi.
- Ngôn ngữ.

Nút **Tạo mới** trong vùng Đối tượng tùy chỉnh mở hai lựa chọn:

1. **Đối tượng tùy chỉnh** — tiếp cận lại người đã tương tác với doanh nghiệp.
2. **Đối tượng tương tự** — tiếp cận người mới tương tự một nguồn có giá trị.

Không diễn giải hai lựa chọn này thành hai loại duy nhất của toàn bộ màn hình tạo đối tượng.

## 2. Nguồn tạo Đối tượng tùy chỉnh

### Nguồn của bạn

- Trang web.
- Danh sách khách hàng.
- Hoạt động trong ứng dụng.
- Hoạt động offline.
- Danh mục.

### Nguồn trên Meta

- Video.
- Trang cá nhân Instagram.
- Mẫu tìm kiếm khách hàng tiềm năng.
- Sự kiện.
- Trải nghiệm tức thì.
- Trang Facebook.
- Mua sắm.
- Bài niêm yết trên Facebook.

Danh sách khả dụng có thể khác theo tài khoản, tài sản, quốc gia và phiên bản giao diện Meta. AI phải coi danh sách trên là taxonomy đào tạo, không cam kết mọi lựa chọn đều đang khả dụng.

## 3. Quy tắc suy luận

- Vị trí + tuổi + giới tính + sở thích là các **điều kiện đối tượng thông thường** trong màn hình tạo đối tượng mới.
- Việc thêm một Custom Audience để loại trừ không biến toàn bộ cấu hình thành một “loại tệp Custom” duy nhất.
- Một cấu hình có thể đồng thời dùng điều kiện thông thường, Custom Audience bao gồm và Custom Audience loại trừ.
- Custom Audience cần chỉ rõ nguồn, điều kiện tương tác, tài sản liên quan, khoảng lưu và mục đích bao gồm/loại trừ.
- Lookalike cần nguồn đủ điều kiện và quy mô/dải phần trăm; AI không được tự khẳng định nguồn đủ dữ liệu.
- Trong giao diện hiện tại được ghi nhận ngày 2026-08-18, vị trí không còn chọn lúc tạo Lookalike. Meta dùng cài đặt vị trí của nhóm quảng cáo khi phân phối.
- `Tệp rộng` chỉ là cách mô tả chiến lược ít giới hạn, không phải tên của toàn bộ màn hình Meta.

## 4. Đối tượng tương tự — nguồn và quy mô

### Nguồn

Ô **Chọn nguồn đối tượng tương tự** cho phép chọn nguồn dữ liệu hoặc một đối tượng hiện có đủ điều kiện. Nút **Tạo nguồn mới** trong giao diện được ghi nhận có:

- **Đối tượng tùy chỉnh**: tạo nguồn từ khách hàng hiện có hoặc người đã tương tác với doanh nghiệp.
- **Đối tượng tùy chỉnh dựa trên giá trị khách hàng**: dùng dữ liệu giá trị khách hàng để Meta ưu tiên tìm người giống nhóm có giá trị nhất.

Nguồn Lookalike có thể là một Custom Audience đã được tạo từ Trang Facebook, Video, Instagram, website, danh sách khách hàng hoặc nguồn hợp lệ khác. Khi người dùng nói “nguồn từ Trang”, AI phải mô tả đúng chuỗi:

```text
Trang Facebook → tạo Custom Audience từ người tương tác Trang
→ dùng Custom Audience đó làm nguồn Lookalike
```

Không khẳng định Page thô luôn được chọn trực tiếp nếu chưa kiểm tra các nguồn Meta đang hiển thị cho tài khoản.

### Quy mô phần trăm

- Dải hiện thấy trên giao diện là `0%–10%`.
- `1%` là nhóm dân số được Meta xếp giống nguồn nhất trong dải đã chọn; không có nghĩa là “chỉ giống nguồn 1%”.
- Tỷ lệ càng lớn thì quy mô càng lớn và rộng; mức tương đồng trung bình thường giảm.
- Trường **Số đối tượng tương tự** cho phép tạo số lượng/dải tệp mà giao diện tài khoản hỗ trợ. Mỗi dải phải được ghi rõ, ví dụ `0–1%`, `1–2%`, không chỉ ghi mơ hồ “Lookalike 1%”.
- Vị trí phân phối được xác định ở nhóm quảng cáo theo giao diện hiện tại, nên note Planner phải giữ vị trí ở cấu hình ad set.

## 5. Cách ghi trong tool

Tool nên biểu đạt một bản thiết lập đối tượng có nhiều thành phần:

```text
Điều kiện thông thường: Nữ, 18–40, Phan Thiết +40 km, sở thích chăm sóc da
Bao gồm Custom Audience: Không
Loại trừ Custom Audience: Người đã nhắn tin Page 365 ngày
Lookalike: Không
Ghi chú Ads thủ: Xác nhận Page, thời gian lưu và tệp loại trừ tồn tại trên tài khoản
```

Nếu UI dùng nhãn `Tệp rộng / Đối tượng tùy chỉnh / Đối tượng tương tự`, AI phải hiểu đó là nhãn tổ chức của tool, không phải ba cấu trúc loại trừ nhau của Meta.
