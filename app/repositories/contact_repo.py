from sqlalchemy import and_, delete, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.contact import Contact, ContactStatus
from app.repositories.block_repo import blocked_between


class ContactRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def lock_pair(self, a: int, b: int) -> None:
        # Один порядок ключей для запросов A → B и B → A, до конца транзакции.
        lo, hi = sorted((a, b))
        await self.db.execute(
            text(
                "SELECT pg_advisory_xact_lock(CAST(:lo AS integer), CAST(:hi AS integer))"
            ),
            {"lo": lo, "hi": hi},
        )

    async def get(self, user_id: int, contact_user_id: int) -> Contact | None:
        result = await self.db.execute(
            select(Contact).where(
                Contact.user_id == user_id,
                Contact.contact_user_id == contact_user_id,
            )
        )
        return result.scalar_one_or_none()

    async def get_pair(self, first: int, second: int) -> tuple[Contact | None, Contact | None]:
        result = await self.db.scalars(select(Contact).where(
            or_(
                and_(Contact.user_id == first, Contact.contact_user_id == second),
                and_(Contact.user_id == second, Contact.contact_user_id == first),
            )
        ))
        rows = {contact.user_id: contact for contact in result}
        return rows.get(first), rows.get(second)

    async def mutual_ids(self, user_id: int) -> list[int]:
        reverse = Contact.__table__.alias("reverse_contact")
        query = (
            select(Contact.contact_user_id)
            .join(
                reverse,
                and_(
                    reverse.c.user_id == Contact.contact_user_id,
                    reverse.c.contact_user_id == Contact.user_id,
                ),
            )
            .where(
                Contact.user_id == user_id,
                Contact.status == ContactStatus.accepted,
                reverse.c.status == ContactStatus.accepted,
                ~blocked_between(user_id, Contact.contact_user_id),
            )
        )
        return list(await self.db.scalars(query))

    async def list_for_user(self, user_id: int) -> list[Contact]:
        result = await self.db.execute(
            select(Contact).where(Contact.user_id == user_id)
        )
        return list(result.scalars().all())

    async def create_pair(
        self, user_id: int, contact_user_id: int
    ) -> tuple[Contact, Contact]:
        """Insert both directions atomically."""
        c1 = Contact(
            user_id=user_id,
            contact_user_id=contact_user_id,
            status=ContactStatus.accepted,
        )
        c2 = Contact(
            user_id=contact_user_id,
            contact_user_id=user_id,
            status=ContactStatus.accepted,
        )
        self.db.add(c1)
        self.db.add(c2)
        await self.db.flush()
        await self.db.refresh(c1)
        await self.db.refresh(c2)
        return c1, c2

    async def delete_pair(self, user_id: int, contact_user_id: int) -> None:
        await self.db.execute(
            delete(Contact).where(
                or_(
                    and_(
                        Contact.user_id == user_id,
                        Contact.contact_user_id == contact_user_id,
                    ),
                    and_(
                        Contact.user_id == contact_user_id,
                        Contact.contact_user_id == user_id,
                    ),
                )
            )
        )

    async def block(self, user_id: int, contact_user_id: int) -> None:
        await self.db.execute(
            update(Contact)
            .where(
                Contact.user_id == user_id, Contact.contact_user_id == contact_user_id
            )
            .values(status=ContactStatus.blocked)
        )

    async def set_unread(self, user_id: int, contact_user_id: int, value: bool) -> None:
        await self.db.execute(
            update(Contact)
            .where(
                Contact.user_id == user_id, Contact.contact_user_id == contact_user_id
            )
            .values(has_unread=value)
        )
