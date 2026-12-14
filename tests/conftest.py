import os
import re
import uuid
from collections.abc import Mapping
from pathlib import Path

import pytest

BASE_URL = os.environ.get("BASE_URL", "http://localhost:8000")

UNIT_TESTS = Path(__file__).resolve().with_name("test_environment_guard.py")
PRODUCTION_SMOKE = UNIT_TESTS.with_name("test_production_smoke.py")


def require_isolated_environment(env: Mapping[str, str]) -> None:
    """Проверить настройки тестового Compose до подключения к ресурсам."""
    run_id = env.get("MESSENGER_TEST_RUN_ID", "")
    if env.get("MESSENGER_TEST_MODE") != "isolated" or not re.fullmatch(
        r"[0-9a-f]{24}", run_id
    ):
        raise ValueError("Требуется изолированное окружение scripts/test-local.sh")

    secret_patterns = {
        "MESSENGER_TEST_DB_PASSWORD": r"test_[0-9a-f]{48}",
        "ADMIN_PASSWORD": r"test_[0-9a-f]{48}",
        "JWT_SECRET": r"test_[0-9a-f]{64}",
        "CRYPTO_KEY": r"[0-9a-f]{64}",
    }
    for name, pattern in secret_patterns.items():
        if not re.fullmatch(pattern, env.get(name, "")):
            raise ValueError(f"{name}: требуется синтетическое значение тестового запуска")

    db_name = f"messenger_test_{run_id}"
    db_password = env["MESSENGER_TEST_DB_PASSWORD"]
    expected = {
        "DATABASE_URL": (
            f"postgresql+asyncpg://{db_name}:{db_password}@db-{run_id}:5432/{db_name}"
        ),
        "REDIS_URL": f"redis://redis-{run_id}:6379/0",
        "BASE_URL": "http://127.0.0.1:18000",
        "MEDIA_DIR": "/app/media",
        "ADMIN_USERNAME": "admin",
    }
    for name, value in expected.items():
        if env.get(name) != value:
            raise ValueError(f"{name}: значение не соответствует тестовому запуску")

    proxy_vars = {"http_proxy", "https_proxy", "all_proxy", "ws_proxy", "wss_proxy"}
    if any(value and name.lower() in proxy_vars for name, value in env.items()):
        raise ValueError("Изолированный запуск требует окружение без прокси")


def production_smoke_url(env: Mapping[str, str]) -> str:
    if env.get("MESSENGER_TEST_MODE") != "production-smoke":
        raise ValueError("Требуется MESSENGER_TEST_MODE=production-smoke")
    base_url = env.get("BASE_URL", "").removesuffix("/")
    if base_url not in {"http://127.0.0.1:8000", "http://localhost:8000"}:
        raise ValueError("Для production-smoke требуется HTTP BASE_URL на loopback:8000")
    # Используем IP напрямую, даже если в BASE_URL указано имя localhost.
    return "http://127.0.0.1:8000"


def pytest_configure(config):
    mode = os.environ.get("MESSENGER_TEST_MODE")
    if mode not in {None, "isolated", "production-smoke"}:
        raise pytest.UsageError("Неизвестный MESSENGER_TEST_MODE")
    try:
        if mode == "isolated":
            require_isolated_environment(os.environ)
            return
        if mode == "production-smoke":
            production_smoke_url(os.environ)
    except ValueError as exc:
        raise pytest.UsageError(str(exc)) from None

    working_dir = config.invocation_params.dir
    if mode == "production-smoke":
        if (
            config.args_source != config.ArgsSource.ARGS
            or len(config.args) != 1
            or config.args[0] not in config.invocation_params.args
            or (working_dir / config.args[0]).resolve() != PRODUCTION_SMOKE
        ):
            raise pytest.UsageError("Выберите только tests/test_production_smoke.py")
    elif any(
        (working_dir / arg.partition("::")[0]).resolve() != UNIT_TESTS for arg in config.args
    ):
        raise pytest.UsageError(
            "Без MESSENGER_TEST_MODE доступны только unit-тесты tests/test_environment_guard.py. "
            "Для интеграционных тестов используйте scripts/test-local.sh."
        )


def pytest_collection_finish(session):
    mode = os.environ.get("MESSENGER_TEST_MODE")
    collected = {item.path.resolve() for item in session.items}
    if mode == "isolated":
        if PRODUCTION_SMOKE in collected:
            raise pytest.UsageError(
                "Для изолированного набора исключите tests/test_production_smoke.py"
            )
    else:
        allowed = PRODUCTION_SMOKE if mode == "production-smoke" else UNIT_TESTS
        if collected - {allowed}:
            raise pytest.UsageError("Собранные тесты выходят за пределы выбранного режима")


def isolated_fixture_environment() -> dict[str, str]:
    env = dict(os.environ)
    try:
        require_isolated_environment(env)
    except ValueError:
        pytest.fail(
            "Сетевые фикстуры требуют проверенного режима isolated",
            pytrace=False,
        )
    return env


@pytest.fixture
def redis_client():
    """Прямое подключение к Redis сервера — для очистки состояния,
    которое тесты не могут сбросить через публичный API (rate limit,
    presence-ключи и т.п.)."""
    env = isolated_fixture_environment()
    try:
        import redis as redis_sync

        r = redis_sync.from_url(
            env["REDIS_URL"], decode_responses=True, socket_timeout=3, socket_connect_timeout=3
        )
        try:
            r.ping()
            yield r
        finally:
            r.close()
    except Exception:
        pytest.fail("Тестовый Redis недоступен", pytrace=False)


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="session")
def client():
    env = isolated_fixture_environment()
    import httpx

    with httpx.Client(base_url=env["BASE_URL"], timeout=10, trust_env=False) as c:
        yield c


@pytest.fixture(scope="session")
def admin_token(client):
    env = isolated_fixture_environment()
    resp = client.post(
        "/auth/login",
        json={"username": env["ADMIN_USERNAME"], "password": env["ADMIN_PASSWORD"]},
    )
    assert resp.status_code == 200, f"Admin login failed: HTTP {resp.status_code}"
    return resp.json()["access_token"]


@pytest.fixture
def make_user(client, admin_token):
    """
    Фабричная фикстура — создаёт пользователей и чистит их после теста.

    Использование:
        def test_something(make_user):
            alice = make_user()           # username генерируется автоматически
            bob   = make_user("bob_xyz")  # или явно

        alice / bob — dict с ключами: id, username, password, token

    Teardown: DELETE /users/me для каждого созданного юзера.
    CASCADE в БД подчищает contacts, chat_members, messages, reactions.
    """
    created: list[dict] = []

    def _factory(username: str | None = None, password: str = "Testpass123!") -> dict:
        if username is None:
            username = f"t_{uuid.uuid4().hex[:8]}"

        inv = client.post("/auth/invite", headers=auth(admin_token))
        assert inv.status_code == 200, f"Invite failed: {inv.text}"
        code = inv.json()["code"]

        reg = client.post(
            "/auth/register",
            json={"username": username, "password": password, "invite_code": code},
        )
        assert reg.status_code == 200, f"Register '{username}' failed: {reg.text}"

        token = reg.json()["access_token"]
        me = client.get("/users/me", headers=auth(token))
        assert me.status_code == 200

        user = {
            "id": me.json()["id"],
            "username": username,
            "password": password,
            "token": token,
        }
        created.append(user)
        return user

    yield _factory

    # Teardown — выполняется даже если тест упал
    for user in created:
        try:
            client.delete("/users/me", headers=auth(user["token"]))
        except Exception:
            pass
