"""Executable verification against tests.support.fake_outgoing_app only."""
import asyncio
import hashlib
import hmac
import json
import os
from tempfile import gettempdir
import time
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4
import httpx
from sqlalchemy import select
from app.core.database import AsyncSessionLocal, engine
from app.crypto.service import decrypt_text
from app.models.outgoing_webhook import OutgoingWebhook, OutgoingDelivery
assert urlparse(os.environ["DATABASE_URL"]).hostname == "127.0.0.1"
assert urlparse(os.environ["DATABASE_URL"]).port not in (None,5432)
assert urlparse(os.environ["BASE_URL"]).hostname == "127.0.0.1"
assert os.environ["OUTGOING_WEBHOOK_ALLOWED_HOSTS"]=="hooks.example.invalid"
assert os.environ.get("QA_OUTGOING_MOCK")=="1"
assert urlparse(os.environ["REDIS_URL"]).hostname == "127.0.0.1"
assert urlparse(os.environ["REDIS_URL"]).port not in (None,6379)
capture=Path(os.environ["QA_OUTGOING_CAPTURE"]).resolve()
assert capture.is_relative_to(Path(gettempdir()).resolve())
def events():
    return [json.loads(line) for line in capture.read_text().splitlines()] if capture.exists() else []
def until(check,seconds=25):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        if check():
            return
        time.sleep(.25)
    raise AssertionError("Mock outgoing delivery did not reach expected state")
with httpx.Client(base_url=os.environ["BASE_URL"],timeout=10) as api:
    admin=api.post("/auth/login",json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]}).raise_for_status().json()["access_token"]
    headers={"Authorization":"Bearer "+admin}
    bot=api.post("/admin/bots",headers=headers,json={"username":"outgoing_proof_"+uuid4().hex[:8]}).raise_for_status().json()
    path=f"/admin/bots/{bot['id']}"
    chat=api.post("/chats/group",headers=headers,json={"name":"Outgoing proof QA","member_ids":[bot["id"]]}).raise_for_status().json()["id"]
    out=path+"/outgoing-webhooks"
    request={"chat_id":chat,"name":"proof","trigger":"!qa","target_url":"https://hooks.example.invalid/qa"}
    try:
        assert api.get(out,headers=headers).raise_for_status().json()["allowed_hosts"]==["hooks.example.invalid"]
        assert api.post(out,headers=headers,json={**request,"target_url":"https://hooks.example.invalid.evil.example/"}).status_code==422
        hook=api.post(out,headers=headers,json=request).raise_for_status().json()
        key=hook["token"]
        assert key not in str(api.get(out,headers=headers).json())
        bot_key=api.post(path+"/tokens",headers=headers,json={"name":"QA","scopes":["messages:write"]}).raise_for_status().json()["token"]
        def human(text,client_id=None):
            return api.post(f"/chats/{chat}/messages",headers=headers,json={"content":text,"client_id":client_id or str(uuid4())}).raise_for_status().json()
        human("unrelated notice")
        api.post(f"/bot/chats/{chat}/messages",headers={"Authorization":"Bearer "+bot_key},json={"content":"!qa bot loop forbidden","client_id":str(uuid4())}).raise_for_status()
        cid=str(uuid4())
        msg=human("!qa delivery",cid)
        assert human("!qa delivery",cid)["deduplicated"] is True
        until(lambda:len(events())==1)
        until(lambda:api.get(out,headers=headers).json()["webhooks"][0]["last_result"]=="delivered")
        retry=human("!qa retry")
        until(lambda:len(events())>=3,35)
        until(lambda:api.get(out,headers=headers).json()["webhooks"][0]["last_result"]=="delivered")
        records=events()
        assert len(records)==3, "Duplicate or nonmatching delivery"
        bodies=[json.loads(r["body"]) for r in records]
        assert [b["text"] for b in bodies]==["!qa delivery","!qa retry","!qa retry"]
        assert [r["status"] for r in records]==[200,503,200]
        assert records[1]["delivery_id"]==records[2]["delivery_id"] and records[0]["delivery_id"]!=records[1]["delivery_id"]
        for record,body in zip(records,bodies):
            expected="sha256="+hmac.new(key.encode(),str(record["timestamp"]).encode()+b"."+record["body"].encode(),hashlib.sha256).hexdigest()
            assert hmac.compare_digest(expected,record["signature"])
            assert body["chat_id"]==chat and body["delivery_id"]==record["delivery_id"] and key not in record["body"]
        async def inspect_storage():
            async with AsyncSessionLocal() as db:
                row=await db.scalar(select(OutgoingWebhook).where(OutgoingWebhook.id==hook["id"]))
                assert row.secret_encrypted!=key and decrypt_text(row.secret_encrypted)==key
                deliveries=list(await db.scalars(select(OutgoingDelivery).where(OutgoingDelivery.webhook_id==hook["id"]).order_by(OutgoingDelivery.id)))
                assert [(d.message_id,d.state,d.attempts) for d in deliveries]==[(msg["id"],"delivered",1),(retry["id"],"delivered",2)]
                assert "content" not in OutgoingDelivery.__table__.columns.keys()
            await engine.dispose()
        asyncio.run(inspect_storage())
        api.delete(out+"/"+str(hook["id"]),headers=headers).raise_for_status()
        human("!qa after revoke")
        api.post(out,headers=headers,json=request).raise_for_status()
        api.patch(path+"/active",headers=headers,json={"active":False}).raise_for_status()
        human("!qa after deactivation")
        time.sleep(4)
        assert len(events())==3
        api.patch(path+"/active",headers=headers,json={"active":True}).raise_for_status()
        assert all(h["status"]=="revoked" for h in api.get(out,headers=headers).json()["webhooks"])
        api.delete(f"/chats/{chat}/members/{bot['id']}",headers=headers).raise_for_status()
        assert api.get(out,headers=headers).json()["webhooks"]==[]
        print("PASS: mock egress HMAC, encrypted key, IDs-only atomic outbox, bot exclusion, dedup, 503 retry, revoke/deactivation/cascade")
    finally:
        api.patch(path+"/active",headers=headers,json={"active":False}).raise_for_status()
        api.delete(f"/chats/{chat}",headers=headers).raise_for_status()
