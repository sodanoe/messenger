"""Offline primary-admin/consent contract. No GIPHY or Redis network access."""
import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.config import settings
from app.core.deps import get_current_user
from app.main import app, api_v1
from app.services.giphy_settings import (
    GIPHY_KEY, GiphySettingsRequest, GiphyConsentRequest, giphy_settings,
    update_giphy_settings, giphy_browser_key, giphy_public_status,
)


class RedisFixture:
    value = None
    async def get(self, key):
        assert key == GIPHY_KEY
        return self.value
    async def set(self, key, value):
        assert key == GIPHY_KEY
        self.value = value
    async def delete(self, key):
        assert key == GIPHY_KEY
        self.value = None
    @asynccontextmanager
    async def lock(self, *_args, **_kwargs):
        yield


FIXTURE_KEY = "fixture-giphy-key-not-real"
NEW_KEY = "different-fixture-key-not-real"


def test_key_saved_privately_activation_and_consent_are_separate(monkeypatch):
    asyncio.run(_test_key_saved_privately_activation_and_consent_are_separate(monkeypatch))


async def _test_key_saved_privately_activation_and_consent_are_separate(monkeypatch):
    redis = RedisFixture()
    monkeypatch.setattr(settings, "GIPHY_SEARCH_ENABLED", False)
    assert not (await giphy_settings(redis)).configured
    result = await update_giphy_settings(redis, GiphySettingsRequest(action="save", api_key=FIXTURE_KEY))
    assert result.configured and not result.enabled and not result.online_available
    assert FIXTURE_KEY not in result.model_dump_json()
    with pytest.raises(HTTPException) as unavailable:
        await update_giphy_settings(redis, GiphySettingsRequest(action="enable"))
    assert unavailable.value.status_code == 409
    with pytest.raises(HTTPException):
        await giphy_browser_key(redis)
    assert not (await giphy_public_status(redis)).online_available
    monkeypatch.setattr(settings, "GIPHY_SEARCH_ENABLED", True)
    assert not (await giphy_settings(redis)).online_available
    await update_giphy_settings(redis, GiphySettingsRequest(action="enable"))
    assert (await giphy_public_status(redis)).online_available
    assert (await giphy_browser_key(redis)).api_key == FIXTURE_KEY
    assert FIXTURE_KEY not in (await giphy_settings(redis)).model_dump_json()
    # Rotation disables disclosure even when deployment gate has been enabled.
    await update_giphy_settings(redis, GiphySettingsRequest(action="save", api_key=NEW_KEY))
    assert not (await giphy_public_status(redis)).online_available
    with pytest.raises(HTTPException):
        await giphy_browser_key(redis)
    await update_giphy_settings(redis, GiphySettingsRequest(action="enable"))
    assert (await giphy_browser_key(redis)).api_key == NEW_KEY
    await update_giphy_settings(redis, GiphySettingsRequest(action="disable"))
    with pytest.raises(HTTPException):
        await giphy_browser_key(redis)
    await update_giphy_settings(redis, GiphySettingsRequest(action="clear"))
    assert redis.value is None


def test_key_requests_strict_and_secret_repr():
    for body in ({"action":"save"},{"action":"clear","api_key":FIXTURE_KEY},
                 {"action":"save","api_key":"https://evil.example.invalid"},
                 {"action":"enable","user_id":1},{"action":"save","api_key":None}):
        with pytest.raises(ValidationError):
            GiphySettingsRequest(**body)
    valid = GiphySettingsRequest(action="save", api_key=FIXTURE_KEY)
    assert FIXTURE_KEY not in repr(valid)
    for value in (False, 1, None, "true"):
        with pytest.raises(ValidationError):
            GiphyConsentRequest(accepted=value)
    assert GiphyConsentRequest(accepted=True).accepted


def test_corrupted_config_fails_closed_but_can_be_removed(monkeypatch):
    asyncio.run(_test_corrupted_config_fails_closed_but_can_be_removed(monkeypatch))


async def _test_corrupted_config_fails_closed_but_can_be_removed(monkeypatch):
    redis = RedisFixture()
    redis.value = "bad test data"
    monkeypatch.setattr(settings, "GIPHY_SEARCH_ENABLED", True)
    with pytest.raises(HTTPException) as exc:
        await giphy_browser_key(redis)
    assert exc.value.status_code == 503
    result = await update_giphy_settings(redis, GiphySettingsRequest(action="clear"))
    assert not result.configured


def test_actual_api_owner_only_and_consent_auth(monkeypatch):
    redis = RedisFixture()
    owner = SimpleNamespace(id=1, username=settings.ADMIN_USERNAME, is_bot=False, is_admin=True)
    delegated = SimpleNamespace(id=2, username="moderator", is_bot=False, is_admin=True)
    ordinary = SimpleNamespace(id=3, username="reader", is_bot=False, is_admin=False)
    who = owner
    monkeypatch.setattr(settings, "GIPHY_SEARCH_ENABLED", False)
    client = TestClient(app, raise_server_exceptions=True)
    with (
        patch("app.routers.admin.get_redis", return_value=redis),
        patch("app.routers.users.get_redis", return_value=redis),
        patch("app.routers.admin.rate_limit", new_callable=AsyncMock),
        patch("app.routers.users.rate_limit", new_callable=AsyncMock),
    ):
        for prefix, target in (("", app), ("/api/v1", api_v1)):
            admin = prefix+"/admin/giphy"
            status = prefix+"/users/me/giphy"
            consent = status+"/consent"
            assert client.get(admin).status_code == 401
            assert client.post(consent,json={"accepted":True}).status_code == 401
            target.dependency_overrides[get_current_user] = lambda: who
            try:
                who = owner
                response=client.patch(admin,json={"action":"save","api_key":FIXTURE_KEY})
                assert response.status_code == 200 and response.json()["configured"]
                assert response.headers["cache-control"] == "private, no-store"
                assert FIXTURE_KEY not in response.text
                assert FIXTURE_KEY not in client.get(admin).text
                for who in (ordinary,delegated):
                    assert client.get(admin).status_code == 403
                    assert client.patch(admin,json={"action":"clear"}).status_code == 403
                who=ordinary
                assert client.get(status).json() == {"online_available":False}
                assert client.post(consent,json={"accepted":True}).status_code == 409
                who=owner
                monkeypatch.setattr(settings,"GIPHY_SEARCH_ENABLED",True)
                assert client.patch(admin,json={"action":"enable"}).status_code == 200
                who=ordinary
                assert client.get(status).json() == {"online_available":True}
                assert client.post(consent,json={"accepted":False}).status_code == 422
                assert client.post(consent,json={"accepted":1}).status_code == 422
                result=client.post(consent,json={"accepted":True})
                assert result.status_code == 200 and result.json()=={"api_key":FIXTURE_KEY}
                assert result.headers["cache-control"] == "private, no-store"
                who=owner
                assert client.patch(admin,json={"action":"clear"}).status_code == 200
                monkeypatch.setattr(settings,"GIPHY_SEARCH_ENABLED",False)
            finally:
                target.dependency_overrides.pop(get_current_user,None)
    client.close()
