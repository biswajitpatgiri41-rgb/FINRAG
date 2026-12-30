import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from sqlalchemy import case, delete, select, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from finrag_core.persistence.base import utc_now
from finrag_core.persistence.models import (
    AuthenticationAuditEvent,
    AuthRefreshToken,
    AuthSession,
    AuthThrottle,
    PasswordResetToken,
    User,
)

ACCESS_TOKEN_LIFETIME = timedelta(minutes=15)
REFRESH_TOKEN_LIFETIME = timedelta(days=30)
RESET_TOKEN_LIFETIME = timedelta(minutes=30)
LOGIN_WINDOW = timedelta(minutes=15)
LOGIN_LOCKOUT = timedelta(minutes=15)
EMAIL_FAILURE_LIMIT = 5
IP_FAILURE_LIMIT = 30


class InvalidCredentialsError(Exception):
    """Raised when authentication fails for any credential/account reason."""


class InvalidSessionError(Exception):
    """Raised for invalid, expired, revoked, or replayed session credentials."""


class InvalidResetTokenError(Exception):
    """Raised when a password reset token is invalid or already consumed."""


@dataclass(frozen=True)
class SessionCredentials:
    session_id: UUID
    access_token: str
    refresh_token: str
    csrf_token: str
    access_expires_at: datetime
    expires_at: datetime


@dataclass(frozen=True)
class AuthenticatedPrincipal:
    user: User
    session: AuthSession


