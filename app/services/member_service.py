from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat import ChatRole, ChatType
from app.models.user import User
from app.repositories.avatar_repo import UserAvatarRepo
from app.repositories.chat.chat_repo import ChatRepo
from app.repositories.chat.member_repo import MemberRepo
from app.services import group_reads
from app.ws.notifier import ChatNotifier


class MemberService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.chats = ChatRepo(db)
        self.members = MemberRepo(db)
        self.notifier = ChatNotifier()

    async def get_other_member_id(self, chat_id: int, me: int) -> int:
        members = await self.members.get_members(chat_id)
        for m in members:
            if m.user_id != me:
                return m.user_id
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Chat member not found",
        )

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

        if await self.members.get_single_member(chat_id, user_id):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="User is already a member",
            )

        if not await self.db.get(User, user_id):
            raise HTTPException(404, "User not found")
        try:
            await self.members.add(chat_id, user_id, ChatRole.member)
        except IntegrityError:
            await self.db.rollback()
            raise HTTPException(409, "Не удалось добавить участника")
        await self.db.commit()
        await self.notifier.member_added(user_id, chat_id, chat.name if chat else None)

    async def remove_member(self, chat_id: int, user_id: int, remover_id: int) -> None:
        chat = await self.chats.lock(chat_id)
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
            raise HTTPException(
                409, "Администратор не может оставить группу без управления"
            )
        await self.members.remove(chat_id, user_id)
        await self.db.commit()
        await group_reads.forget(chat_id, user_id)
        await self.notifier.member_removed(
            user_id, chat_id, chat.name if chat else None
        )
