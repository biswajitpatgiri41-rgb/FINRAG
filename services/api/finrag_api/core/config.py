"""Validated application settings. Secret values must never be logged or returned."""

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    database_url: SecretStr | None = None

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


def get_settings() -> Settings:
    return Settings()
