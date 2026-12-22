from __future__ import annotations
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Word:
    start: float
    end: float
    text: str

    def to_dict(self):
        return asdict(self)


@dataclass(frozen=True)
class Segment:
    start: float
    end: float
    text: str

    def to_dict(self):
        return asdict(self)


@dataclass(frozen=True)
class Clip:
    start: float
    end: float
    score: float
    reasons: tuple[str, ...]
    excerpt: str

    def to_dict(self):
        return asdict(self)
