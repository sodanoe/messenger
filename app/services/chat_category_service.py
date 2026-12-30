"""Private account category CRUD with optimistic revision and serialized writes."""
from uuid import UUID, uuid4, uuid5

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat import ChatMember
from app.models.chat_category import ChatCategory, ChatCategoryLayout
from app.models.user import User
from app.schemas.chat_category import MAX_CATEGORIES, category_name_key, normalize_category_name
from app.ws.pubsub import publish


EMPTY_REVISION = UUID(int=0)


class ChatCategoryService:
    def __init__(self, db: AsyncSession):
        self.db = db

    @staticmethod
    def _base_revision(layout: ChatCategoryLayout | None) -> UUID:
        return layout.revision if layout is not None else EMPTY_REVISION

    @staticmethod
    def _revision(base: UUID, assignments) -> UUID:
        # Membership deletion can remove an assignment independently of a
        # category write. Bind the opaque layout revision to the authorized
        # membership snapshot so a stale device must reload after that change.
        if not assignments:
            return base
        return uuid5(base, ";".join(f"{row.id}:{row.chat_id}:{row.category_id}" for row in assignments))

    async def _account(self, user_id: int, *, write: bool,
                       expected_revision: UUID | None = None) -> ChatCategoryLayout | None:
        # Use the existing user lock to serialize layout creation and mutation
        # without requiring a precreated row for accounts with no categories.
        # Never acquire a chat lock or update User profile/activity metadata.
        active = await self.db.scalar(select(User.id).where(
            User.id == user_id, User.is_active.is_(True), User.is_bot.is_(False),
        ).with_for_update(read=not write))
        if active is None:
            raise HTTPException(403, "Account is inactive")
        layout = await self.db.get(ChatCategoryLayout, user_id, populate_existing=True)
        if write:
            await self._check_revision(user_id, layout, expected_revision)
        return layout

    async def _check_revision(self, user_id: int, layout: ChatCategoryLayout | None,
                              expected_revision: UUID | None) -> None:
        current = self._revision(self._base_revision(layout), await self._assigned_rows(user_id))
        if current != expected_revision:
            raise HTTPException(409, "Chat category revision conflict")

    async def _categories(self, user_id: int) -> list[ChatCategory]:
        return list(await self.db.scalars(select(ChatCategory).where(
            ChatCategory.user_id == user_id,
        ).order_by(ChatCategory.position, ChatCategory.id)))

    async def _assigned_rows(self, user_id: int):
        return (await self.db.execute(select(ChatMember.id, ChatMember.chat_id, ChatMember.category_id).where(
            ChatMember.user_id == user_id, ChatMember.category_id.is_not(None),
        ).order_by(ChatMember.chat_id))).all()

    async def _snapshot(self, user_id: int, base_revision: UUID) -> dict:
        categories = await self._categories(user_id)
        rows = await self._assigned_rows(user_id)
        return {
            "revision": self._revision(base_revision, rows),
            "categories": [{"id": cat.id, "name": cat.name, "position": cat.position} for cat in categories],
            "assignments": [{"chat_id": row.chat_id, "category_id": row.category_id} for row in rows],
        }

    async def get(self, user_id: int) -> dict:
        layout = await self._account(user_id, write=False)
        snapshot = await self._snapshot(user_id, self._base_revision(layout))
        await self.db.rollback()  # release read lock before returning
        return snapshot

    async def _finish(self, user_id: int, layout: ChatCategoryLayout | None, *, changed: bool) -> dict:
        revision = self._base_revision(layout)
        if changed:
            revision = uuid4()
            if layout is None:
                self.db.add(ChatCategoryLayout(user_id=user_id, revision=revision))
            else:
                layout.revision = revision
            await self.db.flush()
        snapshot = await self._snapshot(user_id, revision)
        await self.db.commit()
        if changed:
            # Never include category names/assignment data in chat-member events.
            await publish(user_id, {"type": "chat_categories_updated", "user_id": user_id})
        return snapshot

    @staticmethod
    def _find(categories: list[ChatCategory], category_id: int) -> ChatCategory:
        category = next((cat for cat in categories if cat.id == category_id), None)
        if category is None:
            raise HTTPException(404, "Chat category not found")
        return category

    @staticmethod
    def _name(categories: list[ChatCategory], name: str, *, exclude_id: int | None = None) -> tuple[str, str]:
        try:
            name = normalize_category_name(name)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        name_key = category_name_key(name)
        if any(cat.name_key == name_key and cat.id != exclude_id for cat in categories):
            raise HTTPException(409, "Chat category name already exists")
        return name, name_key

    async def create(self, user_id: int, name: str, expected_revision: UUID) -> dict:
        layout = await self._account(user_id, write=True, expected_revision=expected_revision)
        categories = await self._categories(user_id)
        if len(categories) >= MAX_CATEGORIES:
            raise HTTPException(409, "Chat category limit reached")
        name, name_key = self._name(categories, name)
        self.db.add(ChatCategory(user_id=user_id, name=name, name_key=name_key, position=len(categories)))
        return await self._finish(user_id, layout, changed=True)

    async def rename(self, user_id: int, category_id: int, name: str, expected_revision: UUID) -> dict:
        layout = await self._account(user_id, write=True, expected_revision=expected_revision)
        categories = await self._categories(user_id)
        category = self._find(categories, category_id)
        name, name_key = self._name(categories, name, exclude_id=category.id)
        changed = category.name != name
        if changed:
            category.name, category.name_key = name, name_key
        return await self._finish(user_id, layout, changed=changed)

    async def reorder(self, user_id: int, category_ids: list[int], expected_revision: UUID) -> dict:
        layout = await self._account(user_id, write=True, expected_revision=expected_revision)
        categories = await self._categories(user_id)
        by_id = {cat.id: cat for cat in categories}
        if len(category_ids) != len(by_id) or set(category_ids) != set(by_id):
            raise HTTPException(422, "Order must include every current category exactly once")
        changed = False
        for position, category_id in enumerate(category_ids):
            category = by_id[category_id]
            if category.position != position:
                category.position = position
                changed = True
        return await self._finish(user_id, layout, changed=changed)

    async def assign(self, user_id: int, chat_id: int, category_id: int | None,
                     expected_revision: UUID) -> dict:
        layout = await self._account(user_id, write=True, expected_revision=expected_revision)
        if category_id is not None:
            self._find(await self._categories(user_id), category_id)
        # Match the exact authenticated member. Concurrent membership removal
        # either finishes first (404) or removes this assignment with the row.
        member = await self.db.scalar(select(ChatMember).where(
            ChatMember.user_id == user_id, ChatMember.chat_id == chat_id,
        ).with_for_update().execution_options(populate_existing=True))
        if member is None:
            raise HTTPException(404, "Chat not found")
        # A different chat administrator can remove/rejoin a member without
        # holding this account's layout lock. Recheck once the target member
        # row is locked, before applying a move from a potentially stale UI.
        await self._check_revision(user_id, layout, expected_revision)
        changed = member.category_id != category_id
        if changed:
            member.category_id = category_id
        return await self._finish(user_id, layout, changed=changed)

    async def delete(self, user_id: int, category_id: int, expected_revision: UUID) -> dict:
        layout = await self._account(user_id, write=True, expected_revision=expected_revision)
        categories = await self._categories(user_id)
        category = self._find(categories, category_id)
        # The composite foreign key fails closed on cross-owner assignments.
        # Clear only the preference, never membership, history, or visibility.
        await self.db.execute(update(ChatMember).where(
            ChatMember.user_id == user_id, ChatMember.category_id == category_id,
        ).values(category_id=None))
        await self.db.delete(category)
        for position, remaining in enumerate(cat for cat in categories if cat.id != category_id):
            remaining.position = position
        return await self._finish(user_id, layout, changed=True)
