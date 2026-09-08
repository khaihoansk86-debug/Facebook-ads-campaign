"""Windows Service supervisor for the Khai Hoan Ads Secure MCP Tunnel."""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any

import servicemanager
import win32event
import win32service
import win32serviceutil


SERVICE_NAME = "KhaiHoanAdsMcpTunnel"
PROGRAM_DATA = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData"))
SERVICE_ROOT = PROGRAM_DATA / "KhaiHoanAds" / "mcp-tunnel-service"
CONFIG_PATH = SERVICE_ROOT / "service-config.json"


class ServiceConfigurationError(RuntimeError):
    pass


def load_service_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ServiceConfigurationError(
            f"Không đọc được cấu hình Windows Service tại {path}."
        ) from exc
    if not isinstance(payload, dict):
        raise ServiceConfigurationError("Cấu hình Windows Service phải là JSON object.")

    required_files = ("tunnel_client", "profile_file", "key_file")
    for name in required_files:
        value = Path(str(payload.get(name) or ""))
        if not value.is_absolute() or not value.is_file():
            raise ServiceConfigurationError(f"Thiếu file cấu hình hợp lệ: {name}.")

    app_root = Path(str(payload.get("app_root") or ""))
    if not app_root.is_absolute() or not (app_root / "mcp_server.py").is_file():
        raise ServiceConfigurationError("app_root không chứa mcp_server.py.")

    payload.setdefault("status_file", str(SERVICE_ROOT / "status.json"))
    for name in ("pid_file", "log_file", "status_file"):
        value = Path(str(payload.get(name) or ""))
        if not value.is_absolute():
            raise ServiceConfigurationError(f"Đường dẫn {name} phải là tuyệt đối.")

    port = int(payload.get("health_port") or 8080)
    if port < 1 or port > 65535:
        raise ServiceConfigurationError("health_port không hợp lệ.")
    payload["health_port"] = port
    payload["restart_delay_seconds"] = max(
        1, min(int(payload.get("restart_delay_seconds") or 5), 300)
    )
    return payload


def build_tunnel_command(config: dict[str, Any]) -> list[str]:
    return [
        str(config["tunnel_client"]),
        "run",
        "--profile-file",
        str(config["profile_file"]),
        "--control-plane.api-key",
        f"file:{config['key_file']}",
        "--pid.file",
        str(config["pid_file"]),
        "--health.listen-addr",
        f"127.0.0.1:{config['health_port']}",
        "--log.format",
        "json",
    ]


def classify_tunnel_failure(path: Path) -> str:
    """Return a stable operator-safe category without exposing raw tunnel logs."""
    try:
        with path.open("rb") as stream:
            stream.seek(0, os.SEEK_END)
            size = stream.tell()
            stream.seek(max(0, size - 64 * 1024), os.SEEK_SET)
            content = stream.read().decode("utf-8", errors="replace").lower()
    except OSError:
        return "LOG_UNAVAILABLE"

    if ("api key" in content or "control-plane" in content) and (
        "access is denied" in content or "permission denied" in content
    ):
        return "KEY_FILE_ACCESS_DENIED"
    if ("api key" in content or "control-plane" in content) and (
        "no such file" in content or "cannot find the file" in content
    ):
        return "KEY_FILE_NOT_FOUND"
    if "address already in use" in content or "only one usage of each socket" in content:
        return "HEALTH_PORT_IN_USE"
    if "unauthorized" in content or "status=401" in content or "status 401" in content:
        return "CONTROL_PLANE_UNAUTHORIZED"
    if "forbidden" in content or "status=403" in content or "status 403" in content:
        return "CONTROL_PLANE_FORBIDDEN"
    if "profile" in content and ("invalid" in content or "failed" in content):
        return "PROFILE_INVALID"
    if "mcp" in content and ("failed" in content or "not found" in content):
        return "MCP_TARGET_FAILED"
    return "UNCLASSIFIED"


