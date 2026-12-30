"""Validated application settings. Secret values must never be logged or returned."""

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    database_url: SecretStr | None = None
    auth_token_pepper: SecretStr | None = None
    web_origin: str = Field(default="http://localhost:3000", validation_alias="FINRAG_WEB_ORIGIN")
    public_web_url: str | None = Field(default=None, validation_alias="FINRAG_PUBLIC_WEB_URL")
    session_cookie_secure: bool = True
    smtp_host: str | None = None
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_from_email: str | None = None
    smtp_timeout_seconds: float = Field(default=10, gt=0, le=60)

    @field_validator("database_url", mode="before")
    @classmethod
    def normalize_database_url(cls, value: object) -> object:
        if value is None or value == "":
            return None
        if isinstance(value, str):
            if value.startswith("postgresql://"):
                return value.replace("postgresql://", "postgresql+asyncpg://", 1)
            if value.startswith("postgresql+asyncpg://"):
                return value
        raise ValueError("DATABASE_URL must use PostgreSQL with the asyncpg driver")

    @field_validator("auth_token_pepper")
    @classmethod
    def validate_auth_token_pepper(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and len(value.get_secret_value().encode("utf-8")) < 32:
            raise ValueError("AUTH_TOKEN_PEPPER must contain at least 32 bytes")
        return value

    @property
    def email_delivery_configured(self) -> bool:
        return bool(
            self.smtp_host
            and self.smtp_from_email
            and bool(self.smtp_username) == bool(self.smtp_password)
        )

    @property
    def reset_link_base_url(self) -> str:
        return (self.public_web_url or self.web_origin).rstrip("/")


def get_settings() -> Settings:
    return Settings()
