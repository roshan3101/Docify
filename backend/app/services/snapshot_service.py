import json
from uuid import UUID, uuid4
from uuid import UUID as PyUUID
import asyncpg

from app.repositories.event_repo import EventRepository, DocumentEvent
from app.factories.operation_factory import OperationFactory
from app.config import settings
from app.domain.models import Snapshot
    

class SnapshotService:
    
    def __init__(self, pool: asyncpg.Pool, event_repo: EventRepository):
        self.pool = pool
        self.event_repo = event_repo
        
    async def get_latest(self, document_id: UUID) -> Snapshot | None:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT *
                FROM document_snapshots
                WHERE document_id = $1
                ORDER BY sequence_number DESC
                LIMIT 1
                """,
                str(document_id)
            )
            
            return self._to_model(row) if row else None
        
    
    async def rebuild_content(self, document_id: UUID, up_to_sequence: int | None = None) -> tuple[list, int]:
        
        snapshot = await self.get_latest(document_id)
        
        if snapshot:
            if up_to_sequence is not None and snapshot.sequence_number > up_to_sequence:
                snapshot = None
        
        if snapshot:
            content = snapshot.content
            after_seq = snapshot.sequence_number
        
        else:
            content = []
            after_seq = 0
            
        events = await self.event_repo.get_since(document_id, after_sequence=after_seq)
        
        for event in events:
            if up_to_sequence is not None and event.sequence_number > up_to_sequence:
                break
            raw = {"type": event.operation_type, "payload": event.operation_payload}
            command = OperationFactory.create(raw)
            content = command.execute(content)
            
        latest_seq = after_seq
        for event in reversed(events):
            if up_to_sequence is None or event.sequence_number <= up_to_sequence:
                latest_seq = event.sequence_number
                break
            
            
        return content, latest_seq
    
    
    async def maybe_snapshot(
        self,
        document_id: UUID,
        current_seq: int,
        content: list,
        user_id: UUID
    ) -> bool:
        
        if current_seq % settings.SNAPSHOT_INTERVAL != 0:
            return False
        
        await self._write_snapshot(document_id, content, current_seq, user_id)
        return True
    
    
    async def _write_snapshot(
        self,
        document_id: UUID,
        content: list,
        sequence_number: int,
        created_by: UUID
    ):
        
        async with self.pool.acquire() as conn:
            await conn.execute(
                """ 
                INSERT INTO document_snapshots
                (id, document_id, content, sequence_number, created_by)
                VALUES ($1, $2, $3, $4, $5)
                """,
                str(uuid4()),
                str(document_id),
                json.dumps(content),
                sequence_number,
                str(created_by)
            )
            
            
    def _to_model(self, row) -> Snapshot:
        content = row["content"]
        if isinstance(content, str):
            content = json.loads(content)
            
        return Snapshot(
            id=PyUUID(str(row["id"])),
            document_id=PyUUID(str(row["document_id"])),
            content=content,
            sequence_number=row["sequence_number"],
            created_at=row["created_at"],
            created_by=PyUUID(str(row["created_by"])) if row["created_by"] else None
        )