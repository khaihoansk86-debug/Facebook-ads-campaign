# Hướng dẫn phát triển Facebook Ads Khải Hoàn

Tài liệu này dành cho developer và AI agent tiếp tục dự án. Đọc [README tổng thể](../README.md) trước để hiểu nghiệp vụ.

## 1. Mục tiêu kỹ thuật

Hệ thống cần giúp nhân viên thao tác nhanh nhưng không làm mất các lớp kiểm soát của Meta. Kiến trúc ưu tiên:

- Một nguồn validation ở backend.
- Frontend dễ dùng cho người không chuyên Ads Manager.
- Nhiều bài có thể dùng chung một flow và gom đúng campaign/ad set.
- Snapshot duyệt có thể truy vết.
- Ghi Meta an toàn, `PAUSED`, retry được và không tạo trùng.
- Tích hợp AI chỉ đưa ra đề xuất có cấu trúc; không tự vượt quyền duyệt.

## 2. Ranh giới module

### HTTP và giao diện

- `web_app.py`: parse request, gọi service, auth/session/CSRF, HTTP status và response JSON.
- `web_ui/index.html`: cấu trúc semantic và các vùng màn hình.
- `web_ui/app.js`: state trình duyệt, render, event, gọi API.
- `web_ui/styles.css`: layout responsive và trạng thái trực quan.

Không đặt logic gọi Graph API trực tiếp trong frontend. Không đưa secret vào HTML/JS hoặc biến môi trường public.

### Nghiệp vụ

- `planner_service.py`: schema và invariant của plan/flow.
- `planner_catalog.py`: đọc catalog JSON tĩnh và persistence overlay bundle người dùng.
- `preset_service.py`: validate/CRUD preset.
- `review_service.py`: review state machine, immutable snapshot và publish ledger.
- `meta_service.py`: adapter Meta Graph API và chuyển plan thành Meta objects.
- `meta_delivery_service.py`: đọc danh sách ads theo cursor an toàn, chuẩn hóa lỗi phân phối và chỉ trả metadata không chứa token.
- `meta_audience_workflow.py`: seam điều phối validate preset trước remote write, tạo tệp Meta theo nguồn được hỗ trợ và lưu preset Planner bằng ID thật.
- `meta_publish_workflow.py`: seam publish review duy nhất; chỉ nhận `PAUSED`, giữ invariant retry và gọi publisher idempotent.
- `creative_preview_service.py`: đọc creative, cache và fallback preview.
- `draft_service.py`, `export_service.py`: đường Notion/CSV dự phòng.

Prompt AI chuẩn được quản lý trong source. Không mở endpoint HTTP để sửa prompt hoặc đặt lại AI cost ledger trong runtime. Tương tự, không tạo endpoint nhận payload Planner mới rồi ghi thẳng Campaign/Ad set/Ad; publish phải đi qua snapshot review đã duyệt.

Nếu thêm hành vi, ưu tiên đặt ở module sở hữu dữ liệu thay vì thêm điều kiện rải rác trong `web_app.py` hoặc `app.js`. HTTP handler không tự lặp/biến đổi catalog, manifest hoặc payload publish; module nghiệp vụ phải trả dữ liệu đã sẵn sàng để response.

Trước khi tách tiếp nhóm đọc/query khỏi `meta_service.py`, phải đưa `MetaConfig`, `MetaClient`, `MetaApiError` và `MetaValidationError` vào một adapter nền độc lập. Không để `meta_service.py` và module read/query import vòng lẫn nhau.

## 3. Mô hình Planner

Một payload gồm danh sách link Facebook, danh sách nguồn nội dung tổng `content_refs` và danh sách `flows`. Flow là một cách chạy áp dụng lên một tập nội dung, thường gồm:

