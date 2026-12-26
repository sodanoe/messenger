"""Exact former JOIN vs uncorrelated EXISTS parity in one disposable snapshot."""
import asyncio
import os
import uuid

from tests.local.guard import require_local_qa
from tests.local.postgres_baseline import CaptureSession, demand, require_denied_envelope


def test_history_membership_guard_exact_projection_and_acl(local_client, local_users):
    require_local_qa(os.environ)
    owner, member, outsider = (local_users[key] for key in ("owner", "member", "outsider"))
    a, b, x = (user["headers"] for user in (owner, member, outsider))
    cid = local_client.post("/chats/group", headers=a,
                            json={"name":"Synthetic history parity","member_ids":[member["id"]]}).raise_for_status().json()["id"]
    foreign = local_client.post("/chats/group", headers=a,
                                json={"name":"Synthetic private","member_ids":[]}).raise_for_status().json()["id"]
    path, other_path = f"/chats/{cid}", f"/chats/{foreign}"

    def send(target, headers, **fields):
        return local_client.post(target+"/messages", headers=headers,
                                 json={"client_id":str(uuid.uuid4()), **fields}).raise_for_status().json()

    try:
        media = local_client.post("/media/files", headers=a,
                                  files={"file":("parity.txt", b"synthetic attachment", "text/plain")}).raise_for_status().json()
        root = send(path,a,media_id=media["id"])["id"]
        quote = send(path,b,content="synthetic quote",reply_to_id=root)["id"]
        thread = send(path,a,content="synthetic thread",thread_root_id=root)["id"]
        removed = send(path,a,content="synthetic delete target")["id"]
        deleted_quote = send(path,b,content="synthetic deleted quote",reply_to_id=removed)["id"]
        foreign_mid = send(other_path,a,content="synthetic unrelated chat")["id"]
        local_client.delete(path+f"/messages/{removed}",headers=a).raise_for_status()
        for mid in (root,thread):
            demand(local_client.patch(path+f"/messages/{mid}/pinned",headers=a,json={"pinned":True})
                   .raise_for_status().json()["pinned"], "Synthetic pin failed")
        expected_all = [deleted_quote,thread,quote,root]
        expected_timeline = [deleted_quote,quote,root]

        async def compare(viewers, revoked=False):
            from sqlalchemy import and_, text
            from app.core.database import engine
            from app.models.chat import ChatMember, ChatMessage
            from app.repositories.chat.message_repo import MessageRepo

            cases = [
                ("all", None, 50, {}, expected_all),
                ("latest_limit", None, 2, {}, expected_all[:2]),
                ("timeline", None, 50, {"timeline_only":True}, expected_timeline),
                ("cursor", deleted_quote, 50, {"timeline_only":True}, [quote,root]),
                ("thread", None, 50, {"thread_root_id":root}, [thread]),
                ("thread_cursor", thread, 50, {"thread_root_id":root}, []),
                ("ids", None, 50, {"ids":[root,quote,thread,removed,deleted_quote,foreign_mid]}, expected_all),
                ("foreign_id", None, 50, {"ids":[foreign_mid]}, []),
                ("empty_ids", None, 50, {"ids":[]}, []),
            ]
            try:
                async with engine.connect() as conn:
                    transaction = await conn.begin()
                    try:
                        await conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
                        await conn.execute(text("SET LOCAL statement_timeout = '15s'"))
                        for viewer in viewers:
                            allowed = viewer is None or viewer == owner["id"] or (viewer == member["id"] and not revoked)
                            for label,cursor,limit,kwargs,expected in cases:
                                legacy_cap, new_cap = CaptureSession(), CaptureSession()
                                # Same query builder without optional membership, then
                                # restore precisely the former unique inner JOIN.
                                await MessageRepo(legacy_cap).get_history_with_details(cid,cursor,limit,**kwargs)
                                await MessageRepo(new_cap).get_history_with_details(cid,cursor,limit,viewer_id=viewer,**kwargs)
                                legacy = legacy_cap.statement
                                if viewer is not None:
                                    legacy = legacy.join(ChatMember,and_(ChatMember.chat_id == ChatMessage.chat_id,
                                                                        ChatMember.user_id == viewer))
                                old_result = await conn.execute(legacy)
                                new_result = await conn.execute(new_cap.statement)
                                old_keys, new_keys = tuple(old_result.keys()), tuple(new_result.keys())
                                old_rows,new_rows = old_result.all(),new_result.all()
                                demand(old_keys == new_keys and old_rows == new_rows,
                                       "History JOIN/EXISTS ordered projection parity failed")
                                demand([row[0] for row in new_rows] == (expected if allowed else []),
                                       "History parity authorized/denied expected IDs mismatch")
                                if label == "all" and allowed:
                                    by_id = {row[0]:row._mapping for row in new_rows}
                                    demand(bool(by_id[root]["media_path"]) and by_id[root]["media_name"] == "parity.txt"
                                           and by_id[quote]["reply_id"] == root
                                           and by_id[quote]["reply_media_path"] == by_id[root]["media_path"]
                                           and by_id[quote]["reply_media_name"] == "parity.txt"
                                           and by_id[deleted_quote]["reply_id"] is None
                                           and by_id[thread]["thread_root_id"] == root
                                           and all(row["delivery_version"] is not None for row in by_id.values()),
                                           "History media/reply/thread/delivery projection fixture mismatch")
                    finally:
                        await transaction.rollback()
            finally:
                await engine.dispose()

        asyncio.run(compare([owner["id"],member["id"],outsider["id"],None]))
        # Observe the actual public endpoints and unchanged membership checks.
        timeline = local_client.get(path+"/messages",headers=b,params={"scope":"timeline","mark_read":False}).raise_for_status().json()["messages"]
        demand([row["id"] for row in timeline] == expected_timeline, "Timeline API parity failed")
        quote_row = next(row for row in timeline if row["id"]==quote)
        demand(quote_row["reply_to"]["attachment"]["name"]=="parity.txt", "Reply attachment API mismatch")
        rows = local_client.get(path+f"/threads/{root}/messages",headers=b).raise_for_status().json()["messages"]
        demand([row["id"] for row in rows] == [thread], "Thread API parity failed")
        pins = local_client.get(path+"/pins",headers=b).raise_for_status().json()["messages"]
        demand({row["message_id"] for row in pins}=={root,thread}, "Pinned API parity failed")
        delta = local_client.get(path+"/changes",headers=b,params={"after":0}).raise_for_status().json()
        demand(removed in delta["deleted_ids"] and {row["id"] for row in delta["messages"]}==set(expected_all),
               "Changes API parity failed")
        require_denied_envelope(local_client.get(path+"/messages",headers=x,params={"mark_read":False}),"outsider")
        require_denied_envelope(local_client.get(other_path+"/messages",headers=b,params={"mark_read":False}),"private")
        local_client.delete(path+f"/members/{member['id']}",headers=a).raise_for_status()
        asyncio.run(compare([member["id"],owner["id"],None],revoked=True))
        for endpoint in (path+"/messages",path+f"/threads/{root}/messages",path+"/changes?after=0"):
            require_denied_envelope(local_client.get(endpoint,headers=b),"removed member")
        demand(local_client.get(path+"/pins",headers=b).status_code==404, "Removed member pin access changed")
    finally:
        local_client.delete(path,headers=a).raise_for_status()
        local_client.delete(other_path,headers=a).raise_for_status()
