from dataclasses import dataclass, field
from typing import Optional

FOUND = "found"
NOT_FOUND = "not found"
LOW_CONFIDENCE = "low-confidence"


@dataclass
class FieldResult:
    name: str
    value: Optional[str] = None
    confidence: float = 0.0  # heuristic confidence 0..1, NOT true accuracy
    status: str = NOT_FOUND
    source: str = ""  # line the value came from

    @classmethod
    def missing(cls, name):
        return cls(name=name)
