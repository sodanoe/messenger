"""Redis Pub/Sub bridge для multi-worker WebSocket доставки."""

import asyncio
import json
import logging
import random

import redis.asyncio as aioredis

logger = logging.getLogger(__name__)

_CHANNEL = "ws:events:v2"
_RECONNECT_INITIAL_DELAY = 1.0
_RECONNECT_MAX_DELAY = 5.0
_RECONNECT_JITTER = 0.25
_INBOX_TTL = 300
_PING_INTERVAL = 30


# В онлайне все процессы получают полное событие. Для отсутствующего
# получателя сохраняем только ID, чтобы при входе перепроверить права и текст.
_QUEUE_IF_OFFLINE = """
if redis.call("EXISTS", KEYS[1]) == 0 then
    redis.call("RPUSH", KEYS[2], ARGV[1])
    redis.call("LTRIM", KEYS[2], -50, -1)
    redis.call("EXPIRE", KEYS[2], ARGV[2])
    return 1
end
return 0
"""


async def publish(user_id: int, payload: dict) -> None:
    await publish_to_many([user_id], payload)


async def publish_to_many(user_ids: list[int], payload: dict) -> None:
    from app.core.redis_client import get_redis

    if not user_ids:
        return
    try:
        pipe = get_redis().pipeline()
        if payload["type"] == "new_message":
            for uid in user_ids:
                if uid != payload["sender_id"]:
                    pipe.eval(
                        _QUEUE_IF_OFFLINE,
                        2,
                        f"ws:online:{uid}",
                        f"ws:pending:{uid}",
                        payload["id"],
                        _INBOX_TTL,
                    )
        pipe.publish(_CHANNEL, json.dumps([user_ids, payload], ensure_ascii=False))
        await pipe.execute()
    except Exception:
        logger.exception("WS publish failed")
        if payload["type"] == "new_message":
            # The pipeline may already have succeeded. Never replay content or
            # append duplicate inbox entries. Ask clients to pull committed data.
            hint = json.dumps([user_ids, {"type": "resync_required"}])
            for delay in (0.05, 0.2):
                await asyncio.sleep(delay)
                try:
                    await asyncio.wait_for(get_redis().publish(_CHANNEL, hint), 0.5)
                    return
                except Exception:
                    continue
            logger.warning("Resync hint failed. Clients will reconcile on next sync")


async def drain_inbox(user_id: int) -> None:
    from sqlalchemy import select
    from sqlalchemy.orm import undefer

    from app.core.database import AsyncSessionLocal
    from app.core.redis_client import get_redis
    from app.models import Chat, ChatMember, ChatMessage, MediaFile, User
    from app.models.chat import ChatType
    from app.services.rich_message import render_message_content
    from app.services.rich_budget import MAX_FULL_RICH_DOCUMENTS
    from app.repositories.chat.mention_repo import MentionRepo
    from app.repositories.message_attachment_repo import MessageAttachmentRepo, descriptor
    from app.services.attachment import attachment_fields
    from app.ws.manager import manager

    ids = await get_redis().lpop(f"ws:pending:{user_id}", 50)
    if not ids:
        return
    ordered_ids = sorted({int(mid) for mid in ids})
    for start in range(0, len(ordered_ids), MAX_FULL_RICH_DOCUMENTS):
        chunk = ordered_ids[start:start + MAX_FULL_RICH_DOCUMENTS]
        async with AsyncSessionLocal() as db:
            rows = await db.execute(
                select(ChatMessage, User.username, User.is_bot, MediaFile.path, MediaFile.original_name, MediaFile.size, Chat.type)
                .options(undefer(ChatMessage.rich_content_encrypted))
                .join(Chat, Chat.id == ChatMessage.chat_id)
                .join(ChatMember, ChatMember.chat_id == ChatMessage.chat_id)
                .join(User, User.id == ChatMessage.sender_id)
                .outerjoin(MediaFile, MediaFile.id == ChatMessage.media_id)
                .where(
                    ChatMessage.id.in_(chunk),
                    ChatMessage.is_deleted.is_(False),
                    ChatMember.user_id == user_id,
                )
                .order_by(ChatMessage.id)
            )
            rows = rows.all()
            mentions_by_message = await MentionRepo(db).for_messages([row[0].id for row in rows])
            extras = await MessageAttachmentRepo(db).additional([row[0].id for row in rows])
            payloads = []
            for msg, username, is_bot, path, name, size, chat_type in rows:
                attached = [descriptor(msg.media_id, path, name, size)] if msg.media_id is not None and path else []
                attached.extend(descriptor(file.id, file.path, file.original_name, file.size) for file in extras.get(msg.id, []))
                payloads.append({
                        "type": "new_message",
                        "id": msg.id,
                        "chat_id": msg.chat_id,
                        "sender_id": msg.sender_id,
                        "sender_username": username,
                        **({"sender_is_bot": True} if is_bot else {}),
                        **(await render_message_content(msg, mentions_by_message.get(msg.id, []), group_chat=chat_type == ChatType.group)),
                        "created_at": msg.created_at.isoformat(),
                        "media_url": path,
                        **attachment_fields(path, name, size),
                        **({"attachments": attached} if attached else {}),
                        "replay": True,
                        **({"group_mention": msg.group_mention} if msg.group_mention else {}),
                        **({"mentions": mentions_by_message[msg.id]} if msg.id in mentions_by_message else {}),
                        **({"thread_root_id": msg.thread_root_id} if msg.thread_root_id is not None else {}),
                })
        # Do not hold a DB session/connection while waiting for socket replay
        # capacity. Each next chunk rechecks current chat membership.
        for payload in payloads:
            await manager.send_replay(user_id, payload)



