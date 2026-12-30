from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr, field_validator


class WorkspaceRole(StrEnum):
    OWNER = "OWNER"
    ADMIN = "ADMIN"
    RESEARCHER = "RESEARCHER"
    VIEWER = "VIEWER"


class RegistrationRequest(BaseModel):
    email: EmailStr
    display_name: str = Field(min_length=1, max_length=200)
    password: SecretStr

    @field_validator("display_name", mode="before")
    @classmethod
    def trim_display_name(cls, value: object) -> object:
        if not isinstance(value, str):
            raise ValueError("Display name must be text")  # noqa: TRY004 - Pydantic validation
        return value.strip()

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: SecretStr) -> SecretStr:
        password = value.get_secret_value()
        if len(password) < 12:
            raise ValueError("Password must contain at least 12 characters")
        if len(password.encode("utf-8")) > 1024:
            raise ValueError("Password must not exceed 1024 UTF-8 bytes")
        return value


class LoginRequest(BaseModel):
    email: EmailStr
    password: SecretStr

    @field_validator("password")
    @classmethod
    def limit_password_size(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value().encode("utf-8")) > 1024:
            raise ValueError("Password must not exceed 1024 UTF-8 bytes")
        return value


class PasswordResetRequest(BaseModel):
    email: EmailStr


class PasswordResetApplyRequest(BaseModel):
    token: SecretStr
    new_password: SecretStr

    @field_validator("token")
    @classmethod
    def validate_token(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value() or len(value.get_secret_value()) > 128:
            raise ValueError("Reset token is invalid")
        return value

    @field_validator("new_password")
    @classmethod
    def validate_password(cls, value: SecretStr) -> SecretStr:
        password = value.get_secret_value()
        if len(password) < 12:
            raise ValueError("Password must contain at least 12 characters")
        if len(password.encode("utf-8")) > 1024:
            raise ValueError("Password must not exceed 1024 UTF-8 bytes")
        return value


class MessageResponse(BaseModel):
    message: str


class CsrfTokenResponse(BaseModel):
    csrf_token: str


class AuthenticatedUserResponse(BaseModel):
    id: UUID
    email: EmailStr
    display_name: str


class LoginResponse(BaseModel):
    user: AuthenticatedUserResponse
    access_expires_at: datetime


class SessionRead(BaseModel):
    id: UUID
    created_at: datetime
    access_expires_at: datetime
    expires_at: datetime
    last_used_at: datetime | None
    current: bool

    model_config = ConfigDict(from_attributes=True)


class WorkspaceCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    slug: str = Field(min_length=1, max_length=100, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

    @field_validator("name", mode="before")
    @classmethod
    def trim_name(cls, value: object) -> object:
        if not isinstance(value, str):
            raise ValueError("Workspace name must be text")  # noqa: TRY004 - Pydantic validation
        return value.strip()


class WorkspaceRead(BaseModel):
    id: UUID
    name: str
    slug: str
    role: WorkspaceRole
    created_at: datetime


class WorkspaceInvitationRequest(BaseModel):
    email: EmailStr
    role: WorkspaceRole

    @field_validator("role")
    @classmethod
    def prohibit_owner_invitation(cls, value: WorkspaceRole) -> WorkspaceRole:
        if value is WorkspaceRole.OWNER:
            raise ValueError("Workspace ownership cannot be assigned by invitation")
        return value


class WorkspaceInvitationRead(BaseModel):
    id: UUID
    email: EmailStr
    role: WorkspaceRole
    expires_at: datetime


class WorkspaceInvitationAcceptRequest(BaseModel):
    token: SecretStr

    @field_validator("token")
    @classmethod
    def validate_token(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value() or len(value.get_secret_value()) > 128:
            raise ValueError("Invitation token is invalid")
        return value


class WorkspaceMemberRead(BaseModel):
    user_id: UUID
    email: EmailStr
    display_name: str
    role: WorkspaceRole
    joined_at: datetime


class WorkspaceMemberRoleRequest(BaseModel):
    role: WorkspaceRole

    @field_validator("role")
    @classmethod
    def prohibit_owner_assignment(cls, value: WorkspaceRole) -> WorkspaceRole:
        if value is WorkspaceRole.OWNER:
            raise ValueError("Workspace ownership cannot be assigned as a member role")
        return value


class WorkspaceMemberListResponse(BaseModel):
    members: list[WorkspaceMemberRead]


class WorkspaceListResponse(BaseModel):
    workspaces: list[WorkspaceRead]


class SessionListResponse(BaseModel):
    sessions: list[SessionRead]
