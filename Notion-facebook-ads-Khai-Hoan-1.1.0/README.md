# Notion -> Facebook Ads Khai Hoan

> **Đường vận hành chính:** mở Planner web bằng `run_web_lan.bat`, sau đó để
> ChatGPT/Codex làm việc qua MCP. Frontend không còn Copilot nội tuyến; MCP
> dùng chung catalog, live context và quy trình duyệt với Planner. Planner web
> không còn hiển thị Kiến thức nhanh hoặc luồng CSV/Notion dự phòng.

Local operations tool for preparing Facebook Ads Manager bulk import files from a Notion database. It includes a Windows desktop GUI and a browser-based local planner.

The primary workflow is a browser Planner where Content prepares a concise handoff and Ads operators implement it in Ads Manager. The Notion/CSV workflow below remains a compatibility path for older installations.

## Features

- Create Notion draft rows from one or many Facebook post/reel links.
- Resolve Facebook `/posts/pfbid...` links into numeric `Story ID` when possible, so Ads Manager selects the correct existing post.
- Store campaign, ad set, budget, bid, demographic, placement, device and audience settings in Notion.
- Provide ready-to-use dropdowns for ad set names and audience presets.
- Export multiple approved Notion rows into one CSV file.
- Clone the original Facebook Ads Manager bulk CSV template to preserve Meta's expected columns and formatting.
- Mark exported Notion rows as done to avoid duplicate exports.
- Optional Supabase sync after export for the web dashboard campaign tracker.
- Optional Telegram notification after export.
- Browser planner with preview, searchable reusable presets (including source filters), selective export, and safe retry protection.
- Private Codex/ChatGPT MCP server for planning context, catalog/post lookup, creative previews by link, shared audience/placement/budget presets, plan preview, Meta contract dry-run, handoff submission, and operations insight.
- Authenticated LAN MCP endpoint for employee Codex clients; each employee uses a separate Bearer token and write attribution is bound by the backend identity.
- OAuth-protected HTTPS MCP foundation for ChatGPT Web/Desktop apps, with separate read/write scopes, a read-only planning context tool, handoff tools, and a ledger for recent Meta errors/improvement suggestions. MCP does not publish to Meta.
- Versioned Meta Ads skill catalog exposed through MCP for ChatGPT **Scan Tools** imports.
- Portable Windows GUI built with Python/Tkinter and PyInstaller.

## Workflow

1. Paste one or many Facebook links into the desktop app or local web planner.
2. The app creates draft rows in Notion with status `In progress`.
3. The manager reviews each row in Notion and chooses:
   - `Ten nhom QC`
   - `Mau doi tuong`
   - budget, bid, placement, page, CTA and other settings if needed.
4. When ready, set status to `Ready`, `To-do`, `Not started`, or enable export for `In progress` in the app.
5. Click `Xuat CSV`.
6. The app exports one CSV file in `exports/`.
7. If Supabase is configured, the app syncs a campaign/export summary to the web dashboard.
8. Import the CSV into Facebook Ads Manager.

## Notion Configuration

The repository does not contain a default Notion token or database ID. Copy `.env.example` to `.env`, then provide the IDs for the workspace being used. Existing installations keep their current values in their ignored `.env` file.

## Ad Set Dropdowns

The `Ten nhom QC` Notion column is configured as a dropdown with these options:

- `T2 Tin nhan | Da tuong tac Page`
- `T3 Tin nhan | Da nhan tin page`
- `T1 Video/ThruPlay | Khach lanh Phan Thiet`
- `Tang tuong tac | Khach lanh Phan Thiet`
- `Tang tuong tac | Da tuong tac page`
- `Khach lanh Phan Thiet`

Use the same campaign name and ad set name across multiple rows to group many ads into the same campaign/ad set in Facebook Bulk Import.

## Files

```text
bulk_ads_tool.py              Core Notion, Facebook CSV and export logic
gui_app.py                    Desktop GUI
web_app.py                    Local HTTP API and static web server
mcp_server.py                Private stdio MCP server for ChatGPT/Secure MCP Tunnel
ads_core/mcp_oauth.py        OAuth resource metadata, JWT/JWKS verification and identity claims
ads_core/mcp_skill_catalog.py
                             Approved Meta Ads skill manifest and resource digests
run_mcp_server.bat           Windows launcher for the MCP server
web_ui/                       Browser planner UI
ads_core/planner_service.py   Planner validation and preview
ads_core/draft_service.py     Safe Notion draft creation and retry ledger
ads_core/export_service.py    Selective Facebook CSV export
ads_core/preset_service.py    Audience, budget and placement preset management
tests/                        Python and Playwright test suites
sample/facebook_ads_template.csv
                              Facebook Ads Manager bulk import template
notion_template_columns.csv   Human-readable Notion column reference
config/custom_mapping.example.json
                              Optional Notion-to-Facebook column override mapping
.env.example                  Environment variable template
build_exe.ps1                 PyInstaller build helper
INSTALL.md                    Portable install notes
```

