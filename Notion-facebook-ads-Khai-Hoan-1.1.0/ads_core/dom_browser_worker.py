"""Persistent Playwright Browser Worker for Meta Business Suite / Ads Manager DOM automation.

Used both for daily DOM tasks that Meta Graph API blocks (e.g. attaching CTA MESSAGE_PAGE
in Development Mode, verifying live Ads Manager state) and as the 24/24 Messenger reply
fallback when Graph API `pages_messaging` returns `META_PERMISSION_DENIED` before App Review.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DOM_PROFILE_DIR = ROOT_DIR / ".web_state" / "dom_browser_profile"
DEFAULT_DOM_STATE_PATH = ROOT_DIR / ".web_state" / "dom_worker_state.json"
DEFAULT_DOM_ERROR_SHOT = ROOT_DIR / ".web_state" / "dom_worker_last_error.png"

_DOM_LOCK = threading.RLock()
_LOGIN_SESSION_PROC: dict[str, Any] = {"active": False, "started_at": ""}


class DomWorkerError(RuntimeError):
    """Structured error raised when DOM automation cannot complete safely."""

    def __init__(self, message: str, *, code: str = "DOM_WORKER_ERROR", needs_login: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.needs_login = needs_login


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _resolve_profile_dir(profile_dir: Path | str | None = None) -> Path:
    raw = str(profile_dir or os.environ.get("KH_DOM_BROWSER_PROFILE_DIR") or "").strip()
    return Path(raw) if raw else DEFAULT_DOM_PROFILE_DIR


def _resolve_state_path(state_path: Path | str | None = None) -> Path:
    raw = str(state_path or os.environ.get("KH_DOM_STATE_PATH") or "").strip()
    return Path(raw) if raw else DEFAULT_DOM_STATE_PATH


def _read_dom_state(state_path: Path | None = None) -> dict[str, Any]:
    p = _resolve_state_path(state_path)
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}


def _write_dom_state(updates: dict[str, Any], state_path: Path | None = None) -> dict[str, Any]:
    p = _resolve_state_path(state_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with _DOM_LOCK:
        cur = _read_dom_state(p)
        cur.update(updates)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(p)
        return cur


def _detect_browser_launch_kwargs() -> dict[str, Any]:
    """Prefer installed Chrome/Edge via Playwright channel/executable so zero extra browser download is needed."""
    exe_override = str(os.environ.get("KH_DOM_BROWSER_EXE") or "").strip()
    if exe_override and Path(exe_override).is_file():
        return {"executable_path": exe_override}
    for path_str, ch in (
        (r"C:\Program Files\Google\Chrome\Application\chrome.exe", "chrome"),
        (r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe", "chrome"),
        (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", "msedge"),
        (r"C:\Program Files\Microsoft\Edge\Application\msedge.exe", "msedge"),
    ):
        if Path(path_str).is_file():
            return {"channel": ch}
    return {}


def is_playwright_available() -> bool:
    try:
        import playwright.sync_api  # noqa: F401
        return True
    except ImportError:
        return False


def get_dom_worker_status(
    *,
    profile_dir: Path | str | None = None,
    state_path: Path | str | None = None,
) -> dict[str, Any]:
    """Return readiness & health status for the persistent Xeon/Local DOM Browser Worker."""
    prof = _resolve_profile_dir(profile_dir)
    st_path = _resolve_state_path(state_path)
    st = _read_dom_state(st_path)
    launch_kw = _detect_browser_launch_kwargs()
    pw_ok = is_playwright_available()
    fallback_enabled = str(os.environ.get("KH_DOM_REPLY_FALLBACK", "1")).strip() != "0"
    headless_default = str(os.environ.get("KH_DOM_HEADLESS", "1")).strip() != "0"
    profile_initialized = prof.is_dir() and any(prof.iterdir()) if prof.exists() else False

    return {
        "ok": True,
        "playwright_installed": pw_ok,
        "browser_channel": launch_kw.get("channel") or launch_kw.get("executable_path") or "chromium",
        "fallback_enabled": fallback_enabled,
        "headless": headless_default,
        "profile_dir": str(prof),
        "profile_initialized": profile_initialized,
        "login_window_open": bool(_LOGIN_SESSION_PROC.get("active")),
        "needs_login": bool(st.get("needs_login", not profile_initialized)),
        "last_login_ok_at": str(st.get("last_login_ok_at") or ""),
        "last_action_at": str(st.get("last_action_at") or ""),
        "last_error": str(st.get("last_error") or ""),
        "sent_count": int(st.get("sent_count") or 0),
        "cta_attached_count": int(st.get("cta_attached_count") or 0),
    }


def _is_login_or_checkpoint_url(url: str) -> bool:
    low = str(url or "").lower()
    if any(tok in low for tok in ("/login", "facebook.com/checkpoint", "two_step_verification", "/recover/", "account/status")):
        return True
    return False


def _page_shows_login_form(page: Any) -> bool:
    try:
        if _is_login_or_checkpoint_url(page.url):
            return True
        if page.locator('input[name="email"][type="text"], input#email, input[name="pass"]').count() > 0:
            return True
    except Exception:
        pass
    return False


def run_with_persistent_context(
    fn: Callable[[Any], Any],
    *,
    headless: bool | None = None,
    profile_dir: Path | str | None = None,
    timeout_ms: int = 30000,
) -> Any:
    """Serialize Playwright persistent context execution cleanly across threads."""
    if not is_playwright_available():
        raise DomWorkerError("Chưa cài thư viện Python `playwright` trên máy chủ.", code="PLAYWRIGHT_MISSING")

    from playwright.sync_api import sync_playwright

    prof = _resolve_profile_dir(profile_dir)
    prof.mkdir(parents=True, exist_ok=True)
    use_headless = (str(os.environ.get("KH_DOM_HEADLESS", "1")).strip() != "0") if headless is None else bool(headless)
    launch_kw = _detect_browser_launch_kwargs()

    with _DOM_LOCK:
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                user_data_dir=str(prof),
                headless=use_headless,
                viewport={"width": 1366, "height": 860},
                args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
                **launch_kw,
            )
            try:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                page.set_default_timeout(timeout_ms)
                return fn(page)
            finally:
                try:
                    ctx.close()
                except Exception:
                    pass


def check_dom_login_session(
    *,
    profile_dir: Path | str | None = None,
    state_path: Path | str | None = None,
    headless: bool | None = None,
) -> dict[str, Any]:
    """Read-only probe checking whether the persistent Business Suite browser session is logged in."""
    def _probe(page: Any) -> dict[str, Any]:
        page.goto("https://business.facebook.com/latest/inbox/all", wait_until="domcontentloaded")
        page.wait_for_timeout(3000)
        if _page_shows_login_form(page):
            _write_dom_state(
                {"needs_login": True, "last_error": "Chưa đăng nhập Facebook / Business Suite trên trình duyệt DOM."},
                state_path=state_path,
            )
            return {"ok": False, "logged_in": False, "needs_login": True, "url": page.url}
        _write_dom_state(
            {"needs_login": False, "last_login_ok_at": _utc_now_iso(), "last_error": ""},
            state_path=state_path,
        )
        return {"ok": True, "logged_in": True, "needs_login": False, "url": page.url}

    try:
        return run_with_persistent_context(_probe, headless=headless, profile_dir=profile_dir, timeout_ms=25000)
    except Exception as exc:
        _write_dom_state({"last_error": str(exc)}, state_path=state_path)
        return {"ok": False, "logged_in": False, "needs_login": True, "error": str(exc)}


def open_dom_login_session(
    *,
    target_url: str = "https://business.facebook.com/latest/inbox/all",
    profile_dir: Path | str | None = None,
    state_path: Path | str | None = None,
    wait_seconds: int = 240,
) -> dict[str, Any]:
    """Open a visible browser window on the server/PC desktop so the user can log into Meta once."""
    if _LOGIN_SESSION_PROC.get("active"):
        return {"ok": True, "already_open": True, "message": "Cửa sổ đăng nhập trình duyệt DOM đang mở sẵn."}

    def _bg() -> None:
        _LOGIN_SESSION_PROC["active"] = True
        _LOGIN_SESSION_PROC["started_at"] = _utc_now_iso()
        try:
            def _interactive(page: Any) -> None:
                page.goto(target_url, wait_until="domcontentloaded")
                deadline = time.monotonic() + max(30, int(wait_seconds or 240))
                logged = False
                while time.monotonic() < deadline:
                    try:
                        if not _page_shows_login_form(page) and "business.facebook.com" in str(page.url or "").lower():
                            # Wait briefly to make sure cookies settle, or stay open briefly if user just landed
                            if page.locator('[contenteditable="true"], [role="navigation"], [aria-label*="Inbox"], [aria-label*="Hộp thư"]').count() > 0:
                                logged = True
                                _write_dom_state(
                                    {"needs_login": False, "last_login_ok_at": _utc_now_iso(), "last_error": ""},
                                    state_path=state_path,
                                )
                                page.wait_for_timeout(2000)
                                break
                    except Exception:
                        break
                    page.wait_for_timeout(2000)
                if not logged and _page_shows_login_form(page):
                    _write_dom_state({"needs_login": True, "last_error": "Hết thời gian chờ đăng nhập trình duyệt DOM."}, state_path=state_path)

            run_with_persistent_context(_interactive, headless=False, profile_dir=profile_dir, timeout_ms=30000)
        except Exception as exc:
            _write_dom_state({"last_error": f"Mở trình duyệt đăng nhập lỗi: {exc}"}, state_path=state_path)
        finally:
            _LOGIN_SESSION_PROC["active"] = False

    t = threading.Thread(target=_bg, name="DomWorker-Login", daemon=True)
    t.start()
    return {
        "ok": True,
        "launched": True,
        "profile_dir": str(_resolve_profile_dir(profile_dir)),
        "message": "Đã mở cửa sổ trình duyệt DOM. Hãy đăng nhập Facebook / Business Suite một lần; sau khi vào được Hộp thư, phiên sẽ tự lưu.",
    }


def _build_inbox_url(thread_url: str = "", page_id: str = "", conv_id: str = "") -> str:
    raw = str(thread_url or "").strip()
    if raw and "business.facebook.com" in raw.lower():
        return raw
    if page_id:
        return f"https://business.facebook.com/latest/inbox/messenger?asset_id={page_id}"
    if raw:
        return raw
    return "https://business.facebook.com/latest/inbox/messenger"


def _normalize_dom_name(value: str) -> str:
    return " ".join(str(value or "").strip().lower().split())


def _read_active_pane_headings(page: Any) -> list[str]:
    """Read visible heading texts ONLY from the active center/right thread panes (x >= 440), never the left sidebar."""
    raw = page.evaluate(
        """() => {
            const splitHeadings = [];
            const allHeadings = [];
            document.querySelectorAll('h1, h2, h3, [role="heading"]').forEach(el => {
                const r = el.getBoundingClientRect();
                const t = (el.innerText || '').trim().replace(/\\s+/g, ' ');
                if (!t || r.width <= 0 || r.height <= 0) return;
                allHeadings.push(t);
                if (r.x >= 440 && r.y < 260) {
                    splitHeadings.push(t);
                }
            });
            return splitHeadings.length ? splitHeadings : allHeadings;
        }"""
    )
    return [str(x).strip() for x in (raw or []) if str(x).strip()]


def _active_thread_matches(page: Any, expected_customer_name: str) -> bool:
    exp_name = _normalize_dom_name(expected_customer_name)
    if not exp_name:
        return True
    headings = _read_active_pane_headings(page)
    return any(_normalize_dom_name(h) == exp_name or exp_name in _normalize_dom_name(h) for h in headings)


def _select_thread_in_sidebar(page: Any, expected_customer_name: str, *, max_scrolls: int = 10) -> bool:
    """Locate and click exact customer name in the Business Suite left thread list (x < 440)."""
    exp_name = _normalize_dom_name(expected_customer_name)
    if not exp_name:
        return True
    for step in range(max(1, int(max_scrolls))):
        hit = page.evaluate(
            """(targetLow) => {
                const nodes = document.querySelectorAll('span, div, a, strong');
                for (const el of nodes) {
                    if (el.children.length > 0) continue;
                    const t = (el.innerText || '').trim().toLowerCase().replace(/\\s+/g, ' ');
                    if (!t || t !== targetLow) continue;
                    const r = el.getBoundingClientRect();
                    if (r.width > 0 && r.height > 0 && r.x >= 70 && r.x < 440 && r.y >= 220 && r.y < 850) {
                        return {x: r.x + r.width / 2, y: r.y + r.height / 2};
                    }
                }
                return null;
            }""",
            exp_name,
        )
        if isinstance(hit, dict) and hit.get("x") and hit.get("y"):
            page.mouse.click(float(hit["x"]), float(hit["y"]))
            page.wait_for_timeout(2200)
            if _active_thread_matches(page, expected_customer_name):
                return True
        if step < max_scrolls - 1:
            page.mouse.move(250, 500)
            page.mouse.wheel(0, 520)
            page.wait_for_timeout(850)
    return False


def send_messenger_reply_via_dom(
    message_text: str,
    *,
    thread_url: str = "",
    page_id: str = "",
    conv_id: str = "",
    expected_customer_name: str = "",
    profile_dir: Path | str | None = None,
    state_path: Path | str | None = None,
    headless: bool | None = None,
    timeout_ms: int = 30000,
) -> dict[str, Any]:
    """Send a Messenger reply using the persistent Business Suite browser session."""
    txt = str(message_text or "").strip()[:1900]
    if not txt:
        raise DomWorkerError("Nội dung tin nhắn trống.", code="EMPTY_MESSAGE")

    target_url = _build_inbox_url(thread_url=thread_url, page_id=page_id, conv_id=conv_id)

    def _send(page: Any) -> dict[str, Any]:
        page.goto(target_url, wait_until="domcontentloaded")
        page.wait_for_timeout(3500)
        if _page_shows_login_form(page):
            try:
                DEFAULT_DOM_ERROR_SHOT.parent.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(DEFAULT_DOM_ERROR_SHOT))
            except Exception:
                pass
            _write_dom_state(
                {"needs_login": True, "last_error": "Phiên DOM Business Suite chưa đăng nhập hoặc bị checkpoint."},
                state_path=state_path,
            )
            raise DomWorkerError(
                "Trình duyệt DOM chưa đăng nhập Business Suite (hoặc hết phiên). Hãy mở Trình duyệt DOM đăng nhập 1 lần.",
                code="DOM_LOGIN_REQUIRED",
                needs_login=True,
            )

        # Wait for reply composer to render
        composer = page.locator(
            'div[role="textbox"][contenteditable="true"], textarea[placeholder*="Trả lời"], textarea[placeholder*="Reply"], div[contenteditable="true"][aria-label]'
        ).last
        composer.wait_for(state="visible", timeout=15000)

        # Strict active-pane customer verification (never match the left thread list sidebar!)
        exp_name = _normalize_dom_name(expected_customer_name)
        if exp_name:
            if not _active_thread_matches(page, expected_customer_name):
                _select_thread_in_sidebar(page, expected_customer_name, max_scrolls=10)
            if not _active_thread_matches(page, expected_customer_name):
                active_heads = _read_active_pane_headings(page)
                raise DomWorkerError(
                    f"Không mở đúng hội thoại của '{expected_customer_name}' trên DOM (đang mở: {', '.join(active_heads[:3]) or 'không rõ'}). Đã hủy gửi để tránh gửi nhầm khách.",
                    code="DOM_THREAD_MISMATCH",
                )
            # Re-resolve composer inside the newly opened thread pane
            composer = page.locator(
                'div[role="textbox"][contenteditable="true"], textarea[placeholder*="Trả lời"], textarea[placeholder*="Reply"], div[contenteditable="true"][aria-label]'
            ).last
            composer.wait_for(state="visible", timeout=10000)

        composer.click()
        # Normalize single newlines inside reply to avoid premature Enter submit
        clean_txt = " ".join(txt.splitlines()).strip()
        composer.fill(clean_txt)
        page.wait_for_timeout(300)
        page.keyboard.press("Enter")
        page.wait_for_timeout(2200)

        # Verify sent snippet appears in the active center chat pane (not left sidebar!)
        snippet = clean_txt[:28].lower()

        def _active_chat_text_low() -> str:
            try:
                txt_val = page.evaluate(
                    """() => {
                        const main = document.querySelector('div[role="main"]');
                        const box = main ? main.getBoundingClientRect() : null;
                        if (box && box.width > 500) {
                            // Collect text from message area x >= 440 to exclude left thread sidebar
                            const parts = [];
                            const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
                            let n;
                            while ((n = w.nextNode())) {
                                const v = (n.nodeValue || '').trim();
                                if (!v || !n.parentElement) continue;
                                const r = n.parentElement.getBoundingClientRect();
                                if (r.width > 0 && r.x >= 440 && r.x < 1050) parts.push(v);
                            }
                            if (parts.length) return parts.join(' ');
                        }
                        return document.body ? (document.body.innerText || '') : '';
                    }"""
                )
                return " ".join(str(txt_val or "").lower().split())
            except Exception:
                return ""

        body_after = _active_chat_text_low()
        if snippet and snippet not in body_after:
            # Retry clicking explicit Send button if Enter inserted newline instead of sending
            send_btn = page.locator('[aria-label*="Gửi"], [aria-label*="Send"], button:has-text("Gửi"), button:has-text("Send")').last
            if send_btn.count() > 0 and send_btn.is_visible():
                send_btn.click()
                page.wait_for_timeout(2000)
                body_after = _active_chat_text_low()

        if snippet and snippet not in body_after:
            raise DomWorkerError("Đã gõ nội dung nhưng chưa thấy tin nhắn xuất hiện trong luồng chat DOM.", code="DOM_SEND_UNCONFIRMED")

        st_prev = _read_dom_state(state_path)
        _write_dom_state(
            {
                "needs_login": False,
                "last_login_ok_at": _utc_now_iso(),
                "last_action_at": _utc_now_iso(),
                "last_error": "",
                "sent_count": int(st_prev.get("sent_count") or 0) + 1,
            },
            state_path=state_path,
        )
        return {
            "ok": True,
            "channel": "DOM_BUSINESS_SUITE",
            "message_id": f"dom_{int(time.time())}",
            "thread_url": page.url,
        }

    return run_with_persistent_context(_send, headless=headless, profile_dir=profile_dir, timeout_ms=timeout_ms)


def _extract_short_post_id(post_or_url: str) -> str:
    """Extract the trailing numeric Facebook post/reel/video ID from an ID or URL."""
    raw = str(post_or_url or "").strip().rstrip("/")
    if not raw:
        raise DomWorkerError("Thiếu ID bài viết / link Reel để gắn nút Gửi tin nhắn.", code="DOM_INVALID_POST_ID")
    if "_" in raw and raw.rsplit("_", 1)[-1].isdigit():
        return raw.rsplit("_", 1)[-1]
    m = re.search(r"(?:posts|videos|reel|reels)/(\d+)", raw, re.I)
    if m:
        return m.group(1)
    if raw.isdigit():
        return raw
    m2 = re.search(r"(\d{10,})$", raw)
    if m2:
        return m2.group(1)
    raise DomWorkerError(f"Không nhận diện được ID bài viết từ '{post_or_url}'.", code="DOM_INVALID_POST_ID")


def _save_dom_error_screenshot(page: Any, shot_path: Path = DEFAULT_DOM_ERROR_SHOT) -> None:
    try:
        shot_path.parent.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(shot_path))
    except Exception:
        pass


def _turn_off_ad_preview(page: Any) -> bool:
    """Disable Ads Manager Ad Preview switch so headless Chromium does not stall rendering video previews."""
    try:
        preview_sw = page.get_by_role("switch", name=re.compile(r"Xem trước quảng cáo|Ad preview", re.I)).first
        if preview_sw.count() > 0 and preview_sw.is_visible() and preview_sw.is_checked():
            preview_sw.click()
            page.wait_for_timeout(400)
            return True
    except Exception:
        pass
    return False


def _delete_staging_ad_in_editor(page: Any) -> bool:
    """Delete only the current temporary staging Ad from Ads Manager standalone editor."""
    try:
        more_btn = page.get_by_role("button", name=re.compile(r"Menu hành động|Actions menu", re.I)).first
        if more_btn.count() == 0 or not more_btn.is_visible():
            return False
        more_btn.click()
        page.wait_for_timeout(500)
        del_item = page.get_by_role("menuitem", name=re.compile(r"Xóa|Delete", re.I)).first
        if del_item.count() == 0 or not del_item.is_visible():
            page.keyboard.press("Escape")
            return False
        del_item.click()
        page.wait_for_timeout(800)
        # Confirm deletion modal if Meta prompts one
        if page.get_by_role("dialog").count() > 0:
            confirm_btn = page.get_by_role("dialog").last.get_by_role(
                "button", name=re.compile(r"^(Xóa|Delete|Xóa bản nháp|Discard)$", re.I)
            ).first
            if confirm_btn.count() > 0 and confirm_btn.is_visible():
                confirm_btn.click()
                page.wait_for_timeout(1500)
        return True
    except Exception:
        return False


def delete_ad_draft_via_dom(
    ad_id: str,
    *,
    ad_account_id: str,
    business_id: str = "",
    profile_dir: Path | str | None = None,
    headless: bool | None = None,
    timeout_ms: int = 30000,
) -> dict[str, Any]:
    """Delete a single Ads Manager draft/staging Ad ID without disturbing other drafts."""
    act = str(ad_account_id or "").replace("act_", "").strip()
    clean_ad_id = str(ad_id or "").strip()
    if not act or not clean_ad_id:
        raise DomWorkerError("Thiếu ad_account_id hoặc ad_id để xóa bản nháp DOM.", code="DOM_INVALID_ARGS")

    def _delete(page: Any) -> dict[str, Any]:
        qs = f"act={act}&treenav=true&selected_ad_ids={clean_ad_id}"
        if business_id:
            qs += f"&business_id={str(business_id).strip()}"
        page.goto(f"https://adsmanager.facebook.com/adsmanager/manage/ads/edit/standalone?{qs}", wait_until="domcontentloaded")
        page.wait_for_timeout(2500)
        if _page_shows_login_form(page):
            raise DomWorkerError("Phiên DOM chưa đăng nhập Ads Manager.", code="DOM_LOGIN_REQUIRED", needs_login=True)
        _turn_off_ad_preview(page)
        deleted = _delete_staging_ad_in_editor(page)
        return {"ok": deleted, "ad_id": clean_ad_id, "deleted": deleted, "url": page.url}

    return run_with_persistent_context(_delete, headless=headless, profile_dir=profile_dir, timeout_ms=timeout_ms)


def attach_post_cta_via_dom(
    post_id: str,
    *,
    ad_account_id: str,
    adset_id: str,
    business_id: str = "",
    ad_name: str = "",
    cta_label: str = "Gửi tin nhắn",
    cleanup_draft: bool = True,
    profile_dir: Path | str | None = None,
    state_path: Path | str | None = None,
    headless: bool | None = None,
    timeout_ms: int = 45000,
) -> dict[str, Any]:
    """Attach MESSAGE_PAGE CTA onto an organic Facebook Post/Reel via Ads Manager Update Post DOM flow."""
    short_id = _extract_short_post_id(post_id)
    act = str(ad_account_id or "").replace("act_", "").strip()
    clean_adset = str(adset_id or "").strip()
    if not act or not clean_adset:
        raise DomWorkerError("Thiếu ad_account_id hoặc adset_id để mở trình gắn nút Ads Manager DOM.", code="DOM_INVALID_ARGS")

    staging_name = str(ad_name or f"[DOM-CTA] {short_id}").strip()

    def _attach(page: Any) -> dict[str, Any]:
        created_draft = False
        try:
            qs = f"act={act}&selected_adset_ids={clean_adset}"
            if business_id:
                qs += f"&business_id={str(business_id).strip()}"
            page.goto(f"https://adsmanager.facebook.com/adsmanager/manage/ads?{qs}", wait_until="domcontentloaded")
            page.wait_for_timeout(2000)
            if _page_shows_login_form(page):
                _write_dom_state({"needs_login": True, "last_error": "Chưa đăng nhập Ads Manager trên DOM Worker."}, state_path=state_path)
                raise DomWorkerError("Trình duyệt DOM chưa đăng nhập Meta / Ads Manager.", code="DOM_LOGIN_REQUIRED", needs_login=True)

            create_btn = page.get_by_role("button", name=re.compile(r"^(Tạo|Create)$", re.I)).first
            create_btn.wait_for(state="visible", timeout=25000)
            page.wait_for_timeout(800)
            create_btn.click()

            dlg = page.get_by_role("dialog").last
            name_box = dlg.get_by_role("textbox", name=re.compile(r"Đặt tên cho quảng cáo|Name this ad", re.I)).first
            name_box.wait_for(state="visible", timeout=15000)
            name_box.fill(staging_name)
            dlg.get_by_role("button", name=re.compile(r"^(Tiếp tục|Continue)$", re.I)).first.click()
            dlg.wait_for(state="hidden", timeout=20000)

            page.wait_for_url(re.compile(r"/adsmanager/manage/ads/edit/"), timeout=20000)
            created_draft = True
            preview_sw = page.get_by_role("switch", name=re.compile(r"Xem trước quảng cáo|Ad preview", re.I)).first
            preview_sw.wait_for(state="visible", timeout=20000)
            _turn_off_ad_preview(page)

            # Scroll middle editor pane (x=540 avoids left tree sidebar at x<420!)
            page.mouse.move(540, 450)
            setup_cb = None
            for _ in range(6):
                setup_cb = page.get_by_role(
                    "combobox",
                    name=re.compile(r"Chọn bài viết có sẵn hoặc tạo bài viết mới|Use existing post|Create ad", re.I),
                ).first
                if setup_cb.count() > 0 and setup_cb.is_visible():
                    break
                page.mouse.wheel(0, 320)
                page.wait_for_timeout(300)

            if setup_cb is None or setup_cb.count() == 0:
                raise DomWorkerError("Không tìm thấy mục Thiết lập quảng cáo trong Ads Manager DOM.", code="DOM_SETUP_NOT_FOUND")

            setup_cb.scroll_into_view_if_needed()
            if not re.search(r"Dùng bài viết hiện có|Use existing post", (setup_cb.inner_text() or ""), re.I):
                setup_cb.click()
                page.get_by_role("option", name=re.compile(r"Dùng bài viết hiện có|Use existing post", re.I)).first.click()
                page.wait_for_timeout(900)
            _turn_off_ad_preview(page)

            sel_btn = page.get_by_role("button", name=re.compile(r"^(Chọn bài viết|Select post)$", re.I)).first
            sel_btn.wait_for(state="visible", timeout=15000)
            sel_btn.scroll_into_view_if_needed()
            sel_btn.click()

            post_dlg = page.get_by_role("dialog").last
            post_dlg.wait_for(state="visible", timeout=15000)

            rem_btn = post_dlg.get_by_role("button", name=re.compile(r"^(Gỡ|Remove)$", re.I))
            if rem_btn.count() > 0 and rem_btn.first.is_visible():
                rem_btn.first.click()
                page.wait_for_timeout(400)

            search_box = post_dlg.get_by_role("textbox", name=re.compile(r"Nhập từ khóa hoặc ID bài viết|Enter post ID|keywords", re.I)).first
            search_box.wait_for(state="visible", timeout=10000)
            search_box.fill(short_id)
            search_box.press("Enter")

            row = post_dlg.get_by_role("row").filter(has_text=short_id).first
            try:
                row.wait_for(state="visible", timeout=15000)
            except Exception as exc:
                cancel_btn = post_dlg.get_by_role("button", name=re.compile(r"^(Hủy|Cancel)$", re.I)).first
                if cancel_btn.count() > 0:
                    cancel_btn.click()
                raise DomWorkerError(
                    f"Không tìm thấy bài viết/Reel ID {short_id} trong hộp thoại Chọn bài viết của TKQC.",
                    code="DOM_POST_NOT_FOUND",
                ) from exc

            row.get_by_role("checkbox").first.check()
            page.wait_for_timeout(400)
            post_dlg.get_by_role("button", name=re.compile(r"^(Tiếp tục|Continue)$", re.I)).last.click()
            post_dlg.wait_for(state="hidden", timeout=15000)
            page.wait_for_timeout(1200)

            _turn_off_ad_preview(page)
            page.mouse.move(540, 450)
            cta_cb = page.get_by_role("combobox", name=re.compile(r"Công cụ chọn CTA|CTA|Call to action", re.I)).first
            for _ in range(8):
                if cta_cb.count() > 0 and cta_cb.is_visible():
                    break
                # Expand post card accordion if Ads Manager collapsed it
                ad_content_btn = page.get_by_role("button", name=re.compile(r"Bài viết|Thước phim|Đã chọn 1/", re.I)).first
                if ad_content_btn.count() > 0 and ad_content_btn.get_attribute("aria-expanded") == "false":
                    ad_content_btn.scroll_into_view_if_needed()
                    ad_content_btn.click()
                    page.wait_for_timeout(900)
                if cta_cb.count() > 0 and cta_cb.is_visible():
                    break
                page.mouse.wheel(0, 320)
                page.wait_for_timeout(350)

            cta_cb.wait_for(state="attached", timeout=12000)
            cta_cb.scroll_into_view_if_needed()
            page.wait_for_timeout(400)
            cur_cta = " ".join((cta_cb.inner_text() or "").split())

            already_ready = bool(re.search(r"Gửi tin nhắn|Send message", cur_cta, re.I))
            if not already_ready:
                cta_cb.click(force=True)
                page.wait_for_timeout(700)
                msg_opt = page.get_by_role("option", name=re.compile(rf"{re.escape(cta_label)}|Gửi tin nhắn|Send message", re.I)).first
                if msg_opt.count() == 0:
                    raise DomWorkerError(
                        f"Bài {short_id} không có tùy chọn nút '{cta_label}' trong Nhóm quảng cáo {clean_adset} (hiện tại: {cur_cta}).",
                        code="DOM_CTA_OPTION_MISSING",
                    )
                msg_opt.click(force=True)

                upd_btn = page.get_by_role("dialog").last.get_by_role("button", name=re.compile(r"Cập nhật bài viết|Update post", re.I)).first
                upd_btn.wait_for(state="visible", timeout=10000)
                upd_btn.click()
                page.wait_for_timeout(4500)

            draft_cleaned = False
            if cleanup_draft and created_draft:
                draft_cleaned = _delete_staging_ad_in_editor(page)

            st_prev = _read_dom_state(state_path)
            _write_dom_state(
                {
                    "needs_login": False,
                    "last_login_ok_at": _utc_now_iso(),
                    "last_action_at": _utc_now_iso(),
                    "last_error": "",
                    "cta_attached_count": int(st_prev.get("cta_attached_count") or 0) + (0 if already_ready else 1),
                },
                state_path=state_path,
            )
            return {
                "ok": True,
                "post_id": str(post_id),
                "short_id": short_id,
                "cta_type": "MESSAGE_PAGE",
                "already_ready": already_ready,
                "draft_cleaned": draft_cleaned,
                "adset_id": clean_adset,
            }
        except DomWorkerError as exc:
            _save_dom_error_screenshot(page)
            if cleanup_draft and created_draft:
                _delete_staging_ad_in_editor(page)
            _write_dom_state({"last_error": str(exc)}, state_path=state_path)
            raise
        except Exception as exc:
            _save_dom_error_screenshot(page)
            if cleanup_draft and created_draft:
                _delete_staging_ad_in_editor(page)
            _write_dom_state({"last_error": str(exc)}, state_path=state_path)
            raise DomWorkerError(f"Gắn nút CTA qua DOM lỗi: {exc}", code="DOM_CTA_ATTACH_FAILED") from exc

    return run_with_persistent_context(_attach, headless=headless, profile_dir=profile_dir, timeout_ms=timeout_ms)


def prune_dom_browser_cache(
    *,
    profile_dir: Path | str | None = None,
    min_age_days: int = 0,
) -> dict[str, Any]:
    """Safely prune Chromium cache subdirectories inside dom_browser_profile while preserving Cookies/login."""
    import shutil

    prof = _resolve_profile_dir(profile_dir)
    if not prof.is_dir():
        return {"ok": True, "pruned_bytes": 0, "removed_dirs": []}

    cache_names = (
        "Cache",
        "Code Cache",
        "GPUCache",
        "DawnGraphiteCache",
        "DawnWebGPUCache",
        "GrShaderCache",
        "ShaderCache",
        "GraphiteDawnCache",
    )
    removed: list[str] = []
    freed = 0
    cutoff = time.time() - max(0, int(min_age_days)) * 86400

    with _DOM_LOCK:
        for base in (prof, prof / "Default", prof / "Default" / "Service Worker"):
            if not base.is_dir():
                continue
            for cname in cache_names + (("CacheStorage",) if base.name == "Service Worker" else ()):
                target = base / cname
                if not target.is_dir():
                    continue
                try:
                    if min_age_days > 0 and target.stat().st_mtime > cutoff:
                        continue
                    size_b = sum(f.stat().st_size for f in target.rglob("*") if f.is_file())
                    shutil.rmtree(target, ignore_errors=True)
                    freed += size_b
                    removed.append(str(target.relative_to(prof)))
                except OSError:
                    pass
    return {"ok": True, "pruned_bytes": freed, "pruned_mb": round(freed / (1024 * 1024), 2), "removed_dirs": removed}