```json
{
  "id": "flow-id",
  "campaign_code": "ENG_BASE",
  "campaign_mode": "new",
  "meta_campaign_id": null,
  "adset_code": "...",
  "link_urls": ["https://www.facebook.com/..."],
  "content_ref_ids": [],
  "audience_codes": ["..."],
  "dataset_code": "...",
  "budget_code": "...",
  "custom_budget_values": {"Ngân sách/ngày": "..."},
  "budget_level": "Ad set",
  "bid_strategy": "Mức cao nhất (Highest volume)",
  "bid_value": null,
  "duration_days": 30,
  "frequency_mode": "Target",
  "frequency_count": null,
  "frequency_window_days": null,
  "start_time": "2026-08-04T09:00",
  "end_time": null,
  "placement_code": "...",
  "creative_mode": "existing_post",
  "content_note": "Ý đồ nội dung từ Content",
  "ai_note": "Gợi ý do ChatGPT/Codex qua MCP tạo",
  "operator_note": "Điểm Ads thủ cần kiểm tra",
  "handoff_status": "READY_FOR_REVIEW"
}
```

Nguồn Notion do GPT gửi thẳng trong phiếu MCP bằng `content_refs` cấp kế hoạch với `type="notion_page"`; flow tham chiếu bằng `content_ref_ids`, để trống `link_urls` và dùng `creative_mode="new_creative"`. URL Notion không được đưa vào `links`, không đi qua hàng chờ Planner và không được gọi qua Meta creative resolver/dry-run. Giữ `source_url` để Ads thủ mở lại folder/view và hoàn thiện trong Ads Manager.

Payload cấp kế hoạch có thêm `plan_note`. Các trạng thái bàn giao flow hợp lệ là `DRAFT`, `READY_FOR_REVIEW`, `NEEDS_CHANGES`, `CONFIRMED`. Backend giới hạn `plan_note` ở 4.000 ký tự và mỗi ghi chú flow ở 2.000 ký tự.

`plan_name` là tên kế hoạch tùy chọn, tối đa 200 ký tự; khác `ad_name` của quảng cáo đơn.
Gợi ý: `Cách lập | Page | Mục tiêu | Chủ đề | YYYY-MM-DD`. Người dùng bấm nút để
điền và có thể sửa; không tự ghi đè hoặc đổi tên tài sản Meta. Tên đi qua live context,
MCP schema/cleaner, preview, review snapshot và danh sách/chi tiết phiếu. Tên có nội dung
thuộc hash phiên bản phiếu; tên vắng/rỗng không thêm khóa snapshot để giữ hash kế hoạch cũ.

`budget_level` là `Campaign` hoặc `Ad set`; ngân sách ngày/trọn đời được lấy từ `custom_budget_values`. `frequency_*` chỉ hợp lệ khi cấp ngân sách là `Campaign` và campaign là Engagement hoặc Awareness. Khi dùng Campaign budget, publisher đặt ngân sách ở Campaign và không lặp lại ngân sách trên từng Ad set.

Đây chỉ là ví dụ cấu trúc; code và catalog hiện tại là nguồn chuẩn cho code hợp lệ.

### Quy tắc gom nhóm

- Nhiều link cùng flow tạo nhiều ads dưới cùng cấu trúc ad set.
- Một link có thể thuộc nhiều flow để chạy nhiều tầng/cách thử.
- Không gom hai flow nếu khác campaign đích, objective, conversion location, performance goal, audience, dataset, budget/lịch hoặc placement.
- Khi xóa link, phải xóa link khỏi mọi flow; flow không còn link phải được loại bỏ.
- Khi sửa flow, giữ ID ổn định nếu có thể để UI và retry dễ truy vết.
- Ghi chú và trạng thái bàn giao không phải cấu hình Meta: không đưa vào `notion_values`, không dùng làm khóa gom nhóm hoặc khóa idempotency publish. Chúng vẫn thuộc review hash vì một lần bàn giao có nội dung ghi chú khác là một phiên bản review khác.

### Campaign có sẵn

Chỉ cho reuse khi campaign:

- thuộc `META_AD_ACCOUNT_ID` hiện tại;
- cùng objective với bundle Planner;
- có trạng thái `ACTIVE` hoặc `PAUSED`;
- còn truy cập được ở thời điểm backend validate/publish.

Không tin hoàn toàn vào ID do browser gửi lên; backend phải kiểm tra lại.

## 4. Catalog và preset

Catalog mặc định chỉ đọc nằm tại `config/planner_bundles.json` với các nhóm chính:

