from uuid import UUID, uuid4
from uuid import UUID as PyUUID
from datetime import datetime
import asyncpg
import redis.asyncio as aioredis
from app.domain.models import Permission, Role
from app.config import settings


class PostgresPermissionRepository:
    
    def __init__(self, pool: asyncpg.Pool, redis: aioredis.Redis):
        self.pool = pool
        self.redis = redis
        
    async def get_role(self, document_id: UUID, user_id: UUID) -> Role | None:
        cache_key = f"permission:{document_id}:{user_id}"
        
        cached = await self.redis.get(cache_key)
        if cached:
            return Role(cached)
        
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT role FROM document_permissions
                WHERE document_id = $1 AND user_id = $2
                """,
                str(document_id), str(user_id)
            )

            if not row:
                return None
            
            role = Role(row["role"])
            await self.redis.set(cache_key, role.value, ex=settings.PERMISSION_CACHE_TTL)
            
            return role
        
    async def grant(self, document_id: UUID, user_id: UUID, role: Role, granted_by: UUID) -> Permission:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                INSERT INTO document_permissions (id, document_id, user_id, role, granted_by)
                VALUES ($1, $2, $3, $4, $5)
                ON CONFLICT (document_id, user_id) 
                DO UPDATE SET role = EXCLUDED.role
                RETURNING *
                """,
                str(uuid4()), str(document_id), str(user_id), role.value, str(granted_by)
            )
            
            return self._to_model(row)
    
    async def revoke(self, document_id: UUID, user_id: UUID):
        
        cache_key = f"permission:{document_id}:{user_id}"
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                DELETE FROM document_permissions
                WHERE document_id = $1 AND user_id = $2
                """,
                str(document_id), str(user_id)
            )
            await self.redis.delete(cache_key)
            
    
    async def list_for_document(self, document_id: UUID) -> list[Permission]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT * FROM document_permissions
                WHERE document_id = $1
                """,
                str(document_id)
            )
            return [self._to_model(row) for row in rows]
        
    
    def _to_model(self, row) -> Permission:
        return Permission(
            id=PyUUID(str(row["id"])),
            document_id=PyUUID(str(row["document_id"])),
            user_id=PyUUID(str(row["user_id"])),
            role=Role(row["role"]),
            granted_by=PyUUID(str(row["granted_by"])),
            granted_at=row["granted_at"]
        )