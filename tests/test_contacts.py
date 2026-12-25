"""
Тесты: контакты — добавление, список, блокировка, поиск, удаление.
"""


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_add_contact_creates_pair(client, make_user):
    alice = make_user()
    bob = make_user()

    resp = client.post(
        "/contacts",
        json={"username": bob["username"]},
        headers=auth(alice["token"]),
    )
    assert resp.status_code == 201
    assert resp.json()["contact_user_id"] == bob["id"]

    # Обратная запись — Bob видит Alice в своих контактах
    contacts_b = client.get("/contacts", headers=auth(bob["token"])).json()
    assert any(c["contact_user_id"] == alice["id"] for c in contacts_b)


def test_add_contact_duplicate(client, make_user):
    alice = make_user()
    bob = make_user()

    client.post(
        "/contacts", json={"username": bob["username"]}, headers=auth(alice["token"])
    )
    resp = client.post(
        "/contacts", json={"username": bob["username"]}, headers=auth(alice["token"])
    )
    assert resp.status_code == 409


def test_add_self_forbidden(client, make_user):
    alice = make_user()
    resp = client.post(
        "/contacts",
        json={"username": alice["username"]},
        headers=auth(alice["token"]),
    )
    assert resp.status_code == 400


def test_search_users_found(client, make_user):
    alice = make_user()
    bob = make_user()

    results = client.get(
        f"/users/search?q={bob['username']}", headers=auth(alice["token"])
    ).json()
    assert any(u["username"] == bob["username"] for u in results)


def test_search_requires_token(client, make_user):
    bob = make_user()
    resp = client.get(f"/users/search?q={bob['username']}")
    assert resp.status_code in (401, 403)


def test_block_contact(client, make_user):
    alice = make_user()
    bob = make_user()

    client.post(
        "/contacts", json={"username": bob["username"]}, headers=auth(alice["token"])
    )

    resp = client.post(f"/contacts/{bob['id']}/block", headers=auth(alice["token"]))
    assert resp.status_code == 204


def test_delete_contact(client, make_user):
    alice = make_user()
    bob = make_user()

    client.post(
        "/contacts", json={"username": bob["username"]}, headers=auth(alice["token"])
    )

    resp = client.delete(f"/contacts/{bob['id']}", headers=auth(alice["token"]))
    assert resp.status_code == 204

    contacts = client.get("/contacts", headers=auth(alice["token"])).json()
    assert not any(c["contact_user_id"] == bob["id"] for c in contacts)


def test_blocked_users_are_personal_and_do_not_require_chat(client, make_user):
    alice, bob, carol = make_user(), make_user(), make_user()
    a, b = auth(alice["token"]), auth(bob["token"])
    # The shared test client carries cookies, so test without either credential.
    import httpx

    assert httpx.get(str(client.base_url).rstrip("/") + "/contacts/blocked").status_code == 401
    for target in (bob, carol):
        assert client.post("/contacts", json={"username": target["username"]}, headers=a).status_code == 201
    assert client.post(f"/contacts/{bob['id']}/block", headers=a).status_code == 204
    assert client.get("/contacts/blocked", headers=a).json() == [
        {"user_id": bob["id"], "username": bob["username"]}
    ]
    assert client.get("/contacts/blocked", headers=b).json() == []
    assert client.get("/chats/", headers=a).json()["chats"] == []
    assert client.get(f"/users/search?q={bob['username']}", headers=a).json() == []
    # The other user's block stays intact when Alice unblocks her side.
    assert client.post(f"/contacts/{alice['id']}/block", headers=b).status_code == 204
    assert client.post(f"/contacts/{bob['id']}/unblock", headers=a).status_code == 204
    assert client.get("/contacts/blocked", headers=a).json() == []
    assert client.get("/contacts/blocked", headers=b).json() == [
        {"user_id": alice["id"], "username": alice["username"]}
    ]
    assert client.get(f"/users/search?q={bob['username']}", headers=a).json() == []
    assert client.post(f"/contacts/{alice['id']}/unblock", headers=b).status_code == 204
    assert client.get("/contacts/blocked", headers=b).json() == []
    assert any(u["id"] == bob["id"] for u in client.get(f"/users/search?q={bob['username']}", headers=a).json())
