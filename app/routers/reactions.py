from fastapi import APIRouter, Depends, Path, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_db, get_message_writer
from app.models.user import User
from app.schemas.ids import PathId
from app.schemas.chat import AddReactionRequest, OkResponse
from app.services.reaction_service import ReactionService

router = APIRouter(prefix="/chats", tags=["reactions"])


def get_reaction_service(db: AsyncSession = Depends(get_db)) -> ReactionService:
    return ReactionService(db)


@router.post(
    "/{chat_id}/messages/{message_id}/reactions",
    status_code=status.HTTP_201_CREATED,
    response_model=OkResponse,
)
async def add_reaction(
    chat_id: PathId,
    message_id: PathId,
    body: AddReactionRequest,
    current_user: User = Depends(get_message_writer),
    service: ReactionService = Depends(get_reaction_service),
):
    await service.add_reaction(chat_id, message_id, current_user.id, body.emoji)
    return {"ok": True}


@router.delete(
    "/{chat_id}/messages/{message_id}/reactions/{emoji}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_reaction(
    chat_id: PathId,
    message_id: PathId,
    emoji: str = Path(min_length=1, max_length=32),
    current_user: User = Depends(get_message_writer),
    service: ReactionService = Depends(get_reaction_service),
):
    await service.remove_reaction(chat_id, message_id, current_user.id, emoji)
