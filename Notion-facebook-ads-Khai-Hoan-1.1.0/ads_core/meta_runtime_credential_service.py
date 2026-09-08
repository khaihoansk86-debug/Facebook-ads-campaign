from __future__ import annotations

import base64
import ctypes
import json
import os
import sys
from ctypes import wintypes
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable


_APP_DIR = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent.parent
)
DEFAULT_RUNTIME_CREDENTIAL_PATH = _APP_DIR / ".web_state" / "meta_runtime_credential.json"
_ENTROPY = b"KhaiHoanAds:MetaRuntimeCredential:v1"


class MetaRuntimeCredentialError(ValueError):
    pass


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def _path(value: str | os.PathLike | None = None) -> Path | None:
    configured = str(value if value is not None else os.environ.get("META_RUNTIME_CREDENTIAL_PATH", "")).strip()
    if configured.lower() == "disabled":
        return None
    return Path(configured).resolve() if configured else DEFAULT_RUNTIME_CREDENTIAL_PATH


def _blob(value: bytes) -> tuple[_DataBlob, ctypes.Array]:
    buffer = ctypes.create_string_buffer(value)
    return _DataBlob(len(value), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))), buffer


def protect_with_windows_dpapi(value: bytes) -> bytes:
    if os.name != "nt":
        raise MetaRuntimeCredentialError("Máy này không hỗ trợ mã hóa Windows DPAPI.")
    source, source_buffer = _blob(value)
    entropy, entropy_buffer = _blob(_ENTROPY)
    output = _DataBlob()
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    ok = crypt32.CryptProtectData(
        ctypes.byref(source),
        "Khai Hoan Ads Meta token",
        ctypes.byref(entropy),
        None,
        None,
        0x01,
        ctypes.byref(output),
    )
    _ = source_buffer, entropy_buffer
    if not ok:
        raise MetaRuntimeCredentialError("Windows không thể mã hóa Access Token.")
    try:
        return ctypes.string_at(output.pbData, output.cbData)
    finally:
        kernel32.LocalFree(output.pbData)


def unprotect_with_windows_dpapi(value: bytes) -> bytes:
    if os.name != "nt":
        raise MetaRuntimeCredentialError("Máy này không hỗ trợ giải mã Windows DPAPI.")
    source, source_buffer = _blob(value)
    entropy, entropy_buffer = _blob(_ENTROPY)
    output = _DataBlob()
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(source),
        None,
        ctypes.byref(entropy),
        None,
        None,
        0x01,
        ctypes.byref(output),
    )
    _ = source_buffer, entropy_buffer
    if not ok:
        raise MetaRuntimeCredentialError(
            "Access Token đã lưu không thể giải mã bằng tài khoản Windows hiện tại."
        )
    try:
        return ctypes.string_at(output.pbData, output.cbData)
    finally:
        kernel32.LocalFree(output.pbData)


def _read_document(path: Path) -> dict:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MetaRuntimeCredentialError("File Access Token đã lưu bị hỏng hoặc không đọc được.") from exc
    if not isinstance(document, dict) or document.get("schema_version") != 1:
        raise MetaRuntimeCredentialError("File Access Token đã lưu không đúng phiên bản.")
    return document


def load_runtime_meta_access_token(
    *,
    path: str | os.PathLike | None = None,
    unprotect_func: Callable[[bytes], bytes] = unprotect_with_windows_dpapi,
) -> str:
    target = _path(path)
    if target is None or not target.exists():
        return ""
    document = _read_document(target)
    try:
        encrypted = base64.b64decode(str(document["encrypted_token"]), validate=True)
        token = unprotect_func(encrypted).decode("utf-8").strip()
    except MetaRuntimeCredentialError:
        raise
    except (KeyError, ValueError, UnicodeDecodeError) as exc:
        raise MetaRuntimeCredentialError("Access Token đã lưu bị hỏng hoặc không thể giải mã.") from exc
    if not token:
        raise MetaRuntimeCredentialError("Access Token đã lưu đang trống.")
    return token


def save_runtime_meta_access_token(
    access_token: str,
    *,
    path: str | os.PathLike | None = None,
    validate_func: Callable[[str], dict],
    protect_func: Callable[[bytes], bytes] = protect_with_windows_dpapi,
) -> dict:
    token = str(access_token or "").strip()
    if not token:
        raise MetaRuntimeCredentialError("Hãy dán Access Token trước khi lưu.")
    if len(token) > 16_000 or "\n" in token or "\r" in token:
        raise MetaRuntimeCredentialError("Access Token không đúng định dạng.")
    target = _path(path)
    if target is None:
        raise MetaRuntimeCredentialError("Lưu Access Token trong tool đang bị vô hiệu hóa.")

    validation = validate_func(token)
    if not isinstance(validation, dict):
        raise MetaRuntimeCredentialError("Kết quả kiểm tra Access Token không hợp lệ.")
    try:
        encrypted = protect_func(token.encode("utf-8"))
    except MetaRuntimeCredentialError:
        raise
    except Exception as exc:
        raise MetaRuntimeCredentialError("Không thể mã hóa Access Token bằng Windows.") from exc

    updated_at = datetime.now(timezone.utc).isoformat()
    document = {
        "schema_version": 1,
        "provider": "windows_dpapi_current_user",
        "updated_at": updated_at,
        "encrypted_token": base64.b64encode(encrypted).decode("ascii"),
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(target)
    return {
        "saved": True,
        "saved_in_tool": True,
        "source": "tool",
        "updated_at": updated_at,
        "storage": "Windows DPAPI · chỉ tài khoản Windows hiện tại đọc được",
        "validation": validation,
    }


def runtime_meta_credential_status(
    *,
    path: str | os.PathLike | None = None,
    env_token_configured: bool = False,
) -> dict:
    target = _path(path)
    if target is None:
        return {
            "saved_in_tool": False,
            "source": "env" if env_token_configured else "none",
            "updated_at": "",
            "storage": "Đã vô hiệu hóa",
        }
    saved = target.exists()
    updated_at = ""
    readable = True
    if saved:
        try:
            updated_at = str(_read_document(target).get("updated_at") or "")
        except MetaRuntimeCredentialError:
            readable = False
    return {
        "saved_in_tool": saved,
        "source": "tool" if saved else ("env" if env_token_configured else "none"),
        "updated_at": updated_at,
        "readable": readable,
        "storage": "Windows DPAPI · chỉ tài khoản Windows hiện tại đọc được",
    }
