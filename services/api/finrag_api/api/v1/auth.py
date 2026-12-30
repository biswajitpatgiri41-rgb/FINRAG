"""Authentication, session, and workspace authorization endpoints."""

# FastAPI dependencies are declared through Depends defaults throughout this router.
# ruff: noqa: B008

import hmac
import secrets
from datetime import UTC, datetime
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from finrag_core.authentication.schemas import (
    AuthenticatedUserResponse,
    CsrfTokenResponse,
    LoginRequest,
    LoginResponse,
    MessageResponse,
    PasswordResetApplyRequest,
    PasswordResetRequest,
    RegistrationRequest,
    SessionListResponse,
    SessionRead,
    WorkspaceCreateRequest,
    WorkspaceInvitationAcceptRequest,
    WorkspaceInvitationRead,
    WorkspaceInvitationRequest,
    WorkspaceListResponse,
    WorkspaceMemberListResponse,
    WorkspaceMemberRead,
    WorkspaceMemberRoleRequest,
    WorkspaceRead,
    WorkspaceRole,
)
from finrag_core.authentication.service import (
    AuthenticatedPrincipal,
    AuthenticationService,
    InvalidCredentialsError,
    InvalidResetTokenError,
    InvalidSessionError,
    SessionCredentials,
)
from finrag_core.authentication.workspaces import (
    InsufficientWorkspaceRoleError,
    InvalidInvitationError,
    WorkspaceAuthorizationService,
)
from finrag_core.persistence.models import Workspace
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from finrag_api.core.config import get_settings
from finrag_api.core.dependencies import (
    get_authentication_service,
    get_current_principal,
    get_db_session,
    require_same_origin,
)
from finrag_api.core.email import EmailDeliveryError, SMTPEmailSender

router = APIRouter(prefix="/auth", tags=["authentication"])
workspace_authorization = WorkspaceAuthorizationService()

ACCESS_COOKIE = "finrag_access"
REFRESH_COOKIE = "finrag_refresh"
CSRF_COOKIE = "finrag_csrf"
ACCESS_COOKIE_PATH = "/"
REFRESH_COOKIE_PATH = "/api/v1/auth"


def _set_auth_cookies(response: Response, credentials: SessionCredentials) -> None:
    settings = get_settings()
    response.set_cookie(
        ACCESS_COOKIE,
        credentials.access_token,
        max_age=max(0, int((credentials.access_expires_at - datetime.now(UTC)).total_seconds())),
        httponly=True,
        secure=settings.session_cookie_secure,
        samesite="lax",
        path=ACCESS_COOKIE_PATH,
    )
    response.set_cookie(
        REFRESH_COOKIE,
        credentials.refresh_token,
        max_age=max(0, int((credentials.expires_at - datetime.now(UTC)).total_seconds())),
        httponly=True,
        secure=settings.session_cookie_secure,
        samesite="lax",
        path=REFRESH_COOKIE_PATH,
    )
    response.set_cookie(
        CSRF_COOKIE,
        credentials.csrf_token,
        max_age=max(0, int((credentials.expires_at - datetime.now(UTC)).total_seconds())),
        httponly=False,
        secure=settings.session_cookie_secure,
        samesite="lax",
        path=ACCESS_COOKIE_PATH,
    )


def _clear_auth_cookies(response: Response) -> None:
    settings = get_settings()
    for name, path, httponly in (
        (ACCESS_COOKIE, ACCESS_COOKIE_PATH, True),
        (REFRESH_COOKIE, REFRESH_COOKIE_PATH, True),
        (CSRF_COOKIE, ACCESS_COOKIE_PATH, False),
    ):
        response.delete_cookie(
            name,
            path=path,
            httponly=httponly,
            secure=settings.session_cookie_secure,
            samesite="lax",
        )


def _require_csrf(
    request: Request, principal: AuthenticatedPrincipal, auth: AuthenticationService
) -> str:
    require_same_origin(request)
    cookie_token = request.cookies.get(CSRF_COOKIE)
    header_token = request.headers.get("X-CSRF-Token")
    if (
        not cookie_token
        or not header_token
        or not hmac.compare_digest(cookie_token, header_token)
        or not auth.verify_csrf(principal.session, header_token)
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="CSRF validation failed",
        )
    return header_token


