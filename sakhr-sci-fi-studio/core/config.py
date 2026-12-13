"""Application configuration for sakhr-sci-fi-studio."""

from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class StudioSettings(BaseSettings):
    """Environment-driven settings for sakhr-sci-fi-studio."""

    model_config = SettingsConfigDict(
        env_prefix="STUDIO_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    env: str = Field(
        default="development",
        validation_alias=AliasChoices("ENVIRONMENT", "STUDIO_ENV", "SAKHR_ENV"),
    )
    log_level: str = "INFO"
    host: str = "127.0.0.1"
    port: int = 8001
    llm_provider: str = "mock"
    storage_backend: str = Field(default="sqlite", alias="STORAGE_BACKEND")
    storage_dir: Path = Field(default=Path("./storage"))
    postgres_dsn: str | None = Field(default=None, alias="STUDIO_POSTGRES_DSN")
    postgres_min_pool_size: int = 1
    postgres_max_pool_size: int = 5
    require_human_approval: bool = True
    max_job_attempts: int = 3
    retry_base_delay_seconds: float = 0.05
    openai_api_key: str | None = Field(default=None, alias="OPENAI_API_KEY")
    openai_base_url: str = Field(default="https://api.openai.com/v1", alias="OPENAI_BASE_URL")
    openai_model: str = Field(default="gpt-4o-mini", alias="OPENAI_MODEL")
    gemini_api_key: str | None = Field(default=None, alias="GEMINI_API_KEY")
    gemini_model: str = Field(default="gemini-2.0-flash", alias="GEMINI_MODEL")
    groq_api_key: str | None = Field(default=None, alias="GROQ_API_KEY")
    groq_model: str = Field(default="llama-3.3-70b-versatile", alias="GROQ_MODEL")
    openrouter_api_key: str | None = Field(default=None, alias="OPENROUTER_API_KEY")
    openrouter_model: str = Field(
        default="meta-llama/llama-3.3-70b-instruct:free",
        alias="OPENROUTER_MODEL",
    )
    hf_api_token: str | None = Field(default=None, alias="HF_API_TOKEN")
    elevenlabs_api_key: str | None = Field(default=None, alias="ELEVENLABS_API_KEY")

    # Cloud CORS, Auth, Storage, and GPU Worker Offload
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

    s3_endpoint_url: str | None = Field(default=None, alias="S3_ENDPOINT_URL")
    s3_bucket: str | None = Field(default=None, alias="S3_BUCKET")
    s3_access_key_id: str | None = Field(default=None, alias="S3_ACCESS_KEY_ID")
    s3_secret_access_key: str | None = Field(default=None, alias="S3_SECRET_ACCESS_KEY")
    s3_region: str = Field(default="auto", alias="S3_REGION")
    external_gpu_worker_url: str | None = Field(default=None, alias="EXTERNAL_GPU_WORKER_URL")

    @property
    def effective_require_auth(self) -> bool:
        """Fail closed in production; configurable in dev/test."""
        return bool(self.require_auth or self.env.lower() == "production")

    def parsed_cors_origins(self) -> list[str]:
        """Parse comma-separated CORS origins cleanly."""
        return [origin.strip() for origin in self.cors_allowed_origins.split(",") if origin.strip()]
