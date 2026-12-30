from datetime import UTC, datetime
from urllib.parse import parse_qsl, urlsplit
from uuid import UUID, uuid4

from sqlalchemy import JSON, DateTime, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utc_now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class UUIDPrimaryKeyMixin:
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )


class CreatedTimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class SoftDeleteMixin:
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


JSONDocument = JSON().with_variant(JSONB(), "postgresql")

_SECRET_CONFIGURATION_SUFFIXES = frozenset(
    {
        "apikey",
        "accesskey",
        "authorization",
        "bearertoken",
        "clientsecret",
        "consumersecret",
        "cookie",
        "credential",
        "credentials",
        "passwd",
        "password",
        "privatekey",
        "refreshtoken",
        "secret",
        "secretaccesskey",
        "secretkey",
        "sharedsecret",
        "token",
        "accesstoken",
    }
)


def _is_secret_configuration_key(key: object) -> bool:
    normalized_key = "".join(character for character in str(key).lower() if character.isalnum())
    return any(normalized_key.endswith(suffix) for suffix in _SECRET_CONFIGURATION_SUFFIXES)


def validate_secret_free_configuration(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise TypeError("Integration configuration must be a JSON object")

    def validate_nested(item: object) -> None:
        if isinstance(item, dict):
            for key, nested_item in item.items():
                if _is_secret_configuration_key(key):
                    raise ValueError("Integration configuration must use secret references")
                validate_nested(nested_item)
        elif isinstance(item, list):
            for nested_item in item:
                validate_nested(nested_item)

    validate_nested(value)
    return value


def validate_credential_free_url(value: str | None) -> str | None:
    if value is None:
        return None
    parsed_url = urlsplit(value)
    has_sensitive_query = any(
        _is_secret_configuration_key(key)
        or "".join(character for character in key.lower() if character.isalnum())
        in {"auth", "key", "sig", "signature"}
        for key, _ in parse_qsl(parsed_url.query)
    )
    if parsed_url.username is not None or parsed_url.password is not None or has_sensitive_query:
        raise ValueError("Integration URLs must not contain credentials")
    return value
