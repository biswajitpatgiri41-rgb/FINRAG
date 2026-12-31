"""Authenticated workspace-scoped document APIs."""

# FastAPI dependencies are declared through Depends defaults throughout this router.
# ruff: noqa: B008

from typing import NoReturn
from urllib.parse import quote
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from finrag_core.authentication.service import AuthenticatedPrincipal, AuthenticationService
from finrag_core.documents.errors import (
    DocumentAccessDeniedError,
    DocumentIntegrityError,
    DocumentNotFoundError,
    DocumentStorageError,
    DocumentTooLargeError,
    DuplicateDocumentError,
    IdempotencyConflictError,
    InvalidDocumentStateError,
    InvalidDocumentUploadError,
    UnsupportedDocumentTypeError,
    WorkspaceStorageQuotaExceededError,
)
from finrag_core.documents.service import DocumentService
from finrag_core.schemas.documents import (
    DocumentDeletionResponse,
    DocumentListResponse,
    DocumentRead,
    DocumentUploadResponse,
    DocumentVersionListResponse,
)
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import StreamingResponse

from finrag_api.core.dependencies import (
    get_authentication_service,
    get_current_principal,
    get_db_session,
    get_document_service,
    require_authenticated_csrf,
)

router = APIRouter(prefix="/workspaces/{workspace_id}/documents", tags=["documents"])


def _raise_document_http_error(error: Exception) -> NoReturn:
    if isinstance(error, ValueError):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The upload request is invalid",
        )
    if isinstance(error, DocumentAccessDeniedError):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Workspace access denied")
    if isinstance(error, DocumentNotFoundError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    if isinstance(error, DocumentTooLargeError):
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail=str(error))
    if isinstance(error, WorkspaceStorageQuotaExceededError):
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail=str(error))
    if isinstance(error, (DuplicateDocumentError, IdempotencyConflictError)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error))
    if isinstance(error, UnsupportedDocumentTypeError):
        raise HTTPException(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail=str(error))
    if isinstance(error, InvalidDocumentUploadError):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error))
    if isinstance(error, InvalidDocumentStateError):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error))
    if isinstance(error, (DocumentStorageError, DocumentIntegrityError)):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Document storage or integrity operation failed",
        )
    raise error


@router.post(
    "",
    response_model=DocumentUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_document(
    workspace_id: UUID,
    request: Request,
    response: Response,
    file: UploadFile = File(...),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    auth: AuthenticationService = Depends(get_authentication_service),
    session: AsyncSession = Depends(get_db_session),
    documents: DocumentService = Depends(get_document_service),
) -> DocumentUploadResponse:
    require_authenticated_csrf(request, principal, auth)
    try:
        result = await documents.upload(
            session,
            workspace_id=workspace_id,
            user_id=principal.user.id,
            source=file.file,
            filename=file.filename or "",
            declared_media_type=file.content_type,
            idempotency_key=idempotency_key,
        )
    except (
        DocumentAccessDeniedError,
        DocumentIntegrityError,
        DocumentNotFoundError,
        DocumentStorageError,
        DocumentTooLargeError,
        DuplicateDocumentError,
        IdempotencyConflictError,
        InvalidDocumentStateError,
        InvalidDocumentUploadError,
        UnsupportedDocumentTypeError,
        WorkspaceStorageQuotaExceededError,
        ValueError,
    ) as exc:
        _raise_document_http_error(exc)
    if not result.created:
        response.status_code = status.HTTP_200_OK
    return DocumentUploadResponse(document=result.document, created=result.created)


@router.get("", response_model=DocumentListResponse)
async def list_documents(
    workspace_id: UUID,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
    documents: DocumentService = Depends(get_document_service),
) -> DocumentListResponse:
    try:
        return await documents.list_documents(
            session,
            workspace_id=workspace_id,
            user_id=principal.user.id,
            limit=limit,
            offset=offset,
        )
    except (DocumentAccessDeniedError, DocumentNotFoundError) as exc:
        _raise_document_http_error(exc)


@router.get("/{document_id}", response_model=DocumentRead)
async def get_document(
    workspace_id: UUID,
    document_id: UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
    documents: DocumentService = Depends(get_document_service),
) -> DocumentRead:
    try:
        return await documents.get_document(
            session,
            workspace_id=workspace_id,
            user_id=principal.user.id,
            document_id=document_id,
        )
    except (DocumentAccessDeniedError, DocumentNotFoundError) as exc:
        _raise_document_http_error(exc)


@router.get("/{document_id}/status", response_model=DocumentRead)
async def get_document_status(
    workspace_id: UUID,
    document_id: UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
    documents: DocumentService = Depends(get_document_service),
) -> DocumentRead:
    return await get_document(
        workspace_id=workspace_id,
        document_id=document_id,
        principal=principal,
        session=session,
        documents=documents,
    )


@router.get("/{document_id}/versions", response_model=DocumentVersionListResponse)
async def list_document_versions(
    workspace_id: UUID,
    document_id: UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
    documents: DocumentService = Depends(get_document_service),
) -> DocumentVersionListResponse:
    try:
        return await documents.list_versions(
            session,
            workspace_id=workspace_id,
            user_id=principal.user.id,
            document_id=document_id,
        )
    except (DocumentAccessDeniedError, DocumentNotFoundError) as exc:
        _raise_document_http_error(exc)


@router.get("/{document_id}/download")
async def download_document(
    workspace_id: UUID,
    document_id: UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
    documents: DocumentService = Depends(get_document_service),
) -> StreamingResponse:
    try:
        download = await documents.download(
            session,
            workspace_id=workspace_id,
            user_id=principal.user.id,
            document_id=document_id,
        )
    except (
        DocumentAccessDeniedError,
        DocumentIntegrityError,
        DocumentNotFoundError,
        DocumentStorageError,
    ) as exc:
        _raise_document_http_error(exc)
    return StreamingResponse(
        download.chunks,
        media_type=download.media_type,
        headers={
            "Cache-Control": "private, no-store",
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(download.filename)}",
            "Content-Length": str(download.byte_size),
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/{document_id}", response_model=DocumentDeletionResponse)
async def delete_document(
    workspace_id: UUID,
    document_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    auth: AuthenticationService = Depends(get_authentication_service),
    session: AsyncSession = Depends(get_db_session),
    documents: DocumentService = Depends(get_document_service),
) -> DocumentDeletionResponse:
    require_authenticated_csrf(request, principal, auth)
    try:
        return await documents.delete(
            session,
            workspace_id=workspace_id,
            user_id=principal.user.id,
            document_id=document_id,
        )
    except (
        DocumentAccessDeniedError,
        DocumentIntegrityError,
        DocumentNotFoundError,
        InvalidDocumentStateError,
    ) as exc:
        _raise_document_http_error(exc)


@router.post(
    "/{document_id}/retry", response_model=DocumentRead, status_code=status.HTTP_202_ACCEPTED
)
async def retry_document_processing(
    workspace_id: UUID,
    document_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    auth: AuthenticationService = Depends(get_authentication_service),
    session: AsyncSession = Depends(get_db_session),
    documents: DocumentService = Depends(get_document_service),
) -> DocumentRead:
    require_authenticated_csrf(request, principal, auth)
    try:
        return await documents.retry(
            session,
            workspace_id=workspace_id,
            user_id=principal.user.id,
            document_id=document_id,
        )
    except (
        DocumentAccessDeniedError,
        DocumentIntegrityError,
        DocumentNotFoundError,
        InvalidDocumentStateError,
    ) as exc:
        _raise_document_http_error(exc)
