"""Recovery-code persistence; mutators require the exclusive user row lock."""
from datetime import datetime

from sqlalchemy import delete, func, select

from app.models.recovery_code import RecoveryCode


class RecoveryCodeRepository:
    def __init__(self, db):
        self.db = db

    async def status(self, user_id: int, now: datetime) -> dict:
        count, expiry = (await self.db.execute(
            select(func.count(), func.min(RecoveryCode.expires_at)).where(
                RecoveryCode.user_id == user_id, RecoveryCode.expires_at > now,
            )
        )).one()
        return {"count": count, "expires_at": expiry}

    async def contains(self, user_id: int, digest: str, now: datetime) -> bool:
        return bool(await self.db.scalar(select(RecoveryCode.digest).where(
            RecoveryCode.user_id == user_id, RecoveryCode.digest == digest,
            RecoveryCode.expires_at > now,
        )))

    async def clear(self, user_id: int) -> None:
        await self.db.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user_id))

    async def replace(self, user_id: int, digests: list[str], expiry: datetime) -> None:
        await self.clear(user_id)
        self.db.add_all([RecoveryCode(user_id=user_id, digest=digest, expires_at=expiry) for digest in digests])
