"""Scoped Operator Keys & LAN Discovery for 2-Tier AI Connect Packs.

- **Admin / Dev Key (`X-Operator-Key`, `khop_...`)**: Full backend & Meta operational
  access across machines (still keeps Token reveal/replace locked to localhost).
- **Staff Tool Key (`X-Staff-Key`, `khst_...`)**: Scoped exclusively to Staff-level
  tool actions (creating/editing Projects, binding Fanpages, updating Q&A knowledge,
  voice & Ads playbooks, testing AI replies, syncing/replying Messenger, pushing CAPI).
  Strictly BLOCKED from Meta destructive object-control, project deletion, watchdog
  auto-pause policies, DOM worker management, database backups, and source-code edits.
"""

from __future__ import annotations

import hmac
import os
import secrets
import socket
import threading
from pathlib import Path

DEFAULT_OPERATOR_KEY_PATH = Path(__file__).resolve().parent.parent / ".web_state" / "ai_operator_key.txt"
DEFAULT_STAFF_KEY_PATH = Path(__file__).resolve().parent.parent / ".web_state" / "ai_staff_key.txt"
_KEY_LOCK = threading.RLock()


def _resolve_key_path(key_path: Path | None = None, *, default_path: Path = DEFAULT_OPERATOR_KEY_PATH, env_name: str = "KH_OPERATOR_KEY_PATH") -> Path:
    if key_path is not None and key_path != default_path:
        return Path(key_path)
    env_p = str(os.environ.get(env_name) or "").strip()
    return Path(env_p) if env_p else (key_path or default_path)


def get_or_create_operator_key(*, key_path: Path | None = None) -> str:
    """Return configured `KH_OPERATOR_KEY` env or a persistent Admin key on disk."""
    env_key = str(os.environ.get("KH_OPERATOR_KEY") or "").strip()
    if env_key:
        return env_key
    path = _resolve_key_path(key_path, default_path=DEFAULT_OPERATOR_KEY_PATH, env_name="KH_OPERATOR_KEY_PATH")
    with _KEY_LOCK:
        if path.is_file():
            try:
                existing = path.read_text(encoding="utf-8").strip()
                if len(existing) >= 16:
                    return existing
            except OSError:
                pass
        token = f"khop_{secrets.token_hex(16)}"
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(token, encoding="utf-8")
        tmp.replace(path)
        return token


def verify_operator_key(supplied: str | None, *, key_path: Path | None = None) -> bool:
    cand = str(supplied or "").strip()
    if not cand:
        return False
    expected = get_or_create_operator_key(key_path=key_path)
    return hmac.compare_digest(expected, cand)


def get_or_create_staff_key(*, key_path: Path | None = None) -> str:
    """Return configured `KH_STAFF_KEY` env or a persistent scoped Staff Tool key on disk."""
    env_key = str(os.environ.get("KH_STAFF_KEY") or "").strip()
    if env_key:
        return env_key
    path = _resolve_key_path(key_path, default_path=DEFAULT_STAFF_KEY_PATH, env_name="KH_STAFF_KEY_PATH")
    with _KEY_LOCK:
        if path.is_file():
            try:
                existing = path.read_text(encoding="utf-8").strip()
                if len(existing) >= 16:
                    return existing
            except OSError:
                pass
        token = f"khst_{secrets.token_hex(16)}"
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(token, encoding="utf-8")
        tmp.replace(path)
        return token


def verify_staff_key(supplied: str | None, *, key_path: Path | None = None) -> bool:
    cand = str(supplied or "").strip()
    if not cand:
        return False
    expected = get_or_create_staff_key(key_path=key_path)
    return hmac.compare_digest(expected, cand)


def detect_lan_ipv4() -> str:
    """Best-effort detection of the host's primary non-loopback LAN IPv4 address."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.settimeout(0.25)
        s.connect(("10.255.255.255", 1))
        ip = str(s.getsockname()[0] or "").strip()
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    finally:
        try:
            s.close()
        except OSError:
            pass
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    return ""
