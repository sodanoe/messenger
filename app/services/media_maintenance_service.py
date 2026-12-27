"""Primary-admin, confirmed, bounded filesystem maintenance.

Tickets contain server-selected paths, tied to the caller's current session,
and are consumed atomically with the session-generation check. All filesystem
changes happen under the same advisory lock as uploads and cleanup.
"""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from functools import partial
import hashlib
import json
import logging
from pathlib import Path
import secrets

from fastapi import HTTPException
from redis.exceptions import RedisError
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.core.rate_limit import rate_limit
from app.core.server_roles import is_primary_admin
from app.models.user import User
from app.models.admin_audit import AuditAction
from app.services.admin_audit import audit_durable
from app.repositories.media_reference_repo import MediaReferenceRepository
from app.schemas.storage import MediaMaintenanceAction
from app.services.auth_service import _verify_password
from app.services.totp_management_service import require_fresh_factor
from app.services.token_service import session_active
from app.services.media_diagnostics_service import SCAN_EXECUTOR
from app.services.media_orphan_scan import discover
from app.services.media_quarantine import (
    ACTION_LIMIT, apply_batch, deserialize_candidate, preview_batch, serialize_candidate,
)
from app.services.session_store import refresh_key, version_key


logger = logging.getLogger(__name__)
AUDIT_ACTIONS: dict[MediaMaintenanceAction, tuple[AuditAction, AuditAction]] = {
    "quarantine": ("media.quarantine.request", "media.quarantine.result"),
    "restore": ("media.restore.request", "media.restore.result"),
    "purge": ("media.purge.request", "media.purge.result"),
}
TICKET_TTL = 300
PASSWORD_EXECUTOR = ThreadPoolExecutor(max_workers=1)
UNAVAILABLE = "Media maintenance unavailable"
INVALID_TICKET = "Invalid or expired media maintenance preview"
CONSUME = """
local current = redis.call('GET', KEYS[1])
if not current or current ~= ARGV[1] then return 0 end
local generation = redis.call('GET', KEYS[3]) or '1'
if redis.call('GET', KEYS[2]) ~= generation then return -1 end
redis.call('DEL', KEYS[1])
return 1
"""


def ticket_key(token: str) -> str:
    digest = hashlib.sha256(token.encode("ascii")).hexdigest()
    return f"admin:media-maintenance:ticket:{digest}"


async def wait_for_filesystem(future):
    # Request cancellation cannot release the database's advisory lock while
    # a worker still changes files. Repeated cancellations must wait as well.
    try:
        return await asyncio.shield(future)
    except asyncio.CancelledError:
        while not future.done():
            try:
                await asyncio.shield(future)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        if future.done() and not future.cancelled():
            future.exception()
        raise


