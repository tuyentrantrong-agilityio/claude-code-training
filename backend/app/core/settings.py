from functools import lru_cache
from typing import Self

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SECRET_KEY = "dev-only-secret-key-do-not-use-in-production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    app_env: str = "development"
    log_level: str = "INFO"
    log_format: str = "json"  # "json" or "text"
    database_url: str = "postgresql+asyncpg://recapz:recapz@localhost:5432/recapz"
    cors_origins: list[str] = ["http://localhost:5173"]
    worker_poll_interval_seconds: float = 2.0
    job_max_attempts: int = 3
    job_stale_after_seconds: int = 600
    recording_retention_days: int = Field(default=0, ge=0)  # 0 keeps recordings forever
    cleanup_interval_seconds: int = Field(default=3600, ge=1)
    cleanup_batch_size: int = Field(default=100, ge=1)
    provider_stt_batch: str = "fake"
    provider_stt_stream: str = "fake"
    provider_llm: str = "fake"
    provider_embedding: str = "fake"
    provider_tts: str = "fake"
    provider_timeout_seconds: float = 60
    provider_max_retries: int = 2
    stt_timeout_seconds: float = 600
    deepgram_api_key: str = ""
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    deepgram_model: str = "nova-3"
    anthropic_model: str = "claude-haiku-5-5"
    openai_embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536
    secret_key: str = ""
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/api/v1/auth/google/callback"
    frontend_url: str = "http://localhost:5173"
    dev_login_enabled: bool = False  # local demos only; refused unless APP_ENV is development
    session_ttl_days: int = 14
    invite_ttl_days: int = 7
    storage_dir: str = "./data/recordings"
    max_upload_mb: float = 500
    allowed_upload_extensions: str = "mp3,m4a,wav,mp4,webm,ogg,mov"
    max_document_mb: float = 20
    allowed_document_extensions: str = "txt,md,pdf,docx"
    ffmpeg_path: str = "ffmpeg"
    ffprobe_path: str = "ffprobe"
    decode_timeout_seconds: float = 1800
    recap_max_tokens: int = 2000
    ask_max_tokens: int = 1000
    sse_poll_interval_seconds: float = 1.0
    sse_max_seconds: float = 600
    # In-process rate limits (per API instance). 0 turns a rule off.
    rate_limit_sign_in_per_minute: int = Field(default=10, ge=0)  # per client address
    rate_limit_upload_per_hour: int = Field(default=20, ge=0)  # per user, meetings and documents
    rate_limit_ask_per_minute: int = Field(default=30, ge=0)  # per user, Ask and the MCP ask tool
    rate_limit_token_create_per_hour: int = Field(default=10, ge=0)  # per user

    @property
    def upload_extensions(self) -> frozenset[str]:
        parts = (p.strip().lower().lstrip(".") for p in self.allowed_upload_extensions.split(","))
        return frozenset(p for p in parts if p)

    @property
    def document_extensions(self) -> frozenset[str]:
        parts = (p.strip().lower().lstrip(".") for p in self.allowed_document_extensions.split(","))
        return frozenset(p for p in parts if p)

    @model_validator(mode="after")
    def _require_secret_key(self) -> Self:
        if not self.secret_key:
            if self.app_env != "development":
                raise ValueError("SECRET_KEY is required when APP_ENV is not development")
            self.secret_key = DEV_SECRET_KEY
        return self

    @model_validator(mode="after")
    def _dev_login_only_in_development(self) -> Self:
        if self.dev_login_enabled and self.app_env != "development":
            raise ValueError("DEV_LOGIN_ENABLED can only be true when APP_ENV is development")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
