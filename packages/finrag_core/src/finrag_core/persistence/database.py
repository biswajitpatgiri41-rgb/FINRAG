import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from ipaddress import ip_address

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

logger = logging.getLogger(__name__)


def _database_connect_args(database_url: str) -> dict[str, object]:
    connect_args: dict[str, object] = {"timeout": 10}
    url = make_url(database_url)
    if url.get_backend_name() != "postgresql":
        return connect_args

    host = url.host
    if host is None:
        raise ValueError("PostgreSQL DATABASE_URL must specify an explicit host")
    normalized_host = host.rstrip(".").casefold()
    try:
        is_loopback = ip_address(normalized_host).is_loopback
    except ValueError:
        is_loopback = normalized_host == "localhost" or normalized_host.endswith(".localhost")
    if is_loopback:
        return connect_args

    sslmode = url.query.get("sslmode")
    if sslmode is not None:
        if not isinstance(sslmode, str) or sslmode.casefold() != "verify-full":
            raise ValueError("Remote PostgreSQL connections require sslmode=verify-full")
        return connect_args

    connect_args["ssl"] = "verify-full"
    return connect_args


class DatabaseUnavailableError(RuntimeError):
    """Raised when the database cannot complete a health check."""


class Database:
    def __init__(
        self,
        database_url: str,
        *,
        pool_size: int = 5,
        max_overflow: int = 10,
        pool_timeout_seconds: float = 30,
        pool_recycle_seconds: int = 1800,
    ) -> None:
        if pool_size < 1 or max_overflow < 0:
            raise ValueError("Database pool size must be positive and overflow non-negative")
        if not 0 < pool_timeout_seconds <= 120 or not 60 <= pool_recycle_seconds <= 86400:
            raise ValueError("Database pool timeout or recycle value is outside supported bounds")
        engine_options: dict[str, object] = {
            "pool_pre_ping": True,
            "connect_args": _database_connect_args(database_url),
        }
        if make_url(database_url).get_backend_name() == "postgresql":
            engine_options.update(
                pool_size=pool_size,
                max_overflow=max_overflow,
                pool_timeout=pool_timeout_seconds,
                pool_recycle=pool_recycle_seconds,
            )
        self.engine: AsyncEngine = create_async_engine(database_url, **engine_options)
        self.session_factory = async_sessionmaker(
            self.engine, class_=AsyncSession, expire_on_commit=False
        )

    async def check_connection(self) -> None:
        try:
            async with self.engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
        except SQLAlchemyError as exc:
            logger.error("Database health check failed (%s)", type(exc).__name__)
            raise DatabaseUnavailableError("Database health check failed") from exc

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[AsyncSession]:
        async with self.session_factory() as session, session.begin():
            yield session

    async def dispose(self) -> None:
        await self.engine.dispose()
