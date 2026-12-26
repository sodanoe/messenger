"""Administrative storage aggregates and bounded upload policy."""
from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import ApiResponse, IsoDateTime


class UploadPolicyResponse(ApiResponse):
    max_upload_mb: int = Field(ge=1)
    max_upload_bytes: int = Field(ge=1)


class UploadPolicyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Required nullable field: null explicitly resets the operator override.
    max_upload_mb: int | None = Field(strict=True, ge=1)


class StorageSample(ApiResponse):
    sampled_at: IsoDateTime
    database_bytes: int = Field(ge=0)
    attachment_bytes: int = Field(ge=0)
    logical_attachment_bytes: int = Field(ge=0)
    deduplicated_bytes: int = Field(ge=0)
    attachment_count: int = Field(ge=0)
    avatar_bytes: int = Field(ge=0)
    disk_total_bytes: int | None = Field(ge=0)
    disk_used_bytes: int | None = Field(ge=0)
    disk_free_bytes: int | None = Field(ge=0)


class StorageOverviewResponse(StorageSample):
    max_upload_mb: int = Field(ge=1)
    hard_max_upload_mb: int = Field(ge=1)
    storage_limit_mb: int = Field(ge=1)
    user_limit_mb: int = Field(ge=0)
    min_free_mb: int = Field(ge=0)
    ttl_days: int = Field(ge=1)
    unattached_ttl_hours: int = Field(ge=1)
