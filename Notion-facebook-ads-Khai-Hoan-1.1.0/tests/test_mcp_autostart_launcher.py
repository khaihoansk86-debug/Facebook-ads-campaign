import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


class McpAutostartLauncherTests(unittest.TestCase):
    def test_scheduled_task_uses_a_consoleless_windows_launcher(self):
        installer = (ROOT / "scripts" / "install_mcp_autostart.ps1").read_text(
            encoding="utf-8"
        )
        launcher_path = ROOT / "scripts" / "mcp_autostart_hidden.vbs"

        self.assertTrue(launcher_path.exists())
        launcher = launcher_path.read_text(encoding="utf-8")
        self.assertIn("wscript.exe", installer)
        self.assertIn("mcp_autostart_hidden.vbs", installer)
        self.assertNotIn("-Execute 'powershell.exe'", installer)
        self.assertIn("shell.Run command, 0, False", launcher)


if __name__ == "__main__":
    unittest.main()
