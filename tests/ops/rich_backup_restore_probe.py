"""Rich-v1 and synthetic MFA checks for the real portable selfhost smoke.

Invoked only by backup_restore_smoke.sh's current-schema branch. Never read or
print a real installation's env, credentials, ciphertext, or backup content.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

import httpx
import pyotp

ROOT = Path(os.environ["QA_PATH"]).resolve()
ORIGIN = os.environ["QA_RICH_ORIGIN"]
RESTORED = os.environ["QA_RICH_RESTORED"]
PORTS = {ORIGIN: int(os.environ["ORIGIN_PORT"]), RESTORED: int(os.environ["RESTORED_PORT"])}
FIXTURE = ROOT / "rich-fixture.json"
REVISION = "48_rich_message_content"
TEXT = b"private synthetic rich portable attachment"
PROJECTION = "a**literal**bc @restore-peer see\n@channel code\nfirst\nsecond"


def guard():
    if (not ROOT.is_relative_to(Path(tempfile.gettempdir()).resolve())
            or not ROOT.name.startswith("messenger-backup-qa.") or not ROOT.is_dir()
            or ROOT.stat().st_mode & 0o077 or Path(os.environ["QA_PATH"]).is_symlink()):
        raise RuntimeError("Refusing non-disposable portable QA directory")
    if not re.fullmatch(r"messenger-backup-qa-[0-9a-f]{16}", ORIGIN) or RESTORED != ORIGIN + "-restored":
        raise RuntimeError("Refusing non-disposable Compose project")
    nonce = os.environ["QA_RICH_NONCE"]
    marker = ROOT / ".rich-ops-marker"
    if (not re.fullmatch(r"[a-f0-9]{64}", nonce) or not marker.is_file() or marker.is_symlink()
            or marker.stat().st_mode & 0o077 or marker.read_text().strip() != nonce):
        raise RuntimeError("Refusing portable QA marker mismatch")
    if len(set(PORTS.values())) != 2 or not all(1024 < p <= 65535 and p not in (8000, 8001, 8080)
                                                for p in PORTS.values()):
        raise RuntimeError("Refusing non-disposable loopback port")


def api(project):
    return httpx.Client(base_url=f"http://127.0.0.1:{PORTS[project]}/api/v1", timeout=20, trust_env=False)


def auth(access):
    return {"Authorization": "Bearer " + access}


def login(client, username, password):
    response = client.post("/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.status_code
    return response.json()["access_token"]


def challenge(client, account):
    response = client.post("/auth/login", json={"username": account["username"], "password": account["password"]})
    assert response.status_code == 202 and not response.headers.get("set-cookie")
    return response.json()["login_ticket"]


def complete(client, ticket, method, code):
    return client.post("/auth/login/totp", json={"login_ticket": ticket, "method": method, "code": code})


def read_fixture():
    assert FIXTURE.is_file() and not FIXTURE.is_symlink() and FIXTURE.stat().st_mode & 0o077 == 0
    return json.loads(FIXTURE.read_text())


def write_fixture(data):
    # Synthetic credentials are kept only in the mode-0700 disposable directory.
    path = FIXTURE.with_suffix(".tmp")
    with path.open("x", encoding="utf-8") as file:
        os.chmod(path, 0o600)
        json.dump(data, file, ensure_ascii=False)
    path.replace(FIXTURE)


def compose_sql(project, statement, *, allow_failure=False):
    # Explicit project, private env, and matched local compose only. SQL contains
    # fixture integer IDs and fixed commands, never raw ciphertext/credentials.
    guard()
    source = ROOT / f"{project}.env"
    if not source.is_file() or source.is_symlink() or source.stat().st_mode & 0o077:
        raise RuntimeError("Refusing missing or unsafe disposable env file")
    command = ["docker", "compose", "--project-name", project, "--env-file", str(source),
               "-f", str(Path.cwd() / "deploy/selfhost/compose.yml"), "exec", "-T", "db",
               "psql", "-v", "ON_ERROR_STOP=1", "-U", "messenger", "-d", "messenger", "-Atc", statement]
    result = subprocess.run(command, env={**os.environ, "MESSENGER_PROJECT": project},
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=30)
    if allow_failure:
        assert result.returncode != 0, "DB rich pair guard accepted forbidden update"
        return
    assert result.returncode == 0, "disposable database probe failed"
    return result.stdout.strip()


def capability(client, enabled):
    response = client.get("/capabilities").raise_for_status()
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["rich_v1_write_enabled"] is enabled
    assert body["message_content_formats"] == ["markdown-v1", "rich-v1"]


def default():
    with api(ORIGIN) as client:
        capability(client, False)
    print("PASS: new selfhost defaults to rich writes OFF")


def seed():
    old = json.loads((ROOT / "fixture.json").read_text())
    with api(ORIGIN) as client:
        capability(client, True)
        admin = auth(old["token"])
        peer = auth(old["peer_token"])
        peer_id = client.get("/users/me", headers=peer).raise_for_status().json()["id"]
        group = client.post("/chats/group", headers=admin, json={
            "name": "Rich portable synthetic fixture", "member_ids": [peer_id],
        }).raise_for_status().json()["id"]
        media = client.post("/media/files", headers=admin, files={
            "file": ("rich-portable.txt", TEXT, "text/plain"),
        }).raise_for_status().json()
        doc = {"blocks": [
            {"type": "paragraph", "runs": [
                {"text": "a**literal**", "marks": []},
                {"text": "bc", "marks": [{"type": "bold"}, {"type": "italic"}]},
                {"text": " @restore-peer ", "marks": []},
                {"text": "see", "marks": [{"type": "link", "href": "https://example.invalid/rich"}]},
            ]},
            {"type": "code_block", "text": "@channel code", "language": "text"},
            {"type": "ordered_list", "start": 3, "items": [
                {"runs": [{"text": "first", "marks": []}]},
                {"runs": [{"text": "second", "marks": [{"type": "strike"}]}]},
            ]},
        ]}
        path = f"/chats/{group}/messages"
        body = {"content_format": "rich-v1", "rich_content": doc,
                "client_id": str(uuid4()), "media_id": media["id"]}
        message = client.post(path + "/rich", headers=admin, json=body).raise_for_status().json()
        assert message["content"] == PROJECTION and message["rich_content"] == doc
        assert message["mentions"] == [{"user_id": peer_id, "username": "restore-peer"}]
        assert not message.get("group_mention") and len(message["rich_mentions"]) == 1
        doc["blocks"][0]["runs"][1]["marks"] = [{"type": "bold"}, {"type": "strike"}]
        changed = client.put(path + f"/{message['id']}/rich", headers=admin, json={
            "content_format": "rich-v1", "rich_content": doc,
            "expected_content_revision": message["content_revision"],
        }).raise_for_status().json()
        assert changed["content"] == PROJECTION and changed["rich_content"] == doc
        assert changed["content_revision"] != message["content_revision"]
        reply_doc = {"blocks": [{"type": "paragraph", "runs": [
            {"text": "Rich portable reply", "marks": [{"type": "italic"}]},
        ]}]}
        reply = client.post(path + "/rich", headers=peer, json={
            "content_format": "rich-v1", "rich_content": reply_doc, "client_id": str(uuid4()),
            "reply_to_id": message["id"], "thread_root_id": message["id"],
        }).raise_for_status().json()
        assert reply["reply_to"]["content_format"] == "rich-v1" and "rich_content" not in reply["reply_to"]
        assert client.get(media["url"], headers=peer).raise_for_status().content == TEXT

        # A separate synthetic nonmember has MFA. No real user or owner factor
        # is enabled, and no secret is printed. The legacy peer remains ordinary.
        username, password = "restore-factor-" + secrets.token_hex(4), secrets.token_hex(18)
        invite = client.post("/auth/invite", headers=admin).raise_for_status().json()["code"]
        registered = client.post("/auth/register", json={
            "username": username, "password": password, "invite_code": invite,
        }).raise_for_status().json()["access_token"]
        uid = client.get("/users/me", headers=auth(registered)).raise_for_status().json()["id"]
        account = {"username": username, "password": password, "id": uid}
        setup = client.post("/auth/totp/setup", headers=auth(registered), json={
            "password": password, "purpose": "enable",
        }).raise_for_status().json()
        assert client.post("/auth/totp/confirm", headers=auth(registered), json={
            "setup_ticket": setup["setup_ticket"], "acknowledged": True, "code": pyotp.TOTP(setup["seed"]).now(),
        }).status_code == 204
        opened = complete(client, challenge(client, account), "backup", setup["backup_codes"][0]).raise_for_status()
        assert opened.status_code == 200
        access = opened.json()["access_token"]
        refresh = opened.cookies.get("refresh_token")
        assert refresh
        old_ticket = challenge(client, account)
        pending = client.post("/auth/totp/setup", headers=auth(access), json={
            "password": password, "purpose": "rotate", "method": "backup", "code": setup["backup_codes"][1],
        }).raise_for_status().json()
        ws_ticket = client.post("/auth/ws/ticket", headers=auth(access)).raise_for_status().json()["ticket"]
        assert client.get(path, headers=auth(access)).status_code == 403
        assert client.get(media["url"], headers=auth(access)).status_code == 404
        write_fixture({
            "group": group, "message_id": message["id"], "reply_id": reply["id"],
            "doc": doc, "revision": changed["content_revision"], "reply_doc": reply_doc,
            "reply_revision": reply["content_revision"], "media_url": media["url"], "old_message_id": old["id"],
            "account": account, "seed": setup["seed"], "backup_code": setup["backup_codes"][2],
            "access": access, "refresh": refresh, "login_ticket": old_ticket, "setup_ticket": pending["setup_ticket"],
            "ws_ticket": ws_ticket,
        })
    print("PASS: synthetic rich root/reply, mark-only CAS, media ACL and enrolled disposable nonmember")


def snapshot(project, data):
    mids = ",".join(str(int(data[name])) for name in ("message_id", "reply_id", "old_message_id"))
    uid = int(data["account"]["id"])
    assert compose_sql(project, "SELECT version_num FROM alembic_version") == REVISION
    assert compose_sql(project, "SELECT tgenabled::text FROM pg_trigger WHERE tgname='guard_rich_message_write'") == "O"
    assert compose_sql(project, "SELECT convalidated::text FROM pg_constraint WHERE conname='ck_chat_message_rich_pair'") == "true"
    hashes = compose_sql(project, f"""SELECT id,content_format,encode(sha256(convert_to(content_encrypted,'UTF8')),'hex'),
        coalesce(encode(sha256(convert_to(rich_content_encrypted,'UTF8')),'hex'),'-')
        FROM chat_messages WHERE id IN ({mids}) ORDER BY id""").splitlines()
    assert len(hashes) == 3 and sum("|rich-v1|" in line for line in hashes) == 2
    assert all(re.fullmatch(r"[0-9]+\|(rich-v1|markdown-v1)\|[a-f0-9]{64}\|([a-f0-9]{64}|-)", line) for line in hashes)
    epochs = {int(uid): int(epoch) for uid, epoch in (line.split("|") for line in
              compose_sql(project, "SELECT id,factor_session_epoch FROM users ORDER BY id").splitlines())}
    factor = compose_sql(project, f"""SELECT encode(sha256(convert_to(credential_id||':'||revision||':'||ciphertext,'UTF8')),'hex'),
        last_step FROM user_totp WHERE user_id={uid}""")
    digest, step = factor.split("|")
    assert re.fullmatch(r"[a-f0-9]{64}", digest)
    counts = {table: int(compose_sql(project, f"SELECT count(*) FROM {table}")) for table in
              ("user_totp", "totp_pending", "totp_login_tickets", "totp_backup_codes", "totp_audit", "recovery_codes")}
    return {"message_hashes": hashes, "epochs": epochs, "factor_hash": digest, "last_step": int(step), "counts": counts}


def before_backup():
    data = read_fixture()
    current = snapshot(ORIGIN, data)
    assert current["counts"]["user_totp"] == 1 and current["epochs"][data["account"]["id"]] > 0
    assert all(current["counts"][key] > 0 for key in ("totp_pending", "totp_login_tickets", "totp_backup_codes", "totp_audit", "recovery_codes"))
    mid = int(data["message_id"])
    for change in (
        "content_encrypted=content_encrypted||'x'",
        "rich_content_encrypted=rich_content_encrypted||'x'",
        "content_format='markdown-v1',rich_content_encrypted=NULL",
    ):
        compose_sql(ORIGIN, f"UPDATE chat_messages SET {change} WHERE id={mid}", allow_failure=True)
    assert snapshot(ORIGIN, data) == current
    data["before"] = current
    write_fixture(data)
    print("PASS: actual schema48 trigger refused partial/downgrade writes; stored only ciphertext hashes and numeric counters")


def verify_rich(client, data, admin, peer, *, enabled):
    capability(client, enabled)
    path = f"/chats/{data['group']}/messages"
    history = client.get(path, headers=peer, params={"mark_read": False, "scope": "timeline"}).raise_for_status().json()["messages"]
    message = next(item for item in history if item["id"] == data["message_id"])
    assert message["content_format"] == "rich-v1" and message["content"] == PROJECTION
    assert message["rich_content"] == data["doc"] and message["content_revision"] == data["revision"]
    assert message["attachment"]["name"] == "rich-portable.txt" and len(message["rich_mentions"]) == 1
    thread = client.get(f"/chats/{data['group']}/threads/{data['message_id']}/messages", headers=peer).raise_for_status().json()
    assert thread["root"]["rich_content"] == data["doc"]
    reply = thread["messages"][0]
    assert reply["id"] == data["reply_id"] and reply["rich_content"] == data["reply_doc"]
    assert reply["content_revision"] == data["reply_revision"] and reply["reply_to"]["content_format"] == "rich-v1"
    assert "rich_content" not in reply["reply_to"] and "content_revision" not in reply["reply_to"]
    assert client.get(data["media_url"], headers=peer).raise_for_status().content == TEXT
    # Legacy clients cannot erase formatting, even when writes are enabled.
    assert client.put(path + f"/{data['message_id']}", headers=admin, json={"new_content": PROJECTION}).status_code == 409
    if not enabled:
        assert client.post(path + "/rich", headers=admin, json={
            "content_format": "rich-v1", "rich_content": data["doc"], "client_id": str(uuid4()),
        }).status_code == 409
        assert client.put(path + f"/{data['message_id']}/rich", headers=admin, json={
            "content_format": "rich-v1", "rich_content": data["doc"], "expected_content_revision": data["revision"],
        }).status_code == 409


def restored_early():
    data = read_fixture()
    before = data["before"]
    # JSON object keys are strings; compare exact original IDs/epochs.
    before["epochs"] = {int(uid): value for uid, value in before["epochs"].items()}
    assert f"schema_revision={REVISION}" in (ROOT / "backup/metadata.txt").read_text().splitlines()
    backup_env = (ROOT / "backup/installation.env").read_text().splitlines()
    restored_env = (ROOT / f"{RESTORED}.env").read_text().splitlines()
    for flag in ("RICH_V1_WRITE_ENABLED", "TOTP_ENROLLMENT_ENABLED"):
        assert flag + "=true" in backup_env and flag + "=false" in restored_env
    exported = (ROOT / "backup/redis.json").read_text()
    for name in ("seed", "backup_code", "access", "refresh", "login_ticket", "setup_ticket", "ws_ticket"):
        assert data[name] not in exported, "transient source proof in backup export"

    original = snapshot(ORIGIN, data)
    copy = snapshot(RESTORED, data)
    assert original == before
    assert copy["message_hashes"] == before["message_hashes"] and copy["factor_hash"] == before["factor_hash"]
    assert copy["epochs"] == {uid: value + 1 for uid, value in before["epochs"].items()}
    assert copy["last_step"] >= max(before["last_step"], int(os.environ["QA_RICH_RESTORE_STARTED"]) // 30 + 1)
    assert copy["counts"]["user_totp"] == 1 and copy["counts"]["totp_audit"] == before["counts"]["totp_audit"]
    assert all(copy["counts"][table] == 0 for table in ("totp_pending", "totp_login_tickets", "totp_backup_codes", "recovery_codes"))
    data["replay_floor"] = copy["last_step"]
    with api(RESTORED) as client:
        # Source credentials must not authenticate to the copy. Never print them.
        assert client.get("/users/me", headers=auth(data["access"])).status_code == 401
        assert client.post("/auth/refresh", headers={"Cookie": "refresh_token=" + data["refresh"]}).status_code == 401
        assert complete(client, data["login_ticket"], "backup", data["backup_code"]).status_code == 401
        assert complete(client, challenge(client, data["account"]), "backup", data["backup_code"]).status_code == 401
        if int(time.time() // 30) <= data["replay_floor"]:
            assert complete(client, challenge(client, data["account"]), "totp", pyotp.TOTP(data["seed"]).now()).status_code == 401
        from websockets.sync.client import connect
        from websockets.exceptions import InvalidStatus
        try:
            socket = connect(f"ws://127.0.0.1:{PORTS[RESTORED]}/api/v1/ws?ticket=" + data["ws_ticket"], open_timeout=10)
        except InvalidStatus:
            pass
        else:
            socket.close()
            raise AssertionError("restored copy accepted source one-use WS ticket")
        old = json.loads((ROOT / "fixture.json").read_text())
        admin = auth(login(client, "admin", os.environ["ADMIN_PASSWORD"]))
        peer = auth(login(client, old["peer_name"], old["peer_password"]))
        verify_rich(client, data, admin, peer, enabled=False)
        assert not client.get("/auth/totp", headers=peer).raise_for_status().json()["enrollment_available"]
    write_fixture(data)
    print("PASS: restored rich doc/CAS/media exact, both ciphertext hashes and factor hash exact, write/enrollment OFF, durable epoch and transient credential revocation")


def final():
    data = read_fixture()
    # Existing selfhost same-version update has now finished, so the two images
    # have exercised their real install/backup/restore/update lifecycle.
    before = data["before"]
    original = snapshot(ORIGIN, data)
    assert original["message_hashes"] == before["message_hashes"] and original["factor_hash"] == before["factor_hash"]
    assert original["epochs"] == {int(key): value for key, value in before["epochs"].items()}
    old = json.loads((ROOT / "fixture.json").read_text())
    with api(ORIGIN) as client:
        admin = auth(login(client, "admin", os.environ["ADMIN_PASSWORD"]))
        peer = auth(login(client, old["peer_name"], old["peer_password"]))
        verify_rich(client, data, admin, peer, enabled=True)
        assert client.get("/users/me", headers=auth(data["access"])).status_code == 200
    # Verify an enrolled factor remains enforceable/usable when enrollment is
    # OFF. Wait only for the already-restored replay floor, max ~70s.
    deadline = time.monotonic() + 70
    while int(time.time() // 30) <= data["replay_floor"]:
        assert time.monotonic() < deadline
        time.sleep(.25)
    with api(RESTORED) as client:
        opened = complete(client, challenge(client, data["account"]), "totp", pyotp.TOTP(data["seed"]).now())
        assert opened.status_code == 200, opened.status_code
        fresh = auth(opened.json()["access_token"])
        status = client.get("/auth/totp", headers=fresh).raise_for_status().json()
        assert status["enabled"] and status["backup_count"] == 0 and not status["enrollment_available"]
        assert client.post("/auth/totp/confirm", headers=fresh, json={
            "setup_ticket": data["setup_ticket"], "acknowledged": True,
        }).status_code == 401
        assert client.get(f"/chats/{data['group']}/messages", headers=fresh).status_code == 403
        assert client.get(data["media_url"], headers=fresh).status_code == 404
    print("PASS: original enabled copy intact after installer update; restored existing MFA works after replay floor, old proof/ACL denied")


if __name__ == "__main__":
    guard()
    actions = {"default": default, "seed": seed, "before-backup": before_backup,
               "restored-early": restored_early, "final": final}
    assert len(sys.argv) == 2 and sys.argv[1] in actions
    actions[sys.argv[1]]()