- `campaignBundles`
- `adSetBundles`
- `audiencePresets`
- `datasetPresets`
- `budgetPresets`
- `placementPresets`

Mọi preset do người dùng tạo, sửa hoặc xóa được lưu nguyên tử dưới dạng overlay tại
`.web_state/planner_user_bundles.json`. `load_planner_bundles()` hợp nhất overlay với catalog tĩnh:
upsert thay thế/thêm theo `code`, tombstone giữ việc xóa bundle mặc định, còn preset mặc định mới
trong các bản cập nhật sau vẫn tự xuất hiện. Không ghi dữ liệu runtime trở lại thư mục `config/`.

### Khi thêm campaign/ad set bundle

1. Xác định objective, conversion location và performance goal thật trên Meta.
2. Tạo code ổn định, không dùng label làm ID.
3. Khai báo audience được phép để tránh chọn sai tầng.
4. Nếu publish qua Meta, ánh xạ `adset_code` sang một ad set mẫu đã chạy đúng trong `META_ADSET_TEMPLATE_MAP`.
5. Không bật `META_ALLOW_DEFAULT_TEMPLATE` chỉ để né mapping; chỉ bật nếu mọi bundle thật sự dùng chung cấu hình tối ưu.
6. Thêm test validation và Meta preview/publish tương ứng.

### Khi thêm/sửa preset

- Tách `code`, tên hiển thị và `notionValues`/giá trị kỹ thuật.
- Đối tượng phải phân biệt rõ broad/custom/lookalike.
- “Kiểm soát đối tượng” là giới hạn bắt buộc; “Gợi ý đối tượng” cho phép Meta mở rộng theo cơ chế tối ưu.
- Detailed targeting và exclusion có thể để trống; không ép nhân viên điền khi nghiệp vụ không cần.
- Placement phải mô tả đúng lựa chọn Meta đang hỗ trợ, đặc biệt thiết bị, nền tảng và feed/reels/search.
- Luôn bảo toàn preset người dùng đã lưu; migration cần rõ ràng và có backup/test.
- Test persistence phải chứng minh file catalog tĩnh không đổi và overlay vẫn kế thừa preset mặc định mới.

## 5. Tích hợp Meta

### Đọc bài và creative

Backend resolve link thành `object_story_id`/`effective_object_story_id`. Link numeric có thể xử lý trực tiếp; `pfbid` hoặc permalink cần Page access và có thể phải dò `published_posts`. Link chia sẻ Reel dạng `/share/r/...` được mở bằng GET công khai sang permalink `/reel/...`; nếu Reel không xuất hiện trong `published_posts`, backend dò thêm edge Page `videos` và chỉ chấp nhận `post_id` hợp lệ. Nếu Facebook không cho mở link chia sẻ, lỗi phải hướng dẫn người dùng sao chép URL `/reel/<ID>` thay vì báo chung chung. Nếu Page nằm ngoài BM quảng cáo, cấu hình `META_PAGE_ACCESS_TOKEN` riêng để đọc bài/media/video; token này không được dùng cho tài khoản quảng cáo hay bất kỳ thao tác ghi Meta nào. Khi biến này để trống, backend giữ cơ chế cũ: lấy Page Access Token từ `/me/accounts` bằng `META_ACCESS_TOKEN`. Preview không lấy được không nên chặn lập kế hoạch, nhưng publish bằng bài có sẵn phải resolve được story hợp lệ.

### Tạo tài sản

Thứ tự an toàn:

1. Validate plan và cấu hình backend.
2. Resolve toàn bộ bài có sẵn.
3. Reuse hoặc tạo Campaign `PAUSED`.
4. Tạo Ad set `PAUSED` theo template đã kiểm chứng + ngân sách/lịch/targeting của plan.
5. Tạo creative/ad dùng bài có sẵn và ad `PAUSED`.
6. Ghi ID vào ledger ngay sau từng bước thành công.
7. Trả kết quả từng phần, gồm lỗi cụ thể và số đối tượng đã tạo.

