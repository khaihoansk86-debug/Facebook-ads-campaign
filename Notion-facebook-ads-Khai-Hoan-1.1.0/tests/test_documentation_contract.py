from pathlib import Path
import unittest


APP_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = APP_ROOT.parent


class DocumentationContractTests(unittest.TestCase):
    def test_docs_describe_external_mcp_instead_of_removed_inline_copilot(self):
        documents = [
            WORKSPACE_ROOT / "README.md",
            WORKSPACE_ROOT / "docs" / "PROJECT_FEATURE_NOTE.md",
            WORKSPACE_ROOT / "docs" / "DEVELOPMENT_GUIDE.md",
            WORKSPACE_ROOT / "docs" / "meta_ads_knowledge" / "README.md",
        ]
        combined = "\n".join(path.read_text(encoding="utf-8") for path in documents)

        self.assertNotIn("AI Copilot dạng hộp thoại", combined)
        self.assertNotIn("đưa câu hỏi thẳng sang Copilot", combined)
        self.assertNotIn("trước khi sử dụng trong Copilot", combined)
        self.assertIn("ChatGPT/Codex qua MCP", combined)
        self.assertIn("backend tương thích", combined)

    def test_launcher_guide_has_one_normal_mcp_operating_path(self):
        guide = (APP_ROOT / "docs" / "launcher-guide.md").read_text(encoding="utf-8")

        self.assertIn("Scheduled Task", guide)
        self.assertIn("KhaiHoanAds-MCP-Tunnel", guide)
        self.assertIn("không cần mở terminal", guide)
        self.assertIn("chỉ dùng khi chẩn đoán", guide)
        self.assertIn("start_chatgpt_mcp.bat", guide)

    def test_install_docs_identify_web_planner_and_mcp_as_primary_path(self):
        install = (APP_ROOT / "INSTALL.md").read_text(encoding="utf-8")
        app_readme = (APP_ROOT / "README.md").read_text(encoding="utf-8")

        self.assertIn("Planner web", install)
        self.assertIn("MCP", install)
        self.assertIn("Scheduled Task", install)
        self.assertIn("ChatGPT/Codex", app_readme)
        self.assertIn("MCP", app_readme)
        self.assertIn("không còn Copilot nội tuyến", app_readme)


if __name__ == "__main__":
    unittest.main()
