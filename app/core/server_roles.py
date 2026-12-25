"""Server-wide administration is independent of group/channel membership roles."""
from app.core.config import settings


def is_primary_admin(user) -> bool:
    return user.username == settings.ADMIN_USERNAME and not getattr(user, "is_bot", False)


def is_server_admin(user) -> bool:
    return is_primary_admin(user) or bool(user.is_admin)
