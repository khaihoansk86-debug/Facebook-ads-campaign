# Codex/ChatGPT MCP cho Khải Hoàn Ads Planner

ChatGPT là giao diện hội thoại. Dự án không xây thêm chat UI riêng. MCP server chạy trên máy Windows và chỉ cung cấp dữ liệu cùng các hành động lập kế hoạch an toàn.

## Chọn đúng cách kết nối

- **ChatGPT Web, Desktop và app di động** không đọc `.codex/config.toml` trên máy nhân viên. Các giao diện ChatGPT dùng plugin/app đã cài, kết nối qua Secure MCP Tunnel hoặc MCP HTTPS.
- **Codex CLI và Codex IDE** có thể kết nối trực tiếp MCP `stdio` hoặc Streamable HTTP bằng cấu hình Codex trên máy đang chạy.
- **Pilot nội bộ** dùng Secure MCP Tunnel để giữ MCP trong văn phòng và chỉ mở đường HTTPS đi ra OpenAI. Tunnel không phải kênh phát hành plugin công khai.
- **Bản dùng ổn định cho nhiều nhân viên** cần MCP HTTPS có OAuth 2.1. Nếu chỉ nhân viên Khải Hoàn dùng, quản trị viên workspace phân phối app theo role. Nếu muốn người ngoài công ty tự cài từ Plugins Directory, phải có endpoint công khai ổn định và qua quy trình submission/review của OpenAI.

Tài liệu OpenAI chính thức:

- <https://learn.chatgpt.com/docs/extend/mcp>
- <https://developers.openai.com/plugins/build/auth>
- <https://developers.openai.com/api/docs/guides/secure-mcp-tunnels>
- <https://developers.openai.com/plugins/deploy/submission>

## Mã liên kết nhân viên

Không dùng một mã chung hoặc Bearer token chung cho cả đội. Luồng giống Notion nên là:

1. Quản trị viên mời một nhân viên trong nhà cung cấp danh tính OAuth.
2. Nhân viên cài app Khải Hoàn Ads trong ChatGPT Web/Desktop.
3. ChatGPT mở trang đăng nhập/liên kết OAuth; nhân viên xác nhận bằng mã hoặc đường mời dùng một lần.
4. Nhà cung cấp OAuth đổi phiên liên kết thành access/refresh token riêng cho đúng người và role.
5. MCP kiểm tra chữ ký, issuer, audience/resource, hạn token, scope và tổ chức trên mọi request.
6. Backend lấy danh tính đã xác thực làm `requested_by`/`submitted_by`; tên do mô hình gửi không được tin cậy.
7. Khi nhân viên nghỉ hoặc mất quyền, quản trị viên thu hồi riêng tài khoản/token đó mà không ảnh hưởng người khác.

Mã một lần nên do một nhà cung cấp OAuth đã được kiểm chứng như Auth0 Organizations/passwordless invitation quản lý. Mỗi invitation/OTP gắn với một nhân viên và hết hạn sau khi dùng; không dùng một mã chung cho nhiều người. Không tự viết authorization server hoặc thu thập mã bí mật trong đối số MCP. OpenAI yêu cầu OAuth authorization-code + PKCE S256, protected-resource metadata và authorization-server metadata cho dữ liệu riêng hoặc thao tác ghi.

ChatGPT không dùng custom API key hoặc một header bí mật tự đặt làm cơ chế đăng nhập app MCP. Runtime API key của Secure MCP Tunnel chỉ xác thực tunnel với OpenAI, không phải mã cho nhân viên. Muốn có chốt liên kết giống Notion, phải dùng invite/OTP của IdP rồi để ChatGPT nhận access token OAuth riêng cho từng người.

`MCP_OAUTH_REQUIRED_ORG_ID` là chốt tổ chức của backend, còn mã mời/mã xác minh là chốt onboarding do nhà cung cấp OAuth phát hành. Hai lớp này không thay thế nhau. Không lưu mã mời dùng một lần trong source, `.env`, prompt hoặc nhật ký MCP.

## Phạm vi an toàn

MCP hiện hỗ trợ:

