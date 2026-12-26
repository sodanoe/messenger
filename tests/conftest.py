"""Test classification and reproducible resilience for disposable QA."""
from importlib.util import find_spec
from pathlib import Path
import os
import secrets
import sys

import pytest

from tests.support.qa import (
    RETRY_CASES, TIMEOUTS, RetryAttempt, case_rng, disposable_stack, shuffle_independent,
)

ROOT = Path(__file__).parent
SEED = pytest.StashKey[int]()
ATTEMPT = pytest.StashKey[RetryAttempt]()


def pytest_addoption(parser):
    group = parser.getgroup("messenger QA")
    group.addoption("--qa-seed", type=int, default=None, help="Reproduce QA order and generated data")
    group.addoption("--qa-no-shuffle", action="store_true", help="Preserve collection order")
    group.addoption("--qa-no-retry", action="store_true", help="Fail on the first transport timeout")
    group.addoption("--local-qa", action="store_true", help="Opt into tests/local on disposable runner only")


def pytest_configure(config):
    config.addinivalue_line("markers", "unit: offline unit and ASGI contract tests")
    config.addinivalue_line("markers", "integration: requires a disposable API/Redis stack")
    config.addinivalue_line("markers", "local_qa: opt-in heavy local tests, never production deploy")
    seed = config.getoption("qa_seed")
    if seed is None:
        try:
            seed = int(os.environ["MESSENGER_QA_SEED"]) if "MESSENGER_QA_SEED" in os.environ else secrets.randbits(64)
        except ValueError:
            raise pytest.UsageError("MESSENGER_QA_SEED must be an integer") from None
    config.stash[SEED] = seed


def pytest_report_header(config):
    return f"Messenger QA seed: {config.stash[SEED]} (reproduce: --qa-seed={config.stash[SEED]})"


def pytest_terminal_summary(terminalreporter, config):
    terminalreporter.write_line(pytest_report_header(config))


def relative_path(item):
    return item.path.relative_to(ROOT).as_posix()


def pytest_ignore_collect(collection_path, config):
    # The webhook runs pytest tests/ on production infrastructure. Never
    # discover optional fuzz/load/stateful scenarios in that default suite.
    if collection_path == ROOT / "local" and not config.getoption("local_qa"):
        return True
    return None


def pytest_collection_modifyitems(config, items):
    retries = disposable_stack(os.environ) and not config.getoption("qa_no_retry")
    for item in items:
        path = relative_path(item)
        suite = path.split("/", 1)[0]
        if suite == "local":
            if not config.getoption("local_qa"):
                raise pytest.UsageError("Heavy QA requires --local-qa and the disposable runner")
            item.add_marker(pytest.mark.local_qa)
        if suite in ("unit", "integration"):
            item.add_marker(getattr(pytest.mark, suite))
        if retries and f"{path}::{item.name}" in RETRY_CASES:
            if not config.pluginmanager.hasplugin("rerunfailures"):
                raise pytest.UsageError("Install requirements-test.txt for disposable QA retries")
            attempt = item.stash[ATTEMPT] = RetryAttempt()
            item.add_marker(pytest.mark.flaky(
                reruns=2, reruns_delay=2, only_rerun=TIMEOUTS, condition=attempt,
            ))
    if any(item.get_closest_marker("unit") for item in items):
        missing = [name for name in ("sqlalchemy", "pydantic_settings") if not find_spec(name)]
        if missing:
            raise pytest.UsageError(
                f"Missing {', '.join(missing)} in {sys.executable}. "
                "Install requirements-test.txt in this interpreter."
            )
    if not config.getoption("qa_no_shuffle"):
        shuffle_independent(items, relative_path, config.stash[SEED])


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    attempt = item.stash.get(ATTEMPT, None)
    if attempt is not None:
        attempt.observe(report.when, report.failed, call.excinfo.value if call.excinfo else None)


@pytest.fixture
def qa_rng(request):
    """Stable per-test stream independent of collection order and retries."""
    return case_rng(request.config.stash[SEED], request.node.nodeid)
