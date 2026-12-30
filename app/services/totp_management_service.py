"""Authenticated TOTP management and scoped last-backup recovery.

All factor/proof mutations serialize on the User row, before any factor rows.
"""
import asyncio
from datetime import timedelta
import hmac
import secrets
from uuid import uuid4

import pyotp
from cryptography.exceptions import InvalidTag
from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert

from app.core.config import settings
from app.core.rate_limit import rate_limit
from app.crypto.totp import backup_digest, decrypt_seed, encrypt_seed
from app.models.totp import TotpAudit, TotpBackupCode, TotpCredential, TotpLoginTicket, TotpPending
from app.models.user import User
from app.schemas.totp import TotpRecoveryChallenge, TotpSetup, TotpStatus
from app.services.password_recovery_store import password_fingerprint
from app.services.session_store import SessionStore, version_key
from app.services.token_service import advance_account_session_epoch, session_active
from app.services.totp_login_service import (
    INVALID, MAX_ATTEMPTS, UNAVAILABLE, TotpLoginService, match_step, now, role_of, ticket_digest,
)
from app.ws.pubsub import publish

SETUP_TTL = 600
BACKUP_COUNT = 10


async def backup_count(db, credential_id: str) -> int:
    return int(await db.scalar(select(func.count()).select_from(TotpBackupCode).where(
        TotpBackupCode.credential_id == credential_id,
    )) or 0)


async def is_last_backup(db, user: User, credential: TotpCredential, code: str) -> str | None:
    try:
        # Keep key corruption fail-closed in the same manner as normal login.
        decrypt_seed(user.id, credential.credential_id, credential.ciphertext)
        digest = backup_digest(user.id, credential.credential_id, code)
    except (InvalidTag, ValueError, UnicodeError):
        raise HTTPException(503, UNAVAILABLE) from None
    if digest is None or await backup_count(db, credential.credential_id) != 1:
        return None
    found = await db.scalar(select(TotpBackupCode.digest).where(TotpBackupCode.credential_id == credential.credential_id))
    return digest if found and hmac.compare_digest(found, digest) else None


async def require_fresh_factor(db, redis, user: User, method: str | None, code: str | None, ip: str) -> bool:
    """Caller holds User lock and checked current password and live SID.
    Returns whether a factor was required. The caller commits consumption.
    """
    credential = await db.scalar(select(TotpCredential).where(TotpCredential.user_id == user.id))
    if credential is None:
        return False
    if method not in ("totp", "backup") or not code:
        raise HTTPException(403, "Fresh second factor required")
    login = TotpLoginService(db, redis)
    await login._limits(user.id, ip)
    if not await login._verify_factor(user, credential, method, code):
        raise HTTPException(401, INVALID)
    return True


def pending_matches(row: TotpPending, user: User, credential: TotpCredential | None,
                    digest: str, audience: str, generation: str, sid: str | None) -> bool:
    return bool(
        user.is_active and not user.is_bot and row.user_id == user.id and hmac.compare_digest(row.digest, digest)
        and row.sid == sid and row.audience == audience and row.expires_at > now() and row.failed_attempts < MAX_ATTEMPTS
        and row.auth_epoch == user.auth_epoch and row.role == role_of(user) and row.session_generation == generation
        and hmac.compare_digest(row.password_fingerprint, password_fingerprint(user.password_hash))
        and (row.old_id, row.old_revision) == (
            (credential.credential_id, credential.revision) if credential else (None, None)
        )
    )


