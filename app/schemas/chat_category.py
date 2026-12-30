"""Bounded personal category requests and independent account layout snapshot."""
import unicodedata
from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictStr, field_validator, model_validator

from app.schemas.common import ApiResponse
from app.schemas.ids import MAX_ENTITY_ID

MAX_CATEGORIES = 30
MAX_CATEGORY_NAME = 40
CategoryId = Annotated[int, Field(strict=True, ge=1, le=MAX_ENTITY_ID)]


def normalize_category_name(value: str) -> str:
    name = unicodedata.normalize("NFC", value).strip()
    if not 1 <= len(name) <= MAX_CATEGORY_NAME:
        raise ValueError("Category name must contain 1–40 characters")
    if any(unicodedata.category(char) in {"Cc", "Cs", "Zl", "Zp"} for char in name):
        raise ValueError("Category name must be a single line")
    return name


def category_name_key(name: str) -> str:
    # Normalize Unicode case folding for account-local uniqueness.
    return unicodedata.normalize("NFC", name.casefold())


class CategoryMutation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: UUID


class CategoryNameRequest(CategoryMutation):
    name: StrictStr = Field(min_length=1, max_length=128)

    @field_validator("name")
    @classmethod
    def normalized_name(cls, value: str) -> str:
        return normalize_category_name(value)


class CategoryOrderRequest(CategoryMutation):
    category_ids: list[CategoryId] = Field(max_length=MAX_CATEGORIES)

    @model_validator(mode="after")
    def unique_order(self) -> Self:
        if len(set(self.category_ids)) != len(self.category_ids):
            raise ValueError("Duplicate category IDs")
        return self


class CategoryAssignmentRequest(CategoryMutation):
    category_id: CategoryId | None


class ChatCategoryResponse(ApiResponse):
    id: int
    name: str
    position: int


class ChatCategoryAssignmentResponse(ApiResponse):
    chat_id: int
    category_id: int


class ChatCategoriesResponse(ApiResponse):
    revision: UUID
    categories: list[ChatCategoryResponse]
    assignments: list[ChatCategoryAssignmentResponse]
