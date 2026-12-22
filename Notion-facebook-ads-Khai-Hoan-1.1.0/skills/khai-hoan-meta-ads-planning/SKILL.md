---
name: khai-hoan-meta-ads-planning
description: Phân tích yêu cầu Meta Ads của Khải Hoàn, phân loại cấu hình đối tượng, nguồn Custom Audience, Lookalike, phễu lạnh-ấm-nóng và chuyển thành bản nháp Planner có giải thích. Dùng khi AI cần tư vấn, đào tạo, tạo bundle đối tượng, đánh giá creative, lập hoặc kiểm tra flow quảng cáo trong tool Khải Hoàn.
---

# Khải Hoàn Meta Ads Planning

## Quy trình bắt buộc

1. Đọc [product-principles.md](references/product-principles.md) trước khi đề xuất thay đổi workflow.
2. Đọc [meta-ads-manager-ui-standard.md](references/meta-ads-manager-ui-standard.md) (và [meta-ui-update-protocol.md](references/meta-ui-update-protocol.md) khi nghi ngờ Meta đổi giao diện) để nắm chính xác toàn bộ màn hình, dropdown, tùy chọn Advantage+ vs Thủ công và giới hạn API thật của Meta Ads Manager — không cần chạy quét lại UI mỗi phiên.
3. Với yêu cầu về đối tượng, đọc đầy đủ [audience-taxonomy.md](references/audience-taxonomy.md).
3. Với Planner hoặc phân tầng khách hàng, đọc [khai-hoan-funnel.md](references/khai-hoan-funnel.md) và [planner-analysis.md](references/planner-analysis.md).
4. Với ngân sách hoặc giá thầu, đọc đầy đủ [budget-and-bidding.md](references/budget-and-bidding.md).
5. Với vị trí quảng cáo, đọc đầy đủ [placement-planning.md](references/placement-planning.md).
6. Khi cần đối chiếu cách suy luận, đọc [decision-examples.md](references/decision-examples.md).
7. Khi dùng hình đào tạo, đọc [image-guide.md](references/image-guide.md); phân biệt sơ đồ tái dựng với ảnh chụp Meta.

## Công cụ đọc bắt buộc

- `get_meta_connection_assets`: đọc tài khoản đang cấu hình (`account_id`) và danh sách tài khoản/Page token nhìn thấy trước khi chọn Page cho kế hoạch. Chỉ dùng ID trả về; nếu có nhiều Page, hỏi người dùng chọn đúng Page. `warnings` nghĩa là kết quả có thể chưa đầy đủ. Page nhìn thấy không đồng nghĩa Page thuộc tài khoản đó, và `has_token` không chứng minh mọi quyền đăng quảng cáo. Tool chỉ đọc, không đổi tài khoản toàn hệ thống và không nhận/trả token. Người dùng thêm Page bằng cách cấp quyền cho System User trong BM rồi bấm **Kết nối Meta → Làm mới danh sách**; không yêu cầu thay token nếu chưa có bằng chứng token hỏng.

