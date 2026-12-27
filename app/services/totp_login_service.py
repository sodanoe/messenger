"""Durable password-verified TOTP login. No public enrollment in this phase."""
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import re
import secrets

import pyotp
from cryptography.exceptions import InvalidTag
from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.jwt import create_access_token, create_refresh_token, decode_refresh_token
from app.core.rate_limit import rate_limit
from app.core.server_roles import is_primary_admin
from app.crypto.totp import backup_digest, decrypt_seed
from app.models.totp import TotpAudit, TotpBackupCode, TotpCredential, TotpLoginTicket, TotpPending
from app.models.user import User
from app.schemas.totp import TotpChallenge, TotpRecoveryChallenge
from app.services.password_recovery_store import password_fingerprint
from app.services.session_store import SessionStore, version_key
from app.ws.pubsub import publish

LOGIN_TTL = 300
MAX_ATTEMPTS = 5
INVALID = "Invalid or expired second factor"
UNAVAILABLE = "Second factor is temporarily unavailable"
_TICKET = re.compile(r"[A-Za-z0-9_-]{43}")
_OTP = re.compile(r"[0-9]{6}")


def now() -> datetime:
    return datetime.now(timezone.utc)


def ticket_digest(ticket: str) -> str | None:
    if not _TICKET.fullmatch(ticket):
        return None
    return hashlib.sha256(ticket.encode("ascii")).hexdigest()


def role_of(user: User) -> str:
    return "owner" if is_primary_admin(user) else "admin" if user.is_admin else "member"


def match_step(seed: str, code: str, at: datetime, last_step: int) -> int | None:
    """Return the one unambiguous counter strictly after the last accepted step."""
    if not _OTP.fullmatch(code):
        return None
    otp = pyotp.TOTP(seed, digits=6, digest=hashlib.sha1, interval=30)
    step = otp.timecode(at)
    # Verify all candidates; on the rare collision between adjacent periods,
    # insist on a fresh code rather than selecting a later replayable counter.
    matches = [
        step + offset for offset in (-1, 0, 1)
        if step + offset >= 0 and hmac.compare_digest(code, otp.at(at, counter_offset=offset))
    ]
    if len(matches) != 1 or matches[0] <= last_step:
        return None
    return matches[0]


def valid_state(ticket: TotpLoginTicket, credential: TotpCredential, user: User, digest: str,
                audience: str, generation: str, state: str, at: datetime) -> bool:
    return bool(
        user.is_active and not user.is_bot and ticket.user_id == user.id
        and credential.user_id == user.id and hmac.compare_digest(ticket.digest, digest)
        and ticket.credential_id == credential.credential_id and ticket.revision == credential.revision
        and ticket.auth_epoch == user.auth_epoch and ticket.role == role_of(user)
        and hmac.compare_digest(ticket.password_fingerprint, password_fingerprint(user.password_hash))
        and ticket.session_generation == generation and ticket.audience == audience
        and ticket.state == state and ticket.expires_at > at and ticket.failed_attempts < MAX_ATTEMPTS
    )


