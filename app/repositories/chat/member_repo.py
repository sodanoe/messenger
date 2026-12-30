from sqlalchemy import select, delete, exists, func
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.chat import Chat, ChatMember, ChatRole, ChatType
from app.models.user import User


class MemberRepo:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def add(self, chat_id: int, user_id: int, role: ChatRole) -> ChatMember:
        chat_member = ChatMember(chat_id=chat_id, user_id=user_id, role=role)
        self.db.add(chat_member)
        await self.db.flush()
        await self.db.refresh(chat_member)
        return chat_member

    async def remove(self, chat_id: int, user_id: int) -> None:
        await self.db.execute(
            delete(ChatMember).where(
                ChatMember.chat_id == chat_id,
                ChatMember.user_id == user_id,
            )
        )

    async def get_members(self, chat_id: int) -> list[ChatMember]:
        result = await self.db.execute(
            select(ChatMember).where(ChatMember.chat_id == chat_id)
        )
        return list(result.scalars().all())

    async def get_members_with_usernames(self, chat_id: int) -> list:
        """Участники с именами за один JOIN вместо двух запросов."""
        result = await self.db.execute(
            select(ChatMember.user_id, ChatMember.role, User.username, User.is_active, User.is_bot, ChatMember.channel_author)
            .join(User, User.id == ChatMember.user_id)
            .where(ChatMember.chat_id == chat_id)
        )
        return result.all()

    async def get_single_member(self, chat_id: int, user_id: int) -> ChatMember | None:
        """Получает одного участника с его ролью."""
        result = await self.db.execute(
            select(ChatMember).where(
                ChatMember.chat_id == chat_id, ChatMember.user_id == user_id
            )
        )
        return result.scalar_one_or_none()

    async def count_admins(self, chat_id: int) -> int:
        return int(await self.db.scalar(select(func.count()).select_from(ChatMember).join(User,User.id == ChatMember.user_id).where(
            ChatMember.chat_id == chat_id, ChatMember.role == ChatRole.admin, User.is_active.is_(True),
        )) or 0)

    async def last_admin_group(self, user_id: int) -> int | None:
        peer = ChatMember.__table__.alias("other_admin")
        peer_user = User.__table__.alias("other_admin_user")
        return await self.db.scalar(
            select(ChatMember.chat_id)
            .join(Chat, Chat.id == ChatMember.chat_id)
            .where(
                Chat.type == ChatType.group,
                ChatMember.user_id == user_id,
                ChatMember.role == ChatRole.admin,
                ~exists(select(peer.c.id).join(peer_user,peer_user.c.id == peer.c.user_id).where(
                    peer.c.chat_id == ChatMember.chat_id,
                    peer.c.user_id != user_id,
                    peer.c.role == ChatRole.admin,
                    peer_user.c.is_active.is_(True),
                )),
            )
            .limit(1)
        )

    async def get_member_ids(self, chat_id: int) -> list[int]:
        """Возвращает только список ID пользователей (удобно для нотификатора)."""
        result = await self.db.execute(
            select(ChatMember.user_id).where(ChatMember.chat_id == chat_id)
        )
        return list(result.scalars().all())
