"""Account-only independent sidebar layout metadata."""
from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.rate_limit import rate_limit
from app.core.redis_client import get_redis
from app.models.user import User
from app.schemas.chat_category import (
    CategoryAssignmentRequest, CategoryMutation, CategoryNameRequest, CategoryOrderRequest,
    ChatCategoriesResponse,
)
from app.schemas.ids import PathId
from app.services.chat_category_service import ChatCategoryService


router = APIRouter(prefix="/chat-categories", tags=["chat-categories"])


async def layout_writer(user: User = Depends(get_current_user)) -> User:
    await rate_limit(get_redis(), f"categories:write:{user.id}", 60)
    return user


@router.get("/", response_model=ChatCategoriesResponse)
async def get_categories(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await ChatCategoryService(db).get(user.id)


@router.post("/", status_code=status.HTTP_201_CREATED, response_model=ChatCategoriesResponse)
async def create_category(body: CategoryNameRequest, user: User = Depends(layout_writer),
                          db: AsyncSession = Depends(get_db)):
    return await ChatCategoryService(db).create(user.id, body.name, body.expected_revision)


@router.put("/order", response_model=ChatCategoriesResponse)
async def reorder_categories(body: CategoryOrderRequest, user: User = Depends(layout_writer),
                             db: AsyncSession = Depends(get_db)):
    return await ChatCategoryService(db).reorder(user.id, body.category_ids, body.expected_revision)


@router.put("/assignments/{chat_id}", response_model=ChatCategoriesResponse)
async def assign_category(chat_id: PathId, body: CategoryAssignmentRequest, user: User = Depends(layout_writer),
                          db: AsyncSession = Depends(get_db)):
    return await ChatCategoryService(db).assign(user.id, chat_id, body.category_id, body.expected_revision)


@router.patch("/{category_id}", response_model=ChatCategoriesResponse)
async def rename_category(category_id: PathId, body: CategoryNameRequest, user: User = Depends(layout_writer),
                          db: AsyncSession = Depends(get_db)):
    return await ChatCategoryService(db).rename(user.id, category_id, body.name, body.expected_revision)


@router.delete("/{category_id}", response_model=ChatCategoriesResponse)
async def delete_category(category_id: PathId, body: CategoryMutation, user: User = Depends(layout_writer),
                          db: AsyncSession = Depends(get_db)):
    return await ChatCategoryService(db).delete(user.id, category_id, body.expected_revision)
