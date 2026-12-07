from dataclasses import dataclass, field
from typing import Protocol, Any


@dataclass(frozen=True)
class InputDocument:
    id: str
    kind: str
    text: str


@dataclass(frozen=True)
class Document:
    id: str
    kind: str  # resume | job
    text: str
    annotations: dict
    sha256: str
    annotation_sha256: str


@dataclass(frozen=True)
class Detection:
    skill_name: str
    skill_id: str = ''  # source library key, NOT assumed to be a database UUID
    line: int | None = None
    matched_term: str = ''
    evidence: str = ''
    section: str = ''  # extractor-reported; gold section is separate
    coordinate: str = ''
    start: int | None = None
    end: int | None = None
    requirement_type: str = ''  # may be aggregated over the entire job


@dataclass
class Extraction:
    detections: list[Detection] = field(default_factory=list)
    ambiguous: list[dict] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


class Extractor(Protocol):
    def prepare(self) -> dict:
        """Initialize dependencies; return actual algorithm configuration."""
        ...

    def extract(self, document: InputDocument) -> Extraction:
        """Run on the FULL unchanged document, never on gold annotations."""
        ...
