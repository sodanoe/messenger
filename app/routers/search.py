from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, get_db
from app.models.user import User
from app.core.redis_client import get_redis
from app.core.rate_limit import rate_limit
from app.schemas.search import MessageSearchRequest, MessageSearchResponse
from app.services.search_service import SearchService

router = APIRouter(prefix="/search", tags=["search"])
SEARCH_RATE_LIMIT = 40
@router.post("/messages", response_model=MessageSearchResponse)
async def search_messages(
    body: MessageSearchRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # POST keeps potentially private query text out of URL/access logs.
    await rate_limit(get_redis(), f"search:attempts:{user.id}", SEARCH_RATE_LIMIT)
    return await SearchService(db).search(user.id, body)