ChatGPT MCP setup and its safety boundary are documented in
[`docs/chatgpt-mcp-setup.md`](docs/chatgpt-mcp-setup.md).

## Requirements

- Python 3.11+
- Windows for the packaged GUI build
- A Notion integration token with access to the target database/page
- Facebook Ads Manager bulk import CSV template

Install Python dependencies:

```powershell
pip install -r requirements.txt
```

## Configuration

Copy `.env.example` to `.env`:

```powershell
Copy-Item .env.example .env
```

Then edit `.env`:

```env
NOTION_TOKEN=ntn_xxx
NOTION_DATA_SOURCE_ID=your_notion_data_source_id
NOTION_DATABASE_ID=
PARENT_PAGE_ID=
SAMPLE_CSV=sample/facebook_ads_template.csv
TEMPLATE_ROW_INDEX=0
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=
SUPABASE_URL=https://your-project-ref.supabase.co
SUPABASE_PUBLISHABLE_KEY=
ADS_SYNC_TOKEN=
# Optional fallback only if Supabase accepts service_role over REST.
SUPABASE_SECRET_KEY=
```

Never commit `.env`. It contains private tokens.

The preferred desktop sync flow uses `SUPABASE_PUBLISHABLE_KEY` plus `ADS_SYNC_TOKEN`. The token is checked by Supabase RLS policies through the `x-sync-token` header. Do not put `ADS_SYNC_TOKEN`, `SUPABASE_SECRET_KEY`, Notion tokens, or Telegram tokens in `ads-dashboard`, Vercel public variables, or frontend code.

## Run The GUI

```powershell
.\scripts\legacy\run_tool.ps1
```

Main tabs:

- `Nhap link bai`: paste Facebook links and create draft rows in Notion.
- `Xuat CSV`: export approved rows to one CSV file.
- `Cau hinh`: edit Notion, template CSV and Telegram settings.
- `Notion mau`: create or open the Notion template database.
- `Nhat ky`: inspect runtime logs.

## Run The Local Web Planner

```powershell
.\run_web_lan.bat
```

Or:

```powershell
python web_app.py
```

The server binds to `127.0.0.1:8000` by default. Plans in progress are kept in browser local storage.

The current Planner UI uses a handoff flow:

1. Content prepares the plan and selects `Gửi phiếu cho Ads thủ`.
2. The server stores an immutable snapshot in `.web_state/planner_reviews.json`.
3. Ads operators open `Bàn giao Ads thủ`, read the Campaign → Ad set → Ads tree and implement it in Ads Manager.
4. MCP can read context, validate, create/update/delete eligible Planner presets and submit handoff snapshots; it cannot publish, approve, activate or delete Meta assets. Meta/system presets remain read-only.
5. Legacy review/publish endpoints and ledgers remain for historical compatibility and are not the primary frontend workflow.

Configure Meta only in the backend `.env`:

```env
META_ACCESS_TOKEN=
META_RUNTIME_CREDENTIAL_PATH=
META_API_VERSION=v25.0
META_AD_ACCOUNT_ID=act_123456789
META_PAGE_ID=123456789
META_TEST_MODE=true
META_ADSET_TEMPLATE_MAP={"ENG_POST_COLD":"123456789"}
META_ALLOW_DEFAULT_TEMPLATE=false
PLANNER_SESSION_SECRET=use-another-long-random-secret
PLANNER_INTERNAL_REVIEWER_NAME=Người duyệt nội bộ
NOTION_CAMPAIGN_SUMMARY_PAGE_ID=
NOTION_ADS_OPERATOR_USER_ID=
PLANNER_PUBLIC_BASE_URL=https://ads.example.vn
CAMPAIGN_TRACKING_STORE=
```

Trên máy chạy tool, có thể bấm **Kết nối Meta** để dán System User Access Token mà không sửa `.env`.
Backend kiểm tra token bằng các lệnh đọc Meta, sau đó mã hóa token bằng Windows DPAPI và lưu tại
`.web_state/meta_runtime_credential.json`. Token lưu trong tool được ưu tiên hơn `META_ACCESS_TOKEN` trong `.env`
và có hiệu lực ngay; giao diện/API không trả token trở lại trình duyệt. Việc thay token chỉ thực hiện được qua
`127.0.0.1` trên chính máy chạy backend.

