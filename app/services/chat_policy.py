"""Shared conversation write policy; callers must hold the chat row lock."""
from fastapi import HTTPException

from app.models.chat import Chat


def require_active_chat(chat: Chat) -> None:
    if chat.archived:
        raise HTTPException(409, "Chat is archived")
