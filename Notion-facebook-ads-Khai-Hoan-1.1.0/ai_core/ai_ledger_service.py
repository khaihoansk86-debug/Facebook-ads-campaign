import json
import threading
from pathlib import Path
from datetime import datetime, timezone, timedelta

DEFAULT_AI_LEDGER_PATH = Path(__file__).resolve().parent.parent / ".web_state" / "ai_usage_ledger.json"
LEGACY_AI_LEDGER_PATH = Path(__file__).resolve().parent.parent / "config" / "ai_usage_ledger.json"
_LEDGER_LOCK = threading.RLock()


def _empty_ledger() -> dict:
    return {
        "total_calls": 0,
        "total_prompt_tokens": 0,
        "total_completion_tokens": 0,
        "total_tokens": 0,
        "total_cost_usd": 0.0,
        "total_cost_vnd": 0.0,
        "last_updated": "",
    }


def _write_ledger(path: Path, ledger: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f"{path.suffix}.tmp")
    temporary.write_text(json.dumps(ledger, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)

def _get_ledger_path() -> Path:
    if not DEFAULT_AI_LEDGER_PATH.exists() and LEGACY_AI_LEDGER_PATH.exists():
        try:
            legacy = json.loads(LEGACY_AI_LEDGER_PATH.read_text(encoding="utf-8"))
            if isinstance(legacy, dict):
                _write_ledger(DEFAULT_AI_LEDGER_PATH, legacy)
        except (OSError, json.JSONDecodeError):
            pass
    return DEFAULT_AI_LEDGER_PATH

LEDGER_PATH = DEFAULT_AI_LEDGER_PATH

def _load_ai_usage_ledger_unlocked() -> dict:
    target_path = _get_ledger_path()
    if not target_path.exists():
        return _empty_ledger()
    try:
        payload = json.loads(target_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _empty_ledger()
    return payload if isinstance(payload, dict) else _empty_ledger()


def load_ai_usage_ledger() -> dict:
    with _LEDGER_LOCK:
        return _load_ai_usage_ledger_unlocked()

def set_ai_usage_baseline(initial_vnd: float, initial_calls: int = 0) -> dict:
    with _LEDGER_LOCK:
        ledger = _load_ai_usage_ledger_unlocked()
        ledger["initial_offset_vnd"] = round(initial_vnd, 2)
        ledger["initial_offset_calls"] = initial_calls
        tracked_vnd = ledger.get("tracked_cost_vnd", ledger.get("total_cost_vnd", 0.0))
        ledger["tracked_cost_vnd"] = tracked_vnd
        ledger["total_cost_vnd"] = round(initial_vnd + tracked_vnd, 2)
        vn_tz = timezone(timedelta(hours=7))
        ledger["last_updated"] = datetime.now(vn_tz).isoformat()
        _write_ledger(_get_ledger_path(), ledger)
        return ledger

def record_ai_usage(prompt_tokens: int, completion_tokens: int, cost_usd: float, cost_vnd: float, calls: int = 1) -> dict:
    with _LEDGER_LOCK:
        ledger = _load_ai_usage_ledger_unlocked()
        ledger["total_calls"] = ledger.get("total_calls", 0) + calls
        ledger["total_prompt_tokens"] = ledger.get("total_prompt_tokens", 0) + prompt_tokens
        ledger["total_completion_tokens"] = ledger.get("total_completion_tokens", 0) + completion_tokens
        ledger["total_tokens"] = ledger["total_prompt_tokens"] + ledger["total_completion_tokens"]
        tracked_usd = ledger.get("tracked_cost_usd", ledger.get("total_cost_usd", 0.0)) + cost_usd
        tracked_vnd = ledger.get("tracked_cost_vnd", ledger.get("total_cost_vnd", 0.0)) + cost_vnd
        ledger["tracked_cost_usd"] = round(tracked_usd, 6)
        ledger["tracked_cost_vnd"] = round(tracked_vnd, 2)
        offset_vnd = ledger.get("initial_offset_vnd", 0.0)
        ledger["total_cost_usd"] = round(tracked_usd, 6)
        ledger["total_cost_vnd"] = round(offset_vnd + tracked_vnd, 2)
        vn_tz = timezone(timedelta(hours=7))
        ledger["last_updated"] = datetime.now(vn_tz).isoformat()
        _write_ledger(_get_ledger_path(), ledger)
        return ledger
