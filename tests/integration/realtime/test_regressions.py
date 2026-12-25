"""Targeted acceptance regressions."""
import pytest
from tests.support.api import auth, send_message as _send

def test_ws_two_processes(client, make_user):
    import json
    import os

    from websockets.sync.client import connect

    second = os.getenv("SECOND_BASE_URL")
    if not second:
        pytest.skip("Set SECOND_BASE_URL to another worker using the same DB and Redis")
    a, b = make_user(), make_user()
    gid = client.post(
        "/chats/group", json={"name": "ws", "member_ids": [b["id"]]}, headers=auth(a)
    ).json()["id"]
    base = f"/chats/{gid}"

    def socket(url):
        ticket = client.post("/auth/ws/ticket", headers=auth(b)).json()["ticket"]
        return connect(
            str(url).rstrip("/").replace("http", "ws", 1) + "/ws?ticket=" + ticket
        )

    with socket(client.base_url) as one, socket(second) as two:
        sent = _send(client, (base + "/messages", auth(a)), content="one payload")
        for device in (one, two):
            event = json.loads(device.recv(timeout=4))
            assert event["type"] == "new_message" and event["id"] == sent["id"]
        one.close()
        sent = _send(client, (base + "/messages", auth(a)), content="another")
        assert json.loads(two.recv(timeout=4))["id"] == sent["id"]
    assert client.delete(base, headers=auth(a)).status_code == 204