- đọc ngữ cảnh lập kế hoạch thông minh bằng `get_planning_context`, gồm quy tắc đã duyệt, giới hạn tool, checklist suy luận và tóm tắt catalog;
- đọc catalog Planner;
- lấy bài Page theo khoảng ngày;
- đọc creative/media preview theo danh sách link rõ ràng bằng `get_creative_previews`; nếu đang mở Planner song song, tool có thể fallback sang live context phiên web;
- đọc tài sản đối tượng Meta;
- đọc/lưu preset đối tượng, vị trí và ngân sách;
- cập nhật bundle người dùng đã lưu sau khi người dùng xác nhận;
- xóa preset lưu trong Planner bằng `delete_saved_preset` sau khi người dùng xác nhận rõ; preset Meta/hệ thống vẫn chỉ đọc và thao tác này không xóa tài sản Meta;
- kiểm tra cây kế hoạch;
- chạy dry-run hợp đồng Meta bằng `preview_meta_publish_contract` trước khi gửi duyệt: kiểm tra account, tiền tệ, bài viết có resolve được `object_story_id`, campaign/ad set mẫu và compiler contract;
- gửi thẳng phiếu bàn giao cho Ads thủ với trạng thái nghiệp vụ `NEW` / **Mới giao**; trạng thái lưu trữ nội bộ không được dùng làm nhãn cho người dùng;
- xem trạng thái và chi tiết kế hoạch duyệt;
- xem lỗi Meta publish gần đây từ `.web_state/ops_insight_ledger.json`;
- ghi đề xuất cải tiến tool để Codex/developer xử lý sau.

MCP không cung cấp công cụ publish, duyệt, kích hoạt hoặc xóa Campaign/Ad set/Ads. GPT/Codex lập phiếu và phân tích; Ads thủ chủ động triển khai trong Ads Manager.

GPT nên dùng `get_planning_context` trước khi tư vấn hoặc tạo cấu hình mới để kết hợp kiến thức Meta Ads phổ thông với quy tắc Khải Hoàn đã duyệt. Khi lập plan từ bài viết, GPT nên gọi `get_creative_previews` với link cụ thể để đọc nội dung/media trước khi chọn tầng phễu. Trước khi gọi `submit_planner_review`, GPT nên gọi `preview_meta_publish_contract` để tự sửa nháp sớm; server vẫn tự chạy lại dry-run khi submit và lưu kết quả vào snapshot review, nên người duyệt nhìn thấy trạng thái "sẵn sàng Meta" hoặc lỗi cần sửa ngay trong cây duyệt. GPT có thể dùng `list_meta_errors` để báo lỗi bằng tiếng Việt và chỉ ra lỗi nằm ở campaign, ad set, creative/ad hay kết nối Meta. GPT có thể dùng `create_improvement_suggestion` để ghi vấn đề lặp lại, nhưng không được tự sửa source, đổi preset hệ thống, duyệt thay người dùng, bật/tắt hoặc xóa tài sản Meta.

MCP và web dùng chung các service nghiệp vụ và cùng dữ liệu runtime trong `.web_state/`. Vì vậy bundle do Codex tạo sẽ xuất hiện ở thư viện web; kế hoạch Codex gửi sẽ xuất hiện tại tab **Bàn giao Ads thủ** cho mọi máy đang dùng cùng backend LAN. Với nguồn Notion, GPT gửi thẳng từng bài bằng `content_refs` trong phiếu; Planner web không còn tab/hàng chờ Notion. Planner đang gõ dở trong `localStorage` vẫn thuộc riêng từng trình duyệt và không phải dữ liệu dùng chung.

## Đồng bộ bộ kỹ năng Meta Ads vào ChatGPT

MCP quảng bá extension `io.modelcontextprotocol/skills` và cung cấp snapshot của skill `khai-hoan-meta-ads-planning` cùng toàn bộ references/assets đã duyệt. Mỗi tài nguyên có SHA-256 digest; client chỉ đọc được URI nằm trong manifest cố định và không thể dùng đường dẫn để đọc `.env` hoặc file khác của máy chủ.

