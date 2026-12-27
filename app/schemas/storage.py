"""Administrative storage aggregates and bounded upload policy."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.common import ApiResponse, IsoDateTime, MediaResponse


class UploadPolicyResponse(ApiResponse):
    max_upload_mb: int = Field(ge=1)
    max_upload_bytes: int = Field(ge=1)


class UploadPolicyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Required nullable field: null explicitly resets the operator override.
    max_upload_mb: int | None = Field(strict=True, ge=1)


class MediaReuseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["image", "file"]
    raw_sha256: str = Field(pattern=r"^[a-f0-9]{64}$", min_length=64, max_length=64)
    raw_size: int = Field(strict=True, ge=1)
    original_name: str = Field(max_length=1024)
    image_mime: Literal["image/jpeg", "image/png", "image/gif", "image/webp", "image/heic"] | None = None

    @model_validator(mode="after")
    def mime_matches_kind(self):
        if (self.kind == "image") != (self.image_mime is not None):
            raise ValueError("An image MIME hint is required only for images")
        return self


class MediaReuseResponse(ApiResponse):
    media: MediaResponse | None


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


class MediaDiagnosticsResponse(ApiResponse):
    sampled_at: IsoDateTime
    scanned_entries: int = Field(ge=0)
    partial: bool
    orphan_files: int = Field(ge=0)
    orphan_bytes: int = Field(ge=0)
    quarantine_files: int = Field(ge=0)
    quarantine_bytes: int = Field(ge=0)
    purge_eligible_files: int = Field(ge=0)
    purge_eligible_bytes: int = Field(ge=0)
    quarantine_referenced_files: int = Field(ge=0)
    quarantine_referenced_bytes: int = Field(ge=0)
    expired_live_count: int = Field(ge=0)
    expired_live_logical_bytes: int = Field(ge=0)
    inactive_eligible_count: int = Field(ge=0)
    inactive_eligible_logical_bytes: int = Field(ge=0)


MediaMaintenanceAction = Literal["quarantine", "restore", "purge"]


class MediaMaintenancePreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: MediaMaintenanceAction


class MediaMaintenancePreviewResponse(ApiResponse):
    action: MediaMaintenanceAction
    ticket: str | None
    expires_in: int = Field(ge=0)
    count: int = Field(ge=0)
    bytes: int = Field(ge=0)
    partial: bool


class MediaMaintenanceExecuteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: MediaMaintenanceAction
    ticket: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$", min_length=43, max_length=43)
    confirm: Literal[True]
    password: str = Field(min_length=1, max_length=72)
    mfa_method: Literal["totp", "backup"] | None = None
    mfa_code: str | None = Field(default=None, max_length=128, repr=False)


class MediaMaintenanceExecuteResponse(ApiResponse):
    action: MediaMaintenanceAction
    operation_id: str
    partial: bool
    processed: int = Field(ge=0)
    processed_bytes: int = Field(ge=0)
    protected: int = Field(ge=0)
    changed: int = Field(ge=0)
    conflicts: int = Field(ge=0)
    unsupported: int = Field(ge=0)
    errors: int = Field(ge=0)
    needs_reconciliation: int = Field(ge=0)
    unprocessed: int = Field(ge=0)
