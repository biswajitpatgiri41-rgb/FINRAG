from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, status
from finrag_core.persistence.database import Database, DatabaseUnavailableError
from pydantic import BaseModel

from finrag_api.core.config import get_settings


class HealthResponse(BaseModel):
    status: Literal["ok"]
    service: Literal["finrag-api"]


class ReadinessResponse(BaseModel):
    status: Literal["ready"]
    service: Literal["finrag-api"]


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    database_url = get_settings().database_url
    database = Database(database_url.get_secret_value()) if database_url is not None else None
    application.state.database = database
    try:
        yield
    finally:
        if database is not None:
            await database.dispose()
        application.state.database = None


app = FastAPI(title="FINRAG API", version="0.1.0", lifespan=lifespan)


@app.get("/health", tags=["health"])
async def health() -> HealthResponse:
    return HealthResponse(status="ok", service="finrag-api")


@app.get("/ready", tags=["health"], response_model=ReadinessResponse)
async def ready(request: Request) -> ReadinessResponse:
    database = getattr(request.app.state, "database", None)
    if not isinstance(database, Database):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is not configured",
        )
    try:
        await database.check_connection()
    except DatabaseUnavailableError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is unavailable",
        ) from None
    return ReadinessResponse(status="ready", service="finrag-api")