Trong trang quản lý app/plugin, chọn **Scan Tools** để ChatGPT nhập snapshot skill vào bản nháp. Skill nhập qua MCP là snapshot tại thời điểm quét, không tự cập nhật âm thầm. Sau khi con người duyệt thay đổi kiến thức trong source, cần quét lại, kiểm tra diff và phát hành phiên bản app mới. Cơ chế này giữ mọi nhân viên dùng cùng một bộ quy tắc Meta Ads nhưng không biến phản hồi runtime thành kiến thức chuẩn.

## Kiểm tra MCP tại máy Windows

```powershell
& 'C:\Users\Admin\AppData\Local\Python\pythoncore-3.14-64\python.exe' mcp_server.py --self-test
```

MCP dùng JSON-RPC qua `stdio`. Không mở thêm cổng mạng.

## Kết nối Codex từ máy nhân viên trong LAN

Máy chủ có thể mở MCP Streamable HTTP tại `http://192.168.1.98:8765/mcp`. Đây là endpoint riêng của MCP, khác với web Planner ở cổng `8000`.

### 1. Tạo token riêng cho nhân viên trên máy chủ

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\configure_mcp_lan.ps1 -EmployeeName "Tên nhân viên"
```

Script lưu token vào `.env`, sao chép token mới vào clipboard và không in giá trị token ra màn hình. Mỗi nhân viên phải có token riêng để audit xác định đúng người tạo bundle hoặc gửi kế hoạch. Dùng `-ReplaceExisting` để thu hồi token cũ và cấp token mới.

### 2. Khởi động web và MCP LAN

Đường vận hành chính cho máy local là Scheduled Task `KhaiHoanAds-MCP-Tunnel`, được cài một lần bằng `scripts/install_mcp_autostart.ps1` và chạy ẩn, không cần mở terminal. Task kiểm tra mỗi 5 phút và tự bật lại cả tunnel lẫn web backend cổng `8000` bằng `pythonw.exe`; nó không dừng tiến trình lạ nếu cổng bị chiếm. `start_chatgpt_mcp.bat` và `run_web_lan.bat` chỉ dùng khi chẩn đoán/cài đặt ban đầu. Đường MCP LAN cũ được lưu tại `scripts/legacy/run_mcp_lan.bat` và chỉ dùng khi chủ động vận hành endpoint LAN. MCP bắt buộc Bearer token, giới hạn request 2 MB và kiểm tra `Origin`. Firewall Windows chỉ nên cho phép TCP `8765` từ `LocalSubnet` trên profile `Private`.

Lần đầu, nhấp phải `scripts/legacy/allow_mcp_lan_firewall.bat` và cho phép hộp UAC. Script chỉ tạo rule `Khai Hoan Ads MCP LAN 8765` cho `LocalSubnet`/`Private`, không mở cổng cho mạng Public.

### 3. Cấu hình máy nhân viên

Chép `scripts/configure_codex_mcp_client.ps1` sang máy nhân viên rồi chạy:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\configure_codex_mcp_client.ps1 -ServerIp 192.168.1.98
```

Nhân viên dán token riêng khi được hỏi. Script lưu token vào biến người dùng `KHAI_HOAN_MCP_TOKEN`, kết nối `khai_hoan_ads` với URL máy chủ và không đặt token trực tiếp trong URL hoặc `config.toml`. Sau đó đóng hẳn Codex, mở lại và kiểm tra `/mcp`.

MCP HTTP LAN không phải endpoint Internet công khai. Muốn dùng ngoài văn phòng phải đặt sau HTTPS/reverse proxy, authentication nhân viên và chính sách vận hành riêng; không NAT trực tiếp cổng `8765` ra Internet.

## Kết nối trực tiếp bằng Codex trên máy dự án

Workspace đã có cấu hình dự án tại `../.codex/config.toml`. Khi mở workspace này như một trusted project, Codex IDE/desktop sẽ khởi động `mcp_server.py` bằng Python cục bộ. Tool đọc được phép chạy tự động; tool tạo/sửa bundle hoặc gửi kế hoạch dùng chế độ `prompt`, nên Codex phải hiện xác nhận trước khi ghi.

Sau khi sửa cấu hình MCP, hãy đóng và mở lại workspace Codex hoặc tạo phiên Codex mới. Trong Codex CLI/TUI có thể dùng `/mcp` để kiểm tra server `khai_hoan_ads`. Cấu hình dự án không chứa Meta token hoặc khóa API.