@dataclass(frozen=True)
class PasswordReset:
    email: str
    token: str


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class AuthenticationService:
    def __init__(self, token_pepper: str) -> None:
        if len(token_pepper.encode("utf-8")) < 32:
            raise ValueError("Authentication token pepper must contain at least 32 bytes")
        self._pepper = token_pepper.encode("utf-8")
        self._password_hasher = PasswordHasher(
            time_cost=2,
            memory_cost=19_456,
            parallelism=1,
            hash_len=32,
            salt_len=16,
            type=Type.ID,
        )
        self._dummy_password_hash = self._password_hasher.hash(secrets.token_urlsafe(32))

    @staticmethod
    def _validate_new_password(password: str) -> None:
        if len(password) < 12:
            raise ValueError("Password must contain at least 12 characters")
        if len(password.encode("utf-8")) > 1024:
            raise ValueError("Password must not exceed 1024 UTF-8 bytes")

    def _token_hash(self, token: str) -> str:
        return hmac.new(self._pepper, token.encode("utf-8"), hashlib.sha256).hexdigest()

    def _bucket_hash(self, label: str, value: str) -> str:
        payload = f"{label}:{value}".encode()
        return hmac.new(self._pepper, payload, hashlib.sha256).hexdigest()

    def _login_buckets(self, email: str, remote_ip: str) -> list[tuple[str, int]]:
        return [
            (self._bucket_hash("email", email), EMAIL_FAILURE_LIMIT),
            (self._bucket_hash("ip", remote_ip), IP_FAILURE_LIMIT),
        ]

    @staticmethod
    def _audit(
        action: str, user_id: UUID | None, details: dict[str, object] | None = None
    ) -> AuthenticationAuditEvent:
        return AuthenticationAuditEvent(
            action=action,
            user_id=user_id,
            details_json=details or {},
        )

    async def register(
        self,
        session: AsyncSession,
        *,
        email: str,
        display_name: str,
        password: str,
    ) -> bool:
        self._validate_new_password(password)
        user = User(
            email=email.strip().lower(),
            display_name=display_name.strip(),
            password_hash=self._password_hasher.hash(password),
        )
        session.add(user)
        try:
            await session.flush()
        except IntegrityError:
            await session.rollback()
            return False

        session.add(self._audit("user.registered", user.id))
        await session.commit()
        return True

    async def _is_login_locked(
        self, session: AsyncSession, buckets: list[tuple[str, int]], now: datetime
    ) -> bool:
        hashes = [bucket_hash for bucket_hash, _ in buckets]
        rows = await session.scalars(
            select(AuthThrottle).where(AuthThrottle.bucket_hash.in_(hashes))
        )
        return any(row.locked_until is not None and _as_utc(row.locked_until) > now for row in rows)

    async def _record_login_failure(
        self,
        session: AsyncSession,
        buckets: list[tuple[str, int]],
        now: datetime,
    ) -> None:
        dialect_name = session.get_bind().dialect.name
        insert_statement = postgresql_insert if dialect_name == "postgresql" else sqlite_insert
        if dialect_name not in {"postgresql", "sqlite"}:
            raise RuntimeError("Login throttling requires PostgreSQL or SQLite")

        for bucket_hash, failure_limit in buckets:
            inserted = insert_statement(AuthThrottle).values(
                bucket_hash=bucket_hash,
                attempt_count=1,
                window_started_at=now,
                locked_until=None,
                created_at=now,
                updated_at=now,
            )
            window_expired = AuthThrottle.window_started_at <= now - LOGIN_WINDOW
            incremented_attempts = AuthThrottle.attempt_count + 1
            statement = inserted.on_conflict_do_update(
                index_elements=[AuthThrottle.bucket_hash],
                set_={
                    "attempt_count": case((window_expired, 1), else_=incremented_attempts),
                    "window_started_at": case(
                        (window_expired, now), else_=AuthThrottle.window_started_at
                    ),
                    "locked_until": case(
                        (window_expired, None),
                        (
                            incremented_attempts >= failure_limit,
                            now + LOGIN_LOCKOUT,
                        ),
                        else_=AuthThrottle.locked_until,
                    ),
                    "updated_at": now,
                },
            )
            await session.execute(statement)

    async def login(
        self,
        session: AsyncSession,
        *,
        email: str,
        password: str,
        remote_ip: str,
    ) -> tuple[User, SessionCredentials]:
        normalized_email = email.strip().lower()
        now = utc_now()
        buckets = self._login_buckets(normalized_email, remote_ip)
        if await self._is_login_locked(session, buckets, now):
            raise InvalidCredentialsError

        user = await session.scalar(
            select(User).where(
                User.email == normalized_email,
                User.deleted_at.is_(None),
            )
        )
        stored_hash = user.password_hash if user is not None else None
        candidate_hash = stored_hash or self._dummy_password_hash
        verified = False
        try:
            verified = self._password_hasher.verify(candidate_hash, password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            verified = False

        if user is None or not user.is_active or not verified:
            await self._record_login_failure(session, buckets, now)
            session.add(self._audit("user.login_failed", user.id if user else None))
            await session.commit()
            raise InvalidCredentialsError

        if self._password_hasher.check_needs_rehash(candidate_hash):
            user.password_hash = self._password_hasher.hash(password)
        await session.execute(
            delete(AuthThrottle).where(
                AuthThrottle.bucket_hash.in_([bucket_hash for bucket_hash, _ in buckets])
            )
        )
        credentials = self._new_session(user.id, now)
        session.add(credentials[0])
        session.add(self._audit("user.login_succeeded", user.id))
        await session.commit()
        return user, credentials[1]

    def _new_session(self, user_id: UUID, now: datetime) -> tuple[AuthSession, SessionCredentials]:
        access_token = secrets.token_urlsafe(32)
        refresh_token = secrets.token_urlsafe(32)
        csrf_token = secrets.token_urlsafe(32)
        access_expires_at = now + ACCESS_TOKEN_LIFETIME
        expires_at = now + REFRESH_TOKEN_LIFETIME
        auth_session = AuthSession(
            id=uuid4(),
            user_id=user_id,
            access_token_hash=self._token_hash(access_token),
            refresh_token_hash=self._token_hash(refresh_token),
            csrf_token_hash=self._token_hash(csrf_token),
            access_expires_at=access_expires_at,
            expires_at=expires_at,
            last_used_at=now,
        )
        return auth_session, SessionCredentials(
            session_id=auth_session.id,
            access_token=access_token,
            refresh_token=refresh_token,
            csrf_token=csrf_token,
            access_expires_at=access_expires_at,
            expires_at=expires_at,
        )

    async def resolve_access_token(
        self, session: AsyncSession, access_token: str | None
    ) -> AuthenticatedPrincipal | None:
        if not access_token:
            return None
        result = await session.execute(
            select(AuthSession, User)
            .join(User, User.id == AuthSession.user_id)
            .where(
                AuthSession.access_token_hash == self._token_hash(access_token),
                AuthSession.revoked_at.is_(None),
                AuthSession.access_expires_at > utc_now(),
                AuthSession.expires_at > utc_now(),
                User.is_active.is_(True),
                User.deleted_at.is_(None),
            )
        )
        row = result.first()
        if row is None:
            return None
        auth_session, user = row
        return AuthenticatedPrincipal(user=user, session=auth_session)

    def verify_csrf(self, auth_session: AuthSession, csrf_token: str | None) -> bool:
        return bool(
            csrf_token
            and hmac.compare_digest(auth_session.csrf_token_hash, self._token_hash(csrf_token))
        )

    async def refresh(
        self, session: AsyncSession, *, refresh_token: str, csrf_token: str | None
    ) -> tuple[User, SessionCredentials]:
        hashed_refresh_token = self._token_hash(refresh_token)
        auth_session = await session.scalar(
            select(AuthSession)
            .where(
                AuthSession.refresh_token_hash == hashed_refresh_token,
                AuthSession.revoked_at.is_(None),
            )
            .with_for_update()
        )
        if auth_session is None:
            previous_session = await session.scalar(
                select(AuthSession)
                .where(
                    AuthSession.previous_refresh_token_hash == hashed_refresh_token,
                    AuthSession.revoked_at.is_(None),
                )
                .with_for_update()
            )
            if previous_session is not None:
                previous_session.revoked_at = utc_now()
                session.add(
                    self._audit("session.refresh_replay_detected", previous_session.user_id)
                )
                await session.commit()
            else:
                used_token = await session.scalar(
                    select(AuthRefreshToken).where(
                        AuthRefreshToken.token_hash == hashed_refresh_token
                    )
                )
                if used_token is not None:
                    used_session = await session.get(AuthSession, used_token.auth_session_id)
                    if used_session is not None and used_session.revoked_at is None:
                        used_session.revoked_at = utc_now()
                        session.add(
                            self._audit(
                                "session.refresh_replay_detected",
                                used_session.user_id,
                            )
                        )
                        await session.commit()
            raise InvalidSessionError

        now = utc_now()
        if _as_utc(auth_session.expires_at) <= now or not self.verify_csrf(
            auth_session, csrf_token
        ):
            raise InvalidSessionError
        user = await session.get(User, auth_session.user_id)
        if user is None or not user.is_active or user.deleted_at is not None:
            auth_session.revoked_at = now
            await session.commit()
            raise InvalidSessionError

        new_access_token = secrets.token_urlsafe(32)
        new_refresh_token = secrets.token_urlsafe(32)
        new_csrf_token = secrets.token_urlsafe(32)
        session.add(
            AuthRefreshToken(
                auth_session_id=auth_session.id,
                token_hash=auth_session.refresh_token_hash,
                consumed_at=now,
            )
        )
        auth_session.previous_refresh_token_hash = auth_session.refresh_token_hash
        auth_session.refresh_token_hash = self._token_hash(new_refresh_token)
        auth_session.access_token_hash = self._token_hash(new_access_token)
        auth_session.csrf_token_hash = self._token_hash(new_csrf_token)
        auth_session.access_expires_at = min(
            now + ACCESS_TOKEN_LIFETIME, _as_utc(auth_session.expires_at)
        )
        auth_session.last_used_at = now
        session.add(self._audit("session.refreshed", user.id))
        await session.commit()
        return user, SessionCredentials(
            session_id=auth_session.id,
            access_token=new_access_token,
            refresh_token=new_refresh_token,
            csrf_token=new_csrf_token,
            access_expires_at=auth_session.access_expires_at,
            expires_at=_as_utc(auth_session.expires_at),
        )

    async def revoke_session(
        self, session: AsyncSession, principal: AuthenticatedPrincipal
    ) -> None:
        principal.session.revoked_at = utc_now()
        session.add(self._audit("session.revoked", principal.user.id))
        await session.commit()

    async def revoke_all_sessions(self, session: AsyncSession, user: User) -> None:
        now = utc_now()
        await session.execute(
            update(AuthSession)
            .where(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None))
            .values(revoked_at=now, updated_at=now)
        )
        session.add(self._audit("sessions.revoked_all", user.id))
        await session.commit()

    async def list_sessions(
        self, session: AsyncSession, user: User, current_session_id: UUID
    ) -> list[tuple[AuthSession, bool]]:
        now = utc_now()
        auth_sessions = await session.scalars(
            select(AuthSession)
            .where(
                AuthSession.user_id == user.id,
                AuthSession.revoked_at.is_(None),
                AuthSession.expires_at > now,
            )
            .order_by(AuthSession.created_at.desc())
        )
        return [(item, item.id == current_session_id) for item in auth_sessions]

    async def revoke_other_session(
        self, session: AsyncSession, user: User, session_id: UUID
    ) -> bool:
        auth_session = await session.scalar(
            select(AuthSession).where(
                AuthSession.id == session_id,
                AuthSession.user_id == user.id,
                AuthSession.revoked_at.is_(None),
            )
        )
        if auth_session is None:
            return False
        auth_session.revoked_at = utc_now()
        session.add(self._audit("session.revoked", user.id))
        await session.commit()
        return True

    async def request_password_reset(
        self, session: AsyncSession, email: str
    ) -> PasswordReset | None:
        normalized_email = email.strip().lower()
        user = await session.scalar(
            select(User).where(
                User.email == normalized_email,
                User.is_active.is_(True),
                User.deleted_at.is_(None),
            )
        )
        if user is None:
            return None

        now = utc_now()
        await session.execute(
            update(PasswordResetToken)
            .where(
                PasswordResetToken.user_id == user.id,
                PasswordResetToken.consumed_at.is_(None),
            )
            .values(consumed_at=now)
        )
        raw_token = secrets.token_urlsafe(32)
        session.add(
            PasswordResetToken(
                user_id=user.id,
                token_hash=self._token_hash(raw_token),
                expires_at=now + RESET_TOKEN_LIFETIME,
            )
        )
        session.add(self._audit("user.password_reset_requested", user.id))
        await session.commit()
        return PasswordReset(email=user.email, token=raw_token)

    async def cancel_password_reset(self, session: AsyncSession, token: str) -> None:
        reset_token = await session.scalar(
            select(PasswordResetToken).where(
                PasswordResetToken.token_hash == self._token_hash(token),
                PasswordResetToken.consumed_at.is_(None),
            )
        )
        if reset_token is not None:
            reset_token.consumed_at = utc_now()
            await session.commit()

    async def reset_password(self, session: AsyncSession, *, token: str, new_password: str) -> bool:
        self._validate_new_password(new_password)
        reset_token = await session.scalar(
            select(PasswordResetToken)
            .where(
                PasswordResetToken.token_hash == self._token_hash(token),
                PasswordResetToken.consumed_at.is_(None),
            )
            .with_for_update()
        )
        now = utc_now()
        if reset_token is None or _as_utc(reset_token.expires_at) <= now:
            raise InvalidResetTokenError
        user = await session.get(User, reset_token.user_id)
        if user is None or not user.is_active or user.deleted_at is not None:
            raise InvalidResetTokenError

        user.password_hash = self._password_hasher.hash(new_password)
        await session.execute(
            update(AuthSession)
            .where(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None))
            .values(revoked_at=now, updated_at=now)
        )
        await session.execute(
            update(PasswordResetToken)
            .where(
                PasswordResetToken.user_id == user.id,
                PasswordResetToken.consumed_at.is_(None),
            )
            .values(consumed_at=now)
        )
        session.add(self._audit("user.password_reset_completed", user.id))
        await session.commit()
        return True
