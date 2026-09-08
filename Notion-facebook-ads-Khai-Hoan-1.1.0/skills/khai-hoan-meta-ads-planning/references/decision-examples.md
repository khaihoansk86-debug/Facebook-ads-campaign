# Ví dụ quyết định

## Ví dụ 1 — Điều kiện thông thường kèm loại trừ

Yêu cầu: “Nữ Phan Thiết +40 km, 18–40 tuổi, thích trị mụn/chăm sóc da; loại trừ người đã nhắn tin.”

Kết luận đúng:

- Điều kiện thông thường: vị trí, tuổi, giới tính, sở thích.
- Custom Audience bao gồm: không có.
- Custom Audience loại trừ: người đã nhắn tin; cần xác nhận Page và khoảng lưu.
- Không gọi toàn bộ cấu hình là một Custom Audience.
- Không gọi `Tệp rộng` là loại đối tượng chính thức của màn hình Meta.

## Ví dụ 2 — Remarketing video

Yêu cầu: “Chạy tin nhắn cho người đã xem ít nhất 75% video trị mụn trong 30 ngày.”

Kết luận đúng:

- Custom Audience → Nguồn trên Meta → Video.
- Điều kiện: xem tối thiểu 75%, nhóm video được chỉ định, lưu 30 ngày.
- Mục đích: bao gồm ở tầng 2.
- Cần Ads thủ xác nhận video/tài sản và tệp có đủ quy mô.

## Ví dụ 3 — Lookalike

Yêu cầu: “Mở rộng khách mới giống danh sách khách đã mua.”

Kết luận đúng:

- Đối tượng tương tự từ Custom Audience danh sách khách hàng hợp lệ; nếu có giá trị khách hàng thì cân nhắc nguồn dựa trên giá trị.
- Cần xác nhận tệp nguồn, số lượng/dải phần trăm và vị trí ở nhóm quảng cáo.
- Không tự chọn `0–1%` hoặc khẳng định nguồn đủ dữ liệu nếu người dùng chưa nói.
- Nếu chọn `0–1%`, giải thích đây là nhóm giống nguồn nhất trong dải, không phải mức tương đồng 1%.

## Ví dụ 4 — Lookalike từ người tương tác Trang

Yêu cầu: “Tạo tệp tương tự 1% từ người đã tương tác Page.”

Kết luận đúng:

- Tạo hoặc chọn Custom Audience nguồn từ Trang Facebook với điều kiện và khoảng lưu rõ ràng.
- Dùng Custom Audience đó làm nguồn Lookalike.
- Ghi quy mô là `0–1%` nếu đúng dải người dùng chọn.
- Ghi vị trí tại nhóm quảng cáo; không yêu cầu chọn quốc gia trong bước tạo Lookalike của giao diện hiện tại.
- Cần Ads thủ xác nhận tệp nguồn đủ điều kiện và Meta đã tạo xong.

## Ví dụ sai cần tránh

- “Có loại trừ người nhắn tin nên đây là Đối tượng tùy chỉnh.”
- “Nữ + tuổi + sở thích chắc chắn là Tệp rộng Advantage+.”
- “Luôn loại trừ người đã nhắn tin” khi người dùng chưa yêu cầu và chưa xác nhận tệp.
- Bịa ID Custom Audience, Page hoặc campaign.
- Ghi ngân sách ở Campaign nhưng đồng thời nhân cùng số tiền cho mọi ad set.
- Nhầm mục tiêu chi phí trên mỗi kết quả hoặc giới hạn giá thầu với ngân sách chi tiêu.
- Nói tool đã publish CBO hoặc bid cap trong khi backend hiện chỉ gửi ngân sách vào ad set.

## Ví dụ 5 — Ngân sách nhóm quảng cáo

Yêu cầu: “Mỗi nhóm 50 USD, chạy một tháng, dùng mức cao nhất.”

Kết luận đúng:

- Cấp ngân sách: Ad set.
- Số tiền: cần xác nhận 50 USD/ngày hay 50 USD trọn đời; không tự suy đoán.
- Lịch: một tháng, cần ngày giờ bắt đầu và kết thúc cụ thể.
- Chiến lược giá thầu: Mức cao nhất.
- Chia sẻ tối đa 20%: hỏi hoặc ghi rõ bật/tắt; backend hiện chưa nhận lựa chọn này từ Planner.

## Ví dụ 6 — Ngân sách chiến dịch và mục tiêu chi phí

Yêu cầu: “Campaign 300 USD/ngày, mục tiêu 5 USD cho mỗi tin nhắn.”

Kết luận đúng:

- Cấp ngân sách: Campaign.
- Loại ngân sách: theo ngày; số tiền 300 USD.
- Chiến lược giá thầu: Mục tiêu chi phí trên mỗi kết quả; giá trị 5 USD.
- Loại kết quả cần đối chiếu với performance goal tin nhắn của ad set.
- Đánh dấu CẦN ADS THỦ XÁC NHẬN vì backend hiện chưa publish ngân sách campaign và chiến lược này.

## Ví dụ 7 — Giới hạn tần suất chiến dịch nhận biết

Yêu cầu: “Chạy nhận biết bằng ngân sách chiến dịch và không muốn một người thấy quá nhiều; đặt giới hạn 2 lần trong 7 ngày.”

Kết luận đúng:

- Cấp ngân sách: Campaign.
- Kiểm soát tần suất chiến dịch: Bật → Giới hạn.
- Nhịp tần suất: `2 lần / 7 ngày`.
- Mục đích: hạn chế lặp quá nhiều; không gọi đây là ngân sách hoặc bid cap.
- Cần Ads thủ xác nhận objective/cấu hình chiến dịch hiện tại còn hỗ trợ lựa chọn này và nhập thủ công trên Meta, vì tool chưa publish thiết lập tần suất.

Nếu yêu cầu chỉ nói “chạy nhận biết đỡ lặp”, AI phải hỏi hoặc đánh dấu thiếu số lần/khoảng ngày; không tự lấy `2 lần / 7 ngày` từ ảnh minh họa.
