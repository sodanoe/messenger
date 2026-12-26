"""Contract tests for the actual rerun plugin, isolation guard, and seed."""
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

from tests.support.qa import case_rng, disposable_stack, shuffle_independent


def test_disposable_stack_guard():
    env = {"BASE_URL": "http://127.0.0.1:19000/api/v1", "REDIS_URL": "redis://127.0.0.1:19001/0"}
    assert disposable_stack(env)
    for key, value in (
        ("BASE_URL", "https://example.test/api/v1"),
        ("BASE_URL", "http://127.0.0.1:8000"),
        ("BASE_URL", "http://127.0.0.1:invalid"),
        ("REDIS_URL", "redis://127.0.0.1:6379"),
        ("REDIS_URL", "redis://remote.example:19001/0"),
        ("REDIS_URL", ""),
        ("REDIS_URL", "redis://127.0.0.1:1"),
        ("SECOND_BASE_URL", "https://example.test/api/v1"),
    ):
        assert not disposable_stack({**env, key: value})


def test_seeded_order_and_data_reproducibility():
    items = [
        SimpleNamespace(name=str(i), path=path)
        for i, path in enumerate((
            "unit/test_attachments.py", "integration/runtime/test_rate_limit.py",
            "unit/test_mentions.py", "unit/test_search.py",
            "integration/messages/test_saved_messages.py",
            "integration/identity/test_password_recovery.py",
            "integration/messages/test_saved_messages.py",
        ))
    ]
    first, repeat = items.copy(), items.copy()
    shuffle_independent(first, lambda item: item.path, 312)
    shuffle_independent(repeat, lambda item: item.path, 312)
    assert first == repeat
    assert {item.name for item in first} == {item.name for item in items}
    assert first[1] is items[1] and first[5] is items[5]
    assert {first[4].name, first[6].name} == {"4", "6"}
    first_rng, repeat_rng = case_rng(1, "a"), case_rng(1, "a")
    assert [first_rng.getrandbits(128) for _ in range(8)] == [repeat_rng.getrandbits(128) for _ in range(8)]
    assert case_rng(1, "a").getrandbits(128) != case_rng(1, "b").getrandbits(128)
    assert case_rng(1, "a").getrandbits(128) != case_rng(2, "a").getrandbits(128)


def test_plugin_retries_only_clean_transport_timeout(tmp_path):
    # Exercise the installed plugin and the real report hook, not a mock of it.
    (tmp_path / "conftest.py").write_text("""
import pytest
from tests.conftest import ATTEMPT, pytest_runtest_makereport
from tests.support.qa import RetryAttempt, TIMEOUTS

def pytest_collection_modifyitems(items):
    for item in items:
        attempt = item.stash[ATTEMPT] = RetryAttempt()
        item.add_marker(pytest.mark.flaky(reruns=2, only_rerun=TIMEOUTS, condition=attempt))
""")
    (tmp_path / "test_attempts.py").write_text("""
import httpx
import pytest
from pathlib import Path

@pytest.fixture
def attempt(request):
    name = request.node.name
    path = Path(name)
    count = int(path.read_text()) + 1 if path.exists() else 1
    path.write_text(str(count))
    yield count
    if name == 'test_bad_teardown':
        assert False, 'Broken teardown'

def test_recovers(attempt):
    if attempt < 3:
        raise httpx.ReadTimeout('slow QA transport')
    assert attempt == 3

def test_assertion(attempt):
    assert False, 'Functional regression'

def test_exhausted(attempt):
    raise httpx.ConnectTimeout('still unavailable')

def test_bad_teardown(attempt):
    raise httpx.ReadTimeout('slow plus broken teardown')

def test_http_error(attempt):
    raise httpx.HTTPStatusError('server error', request=httpx.Request('GET', 'http://example.test'),
                                response=httpx.Response(500))

def test_assertion_after_timeout(attempt):
    if attempt == 1:
        raise httpx.ReadTimeout('slow')
    assert False, 'Regression on retry'
""")
    repo = str(Path(__file__).resolve().parents[2])
    env = {**os.environ, "PYTHONPATH": repo}
    # Avoid an inherited global pytest command-line override.
    env.pop("PYTEST_ADDOPTS", None)
    process = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--tb=short", str(tmp_path)],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=30,
    )
    assert process.returncode == 1, process.stdout + process.stderr
    expected = {"test_recovers": "3", "test_assertion": "1", "test_exhausted": "3",
                "test_bad_teardown": "1", "test_http_error": "1", "test_assertion_after_timeout": "2"}
    assert {name: (tmp_path / name).read_text() for name in expected} == expected
    assert "5 rerun" in process.stdout and "Broken teardown" in process.stdout
