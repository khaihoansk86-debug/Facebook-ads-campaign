"""Read-only Meta Ads Manager UI crawler via Edge CDP (http://127.0.0.1:9222).

Connects only to an explicit user-started Edge remote-debugging port, verifies the
session is authenticated (stops with LOGIN_REQUIRED if on login/2FA/checkpoint),
and captures screenshots + sanitized UI labels/fields across Campaigns, AdSets,
Ads, and Custom Audiences without publishing or modifying live spend.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from playwright.sync_api import Page, sync_playwright

CDP_URL = "http://127.0.0.1:9222"
ACT_ID = "1074944812208397"
OUT_DIR = Path(__file__).resolve().parent.parent / "scratch" / "ads_ui_crawl"
SHOT_DIR = OUT_DIR / "shots"

UI_DUMP_JS = r"""
() => {
  const isVis = (el) => {
    if (!el) return false;
    const s = getComputedStyle(el);
    if (s.display === 'none' || s.visibility === 'hidden' || s.opacity === '0') return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const dialogs = Array.from(document.querySelectorAll("[role='dialog'], [aria-modal='true']")).filter(isVis);
  const root = dialogs.length ? dialogs[dialogs.length - 1] : document.body;
  const headings = Array.from(root.querySelectorAll("h1,h2,h3,h4,[role='heading']")).filter(isVis)
    .map(e => (e.innerText || "").replace(/\s+/g, " ").trim().slice(0, 140))
    .filter(Boolean);
  const items = [];
  const seen = new Set();
  const sel = "button,[role='button'],[role='radio'],[role='checkbox'],[role='combobox'],[role='option'],[role='menuitem'],[role='menuitemradio'],[role='tab'],input,select,textarea,label";
  for (const el of Array.from(root.querySelectorAll(sel))) {
    if (!isVis(el)) continue;
    if (el.tagName === 'INPUT' && el.type === 'password') continue;
    const role = el.getAttribute('role') || el.tagName.toLowerCase();
    const text = (el.innerText || "").replace(/\s+/g, " ").trim().slice(0, 180);
    const aria = (el.getAttribute('aria-label') || "").trim().slice(0, 140);
    const ph = (el.getAttribute('placeholder') || "").trim().slice(0, 100);
    const key = `${role}|${aria}|${ph}|${text}`;
    if (seen.has(key)) continue;
    seen.add(key);
    items.push({
      role,
      tag: el.tagName.toLowerCase(),
      type: el.getAttribute('type') || undefined,
      aria: aria || undefined,
      placeholder: ph || undefined,
      text: text || undefined,
      checked: el.getAttribute('aria-checked') || (typeof el.checked === 'boolean' ? el.checked : undefined),
      selected: el.getAttribute('aria-selected') || undefined,
      disabled: el.disabled || el.getAttribute('aria-disabled') === 'true' || undefined,
    });
    if (items.length >= 220) break;
  }
  return {
    url: location.href.split('#')[0],
    title: document.title,
    dialog_count: dialogs.length,
    headings: Array.from(new Set(headings)).slice(0, 30),
    controls: items,
  };
}
"""


def _is_auth_screen(url: str, title: str) -> bool:
    low = f"{url} {title}".lower()
    return any(tok in low for tok in ("login", "checkpoint", "two_step", "two-factor", "log in"))


def _snap(page: Page, name: str, records: list[dict[str, Any]]) -> dict[str, Any]:
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    shot_path = SHOT_DIR / f"{name}.png"
    page.screenshot(path=str(shot_path), full_page=False)
    data = page.evaluate(UI_DUMP_JS)
    data["step"] = name
    data["screenshot"] = str(shot_path)
    records.append(data)
    print(f"[CAPTURED] {name} -> {len(data.get('controls', []))} controls | headings={len(data.get('headings', []))}")
    return data


def _click_first(page: Page, labels: list[str], timeout_ms: int = 5000) -> bool:
    for lbl in labels:
        for role in ("button", "menuitem", "menuitemradio", "radio", "tab", "option"):
            loc = page.get_by_role(role, name=lbl)
            if loc.count() > 0:
                try:
                    loc.first.wait_for(state="visible", timeout=timeout_ms)
                    loc.first.click(timeout=timeout_ms)
                    return True
                except Exception:
                    pass
        loc_txt = page.get_by_text(lbl, exact=False)
        if loc_txt.count() > 0:
            try:
                loc_txt.first.wait_for(state="visible", timeout=timeout_ms)
                loc_txt.first.click(timeout=timeout_ms)
                return True
            except Exception:
                pass
    return False


def _close_modal_safe(page: Page) -> None:
    _click_first(page, ["Đóng", "Close", "Hủy", "Cancel"], timeout_ms=2500)
    page.wait_for_timeout(800)
    _click_first(page, ["Bỏ bản nháp", "Discard draft", "Đóng không lưu", "Close without saving", "Bỏ", "Discard"], timeout_ms=2500)
    page.wait_for_timeout(800)


def _compare_with_baseline() -> int:
    baseline_path = Path(__file__).resolve().parent.parent / "skills" / "khai-hoan-meta-ads-planning" / "references" / "meta-ui-baseline.json"
    map_path = OUT_DIR / "ads_manager_ui_map.json"
    if not baseline_path.is_file():
        print(f"MISSING_BASELINE: {baseline_path}")
        return 1
    if not map_path.is_file():
        print(f"MISSING_CAPTURE: {map_path}. Hay chay crawl truoc khi --diff.")
        return 1
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    records = json.loads(map_path.read_text(encoding="utf-8"))
    captured_texts = {
        str(c.get("text") or "").strip()
        for rec in records
        for c in (rec.get("controls") or [])
        if str(c.get("text") or "").strip()
    }
    print(f"Comparing {len(records)} captured screens against baseline {baseline.get('verified_at')}...")
    missing = []
    for section, vals in (
        ("objectives", baseline.get("objectives", [])),
        ("video_audience_tiers", baseline.get("video_audience_tiers", [])),
        ("engagement_conversion_locations", baseline.get("engagement_conversion_locations", [])),
    ):
        for label in vals:
            if not any(label.lower() in txt.lower() for txt in captured_texts):
                missing.append((section, label))
    if missing:
        print(f"[DRIFT_DETECTED] {len(missing)} baseline items missing from capture:")
        for sec, lbl in missing:
            print(f"  - [{sec}] {lbl}")
    else:
        print("[OK] All core baseline items matched latest UI capture.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only Meta Ads Manager UI crawler & baseline diff")
    parser.add_argument("--diff", action="store_true", help="Compare last crawl JSON with meta-ui-baseline.json")
    args = parser.parse_args()
    if args.diff:
        return _compare_with_baseline()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []

    with sync_playwright() as p:
        try:
            browser = p.chromium.connect_over_cdp(CDP_URL)
        except Exception as exc:
            print(f"CDP_CONNECT_ERROR: Không kết nối được Edge tại {CDP_URL}. Hãy chạy D:\\tool ads\\mo_edge_ai_ads.bat trước. Chi tiết: {exc}")
            return 2

        context = browser.contexts[0] if browser.contexts else browser.new_context()
        page = next((pg for pg in context.pages if "adsmanager.facebook.com" in pg.url), None)
        if page is None:
            page = context.pages[0] if context.pages else context.new_page()
            page.goto(f"https://adsmanager.facebook.com/adsmanager/manage/campaigns?act={ACT_ID}", wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(4000)

        page.set_viewport_size({"width": 1440, "height": 900})
        if _is_auth_screen(page.url, page.title()):
            print(f"LOGIN_REQUIRED: Edge đang ở trang đăng nhập ({page.url}). Hãy đăng nhập Facebook/BM trong Edge rồi chạy lại.")
            return 3

        _snap(page, "01_campaigns_overview", records)

        # Open Create Campaign wizard safely
        if _click_first(page, ["Tạo", "Create"], timeout_ms=8000):
            page.wait_for_timeout(2000)
            _snap(page, "02_create_campaign_objectives", records)

            for slug, obj_labels in [
                ("engagement", ["Lượt tương tác", "Engagement"]),
                ("awareness", ["Mức độ nhận biết", "Awareness"]),
                ("leads", ["Khách hàng tiềm năng", "Leads"]),
                ("sales", ["Doanh số", "Sales"]),
                ("traffic", ["Lưu lượng truy cập", "Traffic"]),
            ]:
                if _click_first(page, obj_labels, timeout_ms=3000):
                    page.wait_for_timeout(1200)
                    _snap(page, f"03_obj_{slug}_preview", records)

            # Enter Campaign -> AdSet -> Ad wizard on Engagement (without publishing)
            if _click_first(page, ["Lượt tương tác", "Engagement"], timeout_ms=3000):
                page.wait_for_timeout(800)
                if _click_first(page, ["Tiếp tục", "Continue"], timeout_ms=5000):
                    page.wait_for_timeout(2500)
                    # Handle manual vs Advantage+ intermediate prompt if shown
                    if _click_first(page, ["Chiến dịch lượt tương tác thủ công", "Manual engagement campaign"], timeout_ms=2500):
                        page.wait_for_timeout(800)
                        _click_first(page, ["Tiếp tục", "Continue"], timeout_ms=3000)
                        page.wait_for_timeout(2500)
                    _snap(page, "04_campaign_level_fields", records)

                    if _click_first(page, ["Nhóm quảng cáo mới", "New Engagement Ad Set", "Tiếp", "Next"], timeout_ms=4000):
                        page.wait_for_timeout(2500)
                        _snap(page, "05_adset_top_fields", records)
                        page.mouse.wheel(0, 750)
                        page.wait_for_timeout(1000)
                        _snap(page, "06_adset_mid_audience", records)
                        page.mouse.wheel(0, 850)
                        page.wait_for_timeout(1000)
                        _snap(page, "07_adset_low_placements", records)

                    if _click_first(page, ["Quảng cáo mới", "New Engagement Ad", "Tiếp", "Next"], timeout_ms=4000):
                        page.wait_for_timeout(2500)
                        _snap(page, "08_ad_top_creative", records)
                        page.mouse.wheel(0, 800)
                        page.wait_for_timeout(1000)
                        _snap(page, "09_ad_low_cta_tracking", records)

            _close_modal_safe(page)

        # Inspect Custom Audiences dialog cleanly
        page.goto(f"https://adsmanager.facebook.com/adsmanager/audiences?act={ACT_ID}", wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(4000)
        if not _is_auth_screen(page.url, page.title()):
            _snap(page, "10_audiences_overview", records)
            if _click_first(page, ["Tạo đối tượng", "Create Audience"], timeout_ms=6000):
                page.wait_for_timeout(1000)
                if _click_first(page, ["Đối tượng tùy chỉnh", "Custom Audience"], timeout_ms=5000):
                    page.wait_for_timeout(1500)
                    _snap(page, "11_custom_audience_sources", records)
                    for src_slug, src_labels in [("page", ["Trang Facebook", "Facebook Page"]), ("video", ["Video"])]:
                        if _click_first(page, src_labels, timeout_ms=3000):
                            page.wait_for_timeout(600)
                            if _click_first(page, ["Tiếp", "Next"], timeout_ms=3000):
                                page.wait_for_timeout(1800)
                                _snap(page, f"12_ca_{src_slug}_form", records)
                                _click_first(page, ["Quay lại", "Back"], timeout_ms=2500)
                                page.wait_for_timeout(1000)
                    _close_modal_safe(page)

        out_json = OUT_DIR / "ads_manager_ui_map.json"
        out_json.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"DONE: Saved {len(records)} UI steps to {out_json}")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