Lệnh đọc Meta dùng timeout ngắn để giao diện phản hồi nhanh; lệnh ghi được chờ lâu hơn
(mặc định 90 giây) vì Meta có thể mất thời gian tạo Creative/Ads. Nếu vẫn lỗi, kết quả
`META_PARTIAL` phải giữ mã lỗi máy đọc được, khả năng retry, hướng xử lý và bảng tiến độ
từng flow gồm các ID Campaign/Ad set/Creative/Ad đã tạo. Retry luôn đi qua cùng review và
ledger; không gửi lại payload bằng đường tắt. Lỗi hợp đồng compiler không thể tự retry phải
được ghi là bàn giao Ads thủ và không được hiển thị như một lỗi mạng có thể thử lại.

Không biến publish thành một transaction giả: Meta không rollback đồng bộ ba cấp. Ledger và báo cáo partial là cơ chế phục hồi chính.

### Meta Compiler

`ads_core/meta_compiler.py` là seam duy nhất dịch Planner/AI sang Meta intent. Interface chính gồm hai pha:

1. `compile_tool_plan(...)`: nhận output đã validate của `planner_service.py`, đọc rule có phiên bản trong `config/meta_ads_business_rules.json` và tạo IR thuần, không gọi Meta.
2. `bind_meta_templates(...)`: gắn tài sản Meta thật và đối chiếu hợp đồng objective/performance goal với `optimization_goal`, `billing_event`, `destination_type` của ad set mẫu.

`meta_service.preview_meta_plan()` điều phối đọc account, bài viết, campaign/template rồi gọi compiler. Publish luôn chạy lại cùng compiler trước bất kỳ lệnh ghi nào. Không thêm mapping Meta trực tiếp trong HTTP handler, frontend hoặc prompt AI. Hợp đồng chưa được duyệt phải chặn đúng flow đó, không fallback sang template gần giống. Dry-run và publisher chạy best-effort: flow hợp lệ vẫn được tạo; flow chưa đủ hợp đồng có thể chỉ tạo Campaign `PAUSED` an toàn rồi ghi bàn giao cho Ads thủ. Chỉ lỗi toàn cục như sai tài khoản, không xác định objective Campaign, token/account không dùng được hoặc yêu cầu khác `PAUSED` mới chặn toàn lô.

Binding ad set mẫu theo từng tài khoản nằm tại `.web_state/meta_template_registry.json` và được `ads_core/meta_asset_registry.py` hợp nhất lên cấu hình môi trường. Registry chỉ áp dụng khi `account_id` khớp tuyệt đối; ID khác tài khoản vẫn bị lớp Meta validation từ chối. Đây là runtime asset binding, không phải nơi định nghĩa quy tắc nghiệp vụ.

Phiên bản compiler đầu tiên hỗ trợ hợp đồng đã duyệt cho `ENG_POST_COLD`, `ENG_VIDEO_COLD` và `ENG_MESSAGE_CONVERSATIONS`. “Mức cao nhất” được chuẩn hóa sang `LOWEST_COST_WITHOUT_CAP` và loại bỏ `bid_amount`; cost goal/bid cap vẫn bị chặn đến khi có mapping được kiểm chứng.

Hợp đồng `LEAD_MESSENGER` dùng Ad set Messenger thật làm nguồn targeting và ghi đè có kiểm soát ba trường semantic sang `LEAD_GENERATION` / `IMPRESSIONS` / `MESSENGER` trước khi đối chiếu. `template_overrides` chỉ chấp nhận `optimization_goal`, `billing_event` và `destination_type`; trường khác phải bị compiler chặn. Nếu token thiếu `pages_messaging`, publisher vẫn tạo Campaign và Ad set `PAUSED`, lưu ID vào ledger rồi bàn giao riêng bước Creative/Ad cho Ads thủ; retry sau khi cấp quyền sẽ tái dùng các ID này.

### Custom Audience

Luồng giao diện chính không clone toàn bộ trình tạo Custom Audience của Meta. Content chọn nguồn và nhập `Ghi chú đối tượng`; note đi qua Planner và hiện trong cây duyệt để Ads thủ cấu hình. Preset cũ có `Đối tượng tuỳ chỉnh` dạng `id:name` vẫn tương thích và tiếp tục map vào targeting.

