"""HTTP helpers shared by API integration tests; no fixture side effects."""
import os
from collections.abc import Mapping

BASE_URL = os.environ.get("BASE_URL", "http://localhost:8000")
ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379")


def auth(token_or_user: str | Mapping) -> dict[str, str]:
    token = token_or_user["token"] if isinstance(token_or_user, Mapping) else token_or_user
    return {"Authorization": f"Bearer {token}"}


def get_chat(client, reader, cid):
    return next(
        c
        for c in client.get("/chats/", headers=reader).raise_for_status().json()["chats"]
        if c["id"] == cid
    )


def create_channel(client, headers, slug, visibility="public"):
    return client.post("/channels/", headers=headers, json={
        "name": "Team channel", "slug": slug, "visibility": visibility,
        "description": "A channel for the team",
    }).raise_for_status().json()


def send_message(client, dialog, **body):
    url, headers = dialog
    response = client.post(url, json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()