- `get_planning_context`: gọi trước khi tư vấn hoặc tạo dữ liệu để đọc catalog, live context, bài/flow đang chọn, review và lỗi Meta hiện có.
- `get_funnel_map`: gọi trước khi tư vấn khi `live_planner_context.planner_mode == 'funnel'` để đọc đúng sơ đồ phễu, tầng còn thiếu (`gaps`) và nguy cơ chồng lấn (`overlaps`).
- `get_creative_previews`: gọi với danh sách link hoặc post ID tường minh khi cần đọc nội dung, loại và media của creative; không suy luận creative chỉ từ tên hoặc thumbnail.
- `preview_meta_publish_contract`: gọi trước `submit_planner_review` khi flow dùng bài Facebook để kiểm tra dry-run hợp đồng Meta. Không gọi cho flow chỉ dùng nguồn Notion vì đó là phiếu Ads thủ tự triển khai.
- `get_campaign_work_items`: gọi khi cần biết flow nào đang chờ Ads thủ, đã gắn Campaign nào, Page nào và Notion đã nhận phiếu chưa.
- `get_meta_ads_analysis`: gọi khi người dùng hỏi toàn cảnh hiệu quả tài khoản hoặc cần biết Campaign/quảng cáo nào nên tiếp tục theo dõi, kiểm tra phân phối, xem xét tạm dừng/mở lại hay thử nội dung mới. Luôn nêu khoảng thời gian, bằng chứng số liệu và mức chắc chắn; đây là gợi ý hỗ trợ, không phải lệnh tự động.
- `get_meta_campaign_performance`: gọi khi người dùng hỏi hiệu quả một Campaign thật trên Meta. Chọn khoảng thời gian rõ ràng; đọc cây Campaign → Nhóm quảng cáo → Quảng cáo và các bảng ngày, tuổi/giới tính, địa lý, vị trí, thiết bị trước khi kết luận.
- `attach_meta_campaign_to_flow`: chỉ gọi sau khi người dùng/Ads thủ cung cấp Campaign ID đã tạo trên Meta. Tool dùng GET để đối chiếu tài khoản, Page và objective; cảnh báo lệch nhưng không sửa Campaign.
- `sync_campaign_register`: gọi khi người dùng yêu cầu làm mới trạng thái Campaign và sổ Notion. Tool chỉ đọc Meta; không publish, bật, tắt hoặc xóa tài sản.

## Quy tắc tên kế hoạch

Khi lấy bài từ Page qua MCP: gọi `get_meta_connection_assets`, xác nhận Page với
người dùng, rồi truyền đúng `page_id` vào `get_page_posts` cùng khoảng ngày.
Bỏ trống `page_id` chỉ khi người dùng muốn Page mặc định. Với bài Facebook, giữ
Page trong `link_metadata`; với nguồn Notion, giữ `page_id/page_name` trong
`content_refs`. Không sửa cấu hình tài khoản chung để chọn Page cho một phiếu.

- Gợi ý `plan_name` theo mẫu `Cách lập | Page | Mục tiêu | Chủ đề | YYYY-MM-DD`, tối đa 200 ký tự; ngày theo Việt Nam.
- Cách lập: Tự do, Phễu hoặc Nguồn đối tượng. Dùng Page, mục tiêu và chủ đề đã được người dùng xác nhận, không bịa thông tin thiếu.
- Người dùng có thể sửa tên. Luôn giữ tên đã sửa; chỉ đề xuất thay khi được yêu cầu. Đọc `live_planner_context.plan_name` nếu lập tiếp trên web.
- Gửi `plan_name` trong preview và submit cùng một giá trị. Đây là tên phiếu, không phải `ad_name` (tên quảng cáo đơn), không tự đổi tên Campaign trên Meta.
- Không đưa ngân sách, trạng thái chạy hoặc tên nhân viên vào tên kế hoạch.

## Luồng nguồn Notion

- Khi người dùng giao nội dung theo folder/view Notion, dùng Notion connector để đọc chiến lược hoặc cấu trúc khi được phép; không yêu cầu GET từng bài qua Meta.
- Sau khi đọc đúng folder/database/view người dùng chỉ định, đưa **tên + link của từng bài** thuộc tầng phễu vào `content_refs` với `type="notion_page"`, giữ `source_url`/`source_name`; gán bài vào flow bằng `content_ref_ids` và dùng `creative_mode="new_creative"`.
- Gọi `preview_planner_plan`; sau khi người dùng xác nhận cây kế hoạch, gọi `submit_planner_review` để tạo thẳng phiếu **Mới giao** cho Ads thủ. Không đưa nguồn Notion vào hàng chờ hoặc tab nhập của Planner web.
- `send_notion_sources_to_planner` chỉ là đường tương thích với Planner cũ. Không dùng tool đó trong luồng mới khi người dùng đã yêu cầu tạo phiếu trực tiếp.
- Không đưa URL Notion vào `links`, không gọi `get_creative_previews` cho URL Notion và không xem nguồn Notion là creative đã sẵn sàng publish.
- Phiếu chuyển ý định, tầng phễu, link nguồn và đúng các link bài người dùng đã chọn. Ads thủ mở thẳng từng bài Notion và hoàn thiện quảng cáo trong Ads Manager.
- Khi gửi phiếu, mỗi flow vẫn tạo một dòng công việc nội bộ để giữ liên kết Meta chính xác. Lớp hiển thị Notion gom theo `review_id + campaign_code`, nên mỗi Campaign trong phiếu chỉ có một dòng tổng quan với số nhóm và số quảng cáo. Notion lỗi không làm mất phiếu; lần đồng bộ sau sẽ thử lại.
- Sau khi Ads thủ tạo Campaign, gắn Campaign ID vào đúng dòng flow. Meta là nguồn chuẩn của trạng thái và số liệu; Notion chỉ là bảng tổng quan cho con người.

