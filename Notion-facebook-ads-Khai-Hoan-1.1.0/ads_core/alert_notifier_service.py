"""Throttled Telegram / Operational Alert Notifier for Watchdog, Inbox SLA & DOM Worker."""
from __future__ import annotations

import json
import os
import threading
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

DEFAULT_ALERT_STATE_PATH = Path(__file__).resolve().parent.parent / ".web_state" / "alert_dispatch_state.json"
_ALERT_LOCK = threading.RLock()


def _read_state(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else {}
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}


def _write_state(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def send_telegram_alert(
    text: str,
    *,
    bot_token: str | None = None,
    chat_id: str | None = None,
    timeout: int = 12,
) -> dict[str, Any]:
    """Send a concise alert text to configured Telegram bot chat without raising on network errors."""
    tok = str(bot_token or os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
    cid = str(chat_id or os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
    msg = str(text or "").strip()
    if not tok or not cid or not msg:
        return {"ok": False, "skipped": True, "reason": "missing_telegram_config"}

    req = urllib.request.Request(
        f"https://api.telegram.org/bot{tok}/sendMessage",
        data=json.dumps({"chat_id": cid, "text": msg[:3900], "disable_web_page_preview": True}).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            return {"ok": bool(body.get("ok")), "result": body.get("result")}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def dispatch_watchdog_and_ops_alerts(
    watchdog_doc: dict[str, Any] | None,
    *,
    dom_status: dict[str, Any] | None = None,
    state_path: Path = DEFAULT_ALERT_STATE_PATH,
    cooldown_hours: float = 6.0,
    now_utc: datetime | None = None,
    sender: Any = None,
) -> dict[str, Any]:
    """Send deduplicated Telegram alerts for HIGH Watchdog events, Inbox SLA >=10m, and DOM login loss."""
    if str(os.environ.get("KH_TELEGRAM_ALERTS_ENABLED", "1")).strip() == "0":
        return {"ok": True, "sent_count": 0, "skipped_reason": "disabled"}

    utc_now = now_utc or datetime.now(timezone.utc)
    if utc_now.tzinfo is None:
        utc_now = utc_now.replace(tzinfo=timezone.utc)
    send_fn = sender or send_telegram_alert

    candidates: list[tuple[str, str]] = []
    wd = watchdog_doc or {}
    for al in wd.get("alerts") or []:
        if not isinstance(al, dict):
            continue
        sev = str(al.get("severity") or "").upper()
        code = str(al.get("code") or "")
        if sev != "HIGH" and code != "INBOX_SLA_OVERDUE":
            continue
        obj_id = str(al.get("object_id") or al.get("project_id") or "global")
        key = f"wd:{code}:{obj_id}"
        proj = str(al.get("project_name") or al.get("account_name") or "")
        title = str(al.get("title") or code)
        detail = str(al.get("detail") or "")
        candidates.append((key, f"[{sev}] {proj + ' · ' if proj else ''}{title}\n{detail}"))

    dom = dom_status or {}
    if dom.get("needs_login"):
        candidates.append(
            (
                "dom:needs_login",
                "[CẦN ĐĂNG NHẬP DOM] Phiên Chrome Business Suite trên Xeon bị đăng xuất/checkpoint — mở Cockpit bấm 'Mở trình duyệt đăng nhập'.",
            )
        )

    if not candidates:
        return {"ok": True, "sent_count": 0, "checked_count": 0}

    with _ALERT_LOCK:
        st = _read_state(Path(state_path))
        last_sent = st.get("last_sent") if isinstance(st.get("last_sent"), dict) else {}
        cutoff = utc_now - timedelta(hours=max(0.25, float(cooldown_hours or 6.0)))

        lines_to_send: list[str] = []
        sent_keys: list[str] = []
        for key, msg in candidates:
            prev_iso = str(last_sent.get(key) or "")
            if prev_iso:
                try:
                    prev_dt = datetime.fromisoformat(prev_iso.replace("Z", "+00:00"))
                    if prev_dt.tzinfo is None:
                        prev_dt = prev_dt.replace(tzinfo=timezone.utc)
                    if prev_dt >= cutoff:
                        continue
                except ValueError:
                    pass
            lines_to_send.append("• " + msg)
            sent_keys.append(key)

        if not lines_to_send:
            return {"ok": True, "sent_count": 0, "checked_count": len(candidates), "throttled": True}

        header = "[Khải Hoàn Ads 24/24 · Cảnh báo khẩn]\n"
        res = send_fn(header + "\n".join(lines_to_send[:6]))
        if res and res.get("ok"):
            now_iso = utc_now.isoformat(timespec="seconds")
            for k in sent_keys:
                last_sent[k] = now_iso
            week_ago = utc_now - timedelta(days=7)
            cleaned = {}
            for k, v in last_sent.items():
                try:
                    dt = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    if dt >= week_ago:
                        cleaned[k] = v
                except ValueError:
                    pass
            _write_state(Path(state_path), {"last_sent": cleaned, "updated_at": now_iso})
            return {"ok": True, "sent_count": len(sent_keys), "keys": sent_keys}
        return {"ok": False, "sent_count": 0, "error": res.get("error") or res.get("reason") or "send_failed"}
