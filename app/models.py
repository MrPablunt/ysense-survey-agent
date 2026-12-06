from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping


class QuestionKind(str, Enum):
    SINGLE = "single"
    MULTI = "multi"
    TEXT = "text"
    SCALE = "scale"
    MATRIX = "matrix"


class Lane(str, Enum):
    PROFILE = "profile"
    RULES = "rules"
    LLM = "llm"
    NONE = "none"


class TerminalState(str, Enum):
    IN_PROGRESS = "in_progress"
    COMPLETE = "complete"
    SCREEN_OUT = "screen_out"
    QUOTA_FULL = "quota_full"
    ERROR = "error"
    LOOP_DETECTED = "loop_detected"
    STOPPED = "stopped"
    LEFT_PROVIDER = "left_provider"


TERMINAL_STATES = frozenset(
    {
        TerminalState.COMPLETE,
        TerminalState.SCREEN_OUT,
        TerminalState.QUOTA_FULL,
        TerminalState.ERROR,
        TerminalState.LOOP_DETECTED,
        TerminalState.LEFT_PROVIDER,
    }
)


@dataclass(frozen=True)
class Question:
    """A normalized survey question, ready to be answered."""

    id: str
    kind: QuestionKind
    prompt: str
    options: tuple[str, ...]
    required: bool
    name: str
    frame_id: str
    frame_url: str
    selector: str
    control: str = "text"
    option_selectors: Mapping[str, str] = field(default_factory=dict)
    option_values: tuple[str, ...] = ()
    is_demographic: bool = False
    language: str = "en"
    raw_html: str = ""

    @property
    def is_open_text(self) -> bool:
        return self.kind is QuestionKind.TEXT


@dataclass
class Answer:
    """A routed answer plus the lane that produced it."""

    question_id: str
    value: Any
    lane: Lane
    confidence: float = 1.0
    note: str = ""
    needs_persona: bool = False
    language: str = "en"
