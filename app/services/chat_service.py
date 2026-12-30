import asyncio
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis_client import get_redis
from app.crypto.service import async_decrypt_safe
from app.models.chat import Chat, ChatMember, ChatMessage, ChatRole, ChatType
from app.models.channel import Channel
from app.services.chat_policy import require_active_chat
from app.models.contact import Contact, ContactStatus
from app.models.user import User
from app.repositories.avatar_repo import ChatAvatarRepo, UserAvatarRepo
from app.repositories.block_repo import BlockRepository
from app.repositories.chat.chat_repo import ChatRepo
from app.repositories.chat.member_repo import MemberRepo
from app.repositories.contact_repo import ContactRepository
from app.repositories.media_repo import MediaRepository
from app.repositories.user_repo import UserRepository
from app.services import group_reads
from app.services.file_cleanup import remove_files
from app.services.presence import online_ids
from app.ws.notifier import ChatNotifier


class ChatService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.chats = ChatRepo(db)
        self.members = MemberRepo(db)
        self.contacts = ContactRepository(db)
        self.blocks = BlockRepository(db)
        self.notifier = ChatNotifier()
        self.users = UserRepository(db)

    async def validate_direct_peer(self, user_a_id: int, user_b_id: int) -> None:
        if user_a_id == user_b_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Нельзя создать чат с самим собой",
            )

        if await self.users.active_ids([user_a_id,user_b_id],lock=True) != {user_a_id,user_b_id}:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Пользователь не найден",
            )

    async def create_direct_chat(self, user_a_id: int, user_b_id: int) -> Chat:
        await self.contacts.lock_pair(user_a_id, user_b_id)
        await self.validate_direct_peer(user_a_id, user_b_id)
        existing = await self.chats.find_direct(user_a_id, user_b_id)
        if existing:
            return existing

        if await self.blocks.any_between(user_a_id, user_b_id):
            raise HTTPException(403, "Contact unavailable")

        chat = await self.chats.create_direct(user_a_id, user_b_id)
        await self.db.commit()
        return chat

    async def create_group_chat(
        self, name: str, creator_id: int, members: list[int]
    ) -> Chat:
        members = sorted(set(members) - {creator_id})
        requested = [creator_id,*members]
        if await self.users.active_ids(requested,lock=True) != set(requested):
            raise HTTPException(404, "Пользователь не найден")
        chat = await self.chats.create(ChatType.group, name, creator_id)
        await self.members.add(chat.id, creator_id, ChatRole.admin)
        for member in members:
            await self.members.add(chat.id, member, ChatRole.member)
        await self.db.commit()
        # Creation through another device or API must update all participants.
        await self.notifier.chat_updated([creator_id, *members], chat.id)
        return chat

    async def get_user_chats_list(self, current_user_id: int):
        chats_data = await self.chats.get_user_chats_with_details(current_user_id)

        direct_chat_ids = [
            row.Chat.id for row in chats_data if row.Chat.type == ChatType.direct
        ]

        # Observe Redis presence before reading persisted user activity.
        # Cleanup commits last_activity_at before deleting the final lease,
        # so an offline result cannot be paired with an older DB snapshot.
        mutual = set(await self.contacts.mutual_ids(current_user_id)) if direct_chat_ids else set()
        online = await online_ids(get_redis(), list(mutual))

        members_map: dict = {}
        if direct_chat_ids:
            stmt = (
                select(
                    ChatMember.chat_id,
                    User.id,
                    User.username,
                    User.last_activity_at,
                    User.show_last_seen,
                    User.is_active,
                    User.is_bot,
                    ChatMember.last_read_message_id,
                )
                .join(User, User.id == ChatMember.user_id)
                .where(ChatMember.chat_id.in_(direct_chat_ids))
                .where(ChatMember.user_id != current_user_id)
            )
            members_res = await self.db.execute(stmt)
            for m in members_res.all():
                members_map[m.chat_id] = m

        other_user_ids = [m.id for m in members_map.values()]
        user_avatars = await UserAvatarRepo(self.db).latest_paths(other_user_ids)
        group_ids = [
            row.Chat.id for row in chats_data if row.Chat.type == ChatType.group
        ]
        group_avatars = await ChatAvatarRepo(self.db).latest_paths(group_ids)
        read_through = await group_reads.positions(group_ids, current_user_id)
        profiles = (
            await get_redis().mget([f"profile:status:{uid}" for uid in other_user_ids])
            if other_user_ids
            else []
        )
        profile_map = dict(zip(other_user_ids, profiles))
        blocked = await self.blocks.own_ids(current_user_id) if other_user_ids else set()
        statuses = {}
        unread_map: dict[int, bool] = {}
        if other_user_ids:
            contacts_res = await self.db.execute(
                select(
                    Contact.contact_user_id, Contact.has_unread, Contact.status
                ).where(
                    Contact.user_id == current_user_id,
                    Contact.contact_user_id.in_(other_user_ids),
                )
            )
            for row in contacts_res.all():
                statuses[row.contact_user_id] = row.status
                unread_map[row.contact_user_id] = row.has_unread

        decrypted = await asyncio.gather(
            *[async_decrypt_safe(row.last_msg_content) for row in chats_data]
        )

        result = []
        for row, last_msg in zip(chats_data, decrypted):
            chat = row.Chat

            chat_info = {
                "id": chat.id,
                "type": chat.type,
                "name": chat.name,
                "avatar_url": group_avatars.get(chat.id),
                "last_message": last_msg,
                "last_message_id": row.last_message_id,
                "last_sender_id": row.last_sender_id,
                "last_incoming_id": row.last_incoming_id,
                "last_timeline_incoming_id": row.last_timeline_incoming_id,
                "read_through": row.read_through,
                "last_msg_media_id": row.last_msg_media_id,
                "last_msg_file_name": row.last_msg_file_name,
                "updated_at": row.last_msg_at or chat.created_at,
                "is_online": False,
                "has_unread": False,
                "other_user_id": None,
                "favorite": row.favorite,
                "notifications_muted": row.notifications_muted,
            }

            if chat.type == ChatType.group:
                chat_info["archived"] = chat.archived

            if row.Channel is not None:
                chat_info["channel"] = {
                    "slug": row.Channel.slug, "visibility": row.Channel.visibility,
                    "description": row.Channel.description,
                    "posting_policy": row.Channel.posting_policy,
                    "can_post": row.Channel.posting_policy == "open" or row.Channel.owner_id == current_user_id or row.channel_author,
                }

            if chat.type == ChatType.direct:
                chat_info["hidden"] = row.hidden

            if chat.type == ChatType.direct and chat.id in members_map:
                m = members_map[chat.id]
                chat_info["avatar_url"] = user_avatars.get(m.id)
                chat_info["contact_status"] = ContactStatus.blocked if m.id in blocked else statuses.get(m.id)
                chat_info["status"] = profile_map.get(m.id) if m.is_active else None
                chat_info["name"] = m.username
                chat_info["peer_active"] = m.is_active
                if m.is_bot:
                    chat_info["peer_is_bot"] = True
                chat_info["is_online"] = m.is_active and m.id in online
                chat_info["last_seen_at"] = m.last_activity_at if m.is_active and m.id in mutual and m.id not in online and m.show_last_seen else None
                if m.id in mutual:
                    chat_info["peer_read_through"] = m.last_read_message_id
                chat_info["other_user_id"] = m.id
                chat_info["has_unread"] = bool(
                    row.last_incoming_id and unread_map.get(m.id)
                )

            elif chat.type == ChatType.group and chat.id in read_through:
                chat_info["has_unread"] = (row.last_incoming_id or 0) > read_through[
                    chat.id
                ]

            # Until the first persisted receipt, preserve the pre-upgrade state.
            if row.read_through is not None:
                chat_info["has_unread"] = (row.last_incoming_id or 0) > row.read_through
            position = row.read_through
            if position is None and chat.type == ChatType.group:
                position = read_through.get(chat.id)
            chat_info["timeline_has_unread"] = (
                (row.last_timeline_incoming_id or 0) > position if position is not None
                else bool(row.last_timeline_incoming_id and chat_info["has_unread"])
            )
            # A marker is independent of the persistent read position.
            chat_info["manual_unread_token"] = row.manual_unread_token if row.last_message_id else None
            if chat_info["manual_unread_token"]:
                chat_info["has_unread"] = True
                chat_info["timeline_has_unread"] = True
            result.append(chat_info)

        return result

    async def require_admin(self, chat_id: int, user_id: int) -> None:
        """Бросает 403 если юзер не участник или не админ."""
        member = await self.members.get_single_member(chat_id, user_id)
        if not member:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Not a member"
            )
        if member.role != ChatRole.admin:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Admins only"
            )

    async def set_manual_unread(self, chat_id: int, user_id: int, unread: bool) -> dict[str, UUID | None]:
        chat = await self.chats.lock(chat_id)
        member = await self.members.get_single_member(chat_id, user_id) if chat else None
        if not member:
            raise HTTPException(404, "Chat not found")
        if unread and not await self.db.scalar(select(ChatMessage.id).where(
            ChatMessage.chat_id == chat_id, ChatMessage.is_deleted.is_(False),
        ).limit(1)):
            raise HTTPException(409, "Chat has no messages")
        if unread or member.manual_unread_token is not None:
            # Rotate even if already marked so an in-flight read of the old
            # generation cannot clear a newer explicit mark.
            member.manual_unread_token = uuid4() if unread else None
            await self.db.commit()
            await self.notifier.chat_updated([user_id], chat_id)
        return {"manual_unread_token": member.manual_unread_token}

    async def set_favorite(self, chat_id: int, user_id: int, favorite: bool) -> None:
        chat = await self.chats.lock(chat_id)
        member = await self.members.get_single_member(chat_id, user_id) if chat else None
        if not member:
            raise HTTPException(404, "Chat not found")
        if member.favorite != favorite:
            member.favorite = favorite
            await self.db.commit()
            # This preference is private, including its websocket notification.
            await self.notifier.chat_updated([user_id], chat_id)

    async def set_archived(self, chat_id: int, user_id: int, archived: bool) -> None:
        chat = await self.chats.lock(chat_id)
        member = await self.members.get_single_member(chat_id, user_id) if chat else None
        if not member:
            raise HTTPException(404, "Chat not found")
        if chat.type != ChatType.group:
            raise HTTPException(400, "Only groups and channels can be archived")
        channel = await self.db.get(Channel, chat_id)
        if member.role != ChatRole.admin or (channel and channel.owner_id != user_id):
            raise HTTPException(403, "Only group admins or channel owner can archive")
        if chat.archived != archived:
            chat.archived = archived
            recipients = await self.members.get_member_ids(chat.id)
            await self.db.commit()
            await self.notifier.chat_updated(recipients, chat.id)

    async def require_group_write(self, chat_id: int, user_id: int) -> None:
        chat = await self.chats.lock(chat_id)
        if not chat:
            raise HTTPException(404, "Chat not found")
        if chat.type != ChatType.group:
            raise HTTPException(400, "Аватарка доступна только для групп")
        await self.require_admin(chat_id, user_id)
        require_active_chat(chat)

    async def rename_group(self, chat_id: int, user_id: int, name: str) -> None:
        chat = await self.chats.lock(chat_id)
        member = await self.members.get_single_member(chat_id, user_id) if chat else None
        if not member:
            raise HTTPException(404, "Chat not found")
        if member.role != ChatRole.admin:
            raise HTTPException(403, "Only admins can edit groups")
        if chat.type != ChatType.group or await self.db.get(Channel, chat_id):
            raise HTTPException(400, "Only ordinary groups can be renamed here")
        require_active_chat(chat)
        if chat.name != name:
            chat.name = name
            recipients = await self.members.get_member_ids(chat.id)
            await self.db.commit()
            await self.notifier.chat_updated(recipients, chat.id)

    async def set_direct_visibility(self, chat_id: int, user_id: int, hidden: bool) -> None:
        # Same write lock as send_message, so a newer committed message always
        # reopens the dialog and an idempotent retry cannot reopen it.
        chat = await self.chats.lock(chat_id)
        member = await self.members.get_single_member(chat_id, user_id) if chat else None
        if not member:
            raise HTTPException(404, "Chat not found")
        if chat.type != ChatType.direct:
            raise HTTPException(400, "Only direct chats can be closed")
        await self._set_direct_hidden(member, hidden)

    async def _set_direct_hidden(self, member: ChatMember, hidden: bool) -> None:
        """Caller holds the conversation lock; only the acting member changes."""
        if member.hidden == hidden:
            return
        member.hidden = hidden
        await self.db.commit()
        await self.notifier.chat_updated([member.user_id], member.chat_id)

    async def delete_chat(self, chat_id: int, user_id: int) -> None:
        chat = await self.chats.lock(chat_id)
        if not chat:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Чат не найден"
            )
        if chat.type == ChatType.direct:
            # Legacy clients retain a 204 and close only their own dialog.
            # A conversation participant must never erase the peer's history.
            member = await self.members.get_single_member(chat_id, user_id)
            if not member:
                raise HTTPException(403, "Not a member")
            await self._set_direct_hidden(member, True)
            return

        await self.require_admin(chat_id, user_id)
        require_active_chat(chat)
        member_ids = await self.members.get_member_ids(chat_id)
        paths = [a.path for a in await ChatAvatarRepo(self.db).get_history(chat_id)]
        media = MediaRepository(self.db)
        locked_media = await media.lock_chat_files(chat_id)
        await self.db.execute(delete(Chat).where(Chat.id == chat_id))
        paths.extend(await media.remove_unreferenced(locked_media))
        await self.db.commit()
        await remove_files(paths)
        await self.notifier.chat_deleted(member_ids, chat_id)
        await group_reads.forget(chat_id)
