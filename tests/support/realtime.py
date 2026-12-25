"""WebSocket helpers that validate received event contracts."""
import json
from websockets.sync.client import connect
from app.schemas.ws import server_event_adapter


def open_device(client, headers):
    ticket = client.post("/auth/ws/ticket", headers=headers).json()["ticket"]
    return connect(
        str(client.base_url).rstrip("/").replace("http", "ws", 1)
        + "/ws?ticket="
        + ticket
    )


def until_event(device, expected):
    for _ in range(12):
        event = json.loads(device.recv(timeout=4))
        server_event_adapter.validate_python(event)
        if event["type"] == expected:
            return event
    raise AssertionError(expected)
