import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.conftest import require_isolated_environment


@pytest.fixture
def isolated_env():
    run_id = "a" * 24
    db_name = f"messenger_test_{run_id}"
    password = "test_" + "b" * 48
    return {
        "MESSENGER_TEST_MODE": "isolated",
        "MESSENGER_TEST_RUN_ID": run_id,
        "MESSENGER_TEST_DB_PASSWORD": password,
        "ADMIN_PASSWORD": "test_" + "c" * 48,
        "JWT_SECRET": "test_" + "d" * 64,
        "CRYPTO_KEY": "e" * 64,
        "DATABASE_URL": f"postgresql+asyncpg://{db_name}:{password}@db-{run_id}:5432/{db_name}",
        "REDIS_URL": f"redis://redis-{run_id}:6379/0",
        "BASE_URL": "http://127.0.0.1:18000",
        "MEDIA_DIR": "/app/media",
        "ADMIN_USERNAME": "admin",
    }


def test_guard_accepts_isolated_settings(isolated_env):
    require_isolated_environment(isolated_env)


@pytest.mark.parametrize(
    "name,value",
    [
        ("MESSENGER_TEST_MODE", None),
        ("MESSENGER_TEST_MODE", "legacy"),
        ("MESSENGER_TEST_RUN_ID", None),
        ("MESSENGER_TEST_RUN_ID", "a" * 23),
        ("DATABASE_URL", "postgresql+asyncpg://db:5432/messenger"),
        ("DATABASE_URL", None),
        ("REDIS_URL", "redis://localhost:6379"),
        ("REDIS_URL", None),
        ("BASE_URL", "http://127.0.0.1:8000"),
        ("BASE_URL", "http://127.0.0.1:18000@external.invalid"),
        ("BASE_URL", None),
        ("MEDIA_DIR", "/home/nogin/messenger/media"),
        ("MEDIA_DIR", None),
        ("ADMIN_USERNAME", "other_admin"),
        ("MESSENGER_TEST_DB_PASSWORD", None),
        ("ADMIN_PASSWORD", "existing-password"),
        ("JWT_SECRET", None),
        ("CRYPTO_KEY", "a" * 32),
        ("HTTPS_PROXY", "http://proxy.invalid"),
        ("ws_proxy", "http://proxy.invalid"),
    ],
)
def test_guard_rejects_missing_or_foreign_settings(isolated_env, name, value):
    if value is None:
        del isolated_env[name]
    else:
        isolated_env[name] = value
    with pytest.raises(ValueError) as error:
        require_isolated_environment(isolated_env)
    if value is not None:
        assert value not in str(error.value)


@pytest.fixture
def run_pytest(tmp_path):
    guard_file = Path(__file__).resolve()
    source_dir = guard_file.parent
    test_dir = tmp_path / "tests"
    test_dir.mkdir()
    shutil.copyfile(source_dir.parent / "pytest.ini", tmp_path / "pytest.ini")
    for name in ("__init__.py", "conftest.py", guard_file.name, "test_production_smoke.py"):
        shutil.copyfile(source_dir / name, test_dir / name)
    legacy_imported = test_dir / "legacy-imported"
    (test_dir / "test_legacy.py").write_text(
        "from pathlib import Path\n"
        "Path(__file__).with_name('legacy-imported').touch()\n"
        "def test_legacy():\n"
        "    raise AssertionError('Для старого набора разрешён только сбор')\n",
        encoding="utf-8",
    )
    for module in ("httpx", "redis"):
        (tmp_path / f"{module}.py").write_text(
            "from pathlib import Path\n"
            "Path(__file__).with_name('network-imported').touch()\n"
            "raise AssertionError('Импорт сетевой зависимости в проверке guard')\n",
            encoding="utf-8",
        )

    def run_child(env, *args):
        run = subprocess.run(
            [
                sys.executable, "-B", "-m", "pytest", "-p", "no:cacheprovider",
                "-q", *args,
            ],
            cwd=tmp_path,
            env={"PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", **env},
            capture_output=True,
            text=True,
            timeout=30,
        )
        return run.returncode, run.stdout + run.stderr, legacy_imported.exists()

    return run_child


@pytest.fixture
def collect_with_pytest(run_pytest):
    def collect(env, *args):
        return run_pytest(env, "--collect-only", *args)

    return collect


@pytest.fixture
def inherited_env():
    return {
        "BASE_URL": "http://localhost:8000",
        "ADMIN_PASSWORD": "fake-admin-password",
        "REDIS_URL": "redis://:fake-redis-password@redis.invalid:6379/0",
    }


def test_pytest_defaults_to_unit_tests_with_inherited_environment(
    collect_with_pytest, inherited_env
):
    status, output, legacy_imported = collect_with_pytest(inherited_env)
    assert status == pytest.ExitCode.OK, output
    assert "test_environment_guard.py::" in output
    assert "test_production_smoke.py::" not in output
    assert not legacy_imported


