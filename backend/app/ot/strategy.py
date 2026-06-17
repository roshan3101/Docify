from abc import ABC, abstractmethod
from app.domain.commands import Command

class TransformStrategy(ABC):
    
    @abstractmethod
    def transform(self, op_a: Command, op_b: Command) -> Command:
        pass