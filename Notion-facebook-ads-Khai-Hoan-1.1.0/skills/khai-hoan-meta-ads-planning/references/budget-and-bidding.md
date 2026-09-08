# Ngân sách và chiến lược giá thầu

Phiên bản giao diện được ghi nhận: `2026-08-19`.

## 1. Cấp đặt ngân sách

Trong phần **Chiến lược ngân sách** ở cấp chiến dịch, Meta cho chọn một trong hai cách:

### Ngân sách chiến dịch

- Số tiền được đặt ở **Campaign**.
- Meta phân bổ ngân sách giữa các nhóm quảng cáo để tìm cơ hội tốt trên toàn chiến dịch.
- Giao diện gọi đây là ngân sách chiến dịch Advantage+.
- Planner phải ghi rõ cấp ngân sách là `campaign`; không được đồng thời gán lại cùng số tiền như ngân sách riêng cho từng ad set.

### Ngân sách nhóm quảng cáo

- Mỗi **Ad set** có ngân sách riêng.
- Phù hợp khi cần kiểm soát chặt số tiền từng nhóm, từng tệp hoặc từng nhánh test.
- Có tùy chọn **Chia sẻ một phần ngân sách với các nhóm quảng cáo khác**. Theo mô tả giao diện, Meta có thể chia sẻ tối đa `20%` ngân sách nhóm quảng cáo với nhóm khác trong cùng chiến dịch khi có khả năng cải thiện hiệu quả.
- Đây không phải ngân sách chiến dịch đầy đủ; gốc ngân sách vẫn nằm tại từng ad set.

AI phải tách riêng bốn khái niệm:

1. Cấp ngân sách: Campaign hoặc Ad set.
2. Loại ngân sách: theo ngày hoặc trọn đời.
3. Số tiền và tiền tệ của tài khoản quảng cáo.
4. Lịch bắt đầu/kết thúc.

## 2. Chiến lược giá thầu cho chiến dịch

Giao diện được cung cấp thể hiện ba nhánh:

### Mức cao nhất

- Mục đích là nhận được nhiều kết quả nhất trong phạm vi ngân sách.
- Không tự đặt mục tiêu chi phí hoặc giới hạn giá thầu nếu người dùng không yêu cầu.

### Mục tiêu chi phí trên mỗi kết quả

- Nhắm đến một mức chi phí cụ thể trên mỗi kết quả trong khi cố gắng tối đa số kết quả.
- Phải có giá trị mục tiêu, đơn vị tiền tệ và loại kết quả tương ứng với mục tiêu hiệu quả của ad set.
- Không cam kết Meta luôn giữ đúng mức chi phí ở mọi thời điểm.

### Lựa chọn khác → Giới hạn giá thầu

- Đặt trần giá thầu trong phiên đấu giá.
- Giá trị này không đồng nghĩa với ngân sách và cũng không phải lúc nào bằng chi phí thực tế trên mỗi kết quả.
- Chỉ đề xuất khi người vận hành hiểu tác động đến phân phối; giới hạn quá thấp có thể làm giảm hoặc ngừng phân phối.

Tên lựa chọn và tính khả dụng có thể thay đổi theo objective, buying type, performance goal, tài khoản và cập nhật Meta. AI không tự ánh xạ tên giao diện thành enum API nếu backend chưa có mapping đã kiểm thử.

## 3. Kiểm soát tần suất chiến dịch

Trong giao diện được ghi nhận ngày `2026-08-19`, khi chuyển sang **ngân sách chiến dịch**, phần **Kiểm soát tần suất chiến dịch** xuất hiện ở các chiến dịch **Mức độ nhận biết** và **Lượt tương tác**. Tính khả dụng thực tế có thể còn phụ thuộc objective, performance goal, buying type, tài khoản và thay đổi giao diện của Meta; Ads thủ phải kiểm tra lại trước khi triển khai.

Đây là thiết lập ở **cấp Campaign**, tách biệt với:

