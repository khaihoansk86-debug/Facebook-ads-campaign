# Quy tắc làm việc — Facebook Ads Khải Hoàn

> Bắt buộc đọc trước mọi thay đổi code. Mọi quy tắc dưới đây sinh ra từ một lỗi **đã thực sự xảy ra** trong dự án này, không phải lý thuyết. Mỗi quy tắc kèm cách kiểm chứng cụ thể.

---

## 0. Định nghĩa "XONG"

Một nhiệm vụ chỉ được báo xong khi **đủ cả bốn**:

1. Tính năng mới chạy đúng — có output thật dán vào báo cáo.
2. **Các tính năng cũ vẫn chạy** — có bằng chứng, không phải "test vẫn xanh".
3. Có test mới chặn đúng lỗi vừa sửa, và test đó **đã từng đỏ** trước khi sửa.
4. Có ảnh chụp **toàn màn hình** của khu vực bị ảnh hưởng, không cắt cúp.

Thiếu một mục là chưa xong. Báo "đã hoàn tất" khi thiếu mục 2 là vi phạm nặng nhất, vì đó chính là cách ba lần liên tiếp tính năng cũ bị mất mà 277 test vẫn xanh.

---

## 1. Dữ liệu mới phải đi hết đường tới người dùng

**Đã xảy ra hai lần:**
- `funnelStage` thêm vào `planner_bundles.json` nhưng `public_catalog()` cắt mất → sơ đồ phễu phân tầng sai hoàn toàn.
- `funnelBlueprints` thêm vào `planner_bundles.json` nhưng `public_catalog()` cắt mất → nút "Dựng phễu từ mẫu" **không bao giờ hiện**, không báo lỗi.

**Quy tắc.** Khi thêm bất kỳ trường hoặc khoá mới vào dữ liệu, phải lần theo **toàn bộ** đường đi và kiểm chứng từng chặng:

```
file JSON → load_planner_bundles() → public_catalog() → GET /api/... → state trong app.js → DOM
```

Không được dừng ở chặng đầu. Bằng chứng bắt buộc: một lệnh `curl` hoặc `fetch` thật cho thấy trường mới có trong response, và một phép đo DOM cho thấy nó lên tới màn hình.

**Test canh giữ bắt buộc:** mọi khoá cấp cao trong `planner_bundles.json` phải xuất hiện trong `public_catalog()`, trừ khi nằm trong danh sách loại trừ có chủ đích ghi rõ lý do. Thêm khoá mới mà quên → test đỏ ngay.

---

## 2. Hàm whitelist là bẫy im lặng

**Đã xảy ra.** `preset_service._clean_payload()` chỉ trả về 4 khoá cố định. `update_preset()` merge `{**existing, **preset}` nên khoá mặc định đè lên giá trị cũ → sửa bất kỳ preset nào qua giao diện là **xoá sạch tầng phễu của preset đó**, im lặng, không báo lỗi.

**Quy tắc.** Trước khi sửa bất kỳ hàm nào có dạng "chiếu lại vào dict trường cố định" (`_clean_payload`, `public_catalog`, `_summarize_catalog`, `_clean_*`), phải trả lời bằng văn bản:

- Hàm này bỏ trường nào không nằm trong whitelist?
- Nếu caller không gửi trường X, hàm có phát ra giá trị mặc định đè lên dữ liệu cũ không?

Test bắt buộc cho mọi trường mới: **tạo → sửa mà KHÔNG gửi kèm trường đó → giá trị phải còn nguyên.**

---

## 3. Test phải đi qua đúng đường người dùng đi

**Đã xảy ra.** Test Playwright của blueprint báo `2 passed` trong khi nút blueprint không tồn tại trên trang, vì test gọi thẳng hàm nội bộ thay vì mở trang và tìm nút theo chữ hiển thị.

**Quy tắc.**
- Test giao diện phải **mở trang thật**, chờ các lệnh gọi API xong, rồi tìm phần tử **theo chữ người dùng nhìn thấy** hoặc theo `id` thật.
- Cấm test giao diện bằng cách bơm thẳng vào `state` hay gọi hàm render nội bộ. Nếu buộc phải làm vậy, ghi rõ trong test là "không chứng minh phần tử hiện trên màn hình".
- Test API phải gọi qua HTTP thật, không import hàm rồi gọi trực tiếp.

