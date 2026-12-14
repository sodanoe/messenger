import os

import pytest

from tests.conftest import production_smoke_url


def test_messenger_openapi():
    import httpx

    base_url = production_smoke_url(os.environ)
    try:
        with httpx.Client(
            base_url=base_url, timeout=5, trust_env=False, follow_redirects=False
        ) as client:
            response = client.get("/openapi.json")
    except httpx.RequestError:
        pytest.fail("Messenger не ответил на loopback", pytrace=False)

    if response.status_code != 200:
        pytest.fail(f"OpenAPI Messenger вернул HTTP {response.status_code}", pytrace=False)

    try:
        schema = response.json()
        title = schema["info"]["title"]
        login = schema["paths"]["/auth/login"]["post"]
    except (ValueError, KeyError, TypeError):
        pytest.fail("Получена некорректная схема OpenAPI Messenger", pytrace=False)
    if title != "Messenger API" or not isinstance(login, dict):
        pytest.fail("Схема OpenAPI не соответствует Messenger", pytrace=False)
