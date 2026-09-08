# Hướng dẫn bắt buộc cho AI agent

Phạm vi áp dụng: toàn bộ workspace `facebook ads khaihoan/`.

## Trước khi làm việc

0. Bắt buộc đọc và tuân thủ toàn bộ [QUY-TAC-LAM-VIEC-CODEX.md](Notion-facebook-ads-Khai-Hoan-1.1.0/QUY-TAC-LAM-VIEC-CODEX.md), đồng thời báo cáo theo đúng mẫu tại quy tắc 10.
1. Đọc [README.md](README.md) để hiểu sản phẩm, vai trò, luồng duyệt và giới hạn hiện tại.
2. Đọc [docs/DEVELOPMENT_GUIDE.md](docs/DEVELOPMENT_GUIDE.md) trước khi sửa code.
3. Nếu công việc liên quan UI/nghiệp vụ, đọc [docs/PROJECT_FEATURE_NOTE.md](docs/PROJECT_FEATURE_NOTE.md).
4. Ứng dụng chính nằm tại `Notion-facebook-ads-Khai-Hoan-1.1.0/`; `ads-dashboard/` là sản phẩm phụ tách biệt.
5. Vì repository có `.codegraph/`, dùng `codegraph explore "..."` trước khi grep/đọc rộng để tìm symbol, call path và blast radius.
6. Chạy `git status --short` và giữ nguyên mọi thay đổi không thuộc nhiệm vụ. Không reset, checkout hoặc ghi đè cấu hình người dùng.

## Bộ kiến thức Meta Ads chuẩn

- Khi công việc liên quan đối tượng, creative, Planner, phễu hoặc vị trí quảng cáo, đọc và làm theo [`khai-hoan-meta-ads-planning/SKILL.md`](Notion-facebook-ads-Khai-Hoan-1.1.0/skills/khai-hoan-meta-ads-planning/SKILL.md).
- Tài liệu nghiệp vụ chuẩn nằm trong thư mục `references/` của skill; sơ đồ đào tạo nằm trong `assets/` và không được coi là ảnh chụp Meta nguyên bản.
- Quy tắc máy đọc nằm tại `config/meta_ads_business_rules.json`. Không tạo quy tắc mới từ phản hồi runtime nếu chưa được con người duyệt và cập nhật phiên bản trong source.
- Nếu prompt cũ, nhãn UI hoặc kiến thức chung mâu thuẫn với bộ kiến thức đã duyệt, ưu tiên bộ kiến thức đã duyệt và ghi rõ điểm chưa chắc chắn cho Ads thủ xác nhận.

## Quy tắc kiến trúc & Phân tầng nghiêm ngặt

- `web_app.py` chỉ điều phối HTTP/auth/error (Lean Dispatcher); **tuyệt đối không viết logic nghiệp vụ, lặp mảng hay gọi API trực tiếp trong HTTP Handler**. Mọi xử lý nghiệp vụ bắt buộc nằm trong `ads_core/` hoặc `ai_core/`.
- `planner_service.py` là nguồn chuẩn cho validation và preview plan.
- `config/planner_bundles.json` là dữ liệu nghiệp vụ thật; không đổi tên/code/preset hàng loạt khi chưa có yêu cầu rõ. Thư mục `config/` **chỉ chứa dữ liệu cấu hình tĩnh**; không lưu trữ dữ liệu biến đổi runtime tại đây.
- Thư mục `.web_state/` là **nơi duy nhất lưu trữ dữ liệu biến đổi runtime state** (`planner_reviews.json`, `meta_publish_ledger.json`, `creative_preview_cache.json`, `ai_usage_ledger.json`).
- Module `ai_core/` chứa tập trung toàn bộ mã nguồn AI (LLM Client, Intent Orchestrator, Image Analysis Service, AI Cost Ledger).
- Frontend không được tự tái định nghĩa quy tắc quan trọng mà backend chưa validate.
- Giữ Notion/CSV hoạt động như fallback cho đến khi chủ dự án yêu cầu loại bỏ.
- Không chuyển Planner logic sang `ads-dashboard/` ngoài một nhiệm vụ migration riêng.

