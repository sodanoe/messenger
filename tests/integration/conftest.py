"""Fixtures only for tests running against a disposable API/Redis stack."""
import os
import uuid
import httpx
import pytest

from tests.support.api import ADMIN_PASSWORD, ADMIN_USERNAME, BASE_URL, auth
from tests.support.qa import disposable_stack


@pytest.fixture
def redis_client():
    """Прямое подключение к Redis сервера — для очистки состояния,
    которое тесты не могут сбросить через публичный API (rate limit,
    presence-ключи и т.п.)."""
    if not os.environ.get("REDIS_URL"):
        pytest.fail("Set REDIS_URL to the disposable test Redis instance")
    from redis import Redis
    from redis.exceptions import RedisError

    with Redis.from_url(os.environ["REDIS_URL"], decode_responses=True, socket_timeout=3, socket_connect_timeout=3) as redis:
        try:
            redis.ping()
        except RedisError as error:
            pytest.fail(f"Test Redis is not reachable: {type(error).__name__}")
        yield redis


@pytest.fixture(scope="session")
def client():
    if not os.environ.get("BASE_URL"):
        pytest.fail("Set BASE_URL to the disposable test API, never production")
    # The disposable deploy gate shares a small host with build/test workers.
    # A transport read deadline is not a product latency assertion; assertions
    # and the connect deadline remain unchanged. No retries for failed assertions.
    timeout = httpx.Timeout(10, read=20) if disposable_stack(os.environ) else 10
    with httpx.Client(base_url=BASE_URL, timeout=timeout) as c:
        yield c


@pytest.fixture(scope="session")
def admin_token(client):
    resp = client.post(
        "/auth/login",
        json={"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD},
    )
    assert resp.status_code == 200, f"Admin login failed: {resp.text}"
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
