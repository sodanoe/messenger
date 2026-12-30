from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Database
    DATABASE_URL: str

    # Redis
    REDIS_URL: str = "redis://localhost:6379"

    # JWT
    JWT_SECRET: str
    JWT_EXPIRE_MINUTES: int = 15
    COOKIE_SECURE: bool = True

    # Crypto
    CRYPTO_KEY: str  # 32 bytes, hex encoded
    # Rollout switch gates new enrollment only, never existing factor enforcement.
    TOTP_ENROLLMENT_ENABLED: bool = False
    # Gates rich writes only; authorized reads never depend on this switch.
    RICH_V1_WRITE_ENABLED: bool = False
    # Enrollment candidate only; actual provider delivery is not wired.
    WEB_PUSH_ENROLLMENT_ENABLED: bool = False
    # Queue-only prototype; no provider worker can start from this flag.
    WEB_PUSH_QUEUE_ENABLED: bool = False
    WEB_PUSH_PUBLIC_KEY: str = ""
    WEB_PUSH_PROVIDER_HOSTS: str = ""

    @field_validator("WEB_PUSH_PUBLIC_KEY")
    @classmethod
    def valid_push_key(cls, value: str) -> str:
        from app.core.push_enrollment import validate_public_key
        return validate_public_key(value) if value else ""

    @field_validator("WEB_PUSH_PROVIDER_HOSTS")
    @classmethod
    def valid_push_hosts(cls, value: str) -> str:
        from app.core.push_enrollment import allowed_providers
        return ",".join(sorted(allowed_providers(value)))

    # GIPHY readiness gate. Key entry alone never enables browser disclosure.
    GIPHY_SEARCH_ENABLED: bool = False

    # Opt-in aggregate per-worker QA telemetry (no account, SID or payload data).
    WS_FACTOR_GATE_TELEMETRY: bool = False

    # Shared account-level anti-flood budget across devices and machine keys.
    MESSAGE_WRITE_LIMIT_PER_MINUTE: int = Field(300, ge=30, le=5000)

    # Admin
    ADMIN_USERNAME: str = "admin"
    # Empty by default: no outgoing webhook worker or network requests.
    OUTGOING_WEBHOOK_ALLOWED_HOSTS: str = ""

    @field_validator("OUTGOING_WEBHOOK_ALLOWED_HOSTS")
    @classmethod
    def valid_webhook_hosts(cls, value: str) -> str:
        from app.core.outgoing_transport import parse_allowed_hosts
        return ",".join(sorted(parse_allowed_hosts(value)))

    # Media

    MEDIA_DIR: str = "/app/media"

    MEDIA_MAX_UPLOAD_MB: int = Field(20, ge=1)

    MEDIA_STORAGE_LIMIT_MB: int = Field(2048, ge=1)

    MEDIA_USER_LIMIT_MB: int = Field(0, ge=0)  # 0 disables the optional per-user quota
    MEDIA_MIN_FREE_MB: int = Field(128, ge=0)

    MEDIA_MAX_SIZE: int = 1024

    MEDIA_COLORS: int = 64

    MEDIA_QUALITY: int = 55

    MEDIA_TTL_DAYS: int = Field(365, ge=1, le=36500)
    MEDIA_UNATTACHED_TTL_HOURS: int = Field(24, ge=1, le=168)
    EMOJI_MAX_COUNT: int = Field(1000, ge=1)
    EMOJI_USER_MAX_COUNT: int = Field(100, ge=0)

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()  # type: ignore[call-arg]
