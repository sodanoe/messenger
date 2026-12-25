"""Own-session management; no credentials or raw device fingerprints."""
from app.schemas.common import ApiResponse, IsoDateTime


class SessionResponse(ApiResponse):
    id: str
    browser: str | None
    platform: str | None
    created_at: IsoDateTime | None
    last_used_at: IsoDateTime | None
    expires_at: IsoDateTime


class SessionListResponse(ApiResponse):
    current_session: SessionResponse
    sessions: list[SessionResponse]
    next_offset: int | None
    legacy_scan_pending: bool
