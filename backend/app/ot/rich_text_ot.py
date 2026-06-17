from app.domain.commands import Command, InsertCommand, DeleteCommand, FormatCommand
from app.ot.strategy import TransformStrategy


class RichTextOTStrategy(TransformStrategy):
    
    def transform(self, op_a: Command, op_b: Command) -> Command:
        if isinstance(op_a, InsertCommand) and isinstance(op_b, InsertCommand):
            return self._transform_insert_insert(op_a, op_b)
        if isinstance(op_a, InsertCommand) and isinstance(op_b, DeleteCommand):
            return self._transform_insert_delete(op_a, op_b)
        if isinstance(op_a, DeleteCommand) and isinstance(op_b, InsertCommand):
            return self._transform_delete_insert(op_a, op_b)
        if isinstance(op_a, DeleteCommand) and isinstance(op_b, DeleteCommand):
            return self._transform_delete_delete(op_a, op_b)
        if isinstance(op_a, FormatCommand):
            return self._transform_format(op_a, op_b)
        
        return op_a
    
    
    def _transform_insert_insert(
        self, op_a: InsertCommand, op_b: InsertCommand
    ) -> InsertCommand:
        
        if op_a.position < op_b.position:
            return op_a
        
        if op_a.position > op_b.position:
            return InsertCommand(
                position=op_a.position + len(op_b.chars),
                chars=op_a.chars,
                attributes=op_a.attributes,
                idempotency_key=op_a.idempotency_key,
            )
        
        return InsertCommand(
            position=op_a.position + len(op_b.chars),
            chars=op_a.chars,
            attributes=op_a.attributes,
            idempotency_key=op_a.idempotency_key,
        )
        
        
    def _transform_insert_delete(
        self, op_a: InsertCommand, op_b: DeleteCommand
    ) -> InsertCommand:
        
        if op_a.position <= op_b.position:
            return op_a
        
        if op_a.position >= op_b.position + op_b.length:
            return InsertCommand(
                position=op_a.position - op_b.length,
                chars=op_a.chars,
                attributes=op_a.attributes,
                idempotency_key=op_a.idempotency_key,
            )
        
        return InsertCommand(
            position=op_b.position,
            chars=op_a.chars,
            attributes=op_a.attributes,
            idempotency_key=op_a.idempotency_key,
        )
        
    
    def _transform_delete_insert(
        self, op_a: DeleteCommand, op_b: InsertCommand
    ) -> DeleteCommand:
        
        if op_b.position <= op_a.position:
            return DeleteCommand(
                position=op_a.position + len(op_b.chars),
                length=op_a.length,
                idempotency_key=op_a.idempotency_key,
            )     
        
        if op_b.position >= op_a.position + op_a.length:
            return op_a
        
        return DeleteCommand(
            position=op_a.position,
            length=op_a.length + len(op_b.chars),
            idempotency_key=op_a.idempotency_key,
        )
    
    
    def _transform_delete_delete(
        self, op_a: DeleteCommand, op_b: DeleteCommand
    ) -> DeleteCommand | None:
        
        a_start = op_a.position
        a_end = op_a.position + op_a.length
        b_start = op_b.position
        b_end = op_b.position + op_b.length
        
        if a_end <= b_start:
            return op_a
        
        if a_start >= b_end:
            return DeleteCommand(
                position=op_a.position - op_b.length,
                length=op_a.length,
                idempotency_key=op_a.idempotency_key,
            )
            
        overlap_start = max(a_start, b_start)
        overlap_end = min(a_end, b_end)
        new_length = op_a.length - (overlap_end - overlap_start)

        if new_length <= 0:
            return None

        shift = max(0, min(b_end, a_start) - b_start)
        return DeleteCommand(
            position=a_start - shift,
            length=new_length,
            idempotency_key=op_a.idempotency_key,
        )


    def _transform_format(
        self, op_a: FormatCommand, op_b: Command
    ) -> FormatCommand:
        
        if isinstance(op_b, InsertCommand):
            if op_b.position < op_a.position:
                return FormatCommand(
                    position=op_a.position + len(op_b.chars),
                    length=op_a.length,
                    attributes=op_a.attributes,
                    idempotency_key=op_a.idempotency_key,
                )
                
        if isinstance(op_b, DeleteCommand):
            if op_b.position < op_a.position:
                shift = min(op_b.length, op_a.position - op_b.position)
                return FormatCommand(
                    position=op_a.position - shift,
                    length=op_a.length,
                    attributes=op_a.attributes,
                    idempotency_key=op_a.idempotency_key,
                )
                
        return op_a