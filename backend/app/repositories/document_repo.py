from uuid import UUID
from uuid import UUID as PyUUID
import asyncpg
from app.domain.models import Document

class PostgresDocumentRepository:
    
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool
        
    async def create(self, title: str, owner_id: UUID) -> Document:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                INSERT INTO documents (title, owner_id)
                VALUES ($1, $2)
                RETURNING *
                """,
                title, str(owner_id)
            )
            
            return self._to_model(row)
        
    async def get_by_id(self, document_id: UUID) -> Document | None:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT * FROM documents WHERE id = $1 AND deleted_at IS NULL
                """,
                str(document_id)
            )
            
            return self._to_model(row) if row else None
        
    async def list_for_user(self, user_id: UUID) -> list[Document]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT d.* FROM documents d
                JOIN document_permissions dp ON d.id = dp.document_id
                WHERE dp.user_id = $1 AND d.deleted_at IS NULL
                ORDER BY d.updated_at DESC
                """,
                str(user_id)
            )
            
            return [self._to_model(row) for row in rows]
        
    async def update_title(self, document_id: UUID, title: str) -> Document:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                UPDATE documents SET title = $1, updated_at = now()
                WHERE id = $2 AND deleted_at IS NULL
                RETURNING *
                """,
                title, str(document_id)
            )
            
            return self._to_model(row)
        
    async def soft_delete(self, document_id: UUID):
        async with self.pool.acquire() as conn:
            await conn.execute(
                "UPDATE documents SET deleted_at = now() WHERE id = $1",
                str(document_id)
            )
            
    
    def _to_model(self, row) -> Document:
        return Document(
            id=PyUUID(str(row['id'])),
            title=row['title'],
            owner_id=PyUUID(str(row['owner_id'])),
            created_at=row['created_at'],
            updated_at=row['updated_at'],
            deleted_at=row['deleted_at'],
            current_snapshot_id=PyUUID(str(row['current_snapshot_id'])) if row['current_snapshot_id'] else None
        )