def _workspace_read(workspace: Workspace, role: WorkspaceRole) -> WorkspaceRead:
    return WorkspaceRead(
        id=workspace.id,
        name=workspace.name,
        slug=workspace.slug,
        role=role,
        created_at=workspace.created_at,
    )


def _http_workspace_error(_: InsufficientWorkspaceRoleError) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Workspace access denied",
    )


@router.post(
    "/register",
    response_model=MessageResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register(
    body: RegistrationRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    auth: AuthenticationService = Depends(get_authentication_service),
) -> MessageResponse:
    require_same_origin(request)
    await auth.register(
        session,
        email=str(body.email),
        display_name=body.display_name,
        password=body.password.get_secret_value(),
    )
    return MessageResponse(message="If registration is available, the account has been created.")


@router.post("/login", response_model=LoginResponse)
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db_session),
    auth: AuthenticationService = Depends(get_authentication_service),
) -> LoginResponse:
    require_same_origin(request)
    try:
        user, credentials = await auth.login(
            session,
            email=str(body.email),
            password=body.password.get_secret_value(),
            remote_ip=request.client.host if request.client else "unknown",
        )
    except InvalidCredentialsError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        ) from None
    _set_auth_cookies(response, credentials)
    return LoginResponse(
        user=AuthenticatedUserResponse(
            id=user.id,
            email=user.email,
            display_name=user.display_name,
        ),
        access_expires_at=credentials.access_expires_at,
    )


@router.post("/refresh", response_model=LoginResponse)
async def refresh(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db_session),
    auth: AuthenticationService = Depends(get_authentication_service),
) -> LoginResponse:
    require_same_origin(request)
    csrf_cookie = request.cookies.get(CSRF_COOKIE)
    csrf_header = request.headers.get("X-CSRF-Token")
    refresh_token = request.cookies.get(REFRESH_COOKIE)
    if (
        not csrf_cookie
        or not csrf_header
        or not hmac.compare_digest(csrf_cookie, csrf_header)
        or not refresh_token
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF validation failed")
    try:
        user, credentials = await auth.refresh(
            session,
            refresh_token=refresh_token,
            csrf_token=csrf_header,
        )
    except InvalidSessionError:
        _clear_auth_cookies(response)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session is invalid or expired",
        ) from None
    _set_auth_cookies(response, credentials)
    return LoginResponse(
        user=AuthenticatedUserResponse(
            id=user.id,
            email=user.email,
            display_name=user.display_name,
        ),
        access_expires_at=credentials.access_expires_at,
    )


@router.post("/logout", response_model=MessageResponse)
async def logout(
    request: Request,
    response: Response,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
    auth: AuthenticationService = Depends(get_authentication_service),
) -> MessageResponse:
    _require_csrf(request, principal, auth)
    await auth.revoke_session(session, principal)
    _clear_auth_cookies(response)
    return MessageResponse(message="Signed out.")


@router.get("/me", response_model=AuthenticatedUserResponse)
async def current_user(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> AuthenticatedUserResponse:
    return AuthenticatedUserResponse(
        id=principal.user.id,
        email=principal.user.email,
        display_name=principal.user.display_name,
    )


@router.get("/csrf", response_model=CsrfTokenResponse)
async def csrf_token(
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    auth: AuthenticationService = Depends(get_authentication_service),
) -> CsrfTokenResponse:
    token = request.cookies.get(CSRF_COOKIE)
    if not token or not auth.verify_csrf(principal.session, token):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF validation failed")
    return CsrfTokenResponse(csrf_token=token)


@router.post("/password-reset/request", response_model=MessageResponse)
async def request_password_reset(
    body: PasswordResetRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    auth: AuthenticationService = Depends(get_authentication_service),
) -> MessageResponse:
    require_same_origin(request)
    settings = get_settings()
    try:
        mailer = SMTPEmailSender(settings)
    except EmailDeliveryError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Password reset email delivery is unavailable",
        ) from None
    reset = await auth.request_password_reset(session, str(body.email))
    token = reset.token if reset else secrets.token_urlsafe(32)
    recipient = reset.email if reset is not None else str(body.email)
    link = f"{settings.reset_link_base_url}/reset-password#token={quote(token)}"
    try:
        await mailer.send(
            recipient,
            "FINRAG password reset",
            f"If this address has a FINRAG account, use this link to reset its password:\n\n{link}\n\n"
            "The link expires in 30 minutes. If you did not request this, ignore this message.",
        )
    except EmailDeliveryError:
        if reset is not None:
            await auth.cancel_password_reset(session, reset.token)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Password reset email could not be delivered",
        ) from None
    return MessageResponse(
        message="If the account exists, password reset instructions have been sent."
    )


