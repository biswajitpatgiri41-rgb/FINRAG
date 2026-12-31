"""Validated application settings. Secret values must never be logged or returned."""

from ipaddress import ip_address
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from finrag_mcp.auth import OAuthResourceServerConfig
from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    database_url: SecretStr | None = None
    database_pool_size: int = Field(default=5, ge=1, le=100, validation_alias="DATABASE_POOL_SIZE")
    database_max_overflow: int = Field(
        default=10, ge=0, le=100, validation_alias="DATABASE_MAX_OVERFLOW"
    )
    database_pool_timeout_seconds: float = Field(
        default=30, gt=0, le=120, validation_alias="DATABASE_POOL_TIMEOUT_SECONDS"
    )
    database_pool_recycle_seconds: int = Field(
        default=1800, ge=60, le=86400, validation_alias="DATABASE_POOL_RECYCLE_SECONDS"
    )
    auth_token_pepper: SecretStr | None = None
    web_origin: str = Field(default="http://localhost:3000", validation_alias="FINRAG_WEB_ORIGIN")
    public_web_url: str | None = Field(default=None, validation_alias="FINRAG_PUBLIC_WEB_URL")
    finrag_env: Literal["development", "test", "staging", "production"] = Field(
        default="development",
        validation_alias="FINRAG_ENV",
    )
    session_cookie_secure: bool = Field(default=True, validation_alias="SESSION_COOKIE_SECURE")
    smtp_host: str | None = None
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_from_email: str | None = None
    smtp_timeout_seconds: float = Field(default=10, gt=0, le=60)
    nvidia_primary_api_key: SecretStr | None = None
    nvidia_secondary_api_key: SecretStr | None = None
    nvidia_base_url: str = "https://integrate.api.nvidia.com/v1"
    nvidia_primary_model: str | None = None
    nvidia_secondary_model: str | None = None
    nvidia_timeout_seconds: float = Field(default=60, gt=0, le=300)
    nvidia_connect_timeout_seconds: float = Field(default=10, gt=0, le=120)
    nvidia_read_timeout_seconds: float = Field(default=180, gt=0, le=900)
    nvidia_max_retries: int = Field(default=2, ge=0, le=5)
    nvidia_max_concurrent_requests: int = Field(default=4, ge=1, le=128)
    finrag_embedding_provider: Literal["local", "nvidia"] = Field(
        default="local", validation_alias="FINRAG_EMBEDDING_PROVIDER"
    )
    finrag_embedding_model: str | None = Field(
        default=None, validation_alias="FINRAG_EMBEDDING_MODEL"
    )
    finrag_embedding_device: str | None = Field(
        default=None, validation_alias="FINRAG_EMBEDDING_DEVICE"
    )
    finrag_embedding_batch_size: int = Field(
        default=64, ge=1, le=1024, validation_alias="FINRAG_EMBEDDING_BATCH_SIZE"
    )
    nvidia_embedding_api_key: SecretStr | None = Field(
        default=None, validation_alias="NVIDIA_API_KEY"
    )
    nvidia_embedding_model: str | None = Field(
        default=None, validation_alias="NVIDIA_EMBEDDING_MODEL"
    )
    qdrant_url: str | None = Field(default=None, validation_alias="QDRANT_URL")
    qdrant_api_key: SecretStr | None = Field(default=None, validation_alias="QDRANT_API_KEY")
    qdrant_collection: str = Field(default="finrag_chunks", validation_alias="QDRANT_COLLECTION")
    qdrant_timeout_seconds: float = Field(
        default=10, gt=0, le=300, validation_alias="QDRANT_TIMEOUT_SECONDS"
    )
    qdrant_max_retries: int = Field(default=2, ge=0, le=5, validation_alias="QDRANT_MAX_RETRIES")
    finrag_reranker_model: str | None = Field(
        default="BAAI/bge-reranker-base", validation_alias="FINRAG_RERANKER_MODEL"
    )
    data_dir: Path = Field(default=Path("./data"), validation_alias="FINRAG_DATA_DIR")
    document_storage_backend: Literal["local", "r2"] = Field(
        default="local", validation_alias="FINRAG_DOCUMENT_STORAGE_BACKEND"
    )
    r2_account_id: str | None = None
    r2_bucket_name: str | None = None
    r2_access_key_id: SecretStr | None = None
    r2_secret_access_key: SecretStr | None = None
    max_upload_mb: int = Field(default=50, ge=1, le=2048, validation_alias="FINRAG_MAX_UPLOAD_MB")
    workspace_storage_quota_mb: int = Field(
        default=2048, ge=1, le=1048576, validation_alias="FINRAG_WORKSPACE_STORAGE_QUOTA_MB"
    )
    document_retention_days: int = Field(
        default=30, ge=1, le=3650, validation_alias="FINRAG_DOCUMENT_RETENTION_DAYS"
    )
    rate_limit_requests: int = Field(default=120, ge=1, le=10000)
    rate_limit_window_seconds: int = Field(default=60, ge=1, le=3600)
    mcp_allow_session_bearer: bool = Field(
        default=False,
        validation_alias="FINRAG_MCP_ALLOW_SESSION_BEARER",
    )
    mcp_oauth_issuer: str | None = Field(default=None, validation_alias="FINRAG_MCP_OAUTH_ISSUER")
    mcp_oauth_resource: str | None = Field(
        default=None, validation_alias="FINRAG_MCP_OAUTH_RESOURCE"
    )
    mcp_oauth_introspection_url: str | None = Field(
        default=None, validation_alias="FINRAG_MCP_OAUTH_INTROSPECTION_URL"
    )
    mcp_oauth_client_id: str | None = Field(
        default=None, validation_alias="FINRAG_MCP_OAUTH_CLIENT_ID"
    )
    mcp_oauth_client_secret: SecretStr | None = Field(
        default=None, validation_alias="FINRAG_MCP_OAUTH_CLIENT_SECRET"
    )
    mcp_oauth_timeout_seconds: float = Field(
        default=5, gt=0, le=30, validation_alias="FINRAG_MCP_OAUTH_TIMEOUT_SECONDS"
    )
    otel_exporter_otlp_endpoint: str | None = Field(
        default=None, validation_alias="OTEL_EXPORTER_OTLP_ENDPOINT"
    )
    model_pricing_file: Path = Field(
        default=Path("configs/model-pricing.json"),
        validation_alias="FINRAG_MODEL_PRICING_FILE",
    )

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

    @field_validator("auth_token_pepper", mode="before")
    @classmethod
    def normalize_auth_token_pepper(cls, value: object) -> object:
        if value is None or value == "":
            return None
        return value

    @field_validator("auth_token_pepper")
    @classmethod
    def validate_auth_token_pepper(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and len(value.get_secret_value().encode("utf-8")) < 32:
            raise ValueError("AUTH_TOKEN_PEPPER must contain at least 32 bytes")
        return value

    @field_validator(
        "nvidia_primary_api_key",
        "nvidia_secondary_api_key",
        "nvidia_primary_model",
        "nvidia_secondary_model",
        mode="before",
    )
    @classmethod
    def normalize_optional_nvidia_settings(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator(
        "finrag_embedding_model",
        "finrag_embedding_device",
        "nvidia_embedding_api_key",
        "nvidia_embedding_model",
        "qdrant_url",
        "qdrant_api_key",
        "finrag_reranker_model",
        mode="before",
    )
    @classmethod
    def normalize_optional_research_settings(cls, value: object) -> object:
        if value is None or value == "":
            return None
        if isinstance(value, str) and not value.strip():
            return None
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator(
        "mcp_oauth_issuer",
        "mcp_oauth_resource",
        "mcp_oauth_introspection_url",
        "mcp_oauth_client_id",
        mode="before",
    )
    @classmethod
    def normalize_optional_mcp_oauth_settings(cls, value: object) -> object:
        if value is None or value == "":
            return None
        if isinstance(value, str):
            return value.strip() or None
        return value

    @field_validator("mcp_oauth_client_secret", mode="before")
    @classmethod
    def normalize_optional_mcp_oauth_secret(cls, value: object) -> object:
        return None if value is None or value == "" else value

    @field_validator(
        "r2_account_id",
        "r2_bucket_name",
        "r2_access_key_id",
        "r2_secret_access_key",
        mode="before",
    )
    @classmethod
    def normalize_optional_r2_settings(cls, value: object) -> object:
        if value is None or value == "":
            return None
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @model_validator(mode="after")
    def validate_nvidia_model_configuration(self) -> "Settings":
        if not self.session_cookie_secure and (
            self.finrag_env != "development" or not _is_loopback_origin(self.web_origin)
        ):
            raise ValueError(
                "SESSION_COOKIE_SECURE=false is allowed only in development with a loopback "
                "FINRAG_WEB_ORIGIN"
            )
        if (self.nvidia_primary_api_key is None) != (self.nvidia_primary_model is None):
            raise ValueError(
                "NVIDIA_PRIMARY_API_KEY and NVIDIA_PRIMARY_MODEL must be configured together"
            )
        if (self.nvidia_secondary_api_key is None) != (self.nvidia_secondary_model is None):
            raise ValueError(
                "NVIDIA_SECONDARY_API_KEY and NVIDIA_SECONDARY_MODEL must be configured together"
            )
        if self.nvidia_secondary_model is not None and self.nvidia_primary_model is None:
            raise ValueError("NVIDIA secondary model requires a configured primary model")
        if self.nvidia_secondary_model == self.nvidia_primary_model and self.nvidia_primary_model:
            raise ValueError("NVIDIA primary and secondary model IDs must be different")
        if self.document_storage_backend == "r2" and any(
            value is None
            for value in (
                self.r2_account_id,
                self.r2_bucket_name,
                self.r2_access_key_id,
                self.r2_secret_access_key,
            )
        ):
            raise ValueError(
                "R2_ACCOUNT_ID, R2_BUCKET_NAME, R2_ACCESS_KEY_ID, and "
                "R2_SECRET_ACCESS_KEY are required for R2 storage"
            )
        if self.finrag_embedding_provider == "nvidia" and (
            self.nvidia_embedding_api_key is None or self.nvidia_embedding_model is None
        ):
            raise ValueError(
                "NVIDIA_API_KEY and NVIDIA_EMBEDDING_MODEL are required when "
                "FINRAG_EMBEDDING_PROVIDER=nvidia"
            )
        if (self.qdrant_url is None) != (self.finrag_embedding_model is None):
            raise ValueError("QDRANT_URL and FINRAG_EMBEDDING_MODEL must be configured together")
        oauth_values = (
            self.mcp_oauth_issuer,
            self.mcp_oauth_resource,
            self.mcp_oauth_introspection_url,
            self.mcp_oauth_client_id,
            self.mcp_oauth_client_secret,
        )
        if any(value is not None for value in oauth_values) and any(
            value is None for value in oauth_values
        ):
            raise ValueError(
                "FINRAG_MCP_OAUTH_ISSUER, RESOURCE, INTROSPECTION_URL, CLIENT_ID, and "
                "CLIENT_SECRET must be configured together"
            )
        if all(value is not None for value in oauth_values):
            OAuthResourceServerConfig(
                issuer=self.mcp_oauth_issuer or "",
                resource=self.mcp_oauth_resource or "",
                introspection_endpoint=self.mcp_oauth_introspection_url or "",
                client_id=self.mcp_oauth_client_id or "",
                client_secret=self.mcp_oauth_client_secret or SecretStr(""),
                timeout_seconds=self.mcp_oauth_timeout_seconds,
            )
        return self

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

    @property
    def mcp_oauth_config(self) -> OAuthResourceServerConfig | None:
        if self.mcp_oauth_issuer is None:
            return None
        if (
            self.mcp_oauth_resource is None
            or self.mcp_oauth_introspection_url is None
            or self.mcp_oauth_client_id is None
            or self.mcp_oauth_client_secret is None
        ):
            raise RuntimeError("MCP OAuth settings were not validated")
        return OAuthResourceServerConfig(
            issuer=self.mcp_oauth_issuer,
            resource=self.mcp_oauth_resource,
            introspection_endpoint=self.mcp_oauth_introspection_url,
            client_id=self.mcp_oauth_client_id,
            client_secret=self.mcp_oauth_client_secret,
            timeout_seconds=self.mcp_oauth_timeout_seconds,
        )


def get_settings() -> Settings:
    return Settings()


def _is_loopback_origin(origin: str) -> bool:
    try:
        hostname = urlsplit(origin).hostname
    except ValueError:
        return False
    if hostname is None:
        return False
    if hostname.casefold() == "localhost" or hostname.casefold().endswith(".localhost"):
        return True
    try:
        return ip_address(hostname).is_loopback
    except ValueError:
        return False
