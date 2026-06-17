from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID
from enum import Enum

@dataclass
class User:
    id: UUID
    email: str
    name: str
    password_hash: str
    avatar_url: str | None = None
    created_at: datetime = field(default_factory=datetime.utcnow)
    updated_at: datetime = field(default_factory=datetime.utcnow)
    
class Role(str, Enum):
    OWNER = "OWNER"
    EDITOR = "EDITOR"
    COMMENTER = "COMMENTER"
    VIEWER = "VIEWER"
    
@dataclass
class Document:
    id: UUID
    title: str
    owner_id: UUID
    created_at: datetime = field(default_factory=datetime.utcnow)
    updated_at: datetime = field(default_factory=datetime.utcnow)
    deleted_at: datetime | None = None
    current_snapshot_id: UUID | None = None
    
@dataclass
class Permission:
    id: UUID
    document_id: UUID
    user_id: UUID
    role: Role
    granted_by: UUID
    granted_at: datetime = field(default_factory=datetime.utcnow)