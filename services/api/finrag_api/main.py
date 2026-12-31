from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from finrag_core.authentication.service import AuthenticationService
from finrag_core.documents.errors import DocumentStorageError
from finrag_core.documents.jobs import DocumentJobLifecycle
from finrag_core.documents.service import DocumentService
from finrag_core.documents.storage import create_document_storage
from finrag_core.evaluation.cost_tracking import PricingCatalog
from finrag_core.observability import configure_telemetry
from finrag_core.persistence.database import Database, DatabaseUnavailableError
from finrag_core.providers.nvidia import NvidiaChatProvider, NvidiaProviderConfig
from finrag_core.providers.registry import ProviderRegistry
from finrag_mcp.auth import OAuthIntrospectionTokenVerifier
from finrag_mcp.server import MCPRuntime, create_mcp_http_app
from pydantic import BaseModel
from starlette.responses import JSONResponse

from finrag_api.api.v1.auth import router as auth_router
from finrag_api.api.v1.chat import router as chat_router
from finrag_api.api.v1.documents import router as documents_router
from finrag_api.api.v1.providers import router as providers_router
from finrag_api.api.v1.reports import router as reports_router
from finrag_api.api.v1.research import router as research_router
from finrag_api.api.v1.usage import router as usage_router
from finrag_api.core.config import get_settings
from finrag_api.core.logging import configure_logging
from finrag_api.core.middleware import (
    DocumentUploadBodyLimitMiddleware,
    RequestRateLimitMiddleware,
    SecretRedactionAndAuditMiddleware,
)
from finrag_api.core.observability import RequestObservabilityMiddleware
from finrag_api.core.research import ResearchRuntime, create_research_runtime

mcp_runtime = MCPRuntime()


class HealthResponse(BaseModel):
    status: Literal["ok"]
    service: Literal["finrag-api"]


class ReadinessResponse(BaseModel):
    status: Literal["ready"]
    service: Literal["finrag-api"]


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging()
    telemetry_runtime = configure_telemetry(
        service_name="finrag-api",
        endpoint=settings.otel_exporter_otlp_endpoint,
    )
    pricing_catalog = PricingCatalog.load(settings.model_pricing_file)
    database: Database | None = None
    research_runtime: ResearchRuntime | None = None
    provider_registry = ProviderRegistry()
    document_service: DocumentService | None = None
    oauth_verifier: OAuthIntrospectionTokenVerifier | None = None
    try:
        max_upload_bytes = settings.max_upload_mb * 1024 * 1024
        document_storage = create_document_storage(
            backend=settings.document_storage_backend,
            local_root=settings.data_dir / "documents",
            r2_account_id=settings.r2_account_id,
            r2_bucket_name=settings.r2_bucket_name,
            r2_access_key_id=settings.r2_access_key_id,
            r2_secret_access_key=settings.r2_secret_access_key,
        )
        document_service = DocumentService(
            document_storage,
            max_file_size_bytes=max_upload_bytes,
            workspace_quota_bytes=settings.workspace_storage_quota_mb * 1024 * 1024,
            retention_days=settings.document_retention_days,
        )
        if (
            settings.nvidia_primary_api_key is not None
            and settings.nvidia_primary_model is not None
        ):
            provider_registry.register(
                NvidiaChatProvider(NvidiaProviderConfig.from_settings(settings))
            )
        database_url = settings.database_url
        database = (
            Database(
                database_url.get_secret_value(),
                pool_size=settings.database_pool_size,
                max_overflow=settings.database_max_overflow,
                pool_timeout_seconds=settings.database_pool_timeout_seconds,
                pool_recycle_seconds=settings.database_pool_recycle_seconds,
            )
            if database_url is not None
            else None
        )
        if database is not None:
            research_runtime = await create_research_runtime(
                settings,
                provider_registry,
                pricing_catalog,
            )
        authentication_service = (
            AuthenticationService(settings.auth_token_pepper.get_secret_value())
            if settings.auth_token_pepper is not None
            else None
        )
        oauth_config = settings.mcp_oauth_config
        if oauth_config is not None:
            oauth_verifier = OAuthIntrospectionTokenVerifier(oauth_config)
        application.state.database = database
        application.state.authentication_service = authentication_service
        application.state.provider_registry = provider_registry
        application.state.document_service = document_service
        application.state.model_pricing_catalog = pricing_catalog
        application.state.research_runtime = research_runtime
        application.state.research_orchestrator = (
            research_runtime.orchestrator if research_runtime is not None else None
        )
        application.state.mcp_runtime = mcp_runtime
        mcp_runtime.database = database
        mcp_runtime.authentication = authentication_service
        mcp_runtime.document_service = document_service
        mcp_runtime.tool_registry = (
            research_runtime.tool_registry if research_runtime is not None else None
        )
        mcp_runtime.orchestrator = (
            research_runtime.orchestrator if research_runtime is not None else None
        )
        mcp_runtime.oauth_config = oauth_config
        mcp_runtime.oauth_token_verifier = oauth_verifier
        mcp_runtime.allow_session_bearer = settings.mcp_allow_session_bearer
        application.state.document_job_lifecycle = DocumentJobLifecycle()
        yield
    finally:
        try:
            if research_runtime is not None:
                await research_runtime.aclose()
        finally:
            try:
                await provider_registry.aclose()
            finally:
                try:
                    if document_service is not None:
                        await document_service.storage.aclose()
                finally:
                    try:
                        if database is not None:
                            await database.dispose()
                    finally:
                        application.state.database = None
                        application.state.authentication_service = None
                        application.state.provider_registry = None
                        application.state.document_service = None
                        application.state.model_pricing_catalog = None
                        application.state.research_runtime = None
                        application.state.research_orchestrator = None
                        application.state.mcp_runtime = None
                        mcp_runtime.database = None
                        mcp_runtime.authentication = None
                        mcp_runtime.document_service = None
                        mcp_runtime.tool_registry = None
                        mcp_runtime.orchestrator = None
                        mcp_runtime.oauth_config = None
                        mcp_runtime.oauth_token_verifier = None
                        mcp_runtime.allow_session_bearer = False
                        application.state.document_job_lifecycle = None
                        if oauth_verifier is not None:
                            await oauth_verifier.aclose()
                        if telemetry_runtime is not None:
                            telemetry_runtime.shutdown()