Hai nguồn đã có luồng tạo trực tiếp là **Trang web** và **Trang Facebook**. Với nguồn website, frontend phải lấy Pixel/Dataset từ `GET /api/meta/pixels`; backend luôn đọc lại danh sách Pixel của đúng ad account và từ chối ID không còn khả dụng trước khi tạo subtype `WEBSITE`. Các nguồn chưa được hỗ trợ sâu chỉ lưu note bàn giao.

`POST /api/meta/audiences/create` là thao tác ghi Meta và luồng HTTP cần:

- phiên approver hợp lệ;
- CSRF token;
- payload xác nhận điều khoản;
- validate preset cục bộ trước khi gọi Meta;
- chỉ lưu preset sau khi Meta trả audience hợp lệ.

### Delivery issues

Dashboard lỗi chỉ đọc. Nó nhóm Campaign → Ad set → Ad, ưu tiên `issues_info` và `ad_review_feedback`, phân loại error/pending/paused và ẩn active healthy ads. Không tự sửa, bật, tắt hoặc xóa.

### Sổ campaign Meta trên Notion

`campaign_tracking_service.py` là nguồn chuẩn cho danh sách vận hành Campaign. Luồng dữ liệu là
Meta (trạng thái thật) → tool (đối chiếu review và tạo deep link) → database Notion riêng
`NOTION_CAMPAIGN_DATA_SOURCE_ID`. Không fallback sang `NOTION_DATA_SOURCE_ID` của draft cũ.

Luồng bàn giao chính là: Planner tạo snapshot → `register_review_work_items()` tạo một dòng bền vững cho mỗi flow → outbox thử báo Notion → Ads thủ tạo Campaign trong Ads Manager → gắn Campaign ID vào đúng flow → tool chỉ GET Meta → outbox cập nhật Notion. Tool là nguồn chuẩn của kế hoạch, Meta là nguồn chuẩn của trạng thái Campaign, còn Notion là bảng tổng quan cho con người.

- `GET /api/meta/campaign-tracking` chỉ đọc Meta và trả campaign `ACTIVE`/`PAUSED` an toàn cho UI.
- `GET /api/meta/campaign-performance` chỉ đọc một Campaign, cây Ad set/Ad và các breakdown ngày, tuổi/giới tính, địa lý, vị trí, thiết bị; MCP `get_meta_campaign_performance` dùng cùng service cho GPT phân tích.
- `POST /api/notion/campaign-sync` yêu cầu phiên nội bộ + CSRF, đọc Meta lại rồi upsert Notion.
- `GET /api/campaign-work-items` đọc sổ flow; `POST /api/campaign-work-items/{key}/attach` chỉ GET Campaign/Ads từ Meta để kiểm tra account, Page và objective trước khi gắn; `POST /api/campaign-work-items/sync` đọc lại Meta rồi flush outbox Notion.
- `POST /api/reviews` phải lưu phiếu và work item trước khi thử gọi Notion. Lỗi Notion được ghi vào outbox để retry, không được rollback hoặc làm mất phiếu.
- Chỉ tạo dòng mới cho campaign `ACTIVE`; dòng đã tồn tại vẫn được cập nhật khi campaign chuyển `PAUSED`.
- Chỉ `Campaign ID Meta` và `Mở phiếu` trong `NOTION_MACHINE_FIELDS` được cập nhật; cột `Ads thủ` do con người quản lý phải giữ nguyên.
- `PLANNER_PUBLIC_BASE_URL` tạo link `/?view=reviews&review_id=...` khi có phiếu, nếu không dùng `/?view=delivery&campaign_id=...`.
- Lỗi hoặc thiếu cấu hình Notion không được che danh sách Meta và bảng quảng cáo lỗi.

