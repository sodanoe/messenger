"""Ordinary group administrators can delegate without orphaning history."""
from concurrent.futures import ThreadPoolExecutor
import os

import httpx

from tests.support.api import auth


def _group(client, headers, *members):
    return client.post("/chats/group", headers=headers, json={
        "name": "Group roles QA", "member_ids": [m["id"] for m in members],
    }).raise_for_status().json()["id"]


def _role(client, headers, group, user, role):
    return client.patch(f"/chats/{group}/members/{user['id']}/role", headers=headers, json={"role": role})


def _admins(client, headers, group):
    return [member["id"] for member in client.get(f"/chats/{group}/members", headers=headers).raise_for_status().json()["members"]
            if member["role"] == "admin"]


def test_group_admin_can_delegate_and_leave_but_not_orphan(client, make_user):
    alice, bob, outsider = make_user(), make_user(), make_user()
    a, b, c = auth(alice["token"]), auth(bob["token"]), auth(outsider["token"])
    group = _group(client, a, bob)
    try:
        assert _role(client, b, group, bob, "admin").status_code == 403
        assert _role(client, c, group, bob, "admin").status_code == 404
        assert _role(client, a, group, alice, "member").status_code == 409
        assert client.delete("/users/me", headers=a).status_code == 409
        assert client.get("/users/me", headers=a).status_code == 200
        assert _role(client, a, group, bob, "admin").status_code == 204
        assert _role(client, a, group, bob, "admin").status_code == 204
        assert set(_admins(client, a, group)) == {alice["id"], bob["id"]}
        # An admin cannot be kicked directly; roles are changed explicitly.
        assert client.delete(f"/chats/{group}/members/{bob['id']}", headers=a).status_code == 409
        assert client.delete(f"/chats/{group}/members/{alice['id']}", headers=a).status_code == 204
        assert _admins(client, b, group) == [bob["id"]]
        assert client.delete("/users/me", headers=b).status_code == 409
        assert client.get("/users/me", headers=b).status_code == 200
    finally:
        for headers in (b, a):
            if client.delete(f"/chats/{group}", headers=headers).status_code == 204:
                break


def test_parallel_demotions_leave_one_group_admin(client, make_user):
    alice, bob = make_user(), make_user()
    a, b = auth(alice["token"]), auth(bob["token"])
    group = _group(client, a, bob)
    _role(client, a, group, bob, "admin").raise_for_status()
    base = str(client.base_url).rstrip("/")
    second = os.environ.get("SECOND_BASE_URL", base).rstrip("/")
    def demote(args):
        endpoint, headers, user = args
        return httpx.patch(f"{endpoint}/chats/{group}/members/{user['id']}/role",
                           headers=headers, json={"role": "member"}, timeout=15).status_code
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            codes = list(pool.map(demote, [(base, a, alice), (second, b, bob)]))
        assert sorted(codes) == [204, 409]
        assert len(_admins(client, a, group)) == 1
    finally:
        for headers in (b, a):
            if client.delete(f"/chats/{group}", headers=headers).status_code == 204:
                break


def test_parallel_account_deletion_cannot_orphan_group(client, make_user):
    alice, bob = make_user(), make_user()
    a, b = auth(alice["token"]), auth(bob["token"])
    group = _group(client, a, bob)
    _role(client, a, group, bob, "admin").raise_for_status()
    for headers in (a, b):
        client.post(f"/chats/{group}/messages", headers=headers, json={"content": "history"}).raise_for_status()
    base = str(client.base_url).rstrip("/")
    second = os.environ.get("SECOND_BASE_URL", base).rstrip("/")
    def remove(args):
        endpoint, headers = args
        return httpx.delete(endpoint + "/users/me", headers=headers, timeout=15).status_code
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            codes = list(pool.map(remove, [(base, a), (second, b)]))
        assert sorted(codes) == [204, 409]
        survivor, headers = (alice, a) if codes[0] == 409 else (bob, b)
        assert _admins(client, headers, group) == [survivor["id"]]
        assert client.get("/users/me", headers=headers).status_code == 200
        assert client.get(f"/chats/{group}/messages", headers=headers).raise_for_status().json()["messages"]
    finally:
        for headers in (a, b):
            if client.delete(f"/chats/{group}", headers=headers).status_code == 204:
                break


def test_channel_ownership_not_managed_by_group_roles(client, make_user):
    alice, bob = make_user(), make_user()
    a = auth(alice["token"])
    channel = client.post("/channels/", headers=a, json={
        "name": "Channel owner QA", "slug": f"channel-role-{alice['id']}", "visibility": "private",
    }).raise_for_status().json()["id"]
    try:
        client.post(f"/chats/{channel}/members", headers=a, json={"user_id": bob["id"]}).raise_for_status()
        assert _role(client, a, channel, bob, "admin").status_code == 400
        assert _admins(client, a, channel) == [alice["id"]]
    finally:
        client.delete(f"/chats/{channel}", headers=a).raise_for_status()
