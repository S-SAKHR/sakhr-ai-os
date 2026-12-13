"""Application configuration for sakhr-youtube-manager."""

from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class ManagerSettings(BaseSettings):
    """Environment-driven settings for sakhr-youtube-manager."""

    model_config = SettingsConfigDict(
        env_prefix="YM_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    env: str = Field(
        default="development",
        validation_alias=AliasChoices("ENVIRONMENT", "YM_ENV", "SAKHR_ENV"),
    )
    log_level: str = "INFO"
    host: str = "127.0.0.1"
    port: int = 8002
    llm_provider: str = "mock"
    studio_base_url: str = Field(
        default="http://127.0.0.1:8001",
        validation_alias=AliasChoices("YM_STUDIO_BASE_URL", "STUDIO_BASE_URL"),
    )
    studio_timeout_seconds: float = 60.0
    youtube_live_publish_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices("YM_YOUTUBE_LIVE_PUBLISH_ENABLED", "YOUTUBE_LIVE_PUBLISH_ENABLED"),
    )
    youtube_live_mode: bool = Field(default=False, alias="YOUTUBE_LIVE_MODE")
    token_vault_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("YM_TOKEN_VAULT_KEY", "TOKEN_VAULT_KEY"),
    )
    youtube_client_id: str | None = Field(default=None)
    youtube_client_secret: str | None = Field(default=None)
    youtube_redirect_uri: str = "http://127.0.0.1:8002/api/v1/youtube/channels/connect/callback"
    storage_backend: str = Field(default="sqlite", alias="STORAGE_BACKEND")
    storage_dir: Path = Field(default=Path("./storage"))
    postgres_dsn: str | None = Field(default=None, alias="YM_POSTGRES_DSN")
    postgres_min_pool_size: int = 1
    postgres_max_pool_size: int = 5
    openai_api_key: str | None = Field(default=None, alias="OPENAI_API_KEY")
    openai_base_url: str = Field(default="https://api.openai.com/v1", alias="OPENAI_BASE_URL")
    openai_model: str = Field(default="gpt-4o-mini", alias="OPENAI_MODEL")
    gemini_api_key: str | None = Field(default=None, alias="GEMINI_API_KEY")
    groq_api_key: str | None = Field(default=None, alias="GROQ_API_KEY")

    # Cloud CORS & Unified Operator Auth
    cors_allowed_origins: str = Field(
        default="http://localhost:3000,http://127.0.0.1:3000,http://localhost:8001,http://localhost:8002",
        alias="CORS_ALLOWED_ORIGINS",
    )
    cors_origin_regex: str | None = Field(
        default=r"https://.*\.vercel\.app",
        alias="CORS_ORIGIN_REGEX",
    )
    require_auth: bool = Field(default=False, alias="SAKHR_REQUIRE_AUTH")
    jwt_secret: str | None = Field(
        default=None,
        validation_alias=AliasChoices("JWT_SECRET", "SAKHR_JWT_SECRET"),
    )
    jwt_ttl_seconds: int = Field(default=86400, alias="SAKHR_JWT_TTL_SECONDS")
    auth_bootstrap_secret: str | None = Field(
        default=None,
        validation_alias=AliasChoices("AUTH_BOOTSTRAP_SECRET", "SAKHR_BOOTSTRAP_SECRET"),
    )
    operator_username: str = Field(
        default="operator",
        validation_alias=AliasChoices("OPERATOR_USERNAME", "SAKHR_OPERATOR_USERNAME"),
    )
    operator_password_hash: str | None = Field(
        default=None,
        validation_alias=AliasChoices("OPERATOR_PASSWORD_HASH", "SAKHR_OPERATOR_PASSWORD_HASH"),
    )
    operator_password: str | None = Field(
        default=None,
        validation_alias=AliasChoices("OPERATOR_PASSWORD", "SAKHR_OPERATOR_PASSWORD"),
    )

    @property
    def effective_require_auth(self) -> bool:
        """Fail closed in production; configurable in dev/test."""
        return bool(self.require_auth or self.env.lower() == "production")

    def parsed_cors_origins(self) -> list[str]:
        """Parse comma-separated CORS origins cleanly."""
        return [origin.strip() for origin in self.cors_allowed_origins.split(",") if origin.strip()]

    @property
    def normalized_studio_base_url(self) -> str:
        """Ensure Studio base URL always includes an http/https scheme (handles Render hostport)."""
        raw = self.studio_base_url.strip().rstrip("/")
        if raw and not raw.startswith(("http://", "https://")):
            return f"http://{raw}"
        return raw

    @property
    def is_live_youtube_allowed(self) -> bool:
        """True only when both live mode flags are explicitly enabled."""
        return bool(self.youtube_live_mode and self.youtube_live_publish_enabled)
