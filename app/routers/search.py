from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, get_db
from app.models.user import User
from app.core.redis_client import get_redis
from app.schemas.search import MessageSearchRequest, MessageSearchResponse
from app.services.search_service import SearchService

router = APIRouter(prefix="/search", tags=["search"])
SEARCH_RATE_LIMIT = 40
# Atomic fixed window, including expiry; shared between API workers.
_RATE_WINDOW = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], 60) end
return {count, redis.call('TTL', KEYS[1])}
"""


@router.post("/messages", response_model=MessageSearchResponse)
async def search_messages(
    body: MessageSearchRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # POST keeps potentially private query text out of URL/access logs.
    count, ttl = await get_redis().eval(_RATE_WINDOW, 1, f"search:attempts:{user.id}")
    if count > SEARCH_RATE_LIMIT:
        raise HTTPException(429, "Too many search requests", headers={"Retry-After": str(max(1, ttl))})
    return await SearchService(db).search(user.id, body)
