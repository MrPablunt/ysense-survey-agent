from __future__ import annotations

import re

from app.models import TerminalState
from app.observer import PageSnapshot

COMPLETE_PATTERNS = (
    r"gracias por (?:participar|su participación)",
    r"thank you for (?:participating|your participation)",
    r"su (?:respuesta|participación) ha sido registrada",
    r"your (?:response|responses) (?:has|have) been recorded",
    r"encuesta completada",
    r"survey completed",
    r"has been submitted",
    r"finalizado",
    r"completada con éxito",
    r"completed successfully",
    r"already completed (?:this|the|your) survey",
    r"you have already completed",
    r"ya completaste (?:esta|la|el) encuesta",
    r"ya complet[oó] (?:esta|la|el) encuesta",
    r"you (?:have )?completed (?:the|this) survey",
    r"survey (?:is |has been )?complete",
    r"gracias por (?:su|tu) tiempo",
    r"thank you for your (?:time|responses|participation)",
)

SCREEN_OUT_PATTERNS = (
    r"no (?:es|eres) elegible",
    r"you (?:are|'re) not eligible",
    r"no cumple\w* con los requisitos",
    r"does not meet the (?:criteria|requirements)",
    r"lo siento[,.\s]",
    r"we'?re sorry",
    r"screen(?:ed)? out",
    r"ineligible",
    r"disqualified",
)

QUOTA_PATTERNS = (
    r"quota (?:is )?(?:full|closed|reached)",
    r"cupo (?:lleno|completo|cerrado)",
    r"has reached (?:the )?quota",
    r"ya (?:completó|completaste|participó|participaste|respondió|respondiste)",
    r"already (?:completed|participated|taken|responded)",
    r"maximum number of (?:responses|respondents)",
    r"no (?:more )?(?:spots|slots|responses) (?:are )?available",
)

ERROR_PATTERNS = (
    r"internal server error",
    r"service unavailable",
    r"something went wrong",
    r"se produjo un error",
    r"ocurrió un error",
    r"error\s*\d{3}",
    r"temporal(?:ly)? (?:unavailable|down)",
)

LOOP_PATTERNS = (
    r"you have already been (?:to this page|here)",
    r"reload the page",
    r"recarg",
)


class Classifier:
    """Maps a page snapshot to a terminal state."""

    def __init__(
        self,
        complete_patterns: tuple[str, ...] = COMPLETE_PATTERNS,
        screen_out_patterns: tuple[str, ...] = SCREEN_OUT_PATTERNS,
        quota_patterns: tuple[str, ...] = QUOTA_PATTERNS,
        error_patterns: tuple[str, ...] = ERROR_PATTERNS,
    ) -> None:
        self.complete_re = self._compile(complete_patterns)
        self.screen_out_re = self._compile(screen_out_patterns)
        self.quota_re = self._compile(quota_patterns)
        self.error_re = self._compile(error_patterns)
        self.loop_re = self._compile(LOOP_PATTERNS)

    @staticmethod
    def _compile(patterns: tuple[str, ...]) -> re.Pattern[str]:
        return re.compile("|".join(f"(?:{p})" for p in patterns), re.I)

    def classify(self, snapshot: PageSnapshot) -> TerminalState:
        text = snapshot.text or ""
        if not text.strip() and not snapshot.has_controls():
            return TerminalState.ERROR
        if self.complete_re.search(text):
            return TerminalState.COMPLETE
        if self.screen_out_re.search(text):
            return TerminalState.SCREEN_OUT
        if self.quota_re.search(text):
            return TerminalState.QUOTA_FULL
        if self.error_re.search(text):
            return TerminalState.ERROR
        if not snapshot.has_controls():
            return TerminalState.ERROR
        return TerminalState.IN_PROGRESS

    def classify_text(self, text: str, has_controls: bool = True) -> TerminalState:
        if self.complete_re.search(text):
            return TerminalState.COMPLETE
        if self.screen_out_re.search(text):
            return TerminalState.SCREEN_OUT
        if self.quota_re.search(text):
            return TerminalState.QUOTA_FULL
        if self.error_re.search(text):
            return TerminalState.ERROR
        if not has_controls:
            return TerminalState.ERROR
        return TerminalState.IN_PROGRESS

    @staticmethod
    def is_loop(text: str) -> bool:
        return bool(Classifier._compile(LOOP_PATTERNS).search(text or ""))