Database **Quản lý Campaign** cố ý chỉ có bốn cột: `Campaign` (title), `Ads thủ`
(People), `Campaign ID Meta` (rich text) và `Mở phiếu` (URL). Mọi chi tiết Page,
flow, số quảng cáo, trạng thái, kết quả và lỗi Meta ở trong tool; schema sync sẽ dọn
các cột kỹ thuật cũ khỏi database Notion.
`scripts/setup_campaign_tracking_notion.py --write-env` tạo đúng schema và chỉ ghi
`NOTION_CAMPAIGN_DATA_SOURCE_ID` hoặc `NOTION_CAMPAIGN_DATABASE_ID`; nếu cấu hình cha đang là
Database ID, script resolve Page cha trước khi tạo. `--sync-now` là smoke test vận hành đọc Meta
rồi upsert Notion, không phát lệnh ghi Meta.

## 6. Review, auth và CSRF

### Review invariant

- `submit_review` lưu snapshot đã validate.
- `decide_review` chỉ cho chuyển trạng thái hợp lệ.
- `publish_review` chỉ publish bản đã `APPROVED`.
- Không publish payload mới do browser thay thế sau duyệt.
- Cùng yêu cầu retry phải reuse ledger, không tạo lại Meta object đã có ID.

### Session approver

- `GET /api/auth/me` tự cấp phiên duyệt nội bộ, không nhận tên hoặc khóa từ trình duyệt.
- Cookie phải là `HttpOnly`, `SameSite=Strict`; thêm `Secure` khi đi qua HTTPS.
- Tất cả POST nhạy cảm phải kiểm tra CSRF.
- Xóa phiên phải xóa cookie; lần mở khu vực duyệt tiếp theo sẽ tự cấp phiên mới.
- Không trả secret/signing material trong API status.

Phiên tự động không định danh riêng từng nhân viên. Vì vậy chế độ này chỉ dành cho LAN tin cậy; nếu mở Internet phải đặt sau reverse proxy có HTTPS và authentication nhân viên.

## 7. API và lỗi

Quy ước hiện tại:

- Response thành công có `{"ok": true, ...}`.
- Response lỗi có `{"ok": false, "error": "..."}`.
- Validation đầu vào: 400.
- Chưa đăng nhập/CSRF/quyền: 403; credential sai có thể là 401.
- Xung đột review state: 409.
- Meta upstream lỗi: 502.
- Thiếu cấu hình server: dùng 4xx/503 phù hợp, không lộ giá trị secret.

Khi thêm endpoint:

1. Đặt tên theo resource, không theo nút UI.
2. Validate kiểu và giới hạn kích thước payload.
3. Xác định endpoint đọc hay ghi và bắt auth/CSRF đúng mức.
4. Không trả raw exception chứa token/request URL.
5. Thêm test handler và test service riêng.
6. Cập nhật bảng API trong README nếu endpoint có ý nghĩa nghiệp vụ mới.

## 8. UI/UX conventions

- Ngôn ngữ người dùng là tiếng Việt rõ nghĩa; code/ID kỹ thuật giữ ASCII ổn định.
- Một thời điểm chỉ trình bày một flow đang cấu hình; nhiều link có thể được chọn cho flow đó.
- Luôn cho thấy số bài đang chọn và tóm tắt flow đã tạo.
- Có thao tác sửa, nhân bản, xóa flow; xóa link không để state mồ côi.
- Preview lỗi phải có fallback dễ hiểu và không làm vỡ layout.
- Cấu trúc review phải giống mô hình Meta ba cấp để người duyệt đối chiếu nhanh.
- Cảnh báo rõ khi hành động sẽ gọi Meta; nút publish không đồng nghĩa bật chạy.
- Kiểm tra desktop và mobile. Tránh bảng ngang không cuộn hoặc modal không đóng được.

## 9. Tích hợp AI trong tương lai

Mục tiêu AI là đọc nội dung/loại media rồi gợi ý tầng phễu, objective, performance goal, audience, placement, ngân sách thử nghiệm và giải thích. AI không được tự bịa code preset hoặc gọi Meta ghi.

Kiến trúc đề xuất:

```text
Creative đã chuẩn hóa
  → backend tạo prompt có catalog + quy tắc phễu
  → OpenAI Responses API với Structured Outputs
  → validate JSON bằng schema + catalog hiện tại
  → hiển thị “đề xuất”, người dùng sửa/chấp nhận
  → quy trình review bình thường
```