## Kết nối bằng Secure MCP Tunnel

Tài liệu chính thức: <https://developers.openai.com/api/docs/guides/secure-mcp-tunnels>

1. Đăng nhập OpenAI Platform bằng tổ chức sẽ quản lý tunnel.
2. Mở <https://platform.openai.com/settings/organization/tunnels>.
3. Tạo tunnel và liên kết tunnel với ChatGPT workspace cần sử dụng.
4. Tải `tunnel-client` từ trang cài đặt hoặc bản phát hành chính thức.
5. Trên máy Windows, khởi tạo profile `stdio` bằng `tunnel_id` thật:

```powershell
$khTunnelClient = 'C:\Users\Admin\AppData\Local\KhaiHoanAds\tunnel-client\v0.0.10\tunnel-client.exe'
$khPython = 'C:\Users\Admin\AppData\Local\Python\pythoncore-3.14-64\python.exe'
$khMcpServer = 'D:\code facebook ads khaihoan\Notion-facebook-ads-Khai-Hoan-1.1.0\mcp_server.py'
$khMcpCommand = '"{0}" "{1}"' -f $khPython, $khMcpServer

& $khTunnelClient init `
  --sample sample_mcp_stdio_local `
  --profile khai-hoan-ads `
  --tunnel-id tunnel_THAY_BANG_ID_THAT `
  --mcp-command $khMcpCommand

& $khTunnelClient doctor --profile khai-hoan-ads --explain
& $khTunnelClient run --profile khai-hoan-ads
```

`tunnel-client` v0.0.10 đã được cài và kiểm tra SHA-256 tại đường dẫn trên. Runtime API key của tunnel được cung cấp qua biến môi trường `CONTROL_PLANE_API_KEY` trong phiên chạy hoặc kho bí mật của Windows; không ghi key vào repository hoặc chia sẻ cho nhân viên.

Trên máy chủ Windows, có thể sao chép Runtime API key rồi chạy `scripts\configure_tunnel_key.bat` một lần để lưu ở User scope mà không in key. Sau đó chạy `scripts\start_tunnel.ps1` từ PowerShell hoặc Task Scheduler bình thường, không chạy từ sandbox agent. Script dùng PID file và chỉ báo sẵn sàng sau khi có ít nhất một lần poll OpenAI control plane thành công; `/readyz` đơn lẻ chưa đủ chứng minh tunnel đã kết nối.

Tunnel xác thực đường truyền từ máy chủ tới OpenAI, nhưng không tự tạo danh tính nhân viên cho MCP `stdio`. Trong giai đoạn pilot, quyền thành viên ChatGPT workspace là chốt truy cập. Muốn audit theo từng nhân viên và dùng mã liên kết thật, chuyển app sang MCP HTTPS + OAuth hoặc đặt OAuth trên đường tunnel; authorization server vẫn phải truy cập được từ trình duyệt của nhân viên.

## MCP HTTPS + OAuth cho Web và Desktop

Chế độ này dành cho bản nội bộ ổn định hoặc plugin được phát hành. Đặt MCP sau HTTPS/reverse proxy và cấu hình backend bằng secret store của máy chủ, không đặt giá trị thật trong source:

```dotenv
MCP_AUTH_MODE=oauth
MCP_OAUTH_RESOURCE_URL=https://mcp.example.com
MCP_OAUTH_ISSUER=https://your-tenant.example-idp.com/
MCP_OAUTH_AUDIENCE=https://mcp.example.com
MCP_OAUTH_JWKS_URI=https://your-tenant.example-idp.com/.well-known/jwks.json
MCP_OAUTH_REQUIRED_ORG_ID=org_THAY_BANG_ORG_THAT
MCP_OAUTH_ACTOR_CLAIMS=email,name,preferred_username
MCP_OAUTH_READ_SCOPE=planner:read
MCP_OAUTH_WRITE_SCOPE=planner:write
```

Yêu cầu vận hành:

