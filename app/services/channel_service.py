"""Channel discovery and membership over the existing Chat/ChatMember ACL."""

from fastapi import HTTPException
from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.exc import StaleDataError

from app.models.channel import Channel
from app.models.chat import Chat, ChatMember, ChatRole, ChatType
from app.repositories.chat.chat_repo import ChatRepo
from app.repositories.chat.member_repo import MemberRepo
from app.repositories.user_repo import UserRepository
from app.schemas.channel import CreateChannelRequest, UpdateChannelRequest
from app.services.member_service import MemberService
from app.services.chat_policy import require_active_chat
from app.ws.notifier import ChatNotifier
from app.ws.pubsub import publish_to_many


class ChannelService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.chats = ChatRepo(db)
        self.members = MemberRepo(db)
        self.notifier = ChatNotifier()
        self.users = UserRepository(db)

    @staticmethod
    def render(channel: Channel, chat: Chat, member: ChatMember | None) -> dict:
        return {
            "id": chat.id, "name": chat.name, "created_at": chat.created_at,
            "slug": channel.slug, "visibility": channel.visibility,
            "description": channel.description, "role": member.role if member else None, "archived": chat.archived,
            "posting_policy": channel.posting_policy,
            "can_post": bool(member and (channel.posting_policy == "open" or member.user_id == channel.owner_id or member.channel_author)),
        }

    def _visible(self, user_id: int):
        return (
            select(Channel, Chat, ChatMember)
            .join(Chat, Chat.id == Channel.chat_id)
            .outerjoin(ChatMember, and_(ChatMember.chat_id == Channel.chat_id, ChatMember.user_id == user_id))
            .where(or_(Channel.visibility == "public", ChatMember.user_id.is_not(None)))
        )

    async def list(self, user_id: int, cursor: int | None, limit: int, q: str = "") -> dict:
        stmt = self._visible(user_id)
        if q:
            terms = [Chat.name.icontains(q, autoescape=True), Channel.description.icontains(q, autoescape=True)]
            if address := q.removeprefix("#"):
                terms.append(Channel.slug.icontains(address, autoescape=True))
            stmt = stmt.where(or_(*terms))
        if cursor is not None:
            stmt = stmt.where(Channel.chat_id < cursor)
        rows = (await self.db.execute(stmt.order_by(Channel.chat_id.desc()).limit(limit + 1))).all()
        return {
            "channels": [self.render(channel, chat, role) for channel, chat, role in rows[:limit]],
            "next_cursor": rows[limit - 1][0].chat_id if len(rows) > limit else None,
        }

    async def get(self, channel_id: int, user_id: int) -> dict:
        row = (await self.db.execute(self._visible(user_id).where(Channel.chat_id == channel_id))).one_or_none()
        if row is None:
            raise HTTPException(404, "Channel not found")
        return self.render(*row)

    async def create(self, user_id: int, body: CreateChannelRequest) -> dict:
        if user_id not in await self.users.active_ids([user_id],lock=True):
            raise HTTPException(403,"Account is inactive")
        try:
            chat = await self.chats.create(ChatType.group, body.name.strip(), user_id)
            channel = Channel(
                chat_id=chat.id, owner_id=user_id, slug=body.slug,
                visibility=body.visibility, description=body.description.strip(), posting_policy=body.posting_policy,
            )
            self.db.add(channel)
            member = await self.members.add(chat.id, user_id, ChatRole.admin)
            await self.db.commit()
        except IntegrityError:
            await self.db.rollback()
            raise HTTPException(409, "Channel could not be created; public slug may already exist") from None
        return self.render(channel, chat, member)

    async def _locked(self, channel_id: int) -> tuple[Channel, Chat]:
        chat = await self.chats.lock(channel_id)
        channel = await self.db.get(Channel, channel_id) if chat else None
        if not chat or not channel:
            raise HTTPException(404, "Channel not found")
        return channel, chat

    async def update(self, channel_id: int, user_id: int, body: UpdateChannelRequest) -> dict:
        channel, chat = await self._locked(channel_id)
        member = await self.members.get_single_member(chat.id, user_id)
        if not member and channel.visibility == "private":
            raise HTTPException(404, "Channel not found")
        if not member or member.role != ChatRole.admin or channel.owner_id != user_id:
            raise HTTPException(403, "Only the channel owner can edit the channel")
        require_active_chat(chat)
        name = body.name.strip() if body.name is not None else chat.name
        description = body.description.strip() if body.description is not None else channel.description
        policy = body.posting_policy if body.posting_policy is not None else channel.posting_policy
        changed = (name != chat.name or description != channel.description or policy != channel.posting_policy)
        requested_authors = set(body.author_ids or [])
        if body.author_ids is not None:
            current_members = await self.members.get_members(chat.id)
            eligible = {entry.user_id for entry in current_members if entry.user_id != channel.owner_id}
            if not requested_authors.issubset(eligible):
                raise HTTPException(400, "Authors must be current channel members other than owner")
            if await self.users.active_ids([user_id, *requested_authors], lock=True) != {user_id, *requested_authors}:
                raise HTTPException(409, "Cannot appoint an inactive author")
            for entry in current_members:
                designated = entry.user_id in requested_authors
                if designated != entry.channel_author:
                    entry.channel_author = designated
                    changed = True
        if changed:
            chat.name = name
            channel.description = description
            channel.posting_policy = policy
            recipients = await self.members.get_member_ids(chat.id)
            await self.db.commit()
            await self.notifier.chat_updated(recipients, chat.id)
        return self.render(channel, chat, member)

    async def join(self, channel_id: int, user_id: int) -> dict:
        # Serialize against deletion, member removal and ownership transfer.
        channel, chat = await self._locked(channel_id)
        member = await self.members.get_single_member(chat.id, user_id)
        if member:
            return self.render(channel, chat, member)
        if channel.visibility != "public":
            raise HTTPException(404, "Channel not found")
        require_active_chat(chat)
        if user_id not in await self.users.active_ids([user_id],lock=True):
            raise HTTPException(403,"Account is inactive")
        try:
            member = await self.members.add(chat.id, user_id, ChatRole.member)
            recipients = await self.members.get_member_ids(chat.id)
            await self.db.commit()
        except IntegrityError:
            await self.db.rollback()
            raise HTTPException(409, "Channel membership changed; retry") from None
        await self.notifier.member_added(user_id, chat.id, chat.name)
        await self.notifier.chat_updated([uid for uid in recipients if uid != user_id], chat.id)
        return self.render(channel, chat, member)

    async def leave(self, channel_id: int, user_id: int) -> None:
        await self._locked(channel_id)
        if not await self.members.get_single_member(channel_id, user_id):
            raise HTTPException(404, "Channel not found")
        await MemberService(self.db).remove_member(channel_id, user_id, user_id)

    async def transfer(self, channel_id: int, user_id: int, target_id: int) -> dict:
        channel, chat = await self._locked(channel_id)
        member = await self.members.get_single_member(chat.id, user_id)
        if not member and channel.visibility == "private":
            raise HTTPException(404, "Channel not found")
        if not member or member.role != ChatRole.admin or channel.owner_id != user_id:
            raise HTTPException(403, "Only the channel owner can transfer ownership")
        if target_id == user_id:
            return self.render(channel, chat, member)
        target = await self.members.get_single_member(chat.id, target_id)
        if not target:
            raise HTTPException(404, "Channel member not found")
        if await self.users.active_ids([user_id,target_id],lock=True) != {user_id,target_id}:
            raise HTTPException(409,"Cannot transfer ownership to an inactive account")
        if (await self.users.get_by_id(target_id)).is_bot:
            raise HTTPException(409, "Bots cannot own channels")
        channel.owner_id = target_id
        # Ownership alone is not an explicit author grant after a later transfer.
        target.channel_author = False
        member.channel_author = False
        member.role = ChatRole.member
        target.role = ChatRole.admin
        try:
            await self.db.commit()
        except (IntegrityError, StaleDataError):
            await self.db.rollback()
            raise HTTPException(409, "Channel membership changed; retry") from None
        await publish_to_many(await self.members.get_member_ids(chat.id), {"type": "chat_updated", "chat_id": chat.id})
        return self.render(channel, chat, member)