Yêu cầu:

- `OPENAI_API_KEY` chỉ ở backend.
- Gửi nội dung cần thiết, không gửi token/PII không cần thiết.
- Có giới hạn số bài/batch, timeout, retry và theo dõi chi phí.
- Cache theo creative ID/nội dung/model/prompt version.
- Lưu cả đề xuất, lý do, model và prompt version để audit.
- Nếu AI lỗi, Planner thủ công vẫn hoạt động.
- Không mô tả AI là “tự học” nếu chỉ lưu note. Muốn cải thiện phải có bộ dữ liệu feedback, versioned rules/evals và quy trình duyệt thay đổi skill/prompt.

### Gói bàn giao ChatGPT Web

- `ads_core/chatgpt_package_service.py` là nguồn chuẩn cho việc tạo manifest, tải media, giới hạn dung lượng và kiểm tra kết quả nhập.
- ZIP chỉ chứa dữ liệu bài viết, catalog công khai, hướng dẫn, template kết quả và media đã kiểm tra MIME/checksum; tuyệt đối không chứa token hay cấu hình bí mật.
- Một `post_id` đại diện một bài. Nhiều ảnh, poster hoặc video nằm dưới bài đó và không tự biến thành nhiều ads.
- Chỉ tải media HTTPS từ hostname Facebook/`fbcdn.net`; tối đa 30 bài, 8 MB/ảnh, 50 MB/video và 80 MB media/gói.
- Backend không giải nén ZIP người dùng tải lên. File nhập là JSON dưới giới hạn HTTP, phải khớp package đã xuất và được `preview_plan()` validate trước khi frontend áp dụng.
- Import luôn tạo flow `DRAFT`, `creative_mode=existing_post`, `campaign_mode=new`; không gọi Meta và không bỏ qua review.

## 9.1. MCP dùng chung trong LAN và ChatGPT app

- `GET /api/meta/connection-assets` và MCP `get_meta_connection_assets` dùng chung
  service đọc danh sách tài khoản/Page, chỉ GET Meta, phân trang bằng cursor và
  whitelist dữ liệu không có token. Lỗi một danh sách trả `warnings`, giữ danh sách còn lại.
- `get_page_posts` nhận `page_id` tùy chọn (ID số); không truyền thì giữ Page mặc định.
  Giao diện Kết nối Meta chọn Page để mở cửa sổ lấy bài, không đổi tài khoản chung.
  Đây chưa phải bộ chuyển tài khoản đa tenant; dữ liệu vận hành vẫn theo cấu hình backend.

- Transport HTTP nằm trong `ads_core/mcp_http_transport.py`; `mcp_server.py` chỉ chọn transport và tiếp tục dùng các service nghiệp vụ hiện có.
- Endpoint `/mcp` bắt buộc Bearer token riêng theo từng nhân viên. Backend phải ghi đè `requested_by`/`submitted_by` bằng identity đã xác thực; không tin tên do client hoặc mô hình gửi.
- Không thêm tool approve, publish, activate hoặc delete Meta vào MCP. Mọi thao tác ghi Meta tiếp tục đi qua web review, CSRF, compiler và trạng thái `PAUSED`.
- MCP LAN không được mở trực tiếp ra Internet. Cổng `8765` chỉ dành cho `LocalSubnet` trên Windows profile `Private`; triển khai Internet phải có HTTPS, reverse proxy và authentication riêng.
- Secret `MCP_LAN_TOKENS_JSON` chỉ ở `.env`, không được commit, in log hoặc gửi xuống frontend.
- Chế độ HTTPS dùng `MCP_AUTH_MODE=oauth`, protected-resource metadata, `securitySchemes` theo từng tool và runtime challenge `mcp/www_authenticate`. JWT phải kiểm tra RS256, issuer, audience/resource, hạn, subject, scope và organization gate khi được cấu hình.
- Chính sách tool đọc/ghi phải có một nguồn chuẩn dùng chung giữa phần quảng bá scope và phần enforcement. Danh tính HTTP đã xác thực phải ghi đè actor do mô hình gửi; audit OAuth giữ `sub`/`org_id` nhưng không bao giờ giữ token.
- MCP quảng bá extension `io.modelcontextprotocol/skills`. Catalog skill chỉ được đọc các file đã duyệt dưới `skills/khai-hoan-meta-ads-planning/`, trả digest SHA-256 và không nhận đường dẫn filesystem từ client.
- Secure MCP Tunnel dùng cho pilot/developer mode riêng tư. Phát hành công khai cần MCP HTTPS ổn định, OAuth, domain verification và OpenAI review; không dùng tunnel làm endpoint công khai.