- MCP public chỉ chạy `MCP_AUTH_MODE=oauth`; không dùng chế độ static token làm đường dự phòng Internet.
- `MCP_OAUTH_RESOURCE_URL`, issuer, audience và JWKS phải là HTTPS thật và khớp tuyệt đối với cấu hình nhà cung cấp OAuth. Trong triển khai Khải Hoàn, `MCP_OAUTH_AUDIENCE` phải bằng chính xác `MCP_OAUTH_RESOURCE_URL` để token bị ràng buộc đúng resource.
- Profile nhiều nhân viên dùng Auth0 Organization phải đặt `MCP_OAUTH_REQUIRED_ORG_ID`; không để trống chỉ để bỏ qua chốt mời. Chỉ profile tenant riêng/pilot đã gate bằng quyền ChatGPT workspace mới có thể để trống.
- Endpoint `/.well-known/oauth-protected-resource` phải trả metadata resource; phản hồi `401` phải có `WWW-Authenticate` trỏ về metadata này.
- Mỗi tool khai báo `securitySchemes`; khi thiếu token hoặc scope, kết quả tool trả `_meta["mcp/www_authenticate"]` để ChatGPT mở giao diện liên kết/ủy quyền lại.
- Tool đọc cần `planner:read`; tool lưu/cập nhật/xóa preset hoặc gửi phiếu cần `planner:write`; `delete_saved_preset` còn bắt buộc `confirm_delete=true` sau bước xác nhận trong ChatGPT.
- Reverse proxy áp dụng rate limit, timeout, log đã che token và chỉ chuyển tiếp tới tiến trình MCP nội bộ.
- OAuth không mở quyền ghi Meta. MCP không có publish, approve, activate hoặc delete.

Thiết lập tối thiểu ở nhà cung cấp OAuth:

1. Dùng tenant riêng của Khải Hoàn hoặc Organization riêng chỉ nhận thành viên được mời.
2. Khai báo resource/API identifier đúng URL MCP và hai quyền `planner:read`, `planner:write`.
3. Bật authorization-code + PKCE `S256`, authorization-server discovery metadata, JWKS và issuer chính xác. Authorization request phải giữ `resource`; access token phải có `aud` khớp chính xác resource MCP.
4. Chọn một cơ chế đăng ký OAuth client mà IdP và ChatGPT cùng hỗ trợ: Client ID Metadata Document (CIMD), Dynamic Client Registration (DCR), hoặc client tạo sẵn. Không tự viết lớp cấp token trong dự án này.
5. Với client tạo sẵn, sao chép **chính xác** redirect URI do trang quản lý app ChatGPT hiển thị sang IdP; không tự đoán callback URL và không đưa client secret vào source.
6. Nếu dùng Organization, đưa `org_id` vào access token và đặt đúng giá trị đó ở `MCP_OAUTH_REQUIRED_ORG_ID`.
7. Bật `openid`, `email`; nếu workspace giới hạn theo domain, endpoint UserInfo phải trả email thuộc domain được phép và `email_verified=true`.
8. Mời từng nhân viên bằng invitation/passwordless OTP dùng một lần. Thu hồi tài khoản hoặc quyền của đúng người khi họ nghỉ việc.

ChatGPT Web: tạo app/plugin với URL HTTPS MCP rồi chọn OAuth. ChatGPT Desktop/Codex: thêm cùng URL Streamable HTTP, chọn **Authenticate** hoặc chạy `codex mcp login <server-name>`.

## Tạo ứng dụng trong ChatGPT

Tài liệu chính thức: <https://developers.openai.com/api/docs/guides/developer-mode>

1. Trong ChatGPT web, mở **Settings → Security and login** và bật **Developer mode**.
2. Mở <https://chatgpt.com/plugins> và chọn nút tạo app.
3. Đặt tên `Khải Hoàn Ads Planner`.
4. Với pilot văn phòng, chọn **Tunnel** rồi chọn tunnel đã liên kết với workspace. Với bản OAuth ổn định, nhập URL MCP HTTPS và hoàn tất liên kết OAuth.
5. Chọn **Scan Tools**, kiểm tra đủ 26 tool Planner và snapshot skill Meta Ads. Phải có `get_meta_campaign_performance` để đọc một Campaign và `get_meta_ads_analysis` để phân tích toàn tài khoản, cùng `get_planning_context`, `delete_saved_preset`, ba tool sổ Campaign `get_campaign_work_items`, `attach_meta_campaign_to_flow`, `sync_campaign_register` và các tool ops `list_meta_errors`, `create_improvement_suggestion`, `list_improvement_suggestions`. Nếu thiếu hai tool hiệu suất, app vẫn đang giữ catalog action cũ: quét lại rồi phát hành/cập nhật app trước khi thử trong cuộc trò chuyện mới. Không tiếp tục nếu xuất hiện tool publish, duyệt, kích hoạt hoặc xóa quảng cáo Meta.
6. Trong cuộc trò chuyện, chọn app `Khải Hoàn Ads Planner` từ menu công cụ. Lần gọi tool có bảo vệ đầu tiên sẽ mở bước đăng nhập/liên kết.