---

## 4. Mỗi thay đổi giao diện phải chứng minh màn hình cũ còn nguyên

**Đã xảy ra.** Thêm panel "Chế độ lập kế hoạch" vào bên trong grid `#plannerWorkspace` → grid tách thành 2 hàng 720px, đẩy ô dán link, nút "Lấy bài từ Page", cột chọn ad set và danh sách flow ra ngoài khung nhìn. 277 test vẫn xanh vì không test nào kiểm tra các phần tử cũ còn nhìn thấy được.

**Quy tắc.** Mỗi lần thêm/di chuyển phần tử trong một màn hình, phải chạy phép đo này ở **hai kích thước** (1700×1200 và 1366×768):

```js
// mọi phần tử trọng yếu phải có chiều cao > 0 VÀ nằm trong khung nhìn
const ok = id => { const b = document.getElementById(id).getBoundingClientRect();
                   return b.height > 0 && b.top < innerHeight && b.bottom > 0; };
```

Phần tử trọng yếu của tab Planner chia **hai nhóm** — đo sai nhóm sẽ báo động giả:

**Nhóm A — phải thấy ngay khi vừa mở trang** (chiều cao > 0; ở màn hình thấp có thể nằm dưới nếp gấp nhưng phải cuộn tới được):
`linksInput`, `openPagePostsButton`, `linkSelectionList`, `campaignList`, `flowList`, `plannerActionbar`.

**Nhóm B — chỉ xuất hiện sau khi chọn campaign → vị trí chuyển đổi → ad set** (nằm trong `#setupStage`, vốn `hidden` lúc đầu và có vùng cuộn riêng):
`locationList`, `adsetList`, `audienceSelect`, `budgetSelect`, `placementSelect`, `addFlowButton`.

Với nhóm B phải thao tác đúng trình tự rồi mới đo, và dùng `scrollIntoViewIfNeeded()` trước khi kết luận — `addFlowButton` nằm trong vùng cuộn riêng nên `window.scrollTo` không tới được, điều đó **không phải lỗi**.

**Không bao giờ chèn phần tử mới vào trong một CSS grid có `grid-template-columns` cố định.** Thanh điều khiển đặt ngoài grid, ngang hàng với `#aiBridgeBar`.

---

## 5. Chẩn đoán phải chứng minh, không được khẳng định

**Đã xảy ra.** Báo cáo nói 46 test lỗi là do "fixture tham chiếu preset đã không còn trong catalog". Sự thật: các preset đó **vẫn còn nguyên** trong `config/planner_bundles.json`; chúng bị xoá lúc chạy bởi overlay `.web_state/planner_user_bundles.json`. Chẩn đoán sai kiểu này nguy hiểm hơn cả lỗi gốc, vì lần sau có lỗi thật cũng sẽ bị gạt đi với cùng lý do.

**Quy tắc.** Mọi câu giải thích nguyên nhân phải kèm **một phép chạy thật cho thấy đúng và một phép chạy cho thấy sai**. Ví dụ chuẩn:

```
có overlay      -> 12 failures + 28 errors
không có overlay -> sạch
```

Cấm dùng các cụm "baseline có sẵn", "lỗi cũ", "không liên quan" khi chưa có hai phép chạy đối chứng.

---

## 6. Test không được đọc trạng thái sống của máy

**Đã xảy ra.** Test đọc `.web_state/planner_user_bundles.json` thật → bất kỳ nhân viên nào xoá một preset qua giao diện đều làm hỏng bộ test dù code không đổi.

**Quy tắc.** Test không bao giờ đọc `.web_state`, `.env`, hay bất kỳ file trạng thái nào của máy. Dùng thư mục tạm hoặc biến vô hiệu hoá. Đã có `tests/conftest.py` lo việc này — không được gỡ.

---

## 7. Không sửa dữ liệu dùng chung để phục vụ một màn hình