## 10. Kiểm thử

### Unit/API/UI contract

```powershell
& 'C:\Users\Admin\AppData\Local\Python\pythoncore-3.14-64\python.exe' -m unittest discover -s tests -p 'test_*.py'
```

Ưu tiên chạy file test gần module sửa trước, sau đó chạy discover. Tests dùng `unittest`, không giả định `pytest` đã được cài.

Trên máy vận hành đã có bundle người dùng trong `.web_state/`, phải cách ly
fixture test khỏi runtime overlay:

```powershell
$env:PLANNER_USER_BUNDLES_PATH='disabled'
& 'C:\Users\Admin\AppData\Local\Python\pythoncore-3.14-64\python.exe' -m unittest discover -s tests -p 'test_*.py'
Remove-Item Env:PLANNER_USER_BUNDLES_PATH
```

Không xóa hoặc sửa `.web_state/planner_user_bundles.json` chỉ để làm test chạy qua.

### JavaScript syntax

```powershell
node --check web_ui/app.js
node --check tests/e2e/planner.spec.js
```

### Playwright

Khởi động server hoặc dùng script của dự án:

```powershell
npm install
npm run test:e2e
```

Nếu server đã chạy:

```powershell
$env:PLAYWRIGHT_EXTERNAL_SERVER='1'
node node_modules/@playwright/test/cli.js test tests/e2e/planner.spec.js
```

Live Meta E2E chỉ khi chủ dự án cho phép rõ ràng. Giữ `LIVE_META_TEST` tắt mặc định.

### Checklist regression nghiệp vụ

- Import bài theo ngày → chọn tất cả → link xuất hiện đủ.
- Xóa một link → selection và mọi flow cập nhật đúng.
- Một flow + nhiều link → số ads đúng, cùng ad set.
- Một link + nhiều flow → xuất hiện trong từng nhánh đúng.
- Existing campaign chỉ hiện cùng objective và được backend kiểm tra lại.
- Review tree đúng campaign/ad set/ad, snapshot không đổi.
- Reject không publish; approve chưa tự publish.
- Publish tạo `PAUSED`; retry không tạo trùng.
- Một ad lỗi trả partial và các ad còn lại vẫn có kết quả.
- Delivery scan ẩn active healthy, hiển thị lỗi/review/paused và Ads Manager link.
- Session approver đóng/mở/logout được; request sai CSRF bị chặn.

## 11. Git và dữ liệu người dùng

- Luôn xem `git status --short` trước khi sửa.
- Worktree có thể đang dirty; không revert thay đổi của người dùng.
- Không format hoặc rewrite toàn bộ `planner_bundles.json` nếu không cần.
- Không commit `.env`, `.web_state`, exports, cache, build, token hoặc ảnh chụp chứa secret.
- Không dùng `git reset --hard` hoặc checkout phá thay đổi.
- Mỗi thay đổi nên có diff nhỏ, test tương ứng và ghi rõ phần chưa kiểm chứng live.

## 12. Definition of Done

Một thay đổi được coi là hoàn tất khi:

1. Đúng nghiệp vụ và không phá các invariant an toàn.
2. Backend validate mọi dữ liệu ảnh hưởng Meta.
3. UI có trạng thái loading/error/empty/success hợp lý.
4. Unit/API/UI-contract liên quan qua.
5. E2E liên quan qua hoặc giới hạn môi trường được nêu bằng bằng chứng.
6. `git diff --check` sạch và diff không chứa secret.
7. README/dev guide/feature note được cập nhật nếu hành vi người dùng hoặc vận hành thay đổi.
