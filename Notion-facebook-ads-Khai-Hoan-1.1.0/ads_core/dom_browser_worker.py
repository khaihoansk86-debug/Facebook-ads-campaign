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
