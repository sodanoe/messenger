"""Input bounds match PostgreSQL INTEGER primary keys (not delivery BIGINTs)."""
from typing import Annotated

from fastapi import Path, Query
from pydantic import Field

MAX_ENTITY_ID = 2**31 - 1
EntityId = Annotated[int, Field(ge=1, le=MAX_ENTITY_ID)]
PathId = Annotated[int, Path(ge=1, le=MAX_ENTITY_ID)]
CursorId = Annotated[int | None, Query(ge=1, le=MAX_ENTITY_ID)]
