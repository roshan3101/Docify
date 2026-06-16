from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

@dataclass
class User:
    id: UUID
    email: str
    name: str
    password_hash: str
    avatar_url: str | None = None
    created_at: datetime = field(default_factory=datetime.utcnow)
    updated_at: datetime = field(default_factory=datetime.utcnow)