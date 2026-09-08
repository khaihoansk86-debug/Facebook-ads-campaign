# Quy trình phân tích và lập Planner

1. Đọc toàn bộ bài được chọn: nội dung, loại media, số media và link gốc.
2. Mô tả vai trò có thể có của từng creative; không dựa chỉ vào thumbnail.
3. Xác định mục tiêu và tầng phễu trước khi chọn bundle.
4. Tách cấu hình audience thành điều kiện thông thường, bao gồm, loại trừ và Lookalike.
5. Xác định cấp ngân sách Campaign hay Ad set, loại ngân sách ngày/trọn đời, số tiền, lịch, chiến lược giá thầu và kiểm soát tần suất chiến dịch nếu khả dụng.
6. Chỉ gom ads vào cùng ad set khi chúng có cùng mục tiêu hiệu quả, vị trí chuyển đổi, audience, placement, ngân sách/lịch, chiến lược giá thầu và các thiết lập bắt buộc khác. Kiểm soát tần suất ở cấp Campaign phải nhất quán cho các ad set chung chiến dịch.
7. Một flow có thể áp dụng nhiều link. Một link có thể xuất hiện ở nhiều flow nếu có lý do nghiệp vụ rõ.
8. Nêu rõ dùng campaign hiện có hay campaign mới; campaign hiện có phải tương thích objective, cấp ngân sách và chiến lược giá thầu.
9. Ghi riêng: note Content, giải thích AI, note Ads thủ và các điểm cần người duyệt xác nhận.
10. Chỉ tạo bản nháp. Mọi hành động Meta tuân thủ approver, CSRF, idempotency và trạng thái `PAUSED`.

## Khung trả lời đề xuất

```text
Creative: [bài/link]
Vai trò: [tầng phễu và lý do]
Mục tiêu: [mục tiêu đề xuất]
Audience:
- Điều kiện thông thường: ...
- Bao gồm Custom Audience: ...
- Loại trừ Custom Audience: ...
- Lookalike: ...
Placement: ...
Budget: [cấp Campaign/Ad set] · [ngày/trọn đời] · [số tiền/tiền tệ]
Bid strategy: [lựa chọn] · [mục tiêu/giới hạn nếu có]
Campaign frequency: [Tắt/Mục tiêu/Giới hạn] · [số lần/khoảng ngày] · [lý do]
Điểm cần Ads thủ xác nhận: ...
```