**Suýt xảy ra.** Một đặc tả yêu cầu "điền sẵn chuỗi loại trừ". Nhưng flow không có trường loại trừ riêng — loại trừ chỉ nằm trong preset tệp đối tượng, mà preset đó **dùng chung cho mọi kế hoạch**. Nếu làm theo, một lần dựng phễu sẽ âm thầm đổi targeting của mọi campaign khác đang dùng cùng preset.

**Quy tắc.** Trước khi ghi vào bất kỳ đối tượng nào, trả lời: **đối tượng này có bị dùng bởi kế hoạch khác không?** Nếu có, không ghi. Chỉ được gợi ý qua ghi chú để con người quyết định.

Khi đặc tả yêu cầu một việc bất khả thi hoặc nguy hiểm — ví dụ kiểm chứng một trường không tồn tại — **dừng lại và báo**, tuyệt đối không tự chế trường mới hay tự sửa dữ liệu dùng chung để cho qua bài kiểm tra.

---

## 8. Bất biến an toàn — không bao giờ được nới

Sáu điều này không có ngoại lệ, không có "tạm thời":

1. Tài sản Meta chỉ được tạo ở trạng thái **PAUSED**.
2. Mọi ghi lên Meta đi qua **cổng duyệt của con người**.
3. Service không tự gọi I/O — giữ khuôn tiêm phụ thuộc (`client=None`, `*_func`).
4. Không trả nguyên object của Meta ra ngoài — luôn chiếu lại vào dict đã whitelist.
5. Bảng quyền MCP luôn khớp annotation — `tools_for_transport()` phải đạt.
6. Mọi MCP tool ghi đều gọi `_record_write`, kể cả khi chỉ ghi dữ liệu nội bộ.

Khi khảo sát Meta: **chỉ GET**. Không POST, không DELETE, kể cả để "lấy mẫu dữ liệu".

---

## 9. Một nhiệm vụ, một mục tiêu

**Đã xảy ra.** Gộp việc ghi dữ liệu vào catalog chung với hàng loạt thay đổi frontend làm diff rối và không revert được riêng phần sai.

**Quy tắc.** Tách nhiệm vụ chạm vào **dữ liệu nghiệp vụ** (`config/*.json`) khỏi nhiệm vụ chạm vào **code**. Mỗi loại một commit riêng, có kiểm chứng riêng. Diff phải sạch: chỉ chứa đúng thứ nhiệm vụ yêu cầu.

---

## 10. Mẫu báo cáo bắt buộc

Không báo cáo tự do. Dùng đúng khung này:

```
ĐÃ SỬA
  <mô tả ngắn, kèm file:dòng>

CHỨNG MINH LỖI CŨ ĐÃ HẾT
  <output thật trước khi sửa>
  <output thật sau khi sửa>

CHỨNG MINH TÍNH NĂNG CŨ CÒN NGUYÊN
  <phép đo phần tử trọng yếu ở 2 kích thước màn hình>
  <ảnh chụp toàn màn hình>

TEST
  <tên test mới + bằng chứng nó đã từng đỏ>
  <kết quả full suite>

CHƯA LÀM / KHÔNG CHẮC
  <liệt kê thẳng, không giấu>
```

Mục cuối là bắt buộc. Không có gì để ghi thì viết "không có".

---

## Việc phải xong trước khi cho nhân viên dùng thật

Danh sách chặn phát hành, cập nhật khi xong:

- [ ] Planner hiển thị lại đầy đủ — panel chế độ chuyển ra ngoài grid (quy tắc 4)
- [ ] `public_catalog()` trả `funnelBlueprints` — nút "Dựng phễu từ mẫu" hiện thật (quy tắc 1)
- [ ] Test canh giữ khoá catalog + test phần tử trọng yếu ở 2 kích thước
- [ ] Gán tầng phễu cho `AUD_MT2PAUA1` và `AUD_WEBSITE_KHSK_PAGEVIEW_180D`
- [ ] Xử lý `AUD_MT2PAUA1` thiếu ID tệp Meta — hiện đang chạy tệp rộng dù tên là Remarketing
- [ ] Xoá preset ngân sách rác `BUD_`, khôi phục preset gốc nếu còn dùng
- [ ] Chạy thử một vòng đầy đủ với token Meta thật: đọc campaign đang chạy, dry-run hợp đồng, không publish