def write_service_status(
    path: Path,
    *,
    state: str,
    exit_code: int | None = None,
    failure_category: str = "",
) -> None:
    """Persist fixed diagnostic fields only; never copy raw logs or secrets."""
    payload = {
        "state": state,
        "exit_code": exit_code,
        "failure_category": failure_category,
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)


def _append_service_log(path: Path, message: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.stat().st_size > 2 * 1024 * 1024:
        rotated = path.with_suffix(path.suffix + ".1")
        if rotated.exists():
            rotated.unlink()
        path.replace(rotated)
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    with path.open("a", encoding="utf-8") as stream:
        stream.write(f"{timestamp}  {message}\n")


class KhaiHoanAdsMcpTunnelService(win32serviceutil.ServiceFramework):
    _svc_name_ = SERVICE_NAME
    _svc_display_name_ = "Khai Hoan Ads MCP Tunnel"
    _svc_description_ = (
        "Giữ OpenAI Secure MCP Tunnel của Khải Hoàn Ads luôn sẵn sàng."
    )

    def __init__(self, args: list[str]):
        super().__init__(args)
        self.stop_event = win32event.CreateEvent(None, 0, 0, None)
        self.child: subprocess.Popen[bytes] | None = None

    def SvcStop(self) -> None:
        self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
        win32event.SetEvent(self.stop_event)
        self._stop_child()

    def SvcDoRun(self) -> None:
        servicemanager.LogInfoMsg(f"{SERVICE_NAME} bắt đầu.")
        try:
            self._supervise()
        except Exception as exc:  # service boundary: report, then let SCM recover
            servicemanager.LogErrorMsg(
                f"{SERVICE_NAME} dừng vì lỗi: {type(exc).__name__}: {exc}"
            )
            raise
        finally:
            self._stop_child()
            servicemanager.LogInfoMsg(f"{SERVICE_NAME} đã dừng.")

    def _supervise(self) -> None:
        while win32event.WaitForSingleObject(self.stop_event, 0) != win32event.WAIT_OBJECT_0:
            config = load_service_config()
            log_path = Path(str(config["log_file"]))
            status_path = Path(str(config["status_file"]))
            log_path.parent.mkdir(parents=True, exist_ok=True)
            write_service_status(status_path, state="STARTING")
            _append_service_log(log_path.with_name("service.log"), "Bắt đầu tunnel-client.")

            with log_path.open("ab", buffering=0) as output:
                self.child = subprocess.Popen(
                    build_tunnel_command(config),
                    cwd=str(config["app_root"]),
                    stdin=subprocess.DEVNULL,
                    stdout=output,
                    stderr=subprocess.STDOUT,
                    shell=False,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                while self.child.poll() is None:
                    if (
                        win32event.WaitForSingleObject(self.stop_event, 1000)
                        == win32event.WAIT_OBJECT_0
                    ):
                        self._stop_child()
                        return

                exit_code = self.child.returncode
                self.child = None

            _append_service_log(
                log_path.with_name("service.log"),
                f"tunnel-client thoát mã {exit_code}; sẽ tự khởi động lại.",
            )
            _append_service_log(
                log_path.with_name("service.log"),
                f"phan_loai={classify_tunnel_failure(log_path)}",
            )
            write_service_status(
                status_path,
                state="RETRYING",
                exit_code=exit_code,
                failure_category=classify_tunnel_failure(log_path),
            )
            wait_ms = int(config["restart_delay_seconds"]) * 1000
            if win32event.WaitForSingleObject(self.stop_event, wait_ms) == win32event.WAIT_OBJECT_0:
                return

    def _stop_child(self) -> None:
        child = self.child
        if not child or child.poll() is not None:
            self.child = None
            return
        child.terminate()
        try:
            child.wait(timeout=12)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=5)
        finally:
            self.child = None


if __name__ == "__main__":
    win32serviceutil.HandleCommandLine(KhaiHoanAdsMcpTunnelService)
