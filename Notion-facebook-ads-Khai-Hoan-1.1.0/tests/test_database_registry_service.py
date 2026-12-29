import io
import json
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path

from ads_core.database_registry_service import (
    DatabaseRegistryError,
    build_cockpit_db_backup_zip,
    delete_server_database,
    get_server_databases_snapshot,
    save_server_database,
)


class DatabaseRegistryServiceTests(unittest.TestCase):
    def test_cockpit_builtin_reports_empty_when_core_files_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / ".web_state"
            snap = get_server_databases_snapshot(web_state_dir=ws, include_candidates=False)
            self.assertTrue(snap["ok"])
            self.assertEqual(snap["summary"]["total_databases"], 1)
            self.assertEqual(snap["summary"]["primary_status"], "EMPTY")
            primary = snap["databases"][0]
            self.assertEqual(primary["id"], "khaihoan_ads_cockpit")
            self.assertEqual(primary["status"], "EMPTY")

    def test_cockpit_builtin_reports_online_and_registers_sqlite_and_service_dbs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / ".web_state"
            ws.mkdir(parents=True)
            (ws / "meta_projects.json").write_text(json.dumps({"projects": [{"id": "p1"}, {"id": "p2"}]}), encoding="utf-8")
            (ws / "messenger_inbox.json").write_text(json.dumps({"conversations": [{"id": "c1"}]}), encoding="utf-8")
            (ws / "ai_activity_log.json").write_text(json.dumps([{"ev": 1}, {"ev": 2}, {"ev": 3}]), encoding="utf-8")

            # Create a real sibling SQLite DB
            sqlite_path = root / "content_hub.db"
            conn = sqlite3.connect(sqlite_path)
            try:
                conn.execute("CREATE TABLE posts (id INTEGER PRIMARY KEY, title TEXT)")
                conn.execute("INSERT INTO posts (title) VALUES ('A'), ('B')")
                conn.commit()
            finally:
                conn.close()

            snap = save_server_database(
                {
                    "name": "Content Hub SQLite",
                    "project": "Content Hub",
                    "kind": "sqlite",
                    "path": str(sqlite_path),
                    "notes": "DB bài đăng Content Hub",
                },
                web_state_dir=ws,
            )
            self.assertEqual(snap["summary"]["total_databases"], 2)
            self.assertEqual(snap["summary"]["online_databases"], 2)

            sqlite_entry = next(d for d in snap["databases"] if d["id"] == "content_hub_sqlite")
            self.assertEqual(sqlite_entry["status"], "ONLINE")
            self.assertEqual(sqlite_entry["table_count"], 1)
            self.assertEqual(sqlite_entry["tables"][0]["name"], "posts")
            self.assertEqual(sqlite_entry["tables"][0]["record_count"], 2)

            # Removing from widget must keep the real SQLite file untouched
            snap_after = delete_server_database("content_hub_sqlite", web_state_dir=ws)
            self.assertEqual(snap_after["summary"]["total_databases"], 1)
            self.assertTrue(sqlite_path.is_file())

            with self.assertRaises(DatabaseRegistryError):
                delete_server_database("khaihoan_ads_cockpit", web_state_dir=ws)

    def test_backup_zip_excludes_secrets_and_browser_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / ".web_state"
            ws.mkdir(parents=True)
            (ws / "meta_projects.json").write_text('{"projects":[]}', encoding="utf-8")
            (ws / "ai_operator_key.txt").write_text("TOP_SECRET_KEY", encoding="utf-8")
            (ws / "meta_runtime_credentials.json").write_text('{"token":"EAA_SECRET"}', encoding="utf-8")
            prof = ws / "dom_browser_profile"
            prof.mkdir()
            (prof / "Cookies").write_bytes(b"SECRET_COOKIE_BYTES")

            fname, raw_zip = build_cockpit_db_backup_zip(web_state_dir=ws)
            self.assertTrue(fname.endswith(".zip"))
            with zipfile.ZipFile(io.BytesIO(raw_zip), "r") as zf:
                names = set(zf.namelist())
                self.assertIn(".web_state/meta_projects.json", names)
                self.assertIn("backup_manifest.json", names)
                self.assertNotIn(".web_state/ai_operator_key.txt", names)
                self.assertNotIn(".web_state/meta_runtime_credentials.json", names)
                self.assertFalse(any("dom_browser_profile" in n for n in names))


if __name__ == "__main__":
    unittest.main()