@pytest.mark.parametrize(
    "mode,args,message",
    [
        (None, ("tests/",), "Без MESSENGER_TEST_MODE"),
        (None, ("tests/test_legacy.py",), "Без MESSENGER_TEST_MODE"),
        (None, ("tests/test_production_smoke.py",), "Без MESSENGER_TEST_MODE"),
        ("unexpected-mode", ("tests/test_legacy.py",), "Неизвестный MESSENGER_TEST_MODE"),
        ("isolated", ("tests/test_legacy.py",), "Требуется изолированное окружение"),
        ("production-smoke", (), "Выберите только tests/test_production_smoke.py"),
        (
            "production-smoke",
            ("-o", "testpaths=tests/test_production_smoke.py"),
            "Выберите только tests/test_production_smoke.py",
        ),
        ("production-smoke", ("tests/",), "Выберите только tests/test_production_smoke.py"),
        (
            "production-smoke",
            ("tests/test_legacy.py",),
            "Выберите только tests/test_production_smoke.py",
        ),
        (
            "production-smoke",
            ("tests/test_production_smoke.py", "tests/test_legacy.py"),
            "Выберите только tests/test_production_smoke.py",
        ),
    ],
)
def test_pytest_rejects_unsafe_selection(collect_with_pytest, inherited_env, mode, args, message):
    if mode is not None:
        inherited_env["MESSENGER_TEST_MODE"] = mode
    status, output, legacy_imported = collect_with_pytest(inherited_env, *args)
    assert status == pytest.ExitCode.USAGE_ERROR, output
    assert message in output
    assert not legacy_imported
    assert inherited_env["ADMIN_PASSWORD"] not in output
    assert inherited_env["REDIS_URL"] not in output


@pytest.mark.parametrize(
    "base_url",
    [None, "http://external.invalid:8000", "http://127.0.0.1:8000@external.invalid"],
)
def test_pytest_smoke_requires_loopback(collect_with_pytest, inherited_env, base_url):
    inherited_env["MESSENGER_TEST_MODE"] = "production-smoke"
    if base_url is None:
        del inherited_env["BASE_URL"]
    else:
        inherited_env["BASE_URL"] = base_url
    status, output, legacy_imported = collect_with_pytest(
        inherited_env, "tests/test_production_smoke.py"
    )
    assert status == pytest.ExitCode.USAGE_ERROR, output
    assert "требуется HTTP BASE_URL на loopback:8000" in output
    if base_url is not None:
        assert base_url not in output
    assert not legacy_imported


def test_pytest_collects_explicit_smoke_without_credentials(collect_with_pytest):
    status, output, legacy_imported = collect_with_pytest(
        {"MESSENGER_TEST_MODE": "production-smoke", "BASE_URL": "http://127.0.0.1:8000"},
        "tests/test_production_smoke.py",
    )
    assert status == pytest.ExitCode.OK, output
    assert "test_production_smoke.py::test_messenger_openapi" in output
    assert not legacy_imported


def test_pytest_rejects_smoke_selected_only_via_addopts(collect_with_pytest, inherited_env):
    inherited_env["MESSENGER_TEST_MODE"] = "production-smoke"
    inherited_env["PYTEST_ADDOPTS"] = "tests/test_production_smoke.py"
    status, output, legacy_imported = collect_with_pytest(inherited_env)
    assert status == pytest.ExitCode.USAGE_ERROR, output
    assert "Выберите только tests/test_production_smoke.py" in output
    assert not legacy_imported


@pytest.mark.parametrize("fixture_name", ["client", "admin_token", "redis_client"])
@pytest.mark.parametrize("mode", [None, "production-smoke"])
def test_pytest_blocks_inherited_network_fixtures(
    run_pytest, tmp_path, inherited_env, fixture_name, mode
):
    target = "tests/test_environment_guard.py::test_guard_accepts_isolated_settings"
    if mode == "production-smoke":
        inherited_env["MESSENGER_TEST_MODE"] = mode
        target = "tests/test_production_smoke.py"
    inherited_env["PYTEST_ADDOPTS"] = f"-o usefixtures={fixture_name}"
    status, output, legacy_imported = run_pytest(inherited_env, target)
    assert status == pytest.ExitCode.TESTS_FAILED, output
    assert "Сетевые фикстуры требуют проверенного режима isolated" in output
    assert not (tmp_path / "network-imported").exists()
    assert not legacy_imported
    assert inherited_env["ADMIN_PASSWORD"] not in output
    assert inherited_env["REDIS_URL"] not in output
    assert "fake-redis-password" not in output


def test_pytest_collects_legacy_suite_in_isolated_mode(collect_with_pytest, isolated_env):
    status, output, legacy_imported = collect_with_pytest(
        isolated_env, "--ignore=tests/test_production_smoke.py", "tests/"
    )
    assert status == pytest.ExitCode.OK, output
    assert "test_legacy.py::test_legacy" in output
    assert "test_production_smoke.py::" not in output
    assert legacy_imported


def test_pytest_rejects_smoke_in_isolated_mode(collect_with_pytest, isolated_env):
    status, output, legacy_imported = collect_with_pytest(
        isolated_env, "tests/test_production_smoke.py"
    )
    assert status == pytest.ExitCode.USAGE_ERROR, output
    assert "Для изолированного набора исключите tests/test_production_smoke.py" in output
    assert not legacy_imported
