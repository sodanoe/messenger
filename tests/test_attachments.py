"""File attachment safety, authorization and all message surfaces."""
import json
import unittest
import uuid

from websockets.sync.client import connect

from app.services.attachment import attachment_name, check_file_content
from tests.test_review_regressions import auth


class AttachmentUnit(unittest.TestCase):
    def test_sanitized_name_and_format(self):
        self.assertEqual(attachment_name("folder\\test\u202e.txt"), "test.txt")
        self.assertEqual(len(attachment_name("x" * 300 + ".pdf")), 256)
        self.assertTrue(check_file_content(b"hello", ".txt"))
        self.assertFalse(check_file_content(b"hello\x00", ".txt"))
        self.assertFalse(check_file_content(b"<svg>code</svg>", ".pdf"))


def test_private_file_upload_download_reply_thread_and_revoke(client, make_user):
    owner, peer, outsider = make_user(), make_user(), make_user()
    a, b, c = map(auth, (owner, peer, outsider))
    chat = client.post("/chats/group", headers=a, json={"name":"Files","member_ids":[peer["id"]]}).raise_for_status().json()["id"]
    path = f"/chats/{chat}"
    data = "Приватный файл test".encode()
    try:
        for name, body in (("bad.html", b"<script>bad</script>"), ("bad.svg", b"<svg/>"), ("bad.exe", b"MZ"), ("bad.pdf", data), ("empty.txt", b"")):
            assert client.post("/media/files",headers=a,files={"file": (name,body,"application/octet-stream")}).status_code == 415
        media = client.post("/media/files", headers=a, files={"file": ("file.txt", data, "text/plain")}).raise_for_status().json()
        url = media["url"]
        assert url.endswith(".bin") and "file.txt" not in url
        assert client.get(url, headers=b).status_code == 404
        assert client.get(url).status_code == 401
        before = client.get(url, headers=a).raise_for_status()
        assert before.content == data
        assert before.headers["content-type"] == "application/octet-stream"
        assert before.headers["content-disposition"].startswith("attachment;")
        assert "file.txt" in before.headers["content-disposition"]
        assert before.headers["x-content-type-options"] == "nosniff"
        assert "no-store" in before.headers["cache-control"]
        ticket = client.post("/auth/ws/ticket",headers=b).raise_for_status().json()["ticket"]
        wsurl = str(client.base_url).rstrip("/").replace("http","ws",1)+"/ws?ticket="+ticket
        with connect(wsurl,open_timeout=5) as ws:
            ws.send("ping:sync")
            while json.loads(ws.recv(timeout=5))["type"] != "pong":
                pass
            payload = {"media_id":media["id"], "client_id":str(uuid.uuid4())}
            message = client.post(path+"/messages", headers=a, json=payload).raise_for_status().json()
            mid = message["id"]
            attachment = {"url":url,"name":"file.txt","size":len(data)}
            assert message["attachment"] == attachment
            for _ in range(10):
                event = json.loads(ws.recv(timeout=5))
                if event["type"] == "new_message":
                    break
            else:
                raise AssertionError("Missing new_message")
            from app.schemas.ws import server_event_adapter
            server_event_adapter.validate_python(event)
            assert event["attachment"] == attachment
        assert client.get(url,headers=b).raise_for_status().content == data
        preview = next(item for item in client.get("/chats/",headers=b).raise_for_status().json()["chats"] if item["id"] == chat)
        assert preview["last_msg_file_name"] == "file.txt"
        assert client.get(url,headers=c).status_code == 404
        assert client.post(path+"/messages",headers=b,json={"media_id":media["id"]}).status_code == 404
        assert client.post(path+"/messages",headers=a,json=payload).raise_for_status().json()["attachment"] == attachment
        quote = client.post(path+"/messages",headers=b,json={"content":"quote","reply_to_id":mid}).raise_for_status().json()
        assert quote["reply_to"]["attachment"] == attachment
        thread = client.post(path+"/messages", headers=a, json={"media_id":media["id"], "thread_root_id":mid}).raise_for_status().json()
        history = client.get(path+"/messages",headers=b).raise_for_status().json()["messages"]
        assert next(m for m in history if m["id"]==mid)["attachment"] == attachment
        assert next(m for m in history if m["id"]==quote["id"])["reply_to"]["attachment"] == attachment
        threads = client.get(path+f"/threads/{mid}/messages",headers=b).raise_for_status().json()
        assert threads["messages"][0]["attachment"] == attachment
        assert client.get(path+"/media",headers=b).raise_for_status().json()["media"] == []
        client.delete(path+f"/messages/{mid}",headers=a).raise_for_status()
        assert client.get(url,headers=b).raise_for_status().content == data  # still used in thread
        client.delete(path+f"/messages/{thread['id']}",headers=a).raise_for_status()
        assert client.get(url,headers=b).status_code == 404
        assert client.get(url,headers=a).status_code == 404
    finally:
        client.delete(path,headers=a).raise_for_status()


def test_reused_attachment_survives_until_last_chat_or_message_deleted(client, make_user):
    owner = make_user()
    a = auth(owner)
    chats = [client.post("/chats/group", headers=a, json={"name": "Reuse file", "member_ids":[]}).raise_for_status().json()["id"] for _ in range(2)]
    try:
        media = client.post("/media/files", headers=a, files={"file": ("reuse.txt", b"reuse", "text/plain")}).raise_for_status().json()
        first, second = [client.post(f"/chats/{cid}/messages", headers=a, json={"media_id":media["id"]}).raise_for_status().json()["id"] for cid in chats]
        client.delete(f"/chats/{chats[0]}/messages/{first}", headers=a).raise_for_status()
        assert client.get(media["url"], headers=a).raise_for_status().content == b"reuse"
        client.delete(f"/chats/{chats[1]}", headers=a).raise_for_status()
        chats.pop()
        assert client.get(media["url"], headers=a).status_code == 404
        assert client.post(f"/chats/{chats[0]}/messages", headers=a,json={"media_id": media["id"]}).status_code == 404
        assert second > first
    finally:
        for cid in chats:
            client.delete(f"/chats/{cid}", headers=a).raise_for_status()
