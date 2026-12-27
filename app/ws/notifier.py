from app.ws.pubsub import publish, publish_to_many


class ChatNotifier:
    """Типизированная обёртка над publish/publish_to_many.
    Сервисы не знают про формат WS-пейлоадов — знает только notifier."""

    async def new_message(
        self,
        member_ids: list[int],
        sender_id: int,
        payload: dict,
        *, group_targets: set[int] | None = None,
    ) -> None:
        if group_targets:
            targets = [uid for uid in member_ids if uid != sender_id and uid in group_targets]
            await publish_to_many(targets, {**payload, "group_mentioned": True})
            member_ids = [uid for uid in member_ids if uid == sender_id or uid not in group_targets]
        await publish_to_many(member_ids, payload)

    async def thread_follow_updated(self, user_ids: list[int], chat_id: int, root_id: int) -> None:
        await publish_to_many(user_ids, {"type": "thread_follow_updated", "chat_id": chat_id, "root_id": root_id})

    async def thread_updated(self, member_ids: list[int], chat_id: int, root_id: int, reply_count: int, version: int) -> None:
        await publish_to_many(member_ids, {
            "type": "thread_updated", "chat_id": chat_id, "root_id": root_id,
            "reply_count": reply_count, "change_version": version,
        })

    async def chat_read(self, user_id: int, chat_id: int, message_id: int) -> None:
        await publish(
            user_id, {"type": "chat_read", "chat_id": chat_id, "message_id": message_id}
        )

    async def messages_read(self, peer_id: int, chat_id: int, message_id: int) -> None:
        await publish(
            peer_id,
            {"type": "messages_read", "chat_id": chat_id, "message_id": message_id},
        )

    async def message_deleted(
        self,
        member_ids: list[int],
        chat_id: int,
        message_id: int,
    ) -> None:
        await publish_to_many(
            member_ids,
            {
                "type": "message_deleted",
                "chat_id": chat_id,
                "message_id": message_id,
            },
        )

    async def message_edited(
        self,
        member_ids: list[int],
        chat_id: int,
        message_id: int,
        content: str,
        version: int,
        *, mentions: list[dict] | None = None, new_mentions: list[int] | None = None,
        removed_group: bool = False, rich_content_fields: dict | None = None,
    ) -> None:
        await publish_to_many(
            member_ids,
            {
                "type": "message_edited",
                "change_version": version,
                "chat_id": chat_id,
                "content": content,
                "message_id": message_id,
                **(rich_content_fields or {}),
                **({"mentions": mentions, "new_mention_user_ids": new_mentions or []} if mentions is not None else {}),
                **({"group_mention": None} if removed_group else {}),
            },
        )

    async def reaction_update(
        self,
        member_ids: list[int],
        chat_id: int,
        message_id: int,
        reactions: list[dict],
        version: int,
    ) -> None:
        await publish_to_many(
            member_ids,
            {
                "type": "reaction_update",
                "change_version": version,
                "chat_id": chat_id,
                "message_id": message_id,
                "reactions": reactions,
            },
        )

    async def member_added(
        self,
        user_id: int,
        chat_id: int,
        chat_name: str | None,
    ) -> None:
        await publish(
            user_id,
            {
                "type": "group_member_added",
                "chat_id": chat_id,
                "chat_name": chat_name,
            },
        )

    async def member_removed(
        self,
        user_id: int,
        chat_id: int,
        chat_name: str | None,
    ) -> None:
        await publish(
            user_id,
            {
                "type": "member_removed",
                "chat_id": chat_id,
                "chat_name": chat_name,
            },
        )

    async def chat_updated(self, member_ids: list[int], chat_id: int) -> None:
        await publish_to_many(member_ids, {"type": "chat_updated", "chat_id": chat_id})

    async def chat_deleted(self, member_ids: list[int], chat_id: int) -> None:
        await publish_to_many(
            member_ids,
            {
                "type": "chat_deleted",
                "chat_id": chat_id,
            },
        )

    async def contact_updated(self, user_id: int, other_id: int) -> None:
        await publish(user_id, {"type": "contact_updated", "user_id": other_id})

    async def user_online(self, contact_ids: list[int], user_id: int) -> None:
        await publish_to_many(contact_ids, {"type": "user_online", "user_id": user_id})

    async def user_offline(self, contact_ids: list[int], user_id: int) -> None:
        await publish_to_many(contact_ids, {"type": "user_offline", "user_id": user_id})
