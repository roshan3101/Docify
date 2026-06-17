from uuid import UUID

from app.repositories.event_repo import EventRepository
from app.factories.operation_factory import OperationFactory
from app.ot.rich_text_ot import RichTextOTStrategy
from app.domain.commands import Command
from app.domain.errors import DocifyError


class UndoError(DocifyError):
    pass


class UndoService:
    
    def __init__(self, event_repo: EventRepository):
        self.event_repo = event_repo
        self.ot = RichTextOTStrategy()
        
        
    async def compute_undo(self, document_id: UUID, target_seq: int) -> Command:
        
        all_events = await self.event_repo.get_since(document_id, after_sequence=0)
        
        target_event = next(
            (e for e in all_events if e.sequence_number == target_seq),
            None
        )
        
        if not target_event:
            raise UndoError(f"Event {target_seq} not found")
        
        
        raw = {"type": target_event.operation_type, "payload": target_event.operation_payload}
        original_cmd = OperationFactory.create(raw)
        inverse_cmd = original_cmd.inverse()
        
        if inverse_cmd is None:
            raise UndoError(f"Operation at seq {target_seq} is not invertible")
        
        
        ops_after = [e for e in all_events if e.sequence_number > target_seq]
        for event in ops_after:
            concurrent_raw = {
                "type": event.operation_type,
                "payload": event.operation_payload
            }
            
            try:
                concurrent_cmd = OperationFactory.create(concurrent_raw)
                inverse_cmd = self.ot.transform(inverse_cmd, concurrent_cmd)
                if inverse_cmd is None:
                    raise UndoError(f"Undo operation was consumed by concurrent edits")
                
            except UndoError:
                raise
            except Exception as e:
                raise UndoError(f"Failed to transform undo operation: {str(e)}")
            
        return inverse_cmd
    
    async def compute_redo(self, document_id: UUID, undo_seq: int) -> Command:
        return await self.compute_undo(document_id, undo_seq)