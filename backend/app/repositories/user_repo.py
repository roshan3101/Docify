from uuid import UUID
from uuid import UUID as PyUUID
import asyncpg
from app.domain.models import User
from app.repositories.base import UserRepositoryBase

class PostgresUserRepository(UserRepositoryBase):
    
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool
        
    async def create(
        self,
        email: str,
        name: str,
        password_hash: str
    ) -> User:
        
        async with self.pool.acquire() as conn:
            
            row = await conn.fetchrow(
                """
                INSERT INTO users (email, name, password_hash)
                VALUES ($1, $2, $3)
                RETURNING *
                """,
                email, name, password_hash
            )
            
            return self._to_model(row)
        
    async def get_by_email(self, email: str) -> User | None:
        
        async with self.pool.acquire() as conn:
            
            row = await conn.fetchrow(
                "SELECT * FROM users WHERE email = $1", email
            )
            
            return self._to_model(row) if row else None
        
    async def get_by_id(self, user_id: UUID) -> User | None:
        
        async with self.pool.acquire() as conn:
            
            row = await conn.fetchrow(
                "SELECT * FROM users WHERE id = $1", str(user_id)
            )
            
            return self._to_model(row) if row else None
        
    def _to_model(self, row) -> User:
        return User(
            id=PyUUID(str(row["id"])),
            email=row["email"],
            name=row["name"],
            password_hash=row["password_hash"],
            avatar_url=row["avatar_url"],
            created_at=row["created_at"],
            updated_at=row["updated_at"]
        )