class TotpManagementService:
    def __init__(self, db, redis):
        self.db = db
        self.redis = redis
        self.sessions = SessionStore(redis)

    async def generation(self, uid: int) -> str:
        return await self.redis.get(version_key(uid)) or "1"

    async def locked_user(self, uid: int):
        user = await self.db.scalar(select(User).where(User.id == uid).with_for_update().execution_options(populate_existing=True))
        if not user or not user.is_active or user.is_bot:
            raise HTTPException(401, INVALID)
        credential = await self.db.scalar(select(TotpCredential).where(TotpCredential.user_id == uid).execution_options(populate_existing=True))
        return user, credential

    async def status(self, user: User) -> TotpStatus:
        if not user.is_active or user.is_bot:
            raise HTTPException(403, INVALID)
        credential = await self.db.scalar(select(TotpCredential).where(TotpCredential.user_id == user.id))
        event = await self.db.scalar(select(TotpAudit).where(TotpAudit.user_id == user.id).order_by(TotpAudit.id.desc()).limit(1))
        count = await backup_count(self.db, credential.credential_id) if credential else 0
        return TotpStatus(
            enabled=credential is not None, enrollment_available=settings.TOTP_ENROLLMENT_ENABLED,
            backup_count=count, last_backup_recovery_only=count == 1,
            last_action=event.action if event else None,
            last_changed_at=event.created_at.isoformat() if event else None,
        )

    async def _authenticate(self, uid, sid, password, method, code, ip, factor_epoch=0):
        from app.services.auth_service import _verify_password

        await rate_limit(self.redis, f"totp:manage:{uid}", 5, seconds=900)
        user, credential = await self.locked_user(uid)
        if not await asyncio.to_thread(_verify_password, password, user.password_hash):
            raise HTTPException(400, "Incorrect current password")
        if user.factor_session_epoch != factor_epoch or not await session_active(self.redis, uid, sid):
            raise HTTPException(401, INVALID)
        generation = await self.generation(uid)
        await require_fresh_factor(self.db, self.redis, user, method, code, ip)
        return user, credential, generation

    async def prepare(self, uid, sid, password, method, code, purpose, audience, ip, factor_epoch=0) -> TotpSetup:
        user, credential, generation = await self._authenticate(uid, sid, password, method, code, ip, factor_epoch)
        if purpose == "enable":
            if credential or not settings.TOTP_ENROLLMENT_ENABLED:
                raise HTTPException(403, "TOTP enrollment is unavailable")
        elif purpose not in ("replace", "rotate") or not credential:
            raise HTTPException(409, "TOTP state changed")
        setup = await self._prepare_locked(user, credential, purpose, audience, generation, sid)
        await self.db.commit()
        return setup

    async def prepare_recovery(self, user, credential, ticket, digest) -> TotpRecoveryChallenge:
        """Called only on the locked password-verified login with the exact last backup."""
        setup = await self._prepare_locked(user, credential, "recovery", ticket.audience, ticket.session_generation, None, digest, parent_login_digest=ticket.digest)
        ticket.state = "cancelled"
        await self.db.commit()
        return TotpRecoveryChallenge(**setup.model_dump())

    async def _prepare_locked(self, user, credential, purpose, audience, generation, sid, recovery_digest=None, parent_login_digest=None):
        candidate = credential.credential_id if purpose == "rotate" else str(uuid4())
        seed = None if purpose == "rotate" else pyotp.random_base32()
        codes = ["msng_2fa_" + secrets.token_urlsafe(24) for _ in range(BACKUP_COUNT)]
        proof = secrets.token_urlsafe(32)
        values = dict(
            user_id=user.id, digest=ticket_digest(proof), purpose=purpose, sid=sid,
            old_id=credential.credential_id if credential else None, old_revision=credential.revision if credential else None,
            recovery_digest=recovery_digest, parent_login_digest=parent_login_digest, auth_epoch=user.auth_epoch, role=role_of(user),
            password_fingerprint=password_fingerprint(user.password_hash), session_generation=generation,
            audience=audience, candidate_id=candidate, ciphertext=encrypt_seed(user.id, candidate, seed) if seed else None,
            backup_digests=[backup_digest(user.id, candidate, code) for code in codes],
            expires_at=now() + timedelta(seconds=SETUP_TTL), failed_attempts=0,
        )
        stmt = insert(TotpPending).values(**values).on_conflict_do_update(
            index_elements=[TotpPending.user_id], set_={k: v for k, v in values.items() if k != "user_id"},
        )
        await self.db.execute(stmt)
        return TotpSetup(setup_ticket=proof, purpose=purpose, expires_in=SETUP_TTL, seed=seed, backup_codes=codes)

    async def _pending_locked(self, proof, audience, uid=None, sid=None, factor_epoch=0):
        digest = ticket_digest(proof)
        if digest is None:
            raise HTTPException(401, INVALID)
        pending_uid = await self.db.scalar(select(TotpPending.user_id).where(
            TotpPending.digest == digest, TotpPending.audience == audience, TotpPending.expires_at > now(),
        ))
        if pending_uid is None or (uid is not None and pending_uid != uid):
            raise HTTPException(401, INVALID)
        user, credential = await self.locked_user(pending_uid)
        row = await self.db.scalar(select(TotpPending).where(TotpPending.user_id == user.id).with_for_update().execution_options(populate_existing=True))
        gen = await self.generation(user.id)
        if (row is None or not pending_matches(row, user, credential, digest, audience, gen, sid)
                or (uid is None) != (row.purpose == "recovery")):
            raise HTTPException(401, INVALID)
        if sid and (user.factor_session_epoch != factor_epoch or not await session_active(self.redis, user.id, sid)):
            raise HTTPException(401, INVALID)
        return user, credential, row, gen

    async def cancel(self, proof, audience, *, uid=None, sid=None, factor_epoch=0):
        digest = ticket_digest(proof)
        if digest is None:
            return
        try:
            user, _, row, _ = await self._pending_locked(proof, audience, uid, sid, factor_epoch)
        except HTTPException as error:
            if error.status_code == 401:
                return
            raise
        # The User and exact pending row remain locked until commit.
        await self.db.execute(delete(TotpPending).where(
            TotpPending.user_id == user.id, TotpPending.digest == digest,
            TotpPending.audience == audience, TotpPending.purpose == row.purpose,
        ))
        await self.db.commit()

    async def confirm(self, proof, code, audience, ip, *, uid=None, sid=None, action="replace", prelimited=False, factor_epoch=0):
        if not prelimited:
            await rate_limit(self.redis, f"totp:confirm:ip:{ip}", 60)
        user, credential, row, generation = await self._pending_locked(proof, audience, uid, sid, factor_epoch)
        if row.purpose == "enable" and not settings.TOTP_ENROLLMENT_ENABLED:
            raise HTTPException(403, "TOTP enrollment is unavailable")
        if action == "disable" and row.purpose != "recovery":
            raise HTTPException(400, INVALID)
        if row.purpose == "recovery":
            if credential is None or await backup_count(self.db, credential.credential_id) != 1:
                raise HTTPException(401, INVALID)
            found = await self.db.scalar(select(TotpBackupCode.digest).where(TotpBackupCode.credential_id == credential.credential_id))
            if not found or not hmac.compare_digest(found, row.recovery_digest):
                raise HTTPException(401, INVALID)
        step = None
        if row.purpose != "rotate" and action != "disable":
            await TotpLoginService(self.db, self.redis)._limits(user.id, ip)
            try:
                seed = decrypt_seed(user.id, row.candidate_id, row.ciphertext)
                step = match_step(seed, code or "", now(), -1)
            except (InvalidTag, ValueError, UnicodeError):
                raise HTTPException(503, UNAVAILABLE) from None
            if step is None:
                row.failed_attempts += 1
                await self.db.commit()
                raise HTTPException(401, INVALID)
        if row.expires_at <= now():
            raise HTTPException(401, INVALID)

        if row.purpose == "rotate":
            await self.db.execute(delete(TotpBackupCode).where(TotpBackupCode.credential_id == credential.credential_id))
            credential.revision = str(uuid4())
            event = "backup_rotated"
        else:
            if credential:
                # FK cascade consumes old backup digest (including final
                # recovery code) and invalidates login tickets atomically.
                await self.db.delete(credential)
                await self.db.flush()
            if action != "disable":
                self.db.add(TotpCredential(
                    user_id=user.id, credential_id=row.candidate_id, revision=str(uuid4()),
                    ciphertext=row.ciphertext, last_step=step,
                ))
                await self.db.flush()
            event = ("recovery_disabled" if action == "disable" else "recovery_replaced") if row.purpose == "recovery" else (
                "enabled" if row.purpose == "enable" else "replaced"
            )
        if action != "disable":
            self.db.add_all([TotpBackupCode(credential_id=row.candidate_id, digest=d) for d in row.backup_digests])
        await self._commit_change(user, row, generation, sid, event)

    async def disable(self, uid, sid, password, method, code, audience, ip, factor_epoch=0):
        user, credential, generation = await self._authenticate(uid, sid, password, method, code, ip, factor_epoch)
        if credential is None:
            raise HTTPException(409, "TOTP state changed")
        await self.db.delete(credential)
        await self._commit_change(user, None, generation, sid, "disabled")

    async def _commit_change(self, user, row, generation, sid, event):
        uid = user.id
        advance_account_session_epoch(user)
        await self.db.execute(delete(TotpLoginTicket).where(TotpLoginTicket.user_id == uid))
        await self.db.execute(delete(TotpPending).where(TotpPending.user_id == uid))
        self.db.add(TotpAudit(user_id=uid, action=event))
        await self.db.flush()
        # Conditional session revocation MUST precede commit. If logout or
        # revoke raced, no changes commit. Redis failure never disables MFA.
        if not await self.sessions.revoke_all_if_current(uid, generation, sid):
            raise HTTPException(401, INVALID)
        await self.db.commit()
        await publish(uid, {"type": "totp_security_updated", "user_id": uid})
        await publish(uid, {"type": "revoke"})
