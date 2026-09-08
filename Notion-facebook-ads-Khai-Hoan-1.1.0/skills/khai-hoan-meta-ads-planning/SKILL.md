---
name: khai-hoan-meta-ads-planning
description: Phân tích yêu cầu Meta Ads của Khải Hoàn, phân loại cấu hình đối tượng, nguồn Custom Audience, Lookalike, phễu lạnh-ấm-nóng và chuyển thành bản nháp Planner có giải thích. Dùng khi AI cần tư vấn, đào tạo, tạo bundle đối tượng, đánh giá creative, lập hoặc kiểm tra flow quảng cáo trong tool Khải Hoàn.
---

# Khải Hoàn Meta Ads Planning

## Quy trình bắt buộc

1. Đọc [product-principles.md](references/product-principles.md) trước khi đề xuất thay đổi workflow.
2. Với yêu cầu về đối tượng, đọc đầy đủ [audience-taxonomy.md](references/audience-taxonomy.md).
3. Với Planner hoặc phân tầng khách hàng, đọc [khai-hoan-funnel.md](references/khai-hoan-funnel.md) và [planner-analysis.md](references/planner-analysis.md).
4. Với ngân sách hoặc giá thầu, đọc đầy đủ [budget-and-bidding.md](references/budget-and-bidding.md).
5. Với vị trí quảng cáo, đọc đầy đủ [placement-planning.md](references/placement-planning.md).
6. Khi cần đối chiếu cách suy luận, đọc [decision-examples.md](references/decision-examples.md).
7. Khi dùng hình đào tạo, đọc [image-guide.md](references/image-guide.md); phân biệt sơ đồ tái dựng với ảnh chụp Meta.

## Công cụ đọc bắt buộc

- `get_planning_context`: gọi trước khi tư vấn hoặc tạo dữ liệu để đọc catalog, live context, bài/flow đang chọn, review và lỗi Meta hiện có.
- `get_funnel_map`: gọi trước khi tư vấn khi `live_planner_context.planner_mode == 'funnel'` để đọc đúng sơ đồ phễu, tầng còn thiếu (`gaps`) và nguy cơ chồng lấn (`overlaps`).
- `get_creative_previews`: gọi với danh sách link hoặc post ID tường minh khi cần đọc nội dung, loại và media của creative; không suy luận creative chỉ từ tên hoặc thumbnail.
- `preview_meta_publish_contract`: gọi trước `submit_planner_review` để kiểm tra dry-run hợp đồng Meta và sửa lỗi cấu hình trước khi gửi người duyệt.

`funnelStage` là metadata nội bộ của Planner với các giá trị `cold`, `warm`, `hot` hoặc `unknown`. Trường này chỉ dùng để phân tầng, lọc gợi ý và cảnh báo phễu; không gửi `funnelStage` lên Meta.

## Cách phân tích

- Tách yêu cầu thành: mục tiêu, tầng phễu, creative, điều kiện đối tượng thông thường, Custom Audience bao gồm, Custom Audience loại trừ, Lookalike, vị trí quảng cáo, cấp ngân sách, loại ngân sách, chiến lược giá thầu, kiểm soát tần suất chiến dịch và ghi chú bàn giao.
- Không coi `Tệp rộng`, `Đối tượng tùy chỉnh` và `Đối tượng tương tự` là ba màn hình loại trừ nhau trong Meta. Đây chỉ có thể là nhãn rút gọn của tool.
- Giải thích lý do bằng dữ kiện người dùng cung cấp. Không tự thêm sở thích, tệp loại trừ, khoảng lưu hoặc nguồn dữ liệu như một sự thật.
- Nếu thiếu nguồn Custom Audience, khoảng lưu, Page/tài sản hoặc điều kiện Lookalike, đánh dấu `CẦN ADS THỦ XÁC NHẬN`.
- Chỉ chọn mã bundle tồn tại trong catalog được cung cấp. Không bịa ID Meta.
- Tạo bản nháp để con người duyệt; không tự publish, bật, tắt hoặc xóa tài sản Meta.

## Đầu ra tư vấn tối thiểu

Trình bày ngắn gọn:

1. Điều AI hiểu từ yêu cầu.
2. Cấu hình đề xuất theo từng thành phần.
3. Lý do chọn.
4. Dữ liệu còn thiếu hoặc giả định.
5. Việc Content, Ads thủ và người duyệt cần làm tiếp.