class MediaMaintenanceService:
    def __init__(self, db, redis):
        self.db = db
        self.redis = redis

    async def preview(self, user_id: int, sid: str, action: MediaMaintenanceAction) -> dict:
        try:
            await rate_limit(self.redis, f"admin:media-maintenance:preview:{user_id}", 4)
            await rate_limit(self.redis, "admin:storage:diagnostic:all", 6)
            scope = "normal" if action == "quarantine" else "quarantine"
            scan = await asyncio.wait_for(asyncio.get_running_loop().run_in_executor(
                SCAN_EXECUTOR, partial(discover, Path(settings.MEDIA_DIR), scope=scope),
            ), timeout=3.0)
            async with asyncio.timeout(5):
                await self.db.execute(text("SET LOCAL statement_timeout = '2500ms'"))
                known = await MediaReferenceRepository(self.db).known_basenames(
                    {item.relative.name for item in scan.candidates}
                )
            entries, truncated = preview_batch(scan, known, action)
        except (OSError, RuntimeError, ValueError, TimeoutError, SQLAlchemyError, RedisError):
            raise HTTPException(503, UNAVAILABLE) from None
        finally:
            await self.db.rollback()
        result = {"action":action,"ticket":None,"expires_in":0,"count":len(entries),
                  "bytes":sum(item.size for item in entries),"partial":truncated}
        if not entries:
            return result
        token = secrets.token_urlsafe(32)
        payload = json.dumps({
            "user_id":user_id,"sid":sid,"action":action,"partial":truncated,
            "root":[scan.root_dev,scan.root_ino],
            "entries":[serialize_candidate(item) for item in entries],
        }, separators=(",",":"))
        try:
            if not await self.redis.set(ticket_key(token),payload,ex=TICKET_TTL,nx=True):
                raise HTTPException(503, UNAVAILABLE)
        except RedisError:
            raise HTTPException(503, UNAVAILABLE) from None
        return {**result,"ticket":token,"expires_in":TICKET_TTL}

    @staticmethod
    def _parse_ticket(raw, user_id, sid, action):
        try:
            if not isinstance(raw, str) or len(raw) > 256_000:
                raise ValueError("Invalid preview")
            data = json.loads(raw)
            if (data["user_id"] != user_id or data["sid"] != sid or data["action"] != action
                    or type(data["partial"]) is not bool
                    or not isinstance(data["entries"],list) or not 1 <= len(data["entries"]) <= ACTION_LIMIT
                    or not isinstance(data["root"],list) or len(data["root"]) != 2
                    or any(type(v) is not int or v < 0 for v in data["root"])):
                raise ValueError("Invalid preview")
            entries = [deserialize_candidate(row) for row in data["entries"]]
            if len({item.relative for item in entries}) != len(entries):
                raise ValueError("Duplicate preview entry")
            return data, entries
        except (KeyError, TypeError, ValueError):
            raise HTTPException(410, INVALID_TICKET) from None

    async def execute(self, user_id: int, sid: str, action: MediaMaintenanceAction, token: str,
                      password: str, *, method: str | None = None, code: str | None = None, ip: str = "unknown", factor_epoch: int = 0) -> dict:
        started = False
        key = ticket_key(token)
        operation_id = key[-64:][:12]
        try:
            await rate_limit(self.redis, f"admin:media-maintenance:execute:{user_id}", 5, seconds=300)
            raw = await self.redis.get(key)
            data, entries = self._parse_ticket(raw,user_id,sid,action)

            # Bcrypt is intentionally outside the global upload lock.
            password_hash = await self.db.scalar(select(User.password_hash).where(
                User.id==user_id,User.is_active.is_(True),User.is_bot.is_(False)
            ))
            await self.db.rollback()
            if password_hash is None or not await asyncio.wait_for(
                asyncio.get_running_loop().run_in_executor(PASSWORD_EXECUTOR,_verify_password,password,password_hash),
                timeout=3.0,
            ):
                raise HTTPException(400,"Incorrect current password")

            # Durable factor consumption must happen before any filesystem
            # mutation, without committing away the later storage lock.
            owner = await self.db.scalar(select(User).where(User.id == user_id)
                .with_for_update().execution_options(populate_existing=True))
            if (owner is None or not owner.is_active or owner.is_bot or not is_primary_admin(owner)
                    or owner.password_hash != password_hash):
                raise HTTPException(403,"Primary administrator reauthentication required")
            if owner.factor_session_epoch != factor_epoch or not await session_active(self.redis, user_id, sid):
                raise HTTPException(401,"Invalid token")
            await require_fresh_factor(self.db, self.redis, owner, method, code, ip)
            auth_epoch = owner.auth_epoch
            await self.db.commit()

            async with asyncio.timeout(5):
                await self.db.execute(text("SET LOCAL statement_timeout = '2500ms'"))
                locked = await self.db.scalar(select(func.pg_try_advisory_xact_lock(0x4D534743)))
                if not locked:
                    raise HTTPException(409,"Media storage is busy; try again")
                owner = await self.db.scalar(select(User).where(User.id==user_id)
                    .with_for_update(read=True).execution_options(populate_existing=True))
                if (owner is None or not owner.is_active or owner.is_bot or not is_primary_admin(owner)
                        or owner.password_hash != password_hash or owner.auth_epoch != auth_epoch
                        or owner.factor_session_epoch != factor_epoch):
                    raise HTTPException(403,"Primary administrator reauthentication required")
                # Query the same conservative reference set as the CLI,
                # while holding the upload/cleanup lock, before any changes.
                known = await MediaReferenceRepository(self.db).known_basenames(
                    {item.relative.name for item in entries}
                )
                consumed = await self.redis.eval(CONSUME,3,key,refresh_key(user_id,sid),version_key(user_id),raw)
                if consumed == -1:
                    raise HTTPException(401,"Invalid token")
                if consumed != 1:
                    raise HTTPException(410, INVALID_TICKET)

            intent, outcome = AUDIT_ACTIONS[action]
            # Commit the redacted intent before any filesystem mutation. A
            # separate transaction keeps the storage lock held through both
            # the operation and its outcome. An absent outcome is uncertain.
            audit_id = await audit_durable(user_id, intent, 0)
            started = True
            future = asyncio.get_running_loop().run_in_executor(None, partial(
                apply_batch, Path(settings.MEDIA_DIR), entries, known, action,
                expected_root=tuple(data["root"]),
            ))
            result = await wait_for_filesystem(future)
            await audit_durable(user_id, outcome, audit_id)
            logger.info("Media maintenance admin_id=%s operation=%s action=%s result=%s",
                        user_id, operation_id, action, result)
            return {"action":action,"operation_id":operation_id,
                    "partial":data["partial"] or result["processed"] != len(entries),**result}
        except (OSError, RuntimeError, ValueError, TimeoutError, SQLAlchemyError, RedisError):
            if started:
                logger.warning("Media maintenance result uncertain admin_id=%s operation=%s action=%s",
                               user_id,operation_id,action)
                raise HTTPException(503,"Media maintenance outcome uncertain; run a new report") from None
            raise HTTPException(503, UNAVAILABLE) from None
        finally:
            # The worker is complete (including cancellation) before releasing
            # the storage lock. Rollback never claims to undo filesystem moves.
            await self.db.rollback()
