"""Global pytest isolation from mutable Planner runtime state."""

import os


# This must run while pytest loads conftest, before test modules are imported.
# Tests that exercise overlay behavior pass an explicit temporary runtime_path.
os.environ["PLANNER_USER_BUNDLES_PATH"] = "disabled"
os.environ["META_RUNTIME_CREDENTIAL_PATH"] = "disabled"
os.environ["CAMPAIGN_TRACKING_STORE"] = "disabled"
