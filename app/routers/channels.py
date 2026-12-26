from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, get_db
from app.models.user import User
from app.schemas.text import NO_NUL_PATTERN
from app.schemas.ids import PathId, CursorId
from app.schemas.channel import (
    ChannelListResponse, ChannelResponse, CreateChannelRequest, TransferOwnershipRequest, UpdateChannelRequest,
)
from app.services.channel_service import ChannelService

router = APIRouter(prefix="/channels", tags=["channels"])


def get_channel_service(db: AsyncSession = Depends(get_db)) -> ChannelService:
    return ChannelService(db)


@router.get("/", response_model=ChannelListResponse)
async def list_channels(
    cursor: CursorId = None,
    limit: int = Query(50, ge=1, le=100),
    q: str = Query(default="", max_length=128, pattern=NO_NUL_PATTERN),
    user: User = Depends(get_current_user),
    service: ChannelService = Depends(get_channel_service),
):
    return await service.list(user.id, cursor, limit, q.strip())


@router.post("/", status_code=status.HTTP_201_CREATED, response_model=ChannelResponse)
async def create_channel(
    body: CreateChannelRequest,
    user: User = Depends(get_current_user),
    service: ChannelService = Depends(get_channel_service),
):
    return await service.create(user.id, body)


@router.get("/{channel_id}", response_model=ChannelResponse)
async def get_channel(
    channel_id: PathId,
    user: User = Depends(get_current_user),
    service: ChannelService = Depends(get_channel_service),
):
    return await service.get(channel_id, user.id)


@router.patch("/{channel_id}", response_model=ChannelResponse)
async def update_channel(
    channel_id: PathId,
    body: UpdateChannelRequest,
    user: User = Depends(get_current_user),
    service: ChannelService = Depends(get_channel_service),
):
    return await service.update(channel_id, user.id, body)


@router.post("/{channel_id}/join", response_model=ChannelResponse)
async def join_channel(
    channel_id: PathId,
    user: User = Depends(get_current_user),
    service: ChannelService = Depends(get_channel_service),
):
    return await service.join(channel_id, user.id)


@router.delete("/{channel_id}/membership", status_code=status.HTTP_204_NO_CONTENT)
async def leave_channel(
    channel_id: PathId,
    user: User = Depends(get_current_user),
    service: ChannelService = Depends(get_channel_service),
):
    await service.leave(channel_id, user.id)


@router.patch("/{channel_id}/ownership", response_model=ChannelResponse)
async def transfer_ownership(
    channel_id: PathId,
    body: TransferOwnershipRequest,
    user: User = Depends(get_current_user),
    service: ChannelService = Depends(get_channel_service),
):
    return await service.transfer(channel_id, user.id, body.user_id)
