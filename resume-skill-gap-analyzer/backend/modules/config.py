"""Settings read from environment variables."""

import os


def _flag(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in ("1", "true", "yes", "on")


# Runs candidates' code directly on this server, where it can read API keys and
# the database. Leave off on any public deployment.
UNSAFE_CODE_RUNNER_ENABLED = _flag("ENABLE_UNSAFE_CODE_RUNNER")
