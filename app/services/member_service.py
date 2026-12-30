from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat import ChatRole, ChatType
from app.models.channel import Channel
from app.repositories.avatar_repo import UserAvatarRepo
from app.repositories.chat.chat_repo import ChatRepo
from app.repositories.chat.member_repo import MemberRepo
from app.repositories.user_repo import UserRepository
from app.services import group_reads
from app.services.chat_policy import require_active_chat
from app.ws.notifier import ChatNotifier


class MemberService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.chats = ChatRepo(db)
        self.members = MemberRepo(db)
        self.notifier = ChatNotifier()
        self.users = UserRepository(db)

    async def get_members(self, chat_id: int, requester_id: int) -> dict:
        if not await self.members.get_single_member(chat_id, requester_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Not a member"
            )
        members = await self.members.get_members_with_usernames(chat_id)
        avatars = await UserAvatarRepo(self.db).latest_paths(
            [m.user_id for m in members]
        )
        return {
            "members": [
                {
                    "id": m.user_id,
                    "avatar_url": avatars.get(m.user_id),
                    "username": m.username,
                    "role": m.role,
                    **({"channel_author": True} if m.channel_author else {}),
                    "is_active": m.is_active,
                    **({"is_bot": True} if m.is_bot else {}),
                }
                for m in members
            ]
        }

    async def add_member(self, chat_id: int, user_id: int, adder_id: int) -> None:
        chat = await self.chats.lock(chat_id)
        adder = await self.members.get_single_member(chat_id, adder_id)
        if not adder or adder.role != ChatRole.admin:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only admins can add members",
            )

        if not chat:
            raise HTTPException(404, "Chat not found")
        require_active_chat(chat)
        if await self.members.get_single_member(chat_id, user_id):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="User is already a member",
            )

        if await self.users.active_ids([adder_id,user_id],lock=True) != {adder_id,user_id}:
            raise HTTPException(404, "User not found")
        try:
            await self.members.add(chat_id, user_id, ChatRole.member)
        except IntegrityError:
            await self.db.rollback()
            raise HTTPException(409, "Не удалось добавить участника")
        recipients = await self.members.get_member_ids(chat_id)
        await self.db.commit()
        await self.notifier.member_added(user_id, chat_id, chat.name if chat else None)
        await self.notifier.chat_updated([uid for uid in recipients if uid != user_id], chat_id)

    async def set_role(self, chat_id: int, user_id: int, requester_id: int, role: ChatRole) -> None:
        chat = await self.chats.lock(chat_id)
        requester = await self.members.get_single_member(chat_id, requester_id)
        if not chat or not requester:
            raise HTTPException(404, "Chat not found")
        if requester.role != ChatRole.admin:
            raise HTTPException(403, "Only admins can change roles")
        if chat.type != ChatType.group or await self.db.get(Channel, chat_id):
            raise HTTPException(400, "Only ordinary group roles can be changed here")
        member = await self.members.get_single_member(chat_id, user_id)
        if not member:
            raise HTTPException(404, "Not a member")
        active = await self.users.active_ids([user_id,requester_id],lock=True)
        if requester_id not in active:
            raise HTTPException(403,"Account is inactive")
        if member.role == role:
            return
        if role == ChatRole.admin and user_id not in active:
            raise HTTPException(409,"Cannot promote an inactive account")
        if role == ChatRole.admin and (await self.users.get_by_id(user_id)).is_bot:
            raise HTTPException(409, "Bots cannot administer groups")
        if member.role == ChatRole.admin and user_id in active and await self.members.count_admins(chat_id) <= 1:
            raise HTTPException(409, "Назначьте другого администратора группы")
        member.role = role
        recipients = await self.members.get_member_ids(chat_id)
        await self.db.commit()
        await self.notifier.chat_updated(recipients, chat_id)

    async def remove_member(self, chat_id: int, user_id: int, remover_id: int) -> None:
        chat = await self.chats.lock(chat_id)
        if remover_id not in await self.users.active_ids([remover_id],lock=True):
            raise HTTPException(403,"Account is inactive")
        if user_id != remover_id:
            remover = await self.members.get_single_member(chat_id, remover_id)
            if not remover or remover.role != ChatRole.admin:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Only admins can remove members",
                )
        if not chat or chat.type != ChatType.group:
            raise HTTPException(400, "Можно покинуть только группу")
        member = await self.members.get_single_member(chat_id, user_id)
        if not member:
            raise HTTPException(404, "Not a member")
        if member.role == ChatRole.admin:
            channel = await self.db.get(Channel, chat_id)
            if channel or user_id != remover_id or await self.members.count_admins(chat_id) <= 1:
                raise HTTPException(
                    409, "Администратор не может оставить группу без управления"
                )
        await self.members.remove(chat_id, user_id)
        recipients = await self.members.get_member_ids(chat_id)
        await self.db.commit()
        await group_reads.forget(chat_id, user_id)
        await self.notifier.member_removed(
            user_id, chat_id, chat.name if chat else None
        )
        await self.notifier.chat_updated(recipients, chat_id)
