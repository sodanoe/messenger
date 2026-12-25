"""Test suite classification; default pytest discovery still runs every Python test."""
from importlib.util import find_spec
from pathlib import Path
import sys
import pytest

ROOT = Path(__file__).parent


def pytest_configure(config):
    config.addinivalue_line("markers", "unit: offline unit and ASGI contract tests")
    config.addinivalue_line("markers", "integration: requires a disposable API/Redis stack")


def pytest_collection_modifyitems(items):
    for item in items:
        suite = item.path.relative_to(ROOT).parts[0]
        if suite in ("unit", "integration"):
            item.add_marker(getattr(pytest.mark, suite))
    if any(item.get_closest_marker("unit") for item in items):
        missing = [name for name in ("sqlalchemy", "pydantic_settings") if not find_spec(name)]
        if missing:
            raise pytest.UsageError(
                f"Missing {', '.join(missing)} in {sys.executable}. "
                "Install requirements-test.txt in this interpreter."
            )
