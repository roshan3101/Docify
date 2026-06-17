import json
from uuid import UUID, uuid4
from uuid import UUID as PyUUID
import asyncpg

from app.domain.commands import Command
from app.domain.models import DocumentEvent
    

class EventRepository:
    
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool
        
    async def append(
        self,
        document_id: UUID,
        user_id: UUID,
        command: Command,
        client_seq: int,
        sequence_number: int | None = None
    ) -> DocumentEvent:
        
        async with self.pool.acquire() as conn:
            if sequence_number is None:
                sequence_number = await conn.fetchval(
                    """
                    SELECT COALESCE(MAX(sequence_number), 0) + 1
                    FROM document_events
                    WHERE document_id = $1
                    """,
                    str(document_id)
                )
                
            row = await conn.fetchrow(
                """
                INSERT INTO document_events (
                    id, document_id, user_id, sequence_number, operation_type,
                    operation_payload, client_seq, idempotency_key, parent_event_id
                )
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
                ON CONFLICT (document_id, idempotency_key) DO NOTHING
                RETURNING *
                """,
                str(uuid4()),
                str(document_id),
                str(user_id),
                sequence_number,
                command.operation_type,
                json.dumps(command.to_payload()),
                client_seq,
                command.idempotency_key,
                str(command.parent_event_id) if command.parent_event_id else None
            )
            
            if row is None:
                row = await conn.fetchrow(
                    """
                    SELECT * FROM document_events
                    WHERE document_id = $1 AND idempotency_key = $2
                    """,
                    str(document_id),
                    command.idempotency_key
                )
                
            return self._to_model(row)
        
    
    async def get_since(
        self, document_id: UUID, after_sequence: int=0
    ) -> list[DocumentEvent]:
        
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT * FROM document_events
                WHERE document_id = $1 AND sequence_number > $2
                ORDER BY sequence_number ASC
                """,
                str(document_id),
                after_sequence
            )
            
            return [self._to_model(row) for row in rows]
        
        
    async def get_latest_sequence(self, document_id: UUID) -> int:
        async with self.pool.acquire() as conn:
            val = await conn.fetchval(
                """
                SELECT COALESCE(MAX(sequence_number), 0)
                FROM document_events
                WHERE document_id = $1
                """,
                str(document_id)
            )
            return val
    
    
    def _to_model(self, row) -> DocumentEvent:
        payload = row["operation_payload"]
        if isinstance(payload, str):
            payload = json.loads(payload)
            
        return DocumentEvent(
            id=PyUUID(str(row["id"])),
            document_id=PyUUID(str(row["document_id"])),
            user_id=PyUUID(str(row["user_id"])),
            sequence_number=row["sequence_number"],
            operation_type=row["operation_type"],
            operation_payload=payload,
            client_seq=row["client_seq"],
            idempotency_key=row["idempotency_key"],
            parent_event_id=PyUUID(str(row["parent_event_id"])) if row["parent_event_id"] else None,
            created_at=row["created_at"]
        )