# Vị trí quảng cáo và thiết bị

Phiên bản giao diện được ghi nhận: `2026-08-19`.

## 1. Các lớp lựa chọn

AI và người lập kế hoạch phải tách vị trí quảng cáo thành bốn lớp:

1. **Thiết bị**: tất cả thiết bị hoặc chỉ di động theo lựa chọn giao diện đang khả dụng.
2. **Nền tảng**: Facebook, Instagram, Messenger, Audience Network hoặc tổ hợp được Meta hỗ trợ.
3. **Vị trí hiển thị**: ví dụ Bảng feed, Reels hoặc Kết quả tìm kiếm trên Facebook.
4. **Ghi chú hệ điều hành**: Android/iOS và phiên bản nếu đây là yêu cầu bàn giao; note không tự biến thành cấu hình Meta cho đến khi backend có mapping đã kiểm thử.

Không coi tên nền tảng và tên vị trí hiển thị là cùng một trường. Một vị trí chỉ hợp lệ khi nền tảng tương ứng được chọn và Meta đang hỗ trợ tổ hợp đó cho objective, creative, tài khoản và thời điểm triển khai.

## 2. Cách AI suy luận

- Bắt đầu từ mục tiêu, nơi chuyển đổi và loại creative; không chọn placement chỉ vì đó là preset quen dùng.
- Video dọc có thể phù hợp Reels, nhưng AI phải kiểm tra tỷ lệ/loại media thực tế và không tự loại Feed nếu người dùng chưa yêu cầu.
- Khi người dùng nói “chỉ chạy Facebook trên di động”, AI ghi thiết bị `Di động`, nền tảng `Facebook`, sau đó làm rõ các vị trí Facebook cần dùng.
- Khi người dùng nói Feed/Reels/Kết quả tìm kiếm, AI giữ ba lựa chọn thành danh sách vị trí; không đổi thành ba ad set nếu các thiết lập ad set khác vẫn giống nhau.
- Android/iOS là note bàn giao nếu tool chưa có mapping kỹ thuật. Không khẳng định note đã được publish lên Meta.
- Nếu một vị trí không khả dụng với objective/creative, đánh dấu `CẦN ADS THỦ XÁC NHẬN` thay vì bịa tổ hợp thay thế.

## 3. Khung ghi trong Planner

```text
Thiết bị: Tất cả | Di động
Nền tảng: ...
Vị trí hiển thị theo từng nền tảng: ...
Ghi chú Android/iOS: ... | Không áp dụng
Lý do: ...
Điểm Ads thủ xác nhận: tổ hợp có khả dụng với objective, creative và tài khoản hay không
```

Tool là nơi mô tả và bàn giao ý định placement, không cần dựng lại mọi nhánh chi tiết của Ads Manager. Ads thủ xác nhận cấu hình cuối trước khi publish và mọi tài sản do tool tạo vẫn ở trạng thái `PAUSED`.
