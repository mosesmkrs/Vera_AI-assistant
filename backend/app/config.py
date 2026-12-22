from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "postgresql+asyncpg://vera:vera@localhost:5433/vera"
    llm_api_key: str = ""
    llm_provider: str = "openai"
    llm_model: str = "gpt-6-luna"
    email_smtp_host: str = "smtp.gmail.com"
    email_smtp_port: int = 587
    email_smtp_username: str = ""
    email_smtp_password: str = ""
    email_smtp_use_ssl: bool = False
    email_from_name: str = "Vera"
    email_from: str = ""
    email_reply_to: str = ""
    jwt_secret: str = "development-only-change-me"
    clerk_secret_key: str = ""
    clerk_jwks_url: str = ""
    clerk_issuer: str = ""
    clerk_jwt_audience: str = ""
    initial_admin_email: str = ""
    initial_admin_name: str = "Vera Administrator"
    frontend_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    frontend_base_url: str = "http://localhost:5173"
    embedding_model_name: str = "intfloat/multilingual-e5-base"
    chunk_size_tokens: int = 400
    chunk_overlap_tokens: int = 50
    evidence_confidence_threshold: float = 0.55
    answer_confidence_medium_threshold: float = 0.65
    answer_confidence_high_threshold: float = 0.85
    document_review_interval_days: int = Field(default=365, gt=0, le=3650)
    staff_answer_review_interval_days: int = Field(default=90, gt=0, le=3650)
    document_review_reminder_days: int = Field(default=30, ge=0, le=365)
    document_review_reminder_repeat_days: int = Field(default=7, gt=0, le=365)

    @model_validator(mode="after")
    def validate_clerk_settings(self):
        clerk_values_set = bool(
            self.clerk_secret_key or self.clerk_issuer or self.clerk_jwks_url
        )
        if clerk_values_set and not all(
            (self.clerk_secret_key, self.clerk_issuer, self.clerk_jwks_url)
        ):
            raise ValueError(
                "CLERK_SECRET_KEY, CLERK_ISSUER, and CLERK_JWKS_URL must be set together"
            )
        return self

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()