@router.post("/password-reset/apply", response_model=MessageResponse)
async def apply_password_reset(
    body: PasswordResetApplyRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    auth: AuthenticationService = Depends(get_authentication_service),
) -> MessageResponse:
    require_same_origin(request)
    try:
        await auth.reset_password(
            session,
            token=body.token.get_secret_value(),
            new_password=body.new_password.get_secret_value(),
        )
    except InvalidResetTokenError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Reset token is invalid or expired",
        ) from None
    return MessageResponse(message="Password updated. Sign in again on your devices.")


@router.get("/sessions", response_model=SessionListResponse)
async def list_sessions(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
    auth: AuthenticationService = Depends(get_authentication_service),
) -> SessionListResponse:
    sessions = await auth.list_sessions(session, principal.user, principal.session.id)
    return SessionListResponse(
        sessions=[
            SessionRead(
                id=item.id,
                created_at=item.created_at,
                access_expires_at=item.access_expires_at,
                expires_at=item.expires_at,
                last_used_at=item.last_used_at,
                current=current,
            )
            for item, current in sessions
        ]
    )


@router.delete("/sessions/{session_id}", response_model=MessageResponse)
async def revoke_session(
    session_id: UUID,
    request: Request,
    response: Response,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
    auth: AuthenticationService = Depends(get_authentication_service),
) -> MessageResponse:
    _require_csrf(request, principal, auth)
    if not await auth.revoke_other_session(session, principal.user, session_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    if session_id == principal.session.id:
        _clear_auth_cookies(response)
    return MessageResponse(message="Session revoked.")


@router.get("/workspaces", response_model=WorkspaceListResponse)
async def list_workspaces(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> WorkspaceListResponse:
    workspaces = await workspace_authorization.list_accessible(session, principal.user.id)
    return WorkspaceListResponse(
        workspaces=[_workspace_read(workspace, role) for workspace, role in workspaces]
    )


@router.post("/workspaces", response_model=WorkspaceRead, status_code=status.HTTP_201_CREATED)
async def create_workspace(
    body: WorkspaceCreateRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
    auth: AuthenticationService = Depends(get_authentication_service),
) -> WorkspaceRead:
    _require_csrf(request, principal, auth)
    try:
        authorized = await workspace_authorization.create_workspace(
            session,
            owner=principal.user,
            name=body.name,
            slug=body.slug,
        )
    except IntegrityError:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Workspace name is unavailable",
        ) from None
    return _workspace_read(authorized.workspace, authorized.role)


@router.get(
    "/workspaces/{workspace_id}/members",
    response_model=WorkspaceMemberListResponse,
)
async def list_workspace_members(
    workspace_id: UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> WorkspaceMemberListResponse:
    try:
        members = await workspace_authorization.list_members(
            session,
            user_id=principal.user.id,
            workspace_id=workspace_id,
        )
    except InsufficientWorkspaceRoleError as error:
        raise _http_workspace_error(error) from None
    return WorkspaceMemberListResponse(
        members=[
            WorkspaceMemberRead(
                user_id=user.id,
                email=user.email,
                display_name=user.display_name,
                role=role,
                joined_at=joined_at,
            )
            for user, role, joined_at in members
        ]
    )


@router.post(
    "/workspaces/{workspace_id}/invitations",
    response_model=WorkspaceInvitationRead,
    status_code=status.HTTP_201_CREATED,
)
async def invite_workspace_member(
    workspace_id: UUID,
    body: WorkspaceInvitationRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
    auth: AuthenticationService = Depends(get_authentication_service),
) -> WorkspaceInvitationRead:
    _require_csrf(request, principal, auth)
    try:
        await workspace_authorization.authorize(
            session,
            user_id=principal.user.id,
            workspace_id=workspace_id,
            allowed_roles={WorkspaceRole.OWNER, WorkspaceRole.ADMIN},
        )
    except InsufficientWorkspaceRoleError as error:
        raise _http_workspace_error(error) from None
    settings = get_settings()
    try:
        mailer = SMTPEmailSender(settings)
    except EmailDeliveryError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Invitation email delivery is unavailable",
        ) from None
    try:
        issue = await workspace_authorization.invite(
            session,
            actor_user_id=principal.user.id,
            workspace_id=workspace_id,
            email=str(body.email),
            role_name=body.role,
        )
    except InsufficientWorkspaceRoleError as error:
        raise _http_workspace_error(error) from None
    except InvalidInvitationError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An active invitation or membership already exists",
        ) from None
    try:
        invitation_link = (
            f"{settings.reset_link_base_url}/accept-invitation#token={quote(issue.token)}"
        )
        await mailer.send(
            str(body.email),
            "FINRAG workspace invitation",
            f"You have been invited to join a FINRAG workspace as {body.role.value}.\n\n"
            f"Accept the invitation: {invitation_link}\n\nThis link expires in 7 days.",
        )
    except EmailDeliveryError:
        await workspace_authorization.revoke_invitation(
            session,
            actor_user_id=principal.user.id,
            workspace_id=workspace_id,
            invitation_id=issue.invitation.id,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Invitation email could not be delivered",
        ) from None
    return WorkspaceInvitationRead(
        id=issue.invitation.id,
        email=issue.invitation.email,
        role=body.role,
        expires_at=issue.invitation.expires_at,
    )


