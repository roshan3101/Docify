from app.domain.commands import Command, InsertCommand, FormatCommand, DeleteCommand


class UnknownOperationError(Exception):
    pass


class OperationFactory:
    
    _registry = {
        "INSERT": InsertCommand,
        "DELETE": DeleteCommand,
        "FORMAT": FormatCommand,
    }
    
    @classmethod
    def create(cls, raw_message: dict) -> Command:
        op_type = raw_message.get("type", "").upper()
        command_class = cls._registry.get(op_type)
        
        if not command_class:
            raise UnknownOperationError(f"Unknown operation type: {op_type}")
        
        payload = raw_message.get("payload", {})
        idempotency_key = raw_message.get("idempotency_key")
        
        cmd = command_class(**payload)
        
        if idempotency_key:
            cmd.idempotency_key = idempotency_key
            
        cmd.validate()
        return cmd
    
    
    @classmethod
    def register(cls, op_type: str, command_class):
        cls._registry[op_type.upper()] = command_class
        