"""Ephemeral one-use recovery credentials; never stored in database backups."""
from dataclasses import dataclass
import hashlib
import json
import secrets

from app.services.session_store import refresh_key, version_key

RECOVERY_TTL = 15 * 60
_EPOCH_TTL = RECOVERY_TTL * 2
CODE_PREFIX = "msng_reset_"


def recovery_key(user_id: int) -> str:
    return f"password-reset:target:{user_id}"


def issuer_epoch_key(user_id: int) -> str:
    return f"password-reset:issuer-epoch:{user_id}"


def password_fingerprint(password_hash: str) -> str:
    # Bind an ephemeral reset to the credential state in PostgreSQL so a
    # rolled-back Redis AOF cannot replay a successfully consumed code.
    return hashlib.sha256(password_hash.encode()).hexdigest()


def recovery_digest(code: str) -> str:
    return hashlib.sha256(code.encode("ascii")).hexdigest()


@dataclass(frozen=True)
class RecoveryRecord:
    issuer_id: int
    issuer_epoch: str
    digest: str
    target_fingerprint: str
    issuer_fingerprint: str
    raw: str


_ISSUE_IF_CURRENT = """
local generation = redis.call('GET', KEYS[3]) or '1'
if redis.call('GET', KEYS[4]) ~= generation then return 0 end
local epoch = redis.call('GET', KEYS[2]) or ARGV[1]
local record = cjson.decode(ARGV[2])
record.issuer_epoch = epoch
redis.call('SET', KEYS[2], epoch, 'EX', ARGV[3])
redis.call('SET', KEYS[1], cjson.encode(record), 'EX', ARGV[4])
return 1
"""

_CONSUME = """
if redis.call('GET', KEYS[1]) ~= ARGV[1]
   or redis.call('GET', KEYS[2]) ~= ARGV[2] then
    return 0
end
redis.call('DEL', KEYS[1])
return 1
"""

_INVALIDATE = """
redis.call('DEL', KEYS[1])
redis.call('SET', KEYS[2], ARGV[1], 'EX', ARGV[2])
return 1
"""


class PasswordRecoveryStore:
    """Call mutating operations while holding the relevant user row locks."""

    def __init__(self, redis):
        self.redis = redis

    async def issue(self, target_id: int, issuer_id: int, target_fingerprint: str,
                    issuer_fingerprint: str, *, issuer_sid: str) -> str | None:
        # The operator may have logged out between password/MFA verification
        # and this action. Check the exact SID and issue atomically in Redis.
        # Keep the issuer epoch alive longer than any code under it.
        code = CODE_PREFIX + secrets.token_urlsafe(32)
        record = json.dumps(
            {"issuer_id": issuer_id, "digest": recovery_digest(code),
             "target_fingerprint": target_fingerprint, "issuer_fingerprint": issuer_fingerprint},
            separators=(",", ":"),
        )
        issued = await self.redis.eval(
            _ISSUE_IF_CURRENT, 4, recovery_key(target_id), issuer_epoch_key(issuer_id),
            version_key(issuer_id), refresh_key(issuer_id, issuer_sid),
            secrets.token_urlsafe(24), record, _EPOCH_TTL, RECOVERY_TTL,
        )
        return code if issued else None

    async def get(self, target_id: int) -> RecoveryRecord | None:
        raw = await self.redis.get(recovery_key(target_id))
        if not raw:
            return None
        try:
            value = json.loads(raw)
            issuer_id, epoch, digest = value["issuer_id"], value["issuer_epoch"], value["digest"]
            target_fp, issuer_fp = value["target_fingerprint"], value["issuer_fingerprint"]
            if type(issuer_id) is not int or issuer_id <= 0 or not isinstance(epoch, str) or not isinstance(digest, str):
                return None
            if any(not isinstance(item, str) or len(item) != 64 for item in (digest, target_fp, issuer_fp)) or not epoch or len(epoch) > 128:
                return None
            return RecoveryRecord(issuer_id, epoch, digest, target_fp, issuer_fp, raw)
        except (ValueError, KeyError, TypeError):
            return None

    async def current(self, record: RecoveryRecord) -> bool:
        return await self.redis.get(issuer_epoch_key(record.issuer_id)) == record.issuer_epoch

    async def consume(self, target_id: int, record: RecoveryRecord) -> bool:
        return bool(await self.redis.eval(
            _CONSUME, 2, recovery_key(target_id), issuer_epoch_key(record.issuer_id),
            record.raw, record.issuer_epoch,
        ))

    async def cancel_target(self, user_id: int) -> bool:
        return bool(await self.redis.delete(recovery_key(user_id)))

    async def invalidate(self, user_id: int) -> None:
        # Invalidate both recovery for this account and codes it issued.
        await self.redis.eval(
            _INVALIDATE, 2, recovery_key(user_id), issuer_epoch_key(user_id),
            secrets.token_urlsafe(24), _EPOCH_TTL,
        )
