import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ads_core.meta_runtime_credential_service import (
    MetaRuntimeCredentialError,
    load_runtime_meta_access_token,
    runtime_meta_credential_status,
    save_runtime_meta_access_token,
)
from ads_core.meta_service import MetaConfig
from ads_core.meta_service import MetaValidationError, validate_runtime_meta_access_token


class MetaRuntimeCredentialTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = Path(self.temp_dir.name) / "meta-runtime.json"

    def tearDown(self):
        self.temp_dir.cleanup()

    @staticmethod
    def protect(value: bytes) -> bytes:
        return b"protected:" + value[::-1]

    @staticmethod
    def unprotect(value: bytes) -> bytes:
        if not value.startswith(b"protected:"):
            raise ValueError("ciphertext invalid")
        return value.removeprefix(b"protected:")[::-1]

    def test_valid_token_is_encrypted_and_survives_restart(self):
        token = "EAAB-runtime-secret-token-for-test"
        validation = {
            "identity": {"id": "61592693126531", "name": "KhaiHoanWorker2026"},
            "pages": [{"id": "492651163923601", "name": "Phan Thiết"}],
        }

        result = save_runtime_meta_access_token(
            token,
            path=self.path,
            validate_func=lambda candidate: validation if candidate == token else {},
            protect_func=self.protect,
        )

        raw = self.path.read_text(encoding="utf-8")
        self.assertNotIn(token, raw)
        self.assertEqual(load_runtime_meta_access_token(path=self.path, unprotect_func=self.unprotect), token)
        self.assertTrue(result["saved"])
        self.assertEqual(result["validation"], validation)
        self.assertNotIn("access_token", json.dumps(result).lower())

    def test_invalid_token_is_not_persisted(self):
        def reject(_candidate):
            raise MetaRuntimeCredentialError("Token không đọc được Page đã cấu hình.")

        with self.assertRaisesRegex(MetaRuntimeCredentialError, "không đọc được Page"):
            save_runtime_meta_access_token(
                "EAAB-invalid-token-for-test",
                path=self.path,
                validate_func=reject,
                protect_func=self.protect,
            )

        self.assertFalse(self.path.exists())

    def test_status_never_returns_secret(self):
        save_runtime_meta_access_token(
            "EAAB-runtime-secret-token-for-test",
            path=self.path,
            validate_func=lambda _candidate: {"pages": []},
            protect_func=self.protect,
        )

        status = runtime_meta_credential_status(path=self.path, env_token_configured=True)

        self.assertTrue(status["saved_in_tool"])
        self.assertEqual(status["source"], "tool")
        self.assertNotIn("ciphertext", status)
        self.assertNotIn("secret", json.dumps(status).lower())

    def test_meta_config_prefers_saved_runtime_token_over_env(self):
        env = {
            "META_ACCESS_TOKEN": "env-token",
            "META_AD_ACCOUNT_ID": "act_1",
            "META_API_VERSION": "v25.0",
        }
        with patch.dict(os.environ, env, clear=False), patch(
            "ads_core.meta_service.load_runtime_meta_access_token",
            return_value="runtime-token",
        ):
            config = MetaConfig.from_env()

        self.assertEqual(config.access_token, "runtime-token")

    def test_candidate_token_validation_reads_account_identity_and_pages_only(self):
        class FakeClient:
            def __init__(self):
                self.calls = []

            def get(self, path, **params):
                self.calls.append((path, params))
                if path == "me":
                    return {"id": "61592693126531", "name": "KhaiHoanWorker2026"}
                if path == "act_1":
                    return {"id": "act_1", "name": "US", "account_status": 1, "currency": "USD"}
                if path == "me/accounts":
                    return {
                        "data": [
                            {
                                "id": "492651163923601",
                                "name": "Phan Thiết",
                                "tasks": ["ADVERTISE"],
                                "access_token": "page-token-must-not-escape",
                            }
                        ]
                    }
                raise AssertionError(path)

        config = MetaConfig(
            access_token="old-token",
            api_version="v25.0",
            ad_account_id="act_1",
            page_id="492651163923601",
            adset_template_map={},
            default_adset_template_id="",
            allow_default_template=False,
            test_mode=True,
        )
        client = FakeClient()

        result = validate_runtime_meta_access_token(config, "candidate-token", client=client)

        self.assertEqual([call[0] for call in client.calls], ["me", "act_1", "me/accounts"])
        self.assertEqual(result["identity"]["name"], "KhaiHoanWorker2026")
        self.assertEqual(result["pages"][0]["id"], "492651163923601")
        self.assertNotIn("page-token-must-not-escape", json.dumps(result))

    def test_candidate_token_without_default_page_is_rejected(self):
        class FakeClient:
            def get(self, path, **_params):
                if path == "me":
                    return {"id": "1", "name": "Worker"}
                if path == "act_1":
                    return {"id": "act_1", "account_status": 1}
                if path == "me/accounts":
                    return {"data": []}
                raise AssertionError(path)

        config = MetaConfig(
            access_token="old-token",
            api_version="v25.0",
            ad_account_id="act_1",
            page_id="492651163923601",
            adset_template_map={},
            default_adset_template_id="",
            allow_default_template=False,
            test_mode=True,
        )

        with self.assertRaises(MetaValidationError):
            validate_runtime_meta_access_token(config, "candidate-token", client=FakeClient())


if __name__ == "__main__":
    unittest.main()
