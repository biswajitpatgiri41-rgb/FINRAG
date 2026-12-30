"""FastAPI dependency providers for services and repositories."""

from collections.abc import AsyncIterator

from fastapi import HTTPException, Request, status
from finrag_core.persistence.database import Database
from sqlalchemy.ext.asyncio import AsyncSession


def get_database(request: Request) -> Database:
    database = getattr(request.app.state, "database", None)
    if not isinstance(database, Database):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is not configured",
        )
    return database


async def get_db_session(request: Request) -> AsyncIterator[AsyncSession]:
    database = get_database(request)
    async with database.session_factory() as session, session.begin():
        yield session