app = FastAPI(title="FINRAG API", version="0.1.0", lifespan=lifespan)
app.add_middleware(SecretRedactionAndAuditMiddleware)
app.add_middleware(
    RequestRateLimitMiddleware,
    requests=get_settings().rate_limit_requests,
    window_seconds=get_settings().rate_limit_window_seconds,
)
app.add_middleware(
    DocumentUploadBodyLimitMiddleware,
    max_body_bytes=get_settings().max_upload_mb * 1024 * 1024 + 2 * 1024 * 1024,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[get_settings().web_origin.rstrip("/")],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "X-CSRF-Token", "Idempotency-Key", "X-Correlation-ID"],
    expose_headers=["X-Correlation-ID"],
)
app.add_middleware(RequestObservabilityMiddleware)
app.include_router(auth_router, prefix="/api/v1")
app.include_router(research_router, prefix="/api/v1")
app.include_router(reports_router, prefix="/api/v1")
app.include_router(chat_router, prefix="/api/v1")
app.include_router(documents_router, prefix="/api/v1")
app.include_router(providers_router, prefix="/api/v1")
app.include_router(usage_router, prefix="/api/v1")


@app.exception_handler(RequestValidationError)
async def request_validation_error(_: Request, exception: RequestValidationError) -> JSONResponse:
    errors = [
        {key: value for key, value in error.items() if key != "input"}
        for error in exception.errors()
    ]
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={"detail": jsonable_encoder(errors)},
    )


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
    document_service = getattr(request.app.state, "document_service", None)
    if not isinstance(document_service, DocumentService):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Document storage is not configured",
        )
    try:
        await document_service.storage.check_connection()
    except DocumentStorageError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Document storage is unavailable",
        ) from None
    return ReadinessResponse(status="ready", service="finrag-api")


mcp_http_app = create_mcp_http_app(mcp_runtime)
app.mount("/", mcp_http_app, name="mcp")
