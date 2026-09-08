import base64
import hashlib
import unittest

import mcp_server
from ads_core.mcp_skill_catalog import SKILL_URI


class McpSkillCatalogTests(unittest.TestCase):
    def test_initialize_and_skill_catalog_publish_versioned_resources(self):
        initialized = mcp_server.handle_request(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
        )
        listed = mcp_server.handle_request(
            {"jsonrpc": "2.0", "id": 2, "method": "skills/list", "params": {}}
        )

        self.assertIn(
            "io.modelcontextprotocol/skills",
            initialized["result"]["capabilities"]["extensions"],
        )
        self.assertEqual(len(listed["result"]["skills"]), 1)
        skill = listed["result"]["skills"][0]
        self.assertEqual(skill["uri"], SKILL_URI)
        self.assertEqual(skill["frontmatter"]["name"], "khai-hoan-meta-ads-planning")
        self.assertTrue(skill["frontmatter"]["description"])
        self.assertGreater(len(skill["resources"]), 10)
        self.assertTrue(all(item["digest"].startswith("sha256:") for item in skill["resources"]))

        fetched = mcp_server.handle_request(
            {"jsonrpc": "2.0", "id": 3, "method": "skills/get", "params": {"uri": SKILL_URI}}
        )
        self.assertEqual(fetched["result"]["skill"], skill)

    def test_resources_read_matches_manifest_digest_and_rejects_unknown_uri(self):
        listed = mcp_server.handle_request(
            {"jsonrpc": "2.0", "id": 1, "method": "skills/list", "params": {}}
        )
        resources = listed["result"]["skills"][0]["resources"]
        text_manifest = next(item for item in resources if item["uri"].endswith("/SKILL.md"))
        image_manifest = next(item for item in resources if item["uri"].endswith(".png"))

        text_result = mcp_server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "resources/read",
                "params": {"uri": text_manifest["uri"]},
            }
        )["result"]["contents"][0]
        self.assertEqual(text_result["uri"], text_manifest["uri"])
        self.assertEqual(
            "sha256:" + hashlib.sha256(text_result["text"].encode("utf-8")).hexdigest(),
            text_manifest["digest"],
        )

        image_result = mcp_server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "resources/read",
                "params": {"uri": image_manifest["uri"]},
            }
        )["result"]["contents"][0]
        self.assertEqual(
            "sha256:" + hashlib.sha256(base64.b64decode(image_result["blob"])).hexdigest(),
            image_manifest["digest"],
        )

        missing = mcp_server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "resources/read",
                "params": {"uri": "skill://khai-hoan-ads/../../.env"},
            }
        )
        self.assertEqual(missing["error"]["code"], -32602)
        self.assertNotIn(".env", missing["error"]["message"])


if __name__ == "__main__":
    unittest.main()
