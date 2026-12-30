"""Explicit, local terminal only recovery of the configured primary owner's factor."""
import asyncio
from getpass import getpass, GetPassWarning
import sys
import warnings

from sqlalchemy import delete, select
from sqlalchemy.engine import make_url

from app.core.config import settings
from app.core.password_policy import validate_new_password, NewPasswordPolicyError
from app.core.database import AsyncSessionLocal, engine
from app.core.redis_client import close_redis, get_redis
from app.models.totp import TotpAudit, TotpCredential, TotpLoginTicket, TotpPending
from app.models.user import User
from app.repositories.recovery_code_repo import RecoveryCodeRepository
from app.services.auth_service import _hash_password
from app.services.admin_audit import audit
from app.services.password_recovery_store import PasswordRecoveryStore
from app.services.token_service import advance_account_session_epoch, revoke_all


class OwnerFactorRecoveryError(ValueError):
    pass


async def reset_owner_factor(db, redis, password: str) -> None:
    try:
        validate_new_password(password)
    except NewPasswordPolicyError as error:
        raise OwnerFactorRecoveryError(str(error)) from None
    user = await db.scalar(select(User).where(User.username == settings.ADMIN_USERNAME).with_for_update().execution_options(populate_existing=True))
    if user is None or user.username != settings.ADMIN_USERNAME or user.is_bot or not user.is_active:
        raise OwnerFactorRecoveryError("Основной администратор не найден или отключён")
    credential = await db.scalar(select(TotpCredential).where(TotpCredential.user_id == user.id))
    if credential is None:
        raise OwnerFactorRecoveryError("У основного администратора нет активной 2FA")
    user.password_hash = await asyncio.to_thread(_hash_password, password)
    advance_account_session_epoch(user)
    await db.delete(credential)
    await db.execute(delete(TotpLoginTicket).where(TotpLoginTicket.user_id == user.id))
    await db.execute(delete(TotpPending).where(TotpPending.user_id == user.id))
    await RecoveryCodeRepository(db).clear(user.id)
    await PasswordRecoveryStore(redis).invalidate(user.id)
    db.add(TotpAudit(user_id=user.id, action="owner_reset"))
    audit(db, user.id, "user.mfa_owner_recover", user.id)
    await db.flush()
    await revoke_all(redis, user.id)
    await db.commit()


async def run(password: str) -> None:
    try:
        async with AsyncSessionLocal() as db:
            await reset_owner_factor(db, get_redis(), password)
    finally:
        await close_redis()
        await engine.dispose()


def main() -> None:
    if not sys.stdin.isatty() or not sys.stderr.isatty() or len(sys.argv) != 1:
        raise SystemExit("Требуется интерактивный терминал; пароль и подтверждение только с клавиатуры")
    target = make_url(settings.DATABASE_URL)
    print(f"Целевая БД: {target.host or 'local'}:{target.port or 5432}/{target.database}; основной администратор: {settings.ADMIN_USERNAME}", file=sys.stderr)
    print("Операция отключит 2FA только основного администратора, изменит пароль и отзовёт все его сеансы.", file=sys.stderr)
    print("Проверьте, что подключён правильный сервер. Это крайняя мера при утрате приложения и резервных кодов.", file=sys.stderr)
    if input("Введите имя основного администратора: ") != settings.ADMIN_USERNAME or input("Введите RESET OWNER TOTP: ") != "RESET OWNER TOTP":
        raise SystemExit("Операция отменена")
    try:
        # getpass normally warns before falling back to echoing input. Treat
        # this as a hard failure, never read a password with echo enabled.
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            password = getpass("Новый пароль основного администратора: ")
            if password != getpass("Повторите пароль: "):
                raise SystemExit("Пароли не совпадают")
    except GetPassWarning:
        raise SystemExit("Безопасный скрытый ввод пароля недоступен") from None
    try:
        asyncio.run(run(password))
    except OwnerFactorRecoveryError as error:
        raise SystemExit(str(error)) from None
    except Exception:
        raise SystemExit("Не удалось восстановить 2FA. Проверьте подключение к БД и Redis.") from None
    print("2FA основного администратора отключена, пароль изменён, прежние сеансы отозваны.")


if __name__ == "__main__":
    main()