Secure MCP Tunnel phù hợp developer-mode/pilot riêng tư, không dùng để phát hành công khai trong Plugins Directory. Phát hành cho người ngoài workspace cần URL HTTPS ổn định, OAuth, domain verification và quy trình review OpenAI.

## Hướng dẫn đặt trong ChatGPT Project

```text
Bạn là trợ lý lập kế hoạch quảng cáo Khải Hoàn.
Luôn gọi get_planning_context với intent của người dùng trước khi tư vấn chiến lược, tạo tệp, tạo ngân sách, tạo placement hoặc lập Planner.
Sau đó gọi get_planner_catalog/get_saved_presets phần liên quan trước khi đề xuất cấu hình mới.
Kết hợp kiến thức Meta Ads phổ thông với quy tắc Khải Hoàn đã duyệt; nếu mâu thuẫn, ưu tiên planning context/skill/source.
Khi dùng Đối tượng tùy chỉnh hoặc Đối tượng tương tự, gọi get_meta_audience_assets để lấy đúng ID.
Giải thích ngắn lý do chọn đối tượng và placement.
Chỉ gọi create_audience_preset, create_placement_preset, create_budget_preset hoặc update_saved_preset sau khi người dùng xác nhận.
Khi người dùng yêu cầu xóa preset, gọi get_saved_presets để đối chiếu nguồn trước; chỉ gọi delete_saved_preset với confirm_delete=true cho preset nội bộ có thể xóa. Không xóa preset Meta/hệ thống và không diễn giải việc xóa preset thành xóa tài sản Meta.
Mọi bundle phải đi qua validation bắt buộc của backend; nếu thiếu trường, hỏi lại người dùng thay vì tự đoán.
Luôn gọi preview_planner_plan trước submit_planner_review.
Không được publish, duyệt, kích hoạt hoặc xóa quảng cáo; bàn giao phiếu để Ads thủ chủ động triển khai trong Ads Manager.
Sau khi gửi phiếu, gọi get_campaign_work_items để kiểm tra từng flow đã vào hàng đợi Notion. Chỉ gọi attach_meta_campaign_to_flow khi Ads thủ cung cấp Campaign ID; sau đó dùng sync_campaign_register để đọc lại trạng thái Meta và cập nhật Notion.
Khi publish lỗi, gọi list_meta_errors để tổng hợp lỗi theo campaign/ad set/ad bằng tiếng Việt trước khi đề xuất sửa.
Nếu thấy lỗi lặp lại hoặc điểm tool gây nhầm lẫn, hỏi người dùng rồi ghi create_improvement_suggestion; không tự sửa source qua MCP.
```

## Vận hành

- `tunnel-client run --profile khai-hoan-ads` phải luôn chạy trên máy Windows.
- Nhật ký các thao tác ghi nằm mặc định tại `.web_state/mcp_audit.jsonl`.
- Sổ lỗi Meta/GPT ops nằm mặc định tại `.web_state/ops_insight_ledger.json`.
- Không gửi Meta token, khóa người duyệt hoặc runtime API key vào ChatGPT.
- Trong chế độ static/stdio pilot, tên nhân viên chỉ là thông tin bàn giao và chưa phải danh tính OAuth. Trong chế độ HTTPS OAuth, backend ghi đè tên do AI gửi bằng danh tính token và lưu `sub`/`org_id` ổn định vào audit.
- Dùng ChatGPT Business workspace nếu triển khai cho nhiều nhân viên để quản lý app và quyền ở một nơi.