class TotpLoginService:
    def __init__(self, db: AsyncSession, redis) -> None:
        self.db = db
        self.redis = redis
        self.sessions = SessionStore(redis)

    async def generation(self, uid: int) -> str:
        value = await self.redis.get(version_key(uid))
        return value or "1"

    async def start(self, user: User, credential: TotpCredential, audience: str) -> TotpChallenge:
        """Caller holds a shared User lock after password verification."""
        # If ciphertext/key is corrupt, never treat a present factor as absent.
        try:
            decrypt_seed(user.id, credential.credential_id, credential.ciphertext)
        except (InvalidTag, ValueError, UnicodeError):
            raise HTTPException(503, UNAVAILABLE) from None
        raw = secrets.token_urlsafe(32)
        values = {
            "user_id": user.id, "digest": ticket_digest(raw),
            "credential_id": credential.credential_id, "revision": credential.revision,
            "password_fingerprint": password_fingerprint(user.password_hash),
            "auth_epoch": user.auth_epoch, "role": role_of(user), "audience": audience,
            "session_generation": await self.generation(user.id),
            "expires_at": now() + timedelta(seconds=LOGIN_TTL), "failed_attempts": 0,
            "state": "pending", "issued_sid": None,
        }
        stmt = insert(TotpLoginTicket).values(**values).on_conflict_do_update(
            index_elements=[TotpLoginTicket.user_id], set_={k: v for k, v in values.items() if k != "user_id"},
        )
        await self.db.execute(stmt)
        await self.db.commit()
        return TotpChallenge(login_ticket=raw, expires_in=LOGIN_TTL)

    async def _locked(self, digest: str, audience: str):
        # Resolve ID only, then acquire User -> ticket. Never lock the ticket
        # first: credential changes already lock User and may delete tickets.
        uid = await self.db.scalar(select(TotpLoginTicket.user_id).where(
            TotpLoginTicket.digest == digest, TotpLoginTicket.audience == audience,
            TotpLoginTicket.expires_at > now(),
        ))
        if uid is None:
            raise HTTPException(401, INVALID)
        user = await self.db.scalar(select(User).where(User.id == uid).with_for_update().execution_options(populate_existing=True))
        ticket = await self.db.scalar(select(TotpLoginTicket).where(
            TotpLoginTicket.user_id == uid,
        ).with_for_update().execution_options(populate_existing=True))
        credential = await self.db.scalar(select(TotpCredential).where(TotpCredential.user_id == uid).execution_options(populate_existing=True))
        if not user or not ticket or not credential:
            raise HTTPException(401, INVALID)
        return user, ticket, credential

    async def _limits(self, uid: int, ip: str) -> None:
        await rate_limit(self.redis, f"totp:attempt:pair:{ip}:{uid}", 5, seconds=300)
        await rate_limit(self.redis, f"totp:attempt:account:{uid}", 10, seconds=900)

    async def _verify_factor(self, user: User, credential: TotpCredential, method: str, code: str) -> bool:
        try:
            # Even backup factor cannot bypass a corrupt/unavailable master key.
            seed = decrypt_seed(user.id, credential.credential_id, credential.ciphertext)
            if method == "totp":
                matched = match_step(seed, code, now(), credential.last_step)
                if matched is None:
                    return False
                credential.last_step = matched
                return True
            if method != "backup":
                return False
            digest = backup_digest(user.id, credential.credential_id, code)
        except (InvalidTag, ValueError, UnicodeError):
            raise HTTPException(503, UNAVAILABLE) from None
        if digest is None:
            return False
        # The final backup code is reserved for recovery-only; never authenticate an ordinary session with it.
        from app.services.totp_management_service import backup_count
        if await backup_count(self.db, credential.credential_id) <= 1:
            return False
        consumed = await self.db.scalar(delete(TotpBackupCode).where(
            TotpBackupCode.credential_id == credential.credential_id, TotpBackupCode.digest == digest,
        ).returning(TotpBackupCode.digest))
        if consumed is not None:
            self.db.add(TotpAudit(user_id=user.id, action="backup_used"))
        return consumed is not None

    async def complete(self, raw: str, method: str, code: str, ip: str, audience: str,
                       agent: str | None, *, prelimited: bool = False) -> tuple[str, str] | TotpRecoveryChallenge:
        if not prelimited:
            await rate_limit(self.redis, f"totp:attempt:ip:{ip}", 60)
        digest = ticket_digest(raw)
        if digest is None:
            raise HTTPException(401, INVALID)
        user, ticket, credential = await self._locked(digest, audience)
        if not valid_state(ticket, credential, user, digest, audience, await self.generation(user.id), "pending", now()):
            raise HTTPException(401, INVALID)
        await self._limits(user.id, ip)
        if ticket.expires_at <= now():
            raise HTTPException(401, INVALID)
        if method == "backup":
            from app.services.totp_management_service import TotpManagementService, is_last_backup
            last = await is_last_backup(self.db, user, credential, code)
            if last is not None:
                return await TotpManagementService(self.db, self.redis).prepare_recovery(user, credential, ticket, last)
        if not await self._verify_factor(user, credential, method, code):
            ticket.failed_attempts += 1
            if ticket.failed_attempts >= MAX_ATTEMPTS:
                ticket.state = "cancelled"
            # Persist failed attempts on rejection; raising before committing would
            # roll back the durable budget and allow unlimited ticket guesses.
            await self.db.commit()
            raise HTTPException(401, INVALID)
        ticket.state = "verified"
        # Durable consumption BEFORE generating any access/refresh tokens.
        # A failed subsequent issuance burns this proof; no fallback session.
        await self.db.commit()
        if method == "backup":
            await publish(user.id, {"type": "totp_security_updated", "user_id": user.id})
        return await self._issue_verified(digest, audience, agent)

    async def _issue_verified(self, digest: str, audience: str, agent: str | None) -> tuple[str, str]:
        user, ticket, credential = await self._locked(digest, audience)
        generation = await self.generation(user.id)
        if not valid_state(ticket, credential, user, digest, audience, generation, "verified", now()):
            raise HTTPException(401, INVALID)
        uid = user.id
        refresh = create_refresh_token(uid, user.factor_session_epoch)
        _, sid = decode_refresh_token(refresh)
        access = create_access_token(uid, sid, user.factor_session_epoch)
        try:
            if not await self.sessions.issue(uid, sid, agent, expected_generation=generation):
                raise HTTPException(401, INVALID)
            ticket.state = "issued"
            ticket.issued_sid = sid
            await self.db.commit()
        except BaseException:
            # A network/commit error may have occurred after Redis wrote the
            # SID. Revoke that exact orphan when possible; credentials were
            # never returned to the caller. Do not mask the original failure.
            try:
                await self.sessions.revoke_one(uid, sid)
            except Exception:
                pass
            raise
        return access, refresh

    @staticmethod
    def _parent_recovery_predicate(digest, audience):
        return (
            TotpPending.purpose == "recovery",
            TotpPending.parent_login_digest == digest,
            TotpPending.audience == audience,
            TotpPending.expires_at > now(),
        )

    async def _cancel_parent_recovery(self, digest, audience, uid=None):
        if uid is None:
            # The login ticket may have expired or been replaced, while its
            # exact recovery proof has a longer lifetime. Lock User first.
            uid = await self.db.scalar(select(TotpPending.user_id).where(
                *self._parent_recovery_predicate(digest, audience),
            ))
            if uid is None:
                return
            if await self.db.scalar(select(User.id).where(User.id == uid).with_for_update()) is None:
                return
        await self.db.execute(delete(TotpPending).where(
            TotpPending.user_id == uid, *self._parent_recovery_predicate(digest, audience),
        ))
        # Caller commits when already holding User and login ticket.
        return uid

    async def cancel(self, raw: str, ip: str, audience: str, *, prelimited: bool = False) -> None:
        if not prelimited:
            await rate_limit(self.redis, f"totp:cancel:ip:{ip}", 60)
        digest = ticket_digest(raw)
        if digest is None:
            return
        try:
            user, ticket, _ = await self._locked(digest, audience)
        except HTTPException as error:
            if error.status_code == 401:
                if await self._cancel_parent_recovery(digest, audience) is not None:
                    await self.db.commit()
                return
            raise
        if not hmac.compare_digest(ticket.digest, digest) or ticket.audience != audience or ticket.expires_at <= now():
            if await self._cancel_parent_recovery(digest, audience, user.id) is not None:
                await self.db.commit()
            return
        if ticket.state == "issued" and ticket.issued_sid:
            sid = ticket.issued_sid
            await self.sessions.revoke_one(user.id, sid)
            await publish(user.id, {"type": "revoke", "sid": sid})
        await self._cancel_parent_recovery(digest, audience, user.id)
        ticket.state = "cancelled"
        ticket.issued_sid = None
        await self.db.commit()
