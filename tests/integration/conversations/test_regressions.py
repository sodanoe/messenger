"""Targeted acceptance regressions."""
from tests.support.api import auth, send_message as _send

def test_parallel_direct_chat(client, make_user):
    from concurrent.futures import ThreadPoolExecutor

    a, b = make_user(), make_user()

    def create(i):
        sender, receiver = (a, b) if i % 2 else (b, a)
        resp = client.post(
            "/chats/direct", json={"user_id": receiver["id"]}, headers=auth(sender)
        )
        assert resp.status_code == 201
        return resp.json()["id"]

    with ThreadPoolExecutor(max_workers=8) as pool:
        ids = set(pool.map(create, range(16)))
    assert len(ids) == 1
    assert client.delete("/chats/" + str(ids.pop()), headers=auth(a)).status_code == 204


def test_wrong_chat_and_unblock(client, make_user):
    a, b = make_user(), make_user()
    assert (
        client.post(
            "/contacts", json={"username": b["username"]}, headers=auth(a)
        ).status_code
        == 201
    )
    gid = client.post(
        "/chats/direct", json={"user_id": b["id"]}, headers=auth(a)
    ).json()["id"]
    base = f"/chats/{gid}"
    m = _send(client, (base + "/messages", auth(a)), content="original")
    wrong = f"/chats/{gid + 10000}/messages/{m['id']}"
    assert (
        client.put(wrong, json={"new_content": "edited"}, headers=auth(a)).status_code
        == 404
    )
    assert client.delete(wrong, headers=auth(a)).status_code == 404
    assert (
        client.post(
            wrong + "/reactions", json={"emoji": "yes"}, headers=auth(a)
        ).status_code
        == 404
    )
    contact = "/contacts/" + str(b["id"])
    assert client.post(contact + "/block", headers=auth(a)).status_code == 204
    assert (
        client.delete("/contacts/" + str(a["id"]), headers=auth(b)).status_code == 403
    )
    assert (
        client.post(
            base + "/messages", json={"content": "hi"}, headers=auth(b)
        ).status_code
        == 403
    )
    assert client.post(contact + "/unblock", headers=auth(a)).status_code == 204
    assert (
        client.post(
            base + "/messages", json={"content": "hi"}, headers=auth(b)
        ).status_code
        == 201
    )
    assert client.delete(base, headers=auth(a)).status_code == 204
