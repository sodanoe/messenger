"""One-use finite invitations; redemption and revocation serialize on the same row."""
from datetime import datetime, timedelta, timezone
import secrets
import logging
import string

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.invite_code import InviteCode
from app.repositories.invite_repo import InviteRepository
from app.schemas.invites import DEFAULT_INVITE_HOURS, InviteCleanupFilter, InviteStatus
from app.services.admin_audit import audit

logger = logging.getLogger(__name__)


def invite_status(invite: InviteCode, now: datetime) -> InviteStatus:
    if invite.used_at is not None or invite.used_by is not None:
        return "used"
    if invite.revoked_at is not None:
        return "revoked"
    if invite.expires_at is not None and invite.expires_at <= now:
        return "expired"
    return "active"


class InviteService:
    def __init__(self,db: AsyncSession):
        self.db = db
        self.repo = InviteRepository(db)

    @staticmethod
    def serialize(invite, creator, used_by, now):
        state = invite_status(invite,now)
        return {
            "id":invite.id, "code":invite.code if state == "active" else None, "status":state,
            "created_by":invite.created_by, "created_by_username":creator, "created_at":invite.created_at,
            "expires_at":invite.expires_at, "used_by":invite.used_by, "used_by_username":used_by,
            "used_at":invite.used_at,"revoked_at":invite.revoked_at,
        }

    async def create(self,admin_id: int,ttl_hours: int = DEFAULT_INVITE_HOURS) -> InviteCode:
        expires = datetime.now(timezone.utc) + timedelta(hours=ttl_hours)
        alphabet = string.ascii_letters + string.digits
        # 16 cryptographically random alphanumeric characters (~95 bits).
        for _ in range(3):
            code = "".join(secrets.choice(alphabet) for _ in range(16))
            try:
                async with self.db.begin_nested():
                    invite = await self.repo.create(code,admin_id,expires)
            except IntegrityError:
                continue
            audit(self.db, admin_id, "invite.create", invite.id, ttl_hours=ttl_hours)
            await self.db.commit()
            return invite
        raise HTTPException(503,"Could not create invite")

    async def list(self,filter_by: str,cursor: int | None,limit: int) -> dict:
        now = datetime.now(timezone.utc)
        rows = await self.repo.list(filter_by,cursor,limit+1,now)
        return {
            "invites":[self.serialize(row[0],row[1],row[2],now) for row in rows[:limit]],
            "next_cursor":rows[limit-1][0].id if len(rows)>limit else None,
        }

    async def revoke(self,invite_id: int,actor_id: int) -> dict:
        invite = await self.repo.get_for_update(invite_id)
        if invite is None:
            raise HTTPException(404,"Invite not found")
        now = datetime.now(timezone.utc)
        if invite_status(invite,now) == "active":
            invite.revoked_at = now
            audit(self.db, actor_id, "invite.revoke", invite_id)
            await self.db.commit()
        return {"id":invite.id,"status":invite_status(invite,now),"revoked_at":invite.revoked_at}

    async def delete(self, invite_id: int, actor_id: int) -> None:
        # Same row lock as redemption: active codes cannot disappear mid-use.
        invite = await self.repo.get_for_update(invite_id)
        if invite is None:
            raise HTTPException(404, "Invite not found")
        if invite_status(invite, datetime.now(timezone.utc)) == "active":
            raise HTTPException(409, "Revoke an active invite before deleting it")
        await self.db.delete(invite)
        audit(self.db, actor_id, "invite.delete", invite_id)
        await self.db.commit()
        logger.info("Invitation deleted actor_id=%d invite_id=%d", actor_id, invite_id)

    async def cleanup(self, filter_by: InviteCleanupFilter, actor_id: int) -> dict:
        deleted = await self.repo.delete_inactive(filter_by, datetime.now(timezone.utc))
        if deleted:
            audit(self.db, actor_id, "invite.cleanup", 0, deleted_count=deleted)
        await self.db.commit()
        logger.info("Invitations cleaned actor_id=%d filter=%s deleted=%d", actor_id, filter_by, deleted)
        return {"deleted": deleted}
