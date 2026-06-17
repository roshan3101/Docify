from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from uuid import UUID, uuid4


class Command(ABC):
    
    @abstractmethod
    def execute(self, content: list) -> list:
        pass
    
    @abstractmethod
    def inverse(self) -> "Command":
        pass
    
    @abstractmethod
    def to_payload(self) -> dict:
        pass
    
    def validate(self):
        pass
    
    
@dataclass
class InsertCommand(Command):
    position: int
    chars: str
    attributes: dict = field(default_factory=dict)
    idempotency_key: str = field(default_factory=lambda: str(uuid4()))
    parent_event_id: UUID | None = None
    
    @property
    def operation_type(self) -> str:
        return "INSERT"
    
    def execute(self, content: list) -> list:
        new_content = content.copy()
        new_content.insert(self.position, {
            "insert": self.chars,
            "attributes": self.attributes
        })
        
        return new_content
    
    def inverse(self) -> "DeleteCommand":
        return DeleteCommand(
            position=self.position,
            length=len(self.chars)
        )
        
    def to_payload(self) -> dict:
        return {
            "position": self.position,
            "chars": self.chars,
            "attributes": self.attributes,
        }
        
    def validate(self):
        if self.position < 0:
            raise ValueError(f"Position must be >= 0, got {self.position}")
        if not self.chars:
            raise ValueError(f"Chars must not be empty")
        
    
@dataclass
class DeleteCommand(Command):
    position: int
    length: int
    deleted_chars: str = ""
    idempotency_key: str = field(default_factory=lambda: str(uuid4()))
    parent_event_id: UUID | None = None
    
    @property
    def operation_type(self) -> str:
        return "DELETE"
    
    def execute(self, content: list) -> list:
        new_content = content.copy()
        del new_content[self.position:self.position + self.length]
        return new_content

    def inverse(self) -> "InsertCommand":
        return InsertCommand(
            position=self.position,
            chars=self.deleted_chars,
        )
        
    def to_payload(self) -> dict:
        return {
            "position": self.position,
            "length": self.length,
        }
        
    def validate(self):
        if self.position < 0:
            raise ValueError(f"Position must be >= 0, got {self.position}")
        if self.length <= 0:
            raise ValueError(f"Length must be > 0, got {self.length}")
        
        
@dataclass
class FormatCommand(Command):
    position: int
    length: int
    attributes: dict
    idempotency_key: str = field(default_factory=lambda: str(uuid4()))
    parent_event_id: UUID | None = None
    
    @property
    def operation_type(self) -> str:
        return "FORMAT"
    
    def execute(self, content: list) -> list:
        return content
    
    def inverse(self) -> "FormatCommand":
        inverse_attrs = {k: None for k in self.attributes}
        return FormatCommand(
            position=self.position,
            length=self.length,
            attributes=inverse_attrs
        )
        
    def to_payload(self) -> dict:
        return {
            "position": self.position,
            "length": self.length,
            "attributes": self.attributes,
        }
        
    def validate(self):
        if self.position < 0:
            raise ValueError(f"Position must be >= 0, got {self.position}")
        if self.length <= 0:
            raise ValueError(f"Length must be > 0, got {self.length}")