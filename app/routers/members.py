from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, get_db
from app.models.user import User
from app.schemas.ids import PathId
from app.repositories.chat.member_repo import MemberRepo
from app.repositories.chat.mention_repo import MentionRepo
from app.schemas.chat import AddMemberRequest, MemberListResponse, MemberRoleRequest
from app.models.chat import ChatRole
from app.schemas.mention import MentionCandidateResponse
from app.schemas.text import NO_NUL_PATTERN
from app.services.member_service import MemberService

router = APIRouter(prefix="/chats", tags=["members"])


def get_member_service(db: AsyncSession = Depends(get_db)) -> MemberService:
    return MemberService(db)


@router.get("/{chat_id}/members", status_code=status.HTTP_200_OK, response_model=MemberListResponse, response_model_exclude_unset=True)
async def get_members(
    chat_id: PathId,
    current_user: User = Depends(get_current_user),
    service: MemberService = Depends(get_member_service),
):
    return await service.get_members(chat_id, current_user.id)


@router.post("/{chat_id}/members", status_code=status.HTTP_201_CREATED, response_model=type(None))
async def add_member(
    chat_id: PathId,
    body: AddMemberRequest,
    current_user: User = Depends(get_current_user),
    service: MemberService = Depends(get_member_service),
):
    return await service.add_member(chat_id, body.user_id, current_user.id)


@router.patch("/{chat_id}/members/{user_id}/role", status_code=status.HTTP_204_NO_CONTENT)
async def set_member_role(
    chat_id: PathId,
    user_id: PathId,
    body: MemberRoleRequest,
    current_user: User = Depends(get_current_user),
    service: MemberService = Depends(get_member_service),
):
    await service.set_role(chat_id, user_id, current_user.id, ChatRole(body.role))


@router.delete(
    "/{chat_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_member(
    chat_id: PathId,
    user_id: PathId,
    current_user: User = Depends(get_current_user),
    service: MemberService = Depends(get_member_service),
):
    await service.remove_member(chat_id, user_id, current_user.id)


@router.get("/{chat_id}/mentionable", response_model=list[MentionCandidateResponse], response_model_exclude_unset=True)
async def mentionable_members(
    chat_id: PathId,
    q: str = Query("", max_length=64, pattern=NO_NUL_PATTERN),
    limit: int = Query(20, ge=1, le=50),
    include_groups: bool = False,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if not await MemberRepo(db).get_single_member(chat_id, current_user.id):
        raise HTTPException(403, "Not a member")
    return await MentionRepo(db).suggestions(chat_id, current_user.id, q.strip(), limit, include_groups=include_groups)
