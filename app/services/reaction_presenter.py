"""One shared serialization for history and live reaction events."""
from pathlib import Path

from app.repositories.chat.reaction_repo import ReactionRepo


async def render_reactions(repo: ReactionRepo, message_ids: list[int]) -> dict[int, list[dict]]:
    grouped = {}
    for reaction, file_path in await repo.with_sticker_paths(message_ids):
        item = {"emoji": reaction.emoji, "user_id": reaction.user_id}
        if file_path:
            item["custom_emoji_url"] = f"/media/emojis/{Path(file_path).name}"
        grouped.setdefault(reaction.message_id, []).append(item)
    return grouped
