from abc import ABC, abstractmethod
from uuid import UUID
from app.domain.models import User

class UserRepositoryBase(ABC):
    
    @abstractmethod
    async def create(
        self,
        email: str,
        name: str,
        password_hash: str
    ) -> User:
        pass
    
    @abstractmethod
    async def get_by_email(self, email: str) -> User | None:
        pass
    
    @abstractmethod
    async def get_by_id(self, user_id: UUID) -> User | None:
        pass