from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from ..credentials import is_sha256_digest
from .base import (
    Base,
    JSONDocument,
    SoftDeleteMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    validate_credential_free_url,
    validate_secret_free_configuration,
)


class ModelProviderConfiguration(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "model_provider_configurations"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "provider_name",
            "configuration_name",
            name="uq_model_provider_configurations_name",
        ),
        CheckConstraint(
            "secret_reference IS NULL OR secret_reference LIKE 'env://%' "
            "OR secret_reference LIKE 'secret://%' OR secret_reference LIKE 'vault://%'",
            name="ck_model_provider_secret_reference",
        ),
        Index("ix_model_provider_configurations_workspace", "workspace_id"),
    )

    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    provider_name: Mapped[str] = mapped_column(String(100), nullable=False)
    configuration_name: Mapped[str] = mapped_column(String(200), nullable=False)
    model_name: Mapped[str] = mapped_column(String(200), nullable=False)
    base_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    secret_reference: Mapped[str | None] = mapped_column(String(500), nullable=True)
    settings_json: Mapped[dict[str, object]] = mapped_column(
        JSONDocument, nullable=False, default=dict
    )

    @validates("settings_json")
    def validate_settings_json(self, _: str, value: dict[str, object]) -> dict[str, object]:
        return validate_secret_free_configuration(value)

    @validates("secret_reference")
    def validate_secret_reference(self, _: str, value: str | None) -> str | None:
        allowed_prefixes = ("env://", "secret://", "vault://")
        if value is not None and not value.startswith(allowed_prefixes):
            raise ValueError("secret_reference must identify a secret store or environment value")
        return value

    @validates("base_url")
    def validate_base_url(self, _: str, value: str | None) -> str | None:
        return validate_credential_free_url(value)


class MCPConnection(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "mcp_connections"
    __table_args__ = (
        CheckConstraint(
            "transport IN ('streamable_http', 'stdio')", name="ck_mcp_connections_transport"
        ),
        UniqueConstraint("workspace_id", "id", name="uq_mcp_connections_workspace_id"),
        UniqueConstraint("workspace_id", "name", name="uq_mcp_connections_workspace_name"),
        Index("ix_mcp_connections_workspace_enabled", "workspace_id", "is_enabled"),
    )

    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    transport: Mapped[str] = mapped_column(String(30), nullable=False)
    endpoint: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    is_enabled: Mapped[bool] = mapped_column(nullable=False, default=True)
    configuration_json: Mapped[dict[str, object]] = mapped_column(
        JSONDocument, nullable=False, default=dict
    )

    @validates("configuration_json")
    def validate_configuration_json(self, _: str, value: dict[str, object]) -> dict[str, object]:
        return validate_secret_free_configuration(value)

    @validates("endpoint")
    def validate_endpoint(self, _: str, value: str | None) -> str | None:
        return validate_credential_free_url(value)

    credentials: Mapped[list["MCPAccessCredential"]] = relationship(
        back_populates="connection", cascade="all, delete-orphan", passive_deletes=True
    )


class MCPAccessCredential(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "mcp_access_credentials"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "connection_id"],
            ["mcp_connections.workspace_id", "mcp_connections.id"],
            ondelete="CASCADE",
            name="fk_mcp_credentials_workspace_connection",
        ),
        CheckConstraint(
            "length(credential_hash) = 64", name="ck_mcp_access_credentials_hash_length"
        ),
        UniqueConstraint("credential_hash", name="uq_mcp_access_credentials_hash"),
        Index("ix_mcp_access_credentials_connection", "connection_id"),
    )

    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    connection_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    credential_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    @validates("credential_hash")
    def validate_credential_hash(self, _: str, value: str) -> str:
        if not is_sha256_digest(value):
            raise ValueError("credential_hash must be a SHA-256 hex digest")
        return value

    connection: Mapped[MCPConnection] = relationship(
        back_populates="credentials", foreign_keys=[connection_id]
    )