Tab **Theo dõi quảng cáo** dùng một sổ công việc theo khóa `review_id + flow_position`. Ngay khi phiếu được giao,
mỗi flow được lưu vào `.web_state/campaign_work_items.json` và đưa vào outbox Notion; Notion lỗi không làm mất phiếu.
Ads thủ tạo Campaign trong Ads Manager rồi dán Campaign ID vào đúng flow. Tool chỉ dùng Meta GET để đối chiếu tài khoản,
Page, mục tiêu, trạng thái, chi tiêu và kết quả chính; điểm lệch được cảnh báo để Ads thủ tự quyết định, không bị thay âm thầm.
Sổ nội bộ vẫn giữ từng flow để gắn Campaign ID và lỗi chính xác. Trên Notion chỉ có **một Page tổng hợp**;
trong Page là database `Bảng quản lý Campaign`, mỗi `review_id + campaign_code` là một dòng dù Campaign có nhiều nhóm hoặc nhiều bài.
Flow chưa gắn Campaign ID có thể được xóa khỏi danh sách bản nháp trong tool; thao tác này chỉ dọn flow nội bộ và
outbox đồng bộ Notion, không xóa tài sản Meta và không cho phép xóa flow đã gắn Campaign Meta.
Dòng Notion chỉ giữ bốn cột: `Campaign`, `Ads thủ`, `Campaign ID Meta`, `Mở phiếu`.
Page, flow, số quảng cáo, trạng thái và lỗi Meta được xem trong tool qua `Mở phiếu`, không nhân bản thành cột Notion.
Nếu cấu hình `NOTION_ADS_OPERATOR_USER_ID`, dòng mới tự gán Ads thủ bằng thuộc tính People.
`PLANNER_PUBLIC_BASE_URL` phải là URL HTTPS ổn định để nút mở phiếu quay về đúng review/campaign trong tool.
Không dùng `NOTION_DATA_SOURCE_ID` của luồng draft cũ cho sổ này.

Tạo Page tổng hợp duy nhất và lưu ID vào `.env`:

```powershell
python scripts/setup_campaign_tracking_notion.py --write-env
```

Chạy một lượt đồng bộ thủ công để kiểm tra Meta → Notion:

```powershell
python scripts/setup_campaign_tracking_notion.py --sync-now
```

Nếu `PARENT_PAGE_ID` cũ thực chất là Database ID, script tự tìm Page cha và đặt
**Tổng hợp Campaign Ads** cạnh database đó. Script không in `NOTION_TOKEN` và không sửa tài sản Meta.

Each Planner ad-set bundle needs a proven Meta source ad set for full ad-set/ad publishing. A missing or mismatched mapping is isolated to that flow: the tool may still create the safe `PAUSED` Campaign shell and publish other valid flows, while recording exactly what the Ads operator must finish in Ads Manager. It never silently substitutes a nearby optimization, promoted object, targeting, or placement. Use a System User token for the fixed backend; short-lived Graph API Explorer tokens are for testing only. Never expose `META_ACCESS_TOKEN` in Vercel or browser code.

Keep `PLANNER_SESSION_SECRET` on the backend only. The LAN tool creates an internal signed HttpOnly, SameSite session automatically and still requires a CSRF token for write requests. For a Vercel frontend, add real employee authentication at the reverse proxy before exposing this mode to the Internet; do not expose backend secrets as frontend environment variables.

Planner reads each mapped ad set as a configuration template and creates a new ad set directly with the requested schedule, budget, and `PAUSED` status. See [Meta ad-set copy scheduling](../docs/meta-adset-copy-scheduling.md) for the Graph API limitation that led to this design.

## Command Line Export

Export ready rows:

```powershell
python bulk_ads_tool.py export --mark-exported
```

Export without marking rows as exported:

```powershell
python bulk_ads_tool.py export
```

The exported file is written to:

```text
exports/facebook_bulk_YYYYMMDD_HHMMSS.csv
```

The CSV is UTF-16 with tab delimiters, matching Facebook Ads Manager bulk import format.

When Supabase sync is configured, each export also upserts `ads_plans`, `ads_plan_items`, `ads_exports`, and a `sync_logs` success/error entry. If Supabase fails, the CSV export still completes and the warning is printed/logged.

## Build Windows EXE

Install build dependencies:

```powershell
pip install -r requirements.txt
```

Build:

```powershell
.\build_exe.ps1
```

The build helper verifies the installed requirements and bundles the CustomTkinter resources, application assets, planner catalog, and sample CSV. The EXE is generated under `dist/`.

## Verify

```powershell
python -m unittest discover -s tests -p "test_*.py"
npm install
npm run test:e2e
```

## Security Notes

- Do not commit `.env`, `.sync_state.json`, `exports/`, `dist/` or `build/`.
- Do not hardcode Notion tokens, Telegram tokens or Facebook account secrets.
- The sample CSV may contain campaign/template values; review before publishing to a public repository if your ad account setup is sensitive.

## Known Limitations

- Standard Page post URLs can be converted directly to `page_id_post_id`. Short links, share links, and some Reel URLs need `META_PAGE_ID` plus Page read access so the backend can resolve them.
- Only Planner ad-set codes present in `META_ADSET_TEMPLATE_MAP` can publish a complete Ad set → Ads branch. Unmapped branches become operator handoffs without blocking valid branches or a safe `PAUSED` Campaign shell.
- The current local HTTP server has no employee authentication and must not be exposed directly to the public internet. Put authentication and HTTPS in front of it before office-wide deployment.
- Mã CSV/Notion cũ còn trong backend để tương thích dữ liệu lịch sử nhưng không còn là luồng vận hành trên Planner web.

## License

Private/internal project unless a license is added.
