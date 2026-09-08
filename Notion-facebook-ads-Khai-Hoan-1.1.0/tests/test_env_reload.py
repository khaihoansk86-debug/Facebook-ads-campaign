from __future__ import annotations

import ast
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ads_core.notion_api import load_env


ROOT = Path(__file__).resolve().parents[1]


class LoadEnvReloadTests(unittest.TestCase):
    def test_override_is_opt_in(self):
        with tempfile.TemporaryDirectory() as directory:
            env_path = Path(directory) / ".env"
            env_path.write_text("X=moi\n", encoding="utf-8")

            with patch.dict(os.environ, {"X": "cu"}, clear=False):
                load_env(env_path)
                self.assertEqual(os.environ["X"], "cu")

                load_env(env_path, override=True)
                self.assertEqual(os.environ["X"], "moi")

    def test_long_running_entrypoints_always_reload_env(self):
        for relative_path in ("web_app.py", "mcp_server.py"):
            with self.subTest(relative_path=relative_path):
                tree = ast.parse((ROOT / relative_path).read_text(encoding="utf-8"))
                calls = [
                    node
                    for node in ast.walk(tree)
                    if isinstance(node, ast.Call)
                    and (
                        isinstance(node.func, ast.Name)
                        and node.func.id == "load_env"
                        or isinstance(node.func, ast.Attribute)
                        and node.func.attr == "load_env"
                    )
                ]
                self.assertTrue(calls, f"{relative_path} phải có lời gọi load_env")
                missing_override = [
                    node.lineno
                    for node in calls
                    if not any(
                        keyword.arg == "override"
                        and isinstance(keyword.value, ast.Constant)
                        and keyword.value.value is True
                        for keyword in node.keywords
                    )
                ]
                self.assertEqual(
                    missing_override,
                    [],
                    f"{relative_path} phải gọi load_env(..., override=True) ở mọi vị trí",
                )


if __name__ == "__main__":
    unittest.main()
