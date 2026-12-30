"""Инициализация пустой локальной БД. Существующую схему не перестраивает."""

import asyncio
import os
from getpass import getpass

from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.password_policy import validate_new_password
from app.core.database import engine
from app.models import Base, User
from app.models.rich_constraints import RICH_WRITE_FUNCTION, RICH_WRITE_TRIGGER
from app.services.auth_service import _hash_password

REVISION = "54_web_push_delivery_queue"


def initialize(conn):
    ctx = MigrationContext.configure(conn)
    tables = set(inspect(conn).get_table_names())
    if tables:
        if ctx.get_current_revision() in {"12_add_avatars", "13_delivery", "14_read_positions", "15_media_access_indexes", "16_channels", "17_message_threads", "18_message_mentions", "19_emoji_ownership", "20_direct_visibility", "21_user_blocks", "22_chat_archive", "23_chat_favorites", "24_manual_unread", "25_thread_follows", "26_thread_reads", "27_last_seen", "28_saved_messages", "29_pinned_messages", "30_notification_preferences", "31_invite_management", "32_account_activation", "33_server_roles", "34_bot_tokens", "35_incoming_webhooks", "36_outgoing_webhooks", "37_recovery_notices", "38_personal_recovery", "39_media_blobs", "40_temporary_dnd", "41_scheduled_dnd", "42_group_mentions", "43_admin_audit", "44_video_posters", "45_totp_login_core", "46_totp_management", "47_factor_session_epoch", "48_rich_message_content", "49_user_font_size", "50_message_attachments", "51_channel_posting_policy", "52_web_push_subscriptions"}:
            raise RuntimeError("Сначала выполните python -m alembic upgrade head")
        if (
            ctx.get_current_revision() != REVISION
            or not set(Base.metadata.tables) <= tables
        ):
            raise RuntimeError(
                "Непустая БД неизвестной версии. Инициализация отменена."
            )
        return
    scripts = ScriptDirectory.from_config(Config("alembic.ini"))
    if scripts.get_current_head() != REVISION:
        raise RuntimeError("Версия локальной схемы устарела")
    Base.metadata.create_all(conn)
    conn.exec_driver_sql(RICH_WRITE_FUNCTION)
    conn.exec_driver_sql(RICH_WRITE_TRIGGER)
    ctx.stamp(scripts, REVISION)


async def bootstrap():
    if len(bytes.fromhex(settings.CRYPTO_KEY)) != 32:
        raise ValueError("CRYPTO_KEY должен содержать 64 шестнадцатеричные цифры")
    async with engine.begin() as conn:
        await conn.run_sync(initialize)
        async with AsyncSession(bind=conn) as db:
            if admin := await db.scalar(select(User).where(User.username == settings.ADMIN_USERNAME)):
                if admin.is_bot:
                    raise RuntimeError("ADMIN_USERNAME cannot refer to a bot")
                print("Администратор уже существует. Пароль сохранён.")
                return
            if await db.scalar(select(User.id).limit(1)):
                raise RuntimeError(
                    "В базе уже есть пользователи. Проверьте ADMIN_USERNAME."
                )
            password = os.getenv("ADMIN_PASSWORD") or getpass(
                "Пароль локального администратора: "
            )
            validate_new_password(password)
            db.add(
                User(
                    username=settings.ADMIN_USERNAME,
                    password_hash=_hash_password(password),
                )
            )
            await db.flush()
            print(
                "Локальная БД подготовлена, создан администратор",
                settings.ADMIN_USERNAME,
            )


if __name__ == "__main__":
    asyncio.run(bootstrap())
