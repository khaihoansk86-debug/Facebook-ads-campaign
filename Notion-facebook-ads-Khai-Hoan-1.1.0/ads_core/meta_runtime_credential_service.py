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
DEFAULT_RUNTIME_PROFILES_PATH = _APP_DIR / ".web_state" / "meta_bm_profiles.json"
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


def _profiles_path(value: str | os.PathLike | None = None) -> Path | None:
    if value is not None:
        raw = str(value).strip()
        if raw.lower() == "disabled":
            return None
        return Path(raw).resolve()
    env_cred = str(os.environ.get("META_RUNTIME_CREDENTIAL_PATH", "")).strip()
    if env_cred.lower() == "disabled":
        return None
    if env_cred:
        return Path(env_cred).resolve().with_name("meta_bm_profiles.json")
    return DEFAULT_RUNTIME_PROFILES_PATH


def _read_profiles_doc(target: Path | None) -> dict:
    if target is None or not target.exists():
        return {"schema_version": 1, "active_profile_id": "", "profiles": []}
    try:
        doc = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(doc, dict) and isinstance(doc.get("profiles"), list):
            return {
                "schema_version": 1,
                "active_profile_id": str(doc.get("active_profile_id") or ""),
                "profiles": [p for p in doc["profiles"] if isinstance(p, dict)],
            }
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        pass
    return {"schema_version": 1, "active_profile_id": "", "profiles": []}


def _write_profiles_doc(target: Path, doc: dict) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(target)


def _safe_profile_meta(entry: dict, active_id: str) -> dict:
    pid = str(entry.get("profile_id") or "")
    return {
        "profile_id": pid,
        "label": str(entry.get("label") or entry.get("bm_name") or entry.get("system_user_name") or pid),
        "bm_id": str(entry.get("bm_id") or ""),
        "bm_name": str(entry.get("bm_name") or ""),
        "system_user_id": str(entry.get("system_user_id") or ""),
        "system_user_name": str(entry.get("system_user_name") or ""),
        "default_account_id": str(entry.get("default_account_id") or ""),
        "default_page_id": str(entry.get("default_page_id") or ""),
        "account_count": int(entry.get("account_count") or 0),
        "page_count": int(entry.get("page_count") or 0),
        "updated_at": str(entry.get("updated_at") or ""),
        "is_active": bool(pid and pid == active_id),
    }


def list_runtime_meta_profiles(*, profiles_path: str | os.PathLike | None = None) -> dict:
    target = _profiles_path(profiles_path)
    doc = _read_profiles_doc(target)
    active_id = str(doc.get("active_profile_id") or "")
    return {
        "active_profile_id": active_id,
        "profiles": [_safe_profile_meta(p, active_id) for p in doc["profiles"]],
    }


def save_runtime_meta_profile(
    access_token: str,
    *,
    label: str = "",
    validate_func: Callable[[str], dict],
    path: str | os.PathLike | None = None,
    profiles_path: str | os.PathLike | None = None,
    protect_func: Callable[[bytes], bytes] = protect_with_windows_dpapi,
) -> dict:
    cred_res = save_runtime_meta_access_token(
        access_token,
        path=path,
        validate_func=validate_func,
        protect_func=protect_func,
    )
    target = _profiles_path(profiles_path)
    if target is None:
        return {"saved": True, "profile": None, "validation": cred_res["validation"]}

    v = cred_res["validation"]
    ident = v.get("identity") or {}
    bm_id = str(v.get("bm_id") or "")
    bm_name = str(v.get("bm_name") or "")
    su_id = str(ident.get("id") or "")
    su_name = str(ident.get("name") or "")
    profile_id = f"bm_{bm_id or 'custom'}_{su_id or 'user'}"
    clean_label = str(label or "").strip() or (f"{bm_name} · {su_name}" if bm_name and su_name else bm_name or su_name or profile_id)
    token = str(access_token or "").strip()
    encrypted = protect_func(token.encode("utf-8"))
    now_iso = datetime.now(timezone.utc).isoformat()

    doc = _read_profiles_doc(target)
    entry = {
        "profile_id": profile_id,
        "label": clean_label[:120],
        "bm_id": bm_id,
        "bm_name": bm_name,
        "system_user_id": su_id,
        "system_user_name": su_name,
        "default_account_id": str((v.get("account") or {}).get("id") or ""),
        "default_page_id": str(v.get("default_page_id") or ""),
        "account_count": int(v.get("account_count") or len(v.get("accounts") or [])),
        "page_count": len(v.get("pages") or []),
        "updated_at": now_iso,
        "encrypted_token": base64.b64encode(encrypted).decode("ascii"),
    }
    doc["profiles"] = [p for p in doc["profiles"] if str(p.get("profile_id") or "") != profile_id]
    doc["profiles"].insert(0, entry)
    doc["active_profile_id"] = profile_id
    _write_profiles_doc(target, doc)
    return {
        "saved": True,
        "profile": _safe_profile_meta(entry, profile_id),
        "validation": v,
    }


def activate_runtime_meta_profile(
    profile_id: str,
    *,
    path: str | os.PathLike | None = None,
    profiles_path: str | os.PathLike | None = None,
    unprotect_func: Callable[[bytes], bytes] = unprotect_with_windows_dpapi,
    protect_func: Callable[[bytes], bytes] = protect_with_windows_dpapi,
) -> dict:
    pid = str(profile_id or "").strip()
    target = _profiles_path(profiles_path)
    doc = _read_profiles_doc(target)
    entry = next((p for p in doc["profiles"] if str(p.get("profile_id") or "") == pid), None)
    if not entry:
        raise MetaRuntimeCredentialError(f"Không tìm thấy hồ sơ BM '{pid}'.")
    try:
        raw_enc = base64.b64decode(str(entry["encrypted_token"]), validate=True)
        token = unprotect_func(raw_enc).decode("utf-8").strip()
    except Exception as exc:
        raise MetaRuntimeCredentialError("Không thể giải mã Token của hồ sơ BM đã chọn.") from exc
    if not token:
        raise MetaRuntimeCredentialError("Token của hồ sơ BM đang trống.")

    cred_target = _path(path)
    if cred_target is not None:
        re_encrypted = protect_func(token.encode("utf-8"))
        cred_doc = {
            "schema_version": 1,
            "provider": "windows_dpapi_current_user",
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "encrypted_token": base64.b64encode(re_encrypted).decode("ascii"),
        }
        cred_target.parent.mkdir(parents=True, exist_ok=True)
        tmp = cred_target.with_suffix(".tmp")
        tmp.write_text(json.dumps(cred_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(cred_target)

    doc["active_profile_id"] = pid
    if target is not None:
        _write_profiles_doc(target, doc)
    return {
        "activated": True,
        "profile": _safe_profile_meta(entry, pid),
    }


def delete_runtime_meta_profile(
    profile_id: str,
    *,
    profiles_path: str | os.PathLike | None = None,
) -> dict:
    pid = str(profile_id or "").strip()
    target = _profiles_path(profiles_path)
    doc = _read_profiles_doc(target)
    before = len(doc["profiles"])
    doc["profiles"] = [p for p in doc["profiles"] if str(p.get("profile_id") or "") != pid]
    if len(doc["profiles"]) == before:
        raise MetaRuntimeCredentialError(f"Không tìm thấy hồ sơ BM '{pid}' để xóa.")
    if doc.get("active_profile_id") == pid:
        doc["active_profile_id"] = ""
    if target is not None:
        _write_profiles_doc(target, doc)
    return {"deleted": True, "profile_id": pid}
