"""Computer-Use (Playwright) automation to create Meta Page/Video Custom Audiences in Ads Manager UI.

Meta currently rejects ENGAGEMENT Page/Video Custom Audience creation via the Graph API
with (#2654/1713151) or (#100/1870049) for unreviewed/Development apps. This script checks
existing audiences via Graph API first, drives a real Chrome browser through Meta Ads Manager
UI to create only the missing audiences, and verifies the created IDs via Graph API.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import bulk_ads_tool as tool
from ads_core.meta_service import MetaClient, MetaConfig

DEFAULT_CDP_URL = "http://127.0.0.1:9222"
DEFAULT_PROFILE_DIR = PROJECT_ROOT / ".web_state" / "fb_audience_profile"
DEFAULT_SCREENSHOT_DIR = PROJECT_ROOT / "scratch" / "ui_audience_steps"
DEFAULT_PAGE_NAME = "Nhà thuốc Khải Hoàn Skincare - Chăm sóc da chuẩn y khoa Phan Thiết"


@dataclass(frozen=True)
class AudienceSpec:
    """Definition of one Engagement Custom Audience to create via Ads Manager UI."""

    name: str
    source: str  # "page" or "video"
    event: str  # "page_messaged", "page_engaged", or "video_50"
    retention_days: int
    page_name: str = DEFAULT_PAGE_NAME


DEFAULT_SPECS: tuple[AudienceSpec, ...] = (
    AudienceSpec(
        name="KHSK - Da nhan tin 365d",
        source="page",
        event="page_messaged",
        retention_days=365,
    ),
    AudienceSpec(
        name="KHSK - Tuong tac Page 365d",
        source="page",
        event="page_engaged",
        retention_days=365,
    ),
    AudienceSpec(
        name="KHSK - Tuong tac Page 90d",
        source="page",
        event="page_engaged",
        retention_days=90,
    ),
    AudienceSpec(
        name="KHSK - Xem video 50% 365d",
        source="video",
        event="video_50",
        retention_days=365,
    ),
)

EVENT_LABELS: dict[str, tuple[str, ...]] = {
    "page_engaged": (
        "Mọi người đã tương tác với Trang của bạn",
        "Everyone who engaged with your Page",
    ),
    "page_messaged": (
        "Những người đã nhắn tin cho Trang của bạn",
        "People who sent a message to your Page",
    ),
    "video_50": (
        "Những người đã xem tối thiểu 50% video của bạn",
        "People who have watched at least 50% of your video",
    ),
}


def plan_missing_audiences(
    existing_audiences: list[dict[str, Any]],
    specs: tuple[AudienceSpec, ...] | list[AudienceSpec],
) -> list[AudienceSpec]:
    """Return specs whose audience names do not yet exist in the ad account."""
    existing_names = {
        str(item.get("name") or "").strip().casefold()
        for item in existing_audiences
        if str(item.get("name") or "").strip()
    }
    return [spec for spec in specs if spec.name.strip().casefold() not in existing_names]


def audiences_url(ad_account_id: str) -> str:
    """Build direct Ads Manager Audiences URL for an `act_<digits>` account ID."""
    digits = str(ad_account_id or "").removeprefix("act_").strip()
    return f"https://adsmanager.facebook.com/adsmanager/audiences?act={digits}"


def _cdp_reachable(cdp_url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{cdp_url.rstrip('/')}/json/version", timeout=1.5) as resp:
            return resp.status == 200
    except (urllib.error.URLError, TimeoutError, ValueError):
        return False


def _click_first_visible(page: Any, candidates: list[Any], *, timeout_ms: int = 8000, label: str = "") -> None:
    """Click the first visible locator among bilingual/role candidates."""
    last_err: Exception | None = None
    per_try = max(1200, timeout_ms // max(1, len(candidates)))
    for loc in candidates:
        try:
            target = loc.first
            target.wait_for(state="visible", timeout=per_try)
            target.scroll_into_view_if_needed()
            target.click(timeout=per_try)
            return
        except Exception as exc:  # noqa: BLE001 - Playwright locator timeouts vary by subclass
            last_err = exc
    raise RuntimeError(f"Không bấm được nút UI ({label or 'unknown'}): {last_err}")


def _dismiss_tos_if_present(page: Any) -> None:
    for text in ("Tôi đồng ý", "Chấp nhận", "Accept", "I Accept"):
        btn = page.get_by_role("button", name=text).first
        try:
            if btn.is_visible(timeout=1200):
                btn.click()
                page.wait_for_timeout(1200)
                return
        except Exception:
            continue


def _select_page_in_dialog(page: Any, dialog: Any, page_name: str) -> None:
    short_key = "Khải Hoàn Skincare"
    if dialog.get_by_text(short_key, exact=False).first.is_visible(timeout=1200):
        return
    combos = dialog.get_by_role("combobox")
    if combos.count() > 0:
        combos.first.click()
        page.wait_for_timeout(600)
        search = page.locator("input[type='text'], input[type='search']").last
        try:
            if search.is_visible(timeout=1000):
                search.fill(short_key)
                page.wait_for_timeout(800)
        except Exception:
            pass
        _click_first_visible(
            page,
            [
                page.get_by_role("option", name=page_name),
                page.get_by_text(page_name, exact=False),
                page.get_by_text(short_key, exact=False),
            ],
            label=f"chọn Trang {page_name}",
        )


def _fill_retention_and_name(page: Any, dialog: Any, spec: AudienceSpec) -> None:
    num_inputs = dialog.locator("input[type='number'], input[aria-label*='ngày'], input[aria-label*='day']")
    if num_inputs.count() > 0:
        ret_box = num_inputs.first
        ret_box.click()
        ret_box.fill(str(spec.retention_days))
    text_inputs = dialog.locator("input[type='text']")
    name_box = None
    for idx in range(text_inputs.count() - 1, -1, -1):
        cand = text_inputs.nth(idx)
        try:
            if cand.is_visible(timeout=400):
                name_box = cand
                break
        except Exception:
            continue
    if name_box is None:
        raise RuntimeError(f"Không tìm thấy ô nhập Tên đối tượng cho {spec.name}")
    name_box.click()
    name_box.fill(spec.name)


def _create_single_audience_ui(page: Any, spec: AudienceSpec, screenshot_dir: Path) -> None:
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    _dismiss_tos_if_present(page)

    _click_first_visible(
        page,
        [
            page.get_by_role("button", name="Tạo đối tượng"),
            page.get_by_role("button", name="Create Audience"),
            page.get_by_text("Tạo đối tượng", exact=True),
            page.get_by_text("Create Audience", exact=True),
        ],
        timeout_ms=15000,
        label="Tạo đối tượng",
    )
    page.wait_for_timeout(700)

    _click_first_visible(
        page,
        [
            page.get_by_role("menuitem", name="Đối tượng tùy chỉnh"),
            page.get_by_role("menuitem", name="Custom Audience"),
            page.get_by_text("Đối tượng tùy chỉnh", exact=False),
            page.get_by_text("Custom Audience", exact=False),
        ],
        label="Đối tượng tùy chỉnh",
    )
    page.wait_for_timeout(1000)

    source_candidates = (
        [
            page.get_by_text("Trang Facebook", exact=True),
            page.get_by_text("Facebook Page", exact=True),
        ]
        if spec.source == "page"
        else [page.get_by_text("Video", exact=True)]
    )
    _click_first_visible(page, source_candidates, label=f"nguồn {spec.source}")
    page.wait_for_timeout(500)

    _click_first_visible(
        page,
        [
            page.get_by_role("button", name="Tiếp"),
            page.get_by_role("button", name="Next"),
        ],
        label="Tiếp",
    )
    page.wait_for_timeout(1200)
    _dismiss_tos_if_present(page)

    dialog = page.get_by_role("dialog").last
    if spec.source == "page":
        _select_page_in_dialog(page, dialog, spec.page_name)
        page.wait_for_timeout(500)

        # Open event selector (typically the 2nd combobox/dropdown inside the Page dialog)
        combos = dialog.get_by_role("combobox")
        if combos.count() >= 2:
            combos.nth(1).click()
        elif combos.count() == 1:
            combos.first.click()
        page.wait_for_timeout(600)
        labels = EVENT_LABELS[spec.event]
        _click_first_visible(
            page,
            [page.get_by_text(lbl, exact=False) for lbl in labels],
            label=f"sự kiện {spec.event}",
        )
    else:
        combos = dialog.get_by_role("combobox")
        if combos.count() > 0:
            combos.first.click()
            page.wait_for_timeout(600)
        _click_first_visible(
            page,
            [page.get_by_text(lbl, exact=False) for lbl in EVENT_LABELS["video_50"]],
            label="sự kiện video 50%",
        )
        page.wait_for_timeout(600)
        _click_first_visible(
            page,
            [
                dialog.get_by_role("button", name="Chọn video"),
                dialog.get_by_role("button", name="Choose videos"),
                dialog.get_by_text("Chọn video", exact=False),
            ],
            label="Chọn video",
        )
        page.wait_for_timeout(1500)
        vid_dialog = page.get_by_role("dialog").last
        _select_page_in_dialog(page, vid_dialog, spec.page_name)
        page.wait_for_timeout(1500)
        checks = vid_dialog.locator("input[type='checkbox']")
        picked = 0
        for idx in range(min(checks.count(), 12)):
            cb = checks.nth(idx)
            try:
                if not cb.is_checked():
                    cb.click()
                    picked += 1
            except Exception:
                continue
        if picked == 0:
            raise RuntimeError("Không chọn được checkbox video nào trong hộp thoại Chọn video.")
        _click_first_visible(
            vid_dialog,
            [
                vid_dialog.get_by_role("button", name="Xác nhận"),
                vid_dialog.get_by_role("button", name="Confirm"),
            ],
            label="Xác nhận chọn video",
        )
        page.wait_for_timeout(900)

    _fill_retention_and_name(page, dialog, spec)
    page.wait_for_timeout(500)
    page.screenshot(path=str(screenshot_dir / f"before_submit_{spec.event}_{spec.retention_days}.png"))

    _click_first_visible(
        dialog,
        [
            dialog.get_by_role("button", name="Tạo đối tượng"),
            dialog.get_by_role("button", name="Create Audience"),
        ],
        label=f"Tạo đối tượng ({spec.name})",
    )
    page.wait_for_timeout(2500)

    # Dismiss optional "Xong / Done" confirmation card
    for done_label in ("Xong", "Done"):
        done_btn = page.get_by_role("button", name=done_label).last
        try:
            if done_btn.is_visible(timeout=2000):
                done_btn.click()
                page.wait_for_timeout(800)
                break
        except Exception:
            continue


def fetch_existing_audiences(client: MetaClient, ad_account_id: str) -> list[dict[str, Any]]:
    """List current Custom Audiences on the ad account via Meta Graph API."""
    resp = client.get(
        f"{ad_account_id}/customaudiences",
        fields="id,name,subtype,retention_days,approximate_count_lower_bound",
        limit=100,
    )
    return list(resp.get("data", []))


def attach_warm_audiences_to_t3(
    client: MetaClient,
    adset_id: str,
    audiences: list[dict[str, Any]],
) -> dict[str, Any]:
    """Attach warm Page/Video audiences (include) and Messaged 365d (exclude) onto T3 ad set."""
    by_name = {str(a.get("name") or "").strip().casefold(): a for a in audiences}
    include_ids = []
    for target_name in ("khsk - tuong tac page 365d", "khsk - xem video 50% 365d"):
        if target_name in by_name:
            include_ids.append({"id": str(by_name[target_name]["id"]), "name": str(by_name[target_name]["name"])})
    if not include_ids:
        return {"updated": False, "reason": "Chưa tìm thấy tệp Tương tác Page 365d hoặc Xem video 50%."}

    exclude_ids = []
    if "khsk - da nhan tin 365d" in by_name:
        ex = by_name["khsk - da nhan tin 365d"]
        exclude_ids.append({"id": str(ex["id"]), "name": str(ex["name"])})

    cur = client.get(adset_id, fields="id,targeting")
    targeting = dict(cur.get("targeting") or {})
    targeting["custom_audiences"] = include_ids
    if exclude_ids:
        targeting["excluded_custom_audiences"] = exclude_ids
    res = client.post(adset_id, targeting=targeting)
    return {"updated": True, "adset_id": adset_id, "included": include_ids, "excluded": exclude_ids, "meta": res}


def run_computer_use(
    *,
    specs: list[AudienceSpec],
    ad_account_override: str = "",
    cdp_url: str,
    profile_dir: Path,
    screenshot_dir: Path,
    login_timeout_sec: int,
    dry_run: bool,
    attach_t3_adset: str,
) -> dict[str, Any]:
    """Check existing Meta Custom Audiences, create missing ones via UI, and verify via API."""
    tool.load_env(PROJECT_ROOT / ".env", override=True)
    cfg = MetaConfig.from_env()
    if ad_account_override:
        clean_acc = ad_account_override.strip()
        if not clean_acc.startswith("act_"):
            clean_acc = f"act_{clean_acc}"
        cfg = MetaConfig(
            access_token=cfg.access_token,
            api_version=cfg.api_version,
            ad_account_id=clean_acc,
            page_id=cfg.page_id,
            adset_template_map=cfg.adset_template_map,
            default_adset_template_id=cfg.default_adset_template_id,
            allow_default_template=cfg.allow_default_template,
            test_mode=cfg.test_mode,
        )
    cfg.validate(require_page=True)
    client = MetaClient(cfg)

    existing = fetch_existing_audiences(client, cfg.ad_account_id)
    missing = plan_missing_audiences(existing, specs)
    url = audiences_url(cfg.ad_account_id)

    result: dict[str, Any] = {
        "ad_account_id": cfg.ad_account_id,
        "audiences_url": url,
        "already_existing": [a.get("name") for a in existing],
        "planned_to_create": [s.name for s in missing],
        "created_in_ui": [],
        "errors": [],
    }
    if dry_run or not missing:
        if attach_t3_adset and not dry_run:
            result["t3_attach"] = attach_warm_audiences_to_t3(client, attach_t3_adset, existing)
        return result

    from playwright.sync_api import sync_playwright

    use_cdp = bool(cdp_url and _cdp_reachable(cdp_url))
    result["browser_mode"] = f"cdp:{cdp_url}" if use_cdp else f"chrome_profile:{profile_dir}"

    with sync_playwright() as pw:
        if use_cdp:
            browser = pw.chromium.connect_over_cdp(cdp_url)
            context = browser.contexts[0] if browser.contexts else browser.new_context()
            page = context.new_page()
        else:
            profile_dir.mkdir(parents=True, exist_ok=True)
            context = pw.chromium.launch_persistent_context(
                str(profile_dir),
                channel="chrome",
                headless=False,
                viewport={"width": 1440, "height": 900},
            )
            page = context.pages[0] if context.pages else context.new_page()

        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        # Wait for Ads Manager Audiences header/button (gives user time to login once if persistent profile is fresh)
        ready = False
        for text in ("Tạo đối tượng", "Create Audience"):
            try:
                page.get_by_text(text, exact=False).first.wait_for(
                    state="visible",
                    timeout=login_timeout_sec * 1000,
                )
                ready = True
                break
            except Exception:
                continue
        if not ready:
            screenshot_dir.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(screenshot_dir / "login_or_load_timeout.png"))
            raise RuntimeError(
                f"Hết {login_timeout_sec}s chờ Ads Manager tải nút Tạo đối tượng. Hãy đăng nhập Facebook rồi chạy lại."
            )

        for spec in missing:
            try:
                _create_single_audience_ui(page, spec, screenshot_dir)
                result["created_in_ui"].append(spec.name)
            except Exception as exc:  # noqa: BLE001 - capture step screenshot cleanly per item
                screenshot_dir.mkdir(parents=True, exist_ok=True)
                err_shot = screenshot_dir / f"error_{spec.event}_{spec.retention_days}.png"
                try:
                    page.screenshot(path=str(err_shot))
                except Exception:
                    pass
                result["errors"].append({"name": spec.name, "error": str(exc), "screenshot": str(err_shot)})

        if not use_cdp:
            context.close()
        else:
            page.close()

    after = fetch_existing_audiences(client, cfg.ad_account_id)
    result["verified_audiences_after"] = [
        {"id": a.get("id"), "name": a.get("name"), "count": a.get("approximate_count_lower_bound")}
        for a in after
    ]
    if attach_t3_adset:
        result["t3_attach"] = attach_warm_audiences_to_t3(client, attach_t3_adset, after)
    return result


def build_specs_from_args(args: argparse.Namespace) -> list[AudienceSpec]:
    """Build custom audience specs from either single custom flags or the default preset."""
    if args.name:
        source = "video" if args.event == "video_50" else args.source
        return [
            AudienceSpec(
                name=args.name.strip(),
                source=source,
                event=args.event,
                retention_days=args.days,
                page_name=args.page_name.strip() or DEFAULT_PAGE_NAME,
            )
        ]
    return [s for s in DEFAULT_SPECS if args.only == "all" or s.source == args.only]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Tự động tạo Custom Audience Trang Facebook / Video qua Chrome (Computer Use).",
    )
    parser.add_argument("--account", default="", help="Ad Account ID (vd act_1074944812208397), mặc định lấy từ .env.")
    parser.add_argument("--name", default="", help="Tên tệp riêng lẻ muốn tạo (bỏ trống để chạy preset Khải Hoàn).")
    parser.add_argument("--source", choices=("page", "video"), default="page", help="Nguồn tệp khi truyền --name.")
    parser.add_argument("--event", choices=("page_engaged", "page_messaged", "video_50"), default="page_engaged", help="Sự kiện khi truyền --name.")
    parser.add_argument("--days", type=int, default=365, help="Số ngày giữ chân (1..365) khi truyền --name.")
    parser.add_argument("--page-name", default=DEFAULT_PAGE_NAME, help="Tên Fanpage nguồn cần chọn trên UI.")
    parser.add_argument("--cdp", default=DEFAULT_CDP_URL, help="URL Chrome remote debugging (mặc định http://127.0.0.1:9222).")
    parser.add_argument("--profile-dir", default=str(DEFAULT_PROFILE_DIR), help="Thư mục profile Chrome lưu đăng nhập nếu chưa mở CDP.")
    parser.add_argument("--screenshot-dir", default=str(DEFAULT_SCREENSHOT_DIR), help="Thư mục lưu ảnh chụp chẩn đoán.")
    parser.add_argument("--login-timeout", type=int, default=180, help="Số giây tối đa chờ đăng nhập Facebook nếu profile mới.")
    parser.add_argument("--only", choices=("all", "page", "video"), default="all", help="Khi chạy preset: chỉ tạo tệp Page, Video, hoặc cả hai.")
    parser.add_argument("--attach-t3-adset", default="", help="Nếu truyền Ad Set ID (vd 120251808947720549), tự gắn tệp ấm vào T3 sau khi tạo.")
    parser.add_argument("--dry-run", action="store_true", help="Chỉ kiểm tra API xem thiếu tệp nào, chưa mở trình duyệt.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    specs = build_specs_from_args(args)
    report = run_computer_use(
        specs=specs,
        ad_account_override=args.account,
        cdp_url=args.cdp,
        profile_dir=Path(args.profile_dir),
        screenshot_dir=Path(args.screenshot_dir),
        login_timeout_sec=args.login_timeout,
        dry_run=args.dry_run,
        attach_t3_adset=args.attach_t3_adset.strip(),
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report.get("errors") else 0


if __name__ == "__main__":
    raise SystemExit(main())
