"""Interactive operator-only recovery of the configured primary administrator."""
import asyncio
from getpass import getpass
from datetime import datetime, timezone
import sys

from sqlalchemy import select

from app.core.config import settings
from app.core.database import AsyncSessionLocal, engine
from app.core.redis_client import close_redis, get_redis
from app.models.user import User
from app.services.auth_service import _hash_password
from app.services.password_recovery_store import PasswordRecoveryStore
from app.services.token_service import advance_account_session_epoch, revoke_all


async def reset_owner(db, redis, password: str) -> None:
    if len(password) < 6 or len(password.encode()) > 72:
        raise ValueError("Пароль от 6 символов до 72 байт")
    # Local operator has access to the configured stack. Never select an
    # arbitrary user or expose this operation through HTTP.
    user = await db.scalar(
        select(User).where(User.username == settings.ADMIN_USERNAME)
        .with_for_update().execution_options(populate_existing=True)
    )
    if user is None or user.is_bot or not user.is_active:
        raise RuntimeError("Основной администратор не найден или отключён")
    user.password_hash = await asyncio.to_thread(_hash_password, password)
    advance_account_session_epoch(user)
    user.recovery_used_at = datetime.now(timezone.utc)
    await PasswordRecoveryStore(redis).invalidate(user.id)
    await db.flush()
    await revoke_all(redis, user.id)
    await db.commit()


async def run(password: str) -> None:
    try:
        async with AsyncSessionLocal() as db:
            await reset_owner(db, get_redis(), password)
    finally:
        await close_redis()
        await engine.dispose()


def main() -> None:
    if not sys.stdin.isatty() or not sys.stderr.isatty() or len(sys.argv) != 1:
        raise SystemExit("Требуется интерактивный терминал. Не передавайте пароль в аргументах, stdin или переменных окружения.")
    password = getpass("Новый пароль основного администратора: ")
    repeat = getpass("Повторите пароль: ")
    if password != repeat:
        raise SystemExit("Пароли не совпадают.")
    try:
        asyncio.run(run(password))
    except (ValueError, RuntimeError) as error:
        raise SystemExit(str(error)) from None
    except Exception:
        raise SystemExit("Не удалось сменить пароль. Проверьте подключение к БД и Redis.") from None
    print("Пароль основного администратора изменён. Прежние сеансы отозваны.")


if __name__ == "__main__":
    main()