## Công cụ quản lý preset

- Luôn gọi `get_saved_presets` đúng loại trước khi tạo, sửa hoặc xóa để kiểm tra mã, nguồn gốc và tránh thao tác nhầm.
- Với tệp đối tượng, phải đọc riêng hai lớp metadata: `originLabel` cho biết preset do tool, Meta đồng bộ hay người dùng tạo; `metaAssetState`/`metaAssetLabel` cho biết preset có thật sự tham chiếu tài sản Meta hay chưa. Preset người dùng tạo vẫn có thể mang nhãn `Có tài sản Meta` nếu đã gắn ID Custom Audience hoặc Pixel/Dataset.
- `delete_saved_preset` chỉ xóa preset lưu trong Planner sau khi người dùng xác nhận rõ (`confirm_delete=true`). Preset có nguồn Meta/hệ thống là chỉ đọc và phải được giữ nguyên.
- Xóa preset trong Planner không xóa Custom Audience, Campaign, Ad set, Ads hay bất kỳ tài sản nào trên Meta.

`funnelStage` là metadata nội bộ của Planner với các giá trị `cold`, `warm`, `hot` hoặc `unknown`. Trường này chỉ dùng để phân tầng, lọc gợi ý và cảnh báo phễu; không gửi `funnelStage` lên Meta.

## Cách phân tích

- Tách yêu cầu thành: mục tiêu, tầng phễu, creative, điều kiện đối tượng thông thường, Custom Audience bao gồm, Custom Audience loại trừ, Lookalike, vị trí quảng cáo, cấp ngân sách, loại ngân sách, chiến lược giá thầu, kiểm soát tần suất chiến dịch và ghi chú bàn giao.
- Không coi `Tệp rộng`, `Đối tượng tùy chỉnh` và `Đối tượng tương tự` là ba màn hình loại trừ nhau trong Meta. Đây chỉ có thể là nhãn rút gọn của tool.
- Giải thích lý do bằng dữ kiện người dùng cung cấp. Không tự thêm sở thích, tệp loại trừ, khoảng lưu hoặc nguồn dữ liệu như một sự thật.
- Nếu thiếu nguồn Custom Audience, khoảng lưu, Page/tài sản hoặc điều kiện Lookalike, đánh dấu `CẦN ADS THỦ XÁC NHẬN`.
- Chỉ chọn mã bundle tồn tại trong catalog được cung cấp. Không bịa ID Meta.
- Tạo bản nháp để con người duyệt; không tự publish, bật, tắt hoặc xóa tài sản Meta.
- Không kết luận bật/tắt chỉ từ một chỉ số. Với dữ liệu hiệu quả, phải nêu phạm vi thời gian, đối tượng đang so sánh và bằng chứng; mọi thay đổi trạng thái cần Ads thủ xác nhận trong Ads Manager.

## Đầu ra tư vấn tối thiểu

Trình bày ngắn gọn:

1. Điều AI hiểu từ yêu cầu.
2. Cấu hình đề xuất theo từng thành phần.
3. Lý do chọn.
4. Dữ liệu còn thiếu hoặc giả định.
5. Việc Content, Ads thủ và người duyệt cần làm tiếp.
