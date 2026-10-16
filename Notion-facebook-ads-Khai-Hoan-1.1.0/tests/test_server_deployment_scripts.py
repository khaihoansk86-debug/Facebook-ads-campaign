import json
import importlib.util
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
PREFLIGHT = ROOT / "scripts" / "server_preflight.ps1"
SERVICE_WRAPPER = ROOT / "scripts" / "mcp_tunnel_windows_service.py"
SERVICE_INSTALLER = ROOT / "scripts" / "install_mcp_windows_service.ps1"
SERVICE_UNINSTALLER = ROOT / "scripts" / "uninstall_mcp_windows_service.ps1"
AUTOSTART_INSTALLER = ROOT / "scripts" / "install_mcp_autostart.ps1"
AUTOSTART_TASK = ROOT / "scripts" / "mcp_autostart_task.ps1"
AUTOSTART_LAUNCHER = ROOT / "scripts" / "mcp_autostart_hidden.vbs"
E2E_RUNNER = ROOT / "scripts" / "run-e2e.cjs"


class ServerDeploymentScriptTests(unittest.TestCase):
    def test_preflight_is_read_only_and_covers_server_dependencies(self):
        self.assertTrue(PREFLIGHT.exists(), "Thiếu scripts/server_preflight.ps1")
        source = PREFLIGHT.read_text(encoding="utf-8")

        for required in (
            "Windows",
            "Administrator",
            "Python",
            "pywin32",
            "tunnel-client",
            "CONTROL_PLANE_API_KEY",
            "khai-hoan-ads",
            "mcp_server.py",
            "--self-test",
            "get_meta_campaign_performance",
            "get_meta_ads_analysis",
            ".web_state",
            "api.openai.com",
            "graph.facebook.com",
            "SUPABASE_URL",
            "SẴN SÀNG",
            "THIẾU",
            "CẢNH BÁO",
        ):
            self.assertIn(required, source)

        for forbidden in (
            "New-Service",
            "Set-Service",
            "Register-ScheduledTask",
            "SetEnvironmentVariable",
            "Set-Content",
            "Add-Content",
            "Remove-Item",
            "Invoke-RestMethod -Method Post",
            "Invoke-WebRequest -Method Post",
        ):
            self.assertNotIn(forbidden, source)

    @unittest.skipUnless(
        shutil.which("powershell.exe") or shutil.which("powershell"),
        "Preflight chỉ chạy trên Windows PowerShell",
    )
    def test_preflight_json_never_prints_secret_values(self):
        powershell = shutil.which("powershell.exe") or shutil.which("powershell")
        secret_markers = {
            "CONTROL_PLANE_API_KEY": "CONTROL-PLANE-SECRET-NEVER-PRINT",
            "META_ACCESS_TOKEN": "META-SECRET-NEVER-PRINT",
            "SUPABASE_SECRET_KEY": "SUPABASE-SECRET-NEVER-PRINT",
        }
        with tempfile.TemporaryDirectory() as directory:
            app_root = Path(directory)
            (app_root / ".web_state").mkdir()
            (app_root / "scripts").mkdir()
            (app_root / "run_web_lan.bat").write_text("@echo off\n", encoding="utf-8")
            (app_root / ".env").write_text(
                "\n".join(f"{key}={value}" for key, value in secret_markers.items())
                + "\nMETA_AD_ACCOUNT_ID=act_test\nMETA_PAGE_ID=page_test\n",
                encoding="utf-8",
            )
            (app_root / "mcp_server.py").write_text(
                "import json\n"
                "names = ['get_planner_catalog', 'get_planning_context', 'get_funnel_map', "
                "'send_notion_sources_to_planner', 'submit_planner_review', "
                "'get_campaign_work_items', 'get_meta_campaign_performance', "
                "'get_meta_ads_analysis']\n"
                "print(json.dumps({'initialize': {'result': {'protocolVersion': 'test'}}, "
                "'tools': {'result': {'tools': [{'name': name} for name in names]}}}))\n",
                encoding="utf-8",
            )

            environment = os.environ.copy()
            environment.update(secret_markers)
            completed = subprocess.run(
                [
                    powershell,
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(PREFLIGHT),
                    "-AppRoot",
                    str(app_root),
                    "-SkipNetwork",
                    "-Json",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=environment,
                timeout=45,
                check=False,
            )

        output = completed.stdout.strip()
        self.assertTrue(output, completed.stderr)
        report = json.loads(output)
        self.assertIn(report["result"], {"SẴN SÀNG", "THIẾU", "CẢNH BÁO"})
        names = {item["name"] for item in report["checks"]}
        self.assertTrue(
            {
                "Windows",
                "Quyền Administrator",
                "Python",
                "pywin32",
                "MCP self-test",
                "OpenAI HTTPS",
                "Meta HTTPS",
            }.issubset(names)
        )
        combined_output = completed.stdout + completed.stderr
        for secret in secret_markers.values():
            self.assertNotIn(secret, combined_output)

    def test_windows_service_wrapper_supervises_tunnel_without_visible_console(self):
        self.assertTrue(SERVICE_WRAPPER.exists(), "Thiếu Windows Service wrapper")
        source = SERVICE_WRAPPER.read_text(encoding="utf-8")

        for required in (
            "ServiceFramework",
            "KhaiHoanAdsMcpTunnel",
            "CREATE_NO_WINDOW",
            "--profile-file",
            "--control-plane.api-key",
            "file:",
            "SERVICE_STOP_PENDING",
            "terminate",
            "restart_delay_seconds",
        ):
            self.assertIn(required, source)
        self.assertNotIn("shell=True", source)
        self.assertNotIn("CONTROL_PLANE_API_KEY =", source)

    def test_user_autostart_keeps_tunnel_and_web_backend_alive_without_visible_terminal(self):
        installer = AUTOSTART_INSTALLER.read_text(encoding="utf-8")
        task = AUTOSTART_TASK.read_text(encoding="utf-8")
        launcher = AUTOSTART_LAUNCHER.read_text(encoding="utf-8")

        for required in (
            "KhaiHoanAds-MCP-Tunnel",
            "New-ScheduledTaskTrigger -AtLogOn",
            "RepetitionInterval",
            "wscript.exe",
        ):
            self.assertIn(required, installer)
        for required in (
            "tunnel-client",
            "web_app.py",
            "pythonw.exe",
            "http://127.0.0.1:8000/api/health",
            "--no-browser",
        ):
            self.assertIn(required, task)
        self.assertIn("shell.Run command, 0, False", launcher)
        self.assertNotIn("Stop-Process", task)

    def test_e2e_runner_isolates_campaign_register_and_disables_real_notion_sync(self):
        source = E2E_RUNNER.read_text(encoding="utf-8")

        self.assertIn("CAMPAIGN_TRACKING_STORE", source)
        self.assertIn("campaign_work_items.json", source)
        self.assertIn("NOTION_CAMPAIGN_DATA_SOURCE_ID: ''", source)
        self.assertIn("NOTION_CAMPAIGN_DATABASE_ID: ''", source)

    def test_service_installer_uses_program_data_secret_file_and_recovery(self):
        self.assertTrue(SERVICE_INSTALLER.exists(), "Thiếu script cài Windows Service")
        self.assertTrue(SERVICE_UNINSTALLER.exists(), "Thiếu script gỡ Windows Service")
        installer = SERVICE_INSTALLER.read_text(encoding="utf-8")
        uninstaller = SERVICE_UNINSTALLER.read_text(encoding="utf-8")

        for required in (
            "KhaiHoanAdsMcpTunnel",
            "$env:ProgramData",
            "control-plane.key",
            "icacls.exe",
            "/inheritance:r",
            "--startup auto install",
            "sc.exe failure",
            "start= delayed-auto",
            "server_preflight.ps1",
            "health --port 8080 --require-control-plane-poll --json",
            "& icacls.exe $logRoot '/inheritance:e'",
            "'/T' '/Q'",
            "status_file",
            "*{0}:R",
        ):
            self.assertIn(required, installer)
        self.assertNotIn("Write-Host $runtimeKey", installer)
        self.assertNotIn("CONTROL_PLANE_API_KEY=", installer)
        self.assertIn("KhaiHoanAds-MCP-Tunnel", uninstaller)
        self.assertIn("start_tunnel.ps1", uninstaller)
        self.assertNotIn("Remove-Item -Recurse", uninstaller)

    @unittest.skipUnless(os.name == "nt", "Windows Service chỉ chạy trên Windows")
    def test_service_command_references_secret_file_without_secret_value(self):
        spec = importlib.util.spec_from_file_location("mcp_tunnel_windows_service", SERVICE_WRAPPER)
        module = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        spec.loader.exec_module(module)

        secret = "CONTROL-PLANE-SECRET-NEVER-IN-COMMAND"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            tunnel = root / "tunnel-client.exe"
            profile = root / "profile.yaml"
            key_file = root / "control-plane.key"
            app_root = root / "app"
            app_root.mkdir()
            (app_root / "mcp_server.py").write_text("# test\n", encoding="utf-8")
            tunnel.write_bytes(b"test")
            profile.write_text("test: true\n", encoding="utf-8")
            key_file.write_text(secret, encoding="utf-8")
            config_path = root / "service-config.json"
            config_path.write_text(
                json.dumps(
                    {
                        "tunnel_client": str(tunnel),
                        "profile_file": str(profile),
                        "key_file": str(key_file),
                        "app_root": str(app_root),
                        "pid_file": str(root / "client.pid"),
                        "log_file": str(root / "client.log"),
                        "status_file": str(root / "status.json"),
                        "health_port": 8080,
                        "restart_delay_seconds": 5,
                    }
                ),
                encoding="utf-8",
            )

            config = module.load_service_config(config_path)
            command = module.build_tunnel_command(config)

        self.assertIn("--profile-file", command)
        self.assertIn("--control-plane.api-key", command)
        self.assertIn(f"file:{key_file}", command)
        self.assertNotIn(secret, " ".join(command))

    @unittest.skipUnless(os.name == "nt", "Windows Service chi chay tren Windows")
    def test_service_status_file_contains_only_fixed_diagnostics(self):
        spec = importlib.util.spec_from_file_location("mcp_tunnel_windows_service", SERVICE_WRAPPER)
        module = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        spec.loader.exec_module(module)

        with tempfile.TemporaryDirectory() as directory:
            status_path = Path(directory) / "status.json"
            module.write_service_status(
                status_path,
                state="RETRYING",
                exit_code=2,
                failure_category="KEY_FILE_ACCESS_DENIED",
            )
            payload = json.loads(status_path.read_text(encoding="utf-8"))

        self.assertEqual(
            set(payload),
            {"state", "exit_code", "failure_category", "updated_at"},
        )
        self.assertEqual(payload["failure_category"], "KEY_FILE_ACCESS_DENIED")

    @unittest.skipUnless(os.name == "nt", "Windows Service chi chay tren Windows")
    def test_service_failure_classifier_never_returns_raw_log_content(self):
        spec = importlib.util.spec_from_file_location("mcp_tunnel_windows_service", SERVICE_WRAPPER)
        module = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        spec.loader.exec_module(module)

        secret = "CONTROL-PLANE-SECRET-NEVER-RETURN"
        with tempfile.TemporaryDirectory() as directory:
            log_path = Path(directory) / "tunnel-client.log"
            log_path.write_text(
                f"read control-plane api key file: open C:/secret.key: Access is denied. {secret}\n",
                encoding="utf-8",
            )
            category = module.classify_tunnel_failure(log_path)

        self.assertEqual(category, "KEY_FILE_ACCESS_DENIED")
        self.assertNotIn(secret, category)
        self.assertNotIn("C:/secret.key", category)


if __name__ == "__main__":
    unittest.main()
