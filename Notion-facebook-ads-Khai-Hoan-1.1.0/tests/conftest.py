"""Global pytest isolation from mutable Planner runtime state."""

import os


# This must run while pytest loads conftest, before test modules are imported.
# Tests that exercise overlay behavior pass an explicit temporary runtime_path.
os.environ["PLANNER_USER_BUNDLES_PATH"] = "disabled"
os.environ["META_RUNTIME_CREDENTIAL_PATH"] = "disabled"
os.environ["CAMPAIGN_TRACKING_STORE"] = "disabled"


def pytest_runtest_setup(item):
    """Prevent .env AI keys loaded by earlier web_app tests from hitting real external APIs in offline tests."""
    for key in ("AI_API_KEY", "GEMINI_API_KEY", "DEEPSEEK_API_KEY", "GEMINI_MODEL"):
        os.environ.pop(key, None)
