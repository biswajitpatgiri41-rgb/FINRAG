from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ORMReadModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class UserRead(ORMReadModel):
    id: UUID
    email: str
    display_name: str
    is_active: bool


class WorkspaceCreate(BaseModel):
    owner_user_id: UUID
    name: str = Field(min_length=1, max_length=200)
    slug: str = Field(min_length=1, max_length=100, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class WorkspaceRead(ORMReadModel):
    id: UUID
    owner_user_id: UUID
    name: str
    slug: str
    created_at: datetime
    updated_at: datetime


class DocumentRead(ORMReadModel):
    id: UUID
    workspace_id: UUID
    original_filename: str
    media_type: str
    status: str
    created_at: datetime
    updated_at: datetime


class ModelProviderConfigurationRead(ORMReadModel):
    id: UUID
    provider_name: str
    configuration_name: str
    model_name: str
    base_url: str | None


class MCPAccessCredentialRead(ORMReadModel):
    id: UUID
    connection_id: UUID
    label: str
    expires_at: datetime | None = None
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None