- Số tiền và loại ngân sách.
- Chiến lược giá thầu.
- Lịch chạy.
- Tần suất thực tế trong báo cáo sau khi quảng cáo phân phối.

Khi bật, giao diện có hai cách kiểm soát:

### Mục tiêu

- Đặt **số lần trung bình mong muốn** mỗi người nhìn thấy quảng cáo trong một khoảng ngày.
- Đây là mục tiêu phân phối trung bình, không phải trần cứng cho từng người.
- AI chỉ đề xuất khi có lý do về độ phủ, ghi nhớ hoặc nhịp lặp thông điệp; không tự điền con số nếu người dùng chưa đưa ra mục tiêu.

### Giới hạn

- Đặt **số lần tối đa mong muốn** mỗi người nhìn thấy quảng cáo trong một khoảng ngày.
- Ví dụ trong ảnh: `2 lần / 7 ngày`; giao diện mô tả Meta sẽ cố gắng duy trì dưới `2 lượt hiển thị / 7 ngày`.
- Không diễn giải con số này thành ngân sách, giá thầu hoặc cam kết tuyệt đối về mọi cá nhân.

Khi đề xuất tần suất, AI cần xem xét tối thiểu:

1. Objective có phải Mức độ nhận biết/Lượt tương tác và giao diện hiện tại có hỗ trợ hay không.
2. Mục đích là duy trì nhịp lặp trung bình (`Mục tiêu`) hay hạn chế lặp quá nhiều (`Giới hạn`).
3. Quy mô tệp, thời gian chạy, số creative và nguy cơ mỏi quảng cáo.
4. Số lần, khoảng ngày và lý do nghiệp vụ; nếu thiếu phải đánh dấu `CẦN ADS THỦ XÁC NHẬN`.

AI không nên mặc định `2 lần / 7 ngày` cho mọi chiến dịch chỉ vì đây là số xuất hiện trong ảnh minh họa.

## 4. Quy tắc lập Planner

Mỗi kế hoạch phải ghi rõ:

```text
Cấp ngân sách: Campaign | Ad set
Chia sẻ ngân sách ad set: Bật | Tắt | Không áp dụng
Loại ngân sách: Ngày | Trọn đời
Số tiền + tiền tệ: ...
Chiến lược giá thầu: Mức cao nhất | Mục tiêu chi phí/kết quả | Giới hạn giá thầu
Giá trị mục tiêu/giới hạn: ... | Không áp dụng
Kiểm soát tần suất chiến dịch: Tắt | Mục tiêu | Giới hạn
Nhịp tần suất: ... lần / ... ngày | Không áp dụng
Lý do kiểm soát tần suất: ...
Điểm Ads thủ xác nhận: objective/performance goal có hỗ trợ lựa chọn này hay không
```

Hai ads chỉ được gom vào cùng ad set khi các thiết lập cấp ad set tương thích. Khi dùng ngân sách chiến dịch, nhiều ad set có thể chung campaign nhưng vẫn phải tách đúng audience, placement, performance goal và các điều kiện bắt buộc khác.

## 5. Trạng thái hỗ trợ của tool

Tại thời điểm tài liệu này được duyệt:

- UI/Planner đang lưu ngân sách ngày hoặc trọn đời theo từng flow.
- Backend publish gửi `daily_budget` hoặc `lifetime_budget` vào **ad set**.
- Backend tạo campaign với chia sẻ ngân sách ad set bị tắt.
- Backend chưa nhận lựa chọn cấp ngân sách campaign/ad set từ Planner.
- Backend chưa có mapping được kiểm thử cho ba lựa chọn giá thầu nói trên.
- Backend chưa nhận hoặc publish kiểm soát tần suất chiến dịch.

Vì vậy AI chỉ được **tư vấn và ghi note bàn giao** cho CBO, chia sẻ ngân sách, chiến lược giá thầu nâng cao hoặc kiểm soát tần suất chiến dịch. Không nói rằng tool đã tạo được các cấu hình đó cho đến khi UI, schema, validation, Meta mapping và tests được hoàn thiện.
