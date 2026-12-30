"""Start or resume a DM only as part of a successfully committed send."""
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.chat.chat_repo import ChatRepo
from app.repositories.contact_repo import ContactRepository
from app.services.chat_service import ChatService
from app.services.message_service import MessageService
from app.schemas.rich import RichDocument


class DirectMessageService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.chats = ChatRepo(db)
        self.contacts = ContactRepository(db)
        self.chat_service = ChatService(db)
        self.messages = MessageService(db)

    async def send(self, sender: int, recipient: int, content: str, media_id: int | None, client_id: UUID, *, rich: RichDocument | None = None, media_ids: list[int] | None = None):
        await self.contacts.lock_pair(sender, recipient)
        await self.chat_service.validate_direct_peer(sender, recipient)
        existing = await self.chats.find_direct(sender, recipient)
        if existing:
            chat_id = existing.id
            # Existing message/close/delete paths lock chat then pair. Release
            # this lookup lock before taking the existing chat's write lock.
            await self.db.rollback()
        else:
            # No other transaction can see this uncommitted chat. The pair
            # lock serializes concurrent first messages and legacy creation.
            chat_id = (await self.chats.create_direct(sender, recipient)).id
        return await self.messages.send_message(
            chat_id, sender, content, media_id=media_id, client_id=client_id,
            establish_direct=True, **({"media_ids": media_ids} if media_ids is not None else {}), **({"rich": rich} if rich is not None else {}),
        )