async def start_listener(ready: asyncio.Event) -> None:
    from app.core.redis_client import get_redis
    from app.ws.manager import manager

    retry_delay = _RECONNECT_INITIAL_DELAY
    while True:
        pubsub = None

        try:
            redis = get_redis()
            pubsub = redis.pubsub()
            await pubsub.subscribe(_CHANNEL)

            while True:
                message = await pubsub.get_message(
                    ignore_subscribe_messages=False,
                    timeout=_PING_INTERVAL,
                )

                if message is None:
                    # Тишина _PING_INTERVAL секунд — это нормально.
                    # TCP keepalive (socket_keepalive=True в redis_client)
                    # держит соединение живым на уровне ОС. Явный
                    # pubsub.ping() здесь не нужен и опасен: его pong
                    # приходит как pub/sub-сообщение и немедленно
                    # "съедается" следующим get_message(), превращая
                    # этот цикл в busy-loop ~100Hz.
                    continue

                if message["type"] == "subscribe":
                    # Only the actual Redis SUBSCRIBE acknowledgment resets
                    # backoff, including redis-py automatic resubscription.
                    retry_delay = _RECONNECT_INITIAL_DELAY
                    if ready.is_set():
                        await manager.resync()
                    ready.set()
                    logger.info("WS pubsub listener started channel=%s", _CHANNEL)
                    continue

                if message["type"] != "message":
                    continue

                try:
                    users, payload = json.loads(message["data"])
                    if payload["type"] == "revoke":
                        for uid in users:
                            await manager.revoke(uid, payload.get("sid"), payload.get("except_sid"))
                    else:
                        await manager.send_to_many(users, payload)
                except Exception as exc:
                    logger.error("pubsub delivery error: %s", exc, exc_info=True)

        except asyncio.CancelledError:
            raise

        except (
            aioredis.TimeoutError,
            aioredis.ConnectionError,
            aioredis.BusyLoadingError,
        ) as exc:
            logger.warning(
                "Redis connection lost (%s), retry base delay %.2fs",
                exc.__class__.__name__,
                retry_delay,
            )

        except Exception as exc:
            logger.error("WS pubsub listener crashed: %s", exc, exc_info=True)

        finally:
            if pubsub:
                try:
                    # Disconnect/release directly. UNSUBSCRIBE on a failed
                    # transport can itself reconnect; aclose releases the
                    # subscription and pool connection without that roundtrip.
                    await pubsub.aclose()
                except Exception:
                    pass

        # Fast first recovery, bounded retry load during a prolonged outage.
        # Jitter desynchronizes workers without exceeding the previous 5s cap.
        await asyncio.sleep(random.uniform(retry_delay, min(_RECONNECT_MAX_DELAY, retry_delay + _RECONNECT_JITTER)))
        retry_delay = min(_RECONNECT_MAX_DELAY, retry_delay * 2)
