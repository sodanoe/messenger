"""Stage a typed event on the caller's transaction; never commit independently."""
from datetime import timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import AsyncSessionLocal
from app.models.admin_audit import AdminAudit, AuditAction
from app.schemas.common import ApiResponse, IsoDateTime


class AuditEntry(ApiResponse):
    id: int
    actor_id: int
    action: AuditAction
    target_id: int
    created_at: IsoDateTime
    bot_id: int | None
    ttl_hours: int | None
    deleted_count: int | None
    max_upload_mb: int | None


class AuditPage(ApiResponse):
    entries: list[AuditEntry]
    next_cursor: int | None


def audit(db: AsyncSession, actor_id: int, action: AuditAction, target_id: int, *,
          bot_id: int | None = None, ttl_hours: int | None = None,
          deleted_count: int | None = None, max_upload_mb: int | None = None) -> None:
    db.add(AdminAudit(actor_id=actor_id, action=action, target_id=target_id, bot_id=bot_id,
                      ttl_hours=ttl_hours, deleted_count=deleted_count, max_upload_mb=max_upload_mb))


async def audit_durable(actor_id: int, action: AuditAction, target_id: int) -> int:
    """Record an independent intent/outcome around non-transactional filesystem changes.

    Never pass file names, ticket hashes or credentials. An intent without a
    result explicitly means the outcome is unconfirmed, not successful.
    """
    async with AsyncSessionLocal() as db:
        row = AdminAudit(actor_id=actor_id, action=action, target_id=target_id)
        db.add(row)
        await db.flush()
        audit_id = row.id
        await db.commit()
        return audit_id


async def audit_page(db: AsyncSession, cursor: int | None, limit: int) -> AuditPage:
    query = select(AdminAudit).order_by(AdminAudit.id.desc()).limit(limit + 1)
    if cursor is not None:
        query = query.where(AdminAudit.id < cursor)
    rows = (await db.scalars(query)).all()
    entries = [AuditEntry(
        id=row.id, actor_id=row.actor_id, action=row.action, target_id=row.target_id,
        created_at=row.created_at.astimezone(timezone.utc), bot_id=row.bot_id,
        ttl_hours=row.ttl_hours, deleted_count=row.deleted_count, max_upload_mb=row.max_upload_mb,
    ) for row in rows[:limit]]
    return AuditPage(entries=entries, next_cursor=entries[-1].id if len(rows) > limit else None)
