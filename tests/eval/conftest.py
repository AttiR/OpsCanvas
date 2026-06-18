import os

import pytest

# Load repo-root .env so make eval picks up ANTHROPIC_API_KEY without manual export
import app.core.env  # noqa: F401


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "eval: Layer 2 evaluation tests that call real LLM APIs (run via make eval)",
    )


@pytest.fixture
def anthropic_api_key():
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not key:
        pytest.skip(
            "ANTHROPIC_API_KEY not set — add it to .env or export before make eval"
        )
    return key