## Quy tắc chống ảo hóa & Đọc code phẫu thuật (Surgical Reading)

- **Không ảo hóa / Không đoán mò**: Nghiêm cấm tự bịa hoặc giả định logic, tên biến, API signature, schema JSON hay cấu trúc file mà chưa dùng `view_file` hoặc `codegraph explore` kiểm tra file nguồn trực tiếp.
- **Đọc sâu trước khi sửa**: Khi làm việc trên module nào, agent phải dùng `view_file` đọc chính xác và đầy đủ các dòng liên quan trong module đó trước khi tiến hành chỉnh sửa.
- **Giữ sạch thư mục gốc**: Thư mục gốc của dự án chỉ chứa các file entry-point và file cấu hình tiêu chuẩn. Mọi script tiện ích phải đặt tại `scripts/`, các file test scratch phải nằm tại `scratch/`. Không để lại file log hay file tạm ở root.

## Quy tắc an toàn Meta và secret

- Không đọc/in/chụp/commit giá trị thật trong `.env`, token hoặc cookie.
- Không đặt `META_ACCESS_TOKEN`, OpenAI key, Notion token, Supabase secret hay approver key trong frontend.
- Mọi tài sản Meta do tool tạo phải là `PAUSED`.
- Mọi thao tác ghi Meta phải yêu cầu phiên approver + CSRF ở lớp HTTP.
- Không tự bật, tắt hoặc xóa tài sản Meta thật.
- Không chạy script/test live ghi Meta nếu người dùng chưa xác nhận cụ thể.
- Khi retry publish, phải giữ tính idempotent và không phá ledger của tài sản đã tạo.
- Một lỗi ad độc lập không được làm mất kết quả thành công của ads khác; duy trì báo cáo `META_PARTIAL`.

## Quy trình sửa code

1. Dùng CodeGraph tìm luồng gọi và tests liên quan.
2. Đọc đúng module và test gần nhất bằng `view_file`; tránh refactor ngoài phạm vi.
3. Với hành vi mới, thêm hoặc cập nhật unit/API/UI-contract test.
4. Nếu đổi UI flow, cập nhật Playwright phù hợp cho desktop và mobile khi cần.
5. Chạy kiểm tra tối thiểu liên quan; sau đó mới chạy bộ rộng.
6. Dùng `git diff --check` và xem diff cuối để phát hiện lỗi encoding/whitespace/secret.
7. Cập nhật tài liệu nếu thay đổi workflow, biến môi trường, endpoint, trạng thái hoặc invariant.

## Lệnh kiểm tra chuẩn

Chạy từ `Notion-facebook-ads-Khai-Hoan-1.1.0/`:

```powershell
python -m unittest discover -s tests -p 'test_*.py'
node --check web_ui/app.js
node --check tests/e2e/planner.spec.js
npm run test:e2e
```

Trong môi trường hiện tại có thể dùng:

```powershell
& 'C:\Users\Admin\AppData\Local\Python\pythoncore-3.14-64\python.exe' -m unittest discover -s tests -p 'test_*.py'
```

Không coi `tests/test_facebook_csv_mapping.py` lệch tên preset legacy là lỗi của tính năng Planner/Meta mới nếu chưa xác minh fixture. Không bỏ qua âm thầm; ghi rõ trong báo cáo test.

## Tiêu chí hoàn thành

- Hành vi đúng yêu cầu và đúng luồng Content → review → Meta `PAUSED`.
- Không lộ secret, không tạo trùng, không mở rộng quyền ngoài yêu cầu.
- 100% tests liên quan chạy qua hoặc lỗi môi trường được chứng minh rõ.
- Thư mục gốc sạch sẽ, không tạo rác file tạm hay log đè.
- Tài liệu phản ánh đúng trạng thái: “đã có”, “fallback”, hay “định hướng”.