@router.post("/invitations/accept", response_model=MessageResponse)
async def accept_workspace_invitation(
    body: WorkspaceInvitationAcceptRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
    auth: AuthenticationService = Depends(get_authentication_service),
) -> MessageResponse:
    _require_csrf(request, principal, auth)
    try:
        await workspace_authorization.accept_invitation(
            session,
            user=principal.user,
            token=body.token.get_secret_value(),
        )
    except InvalidInvitationError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invitation is invalid or expired",
        ) from None
    return MessageResponse(message="Workspace invitation accepted.")


@router.delete(
    "/workspaces/{workspace_id}/invitations/{invitation_id}",
    response_model=MessageResponse,
)
async def revoke_workspace_invitation(
    workspace_id: UUID,
    invitation_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
    auth: AuthenticationService = Depends(get_authentication_service),
) -> MessageResponse:
    _require_csrf(request, principal, auth)
    try:
        revoked = await workspace_authorization.revoke_invitation(
            session,
            actor_user_id=principal.user.id,
            workspace_id=workspace_id,
            invitation_id=invitation_id,
        )
    except InsufficientWorkspaceRoleError as error:
        raise _http_workspace_error(error) from None
    if not revoked:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invitation not found",
        )
    return MessageResponse(message="Workspace invitation revoked.")


@router.patch(
    "/workspaces/{workspace_id}/members/{member_user_id}",
    response_model=MessageResponse,
)
async def change_workspace_member_role(
    workspace_id: UUID,
    member_user_id: UUID,
    body: WorkspaceMemberRoleRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
    auth: AuthenticationService = Depends(get_authentication_service),
) -> MessageResponse:
    _require_csrf(request, principal, auth)
    try:
        await workspace_authorization.change_member_role(
            session,
            actor_user_id=principal.user.id,
            workspace_id=workspace_id,
            member_user_id=member_user_id,
            role_name=body.role,
        )
    except InsufficientWorkspaceRoleError as error:
        raise _http_workspace_error(error) from None
    return MessageResponse(message="Workspace role updated.")


@router.delete(
    "/workspaces/{workspace_id}/members/{member_user_id}",
    response_model=MessageResponse,
)
async def remove_workspace_member(
    workspace_id: UUID,
    member_user_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
    auth: AuthenticationService = Depends(get_authentication_service),
) -> MessageResponse:
    _require_csrf(request, principal, auth)
    try:
        removed = await workspace_authorization.remove_member(
            session,
            actor_user_id=principal.user.id,
            workspace_id=workspace_id,
            member_user_id=member_user_id,
        )
    except InsufficientWorkspaceRoleError as error:
        raise _http_workspace_error(error) from None
    if not removed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found")
    return MessageResponse(message="Workspace member removed.")
