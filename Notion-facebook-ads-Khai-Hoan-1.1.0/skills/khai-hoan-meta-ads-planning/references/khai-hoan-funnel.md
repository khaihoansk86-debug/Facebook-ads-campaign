# Phễu nghiệp vụ Khải Hoàn

## Ánh xạ tầng nghiệp vụ sang mã Planner

- Tầng 1 — Khách lạnh → `cold`.
- Tầng 2 — Khách ấm → `warm`.
- Tầng 3A — Người đã nhắn tin còn phân vân và Tầng 3B — Khách hàng cũ → `hot`.

Các giá trị trên là metadata nội bộ `funnelStage` để Planner phân tầng và cảnh báo; không gửi lên Meta.

## Tầng 1 — Khách lạnh

- Khu vực Phan Thiết và vùng phục vụ thực tế; chủ yếu nữ theo yêu cầu chiến dịch.
- Video có thể ưu tiên lượt xem video/ThruPlay; ảnh hoặc bài viết chọn mục tiêu phù hợp nội dung.
- Có thể dùng điều kiện tuổi, giới tính, sở thích như gợi ý; không tự coi đó là Custom Audience.
- Loại trừ tệp ấm, người đã nhắn tin hoặc khách cũ chỉ khi người lập kế hoạch yêu cầu và tệp thật tồn tại.

## Tầng 2 — Khách ấm

- Người tương tác Trang Facebook, bài viết, Instagram hoặc xem video theo ngưỡng được duyệt.
- Thường hướng đến tin nhắn, nhưng mục tiêu cuối cùng phụ thuộc creative và chiến dịch.
- Ghi rõ nguồn Custom Audience và khoảng lưu; tách tệp người đã nhắn tin nếu cần đo lường riêng.

## Tầng 3A — Người đã nhắn tin còn phân vân

- Dùng nguồn Trang Facebook/người đã nhắn tin khi tài khoản và API hỗ trợ.
- Thông điệp tập trung giải đáp, bằng chứng, ưu đãi hoặc chốt lịch.
- Có thể loại trừ khách đã mua để tránh sai thông điệp.

## Tầng 3B — Khách hàng cũ

- Nguồn có thể là danh sách khách hàng, hoạt động offline, website hoặc nguồn hợp lệ khác.
- Tách khỏi người mới nhắn tin khi mục tiêu là chăm sóc, tái mua hoặc upsell.
- Dữ liệu khách hàng chỉ được sử dụng khi doanh nghiệp có quyền và tuân thủ điều khoản Meta.

## Chuỗi loại trừ gợi ý

- Tầng `cold` nên loại trừ các tệp thuộc tầng `warm` và `hot`.
- Tầng `warm` nên loại trừ các tệp thuộc tầng `hot`.
- Đây là gợi ý để giảm chồng lấn. Chỉ điền hoặc áp dụng khi tệp thật tồn tại và người lập kế hoạch xác nhận; không tự lưu hoặc tự gửi Meta.

AI không tự động áp một phễu ba tầng cho mọi bài. Một creative có thể phù hợp nhiều tầng, nhưng mỗi flow phải giải thích vai trò và tránh chồng lấn ngoài ý muốn.
