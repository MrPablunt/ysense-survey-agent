from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any, Sequence

from app.llm import LLMClient, NullLLM, build_open_text_prompt
from app.models import Answer, Lane, Question, QuestionKind
from app.persona import Persona
from app.profile import DEMOGRAPHIC_ATTRIBUTES, ProfileMapper, detect_attribute, normalize


@dataclass(frozen=True)
class Rule:
    """Deterministic rule applied to the question prompt."""

    name: str
    pattern: str
    resolver: str
    note: str = ""

    def matches(self, prompt: str) -> bool:
        return bool(re.search(self.pattern, normalize(prompt), re.I))


RULES: tuple[Rule, ...] = (
    Rule(
        name="nps",
        pattern=r"recomend|recommend|nps|0\s*a\s*10",
        resolver="scale_high",
        note="promoters score high",
    ),
    Rule(
        name="satisfaccion",
        pattern=r"satisf|felicidad|contento|happy|satisfech",
        resolver="scale_high_positive",
        note="satisfied respondents skew positive",
    ),
    Rule(
        name="facilidad",
        pattern=r"f[áa]cil|easy|claro|intuitiv|convenient",
        resolver="scale_high_positive",
    ),
    Rule(
        name="probabilidad",
        pattern=r"probabilidad|likelihood|probable|intenci[oó]n|planea",
        resolver="scale_high_positive",
    ),
    Rule(
        name="frecuencia_compra",
        pattern=r"frecuencia|how often|con qu[eé] frecuencia|regularidad",
        resolver="occasional",
    ),
    Rule(
        name="gasto",
        pattern=r"cu[áa]nto gast|c[oó]mo gast|spend|presupuesto|gasto",
        resolver="scale_mid",
    ),
    Rule(
        name="valor_precio",
        pattern=r"value\s+for\s+money|calidad\s*[-\s]?precio|quality\s+for|relaci[oó]n\s+calidad",
        resolver="scale_high_positive",
    ),
    Rule(
        name="si_no_positivo",
        pattern=r"ha comprado|has bought|compr[oó]|us[oó]|usado|utilizado|visited|visitado|particip",
        resolver="yes",
    ),
    Rule(
        name="si_no_negativo",
        pattern=r"ha rechazado|refusado|cancel|dejó|leave|churn",
        resolver="no",
    ),
    Rule(
        name="likert_acuerdo",
        pattern=r"est[áa] de acuerdo|agree|de acuerdo|important|importante|relevante",
        resolver="agree",
    ),
    Rule(
        name="interes",
        pattern=r"interes|interested|curiosidad|me gustar[ií]a",
        resolver="agree",
    ),
)


class Router:
    """Three-lane router: deterministic profile, rules, then LLM.

    Demographics are hard-routed to the profile lane: the LLM never sees them.
    """

    def __init__(
        self,
        persona: Persona,
        llm: LLMClient | None = None,
        rules: Sequence[Rule] = RULES,
    ) -> None:
        self.persona = persona
        self.llm = llm or NullLLM()
        self.rules = tuple(rules)
        self.mapper = ProfileMapper(persona)

    async def route(self, question: Question) -> Answer:
        if question.is_demographic:
            answer = self._profile_lane(question)
            if answer is not None and answer.lane is Lane.PROFILE:
                return answer
            # Demographics never reach the LLM: fall back to deterministic rules.
            fallback = self._rules_lane(question)
            fallback.note = f"{fallback.note};demografia_sin_dato"
            return fallback
        if question.kind is QuestionKind.TEXT:
            attribute = detect_attribute(question.prompt, question.name)
            if attribute in DEMOGRAPHIC_ATTRIBUTES:
                answer = self._profile_lane(question)
                if answer is not None:
                    return answer
                return self._rules_lane(question)
            return await self._llm_lane(question)
        profile_answer = self._profile_lane(question, allow_missing=True)
        if profile_answer is not None:
            return profile_answer
        return self._rules_lane(question)

    # ---------------------------------------------------------------- lane 1

    def _profile_lane(self, question: Question, allow_missing: bool = False) -> Answer | None:
        attribute = detect_attribute(question.prompt, question.name)
        if attribute is None:
            if allow_missing or question.required:
                return None
            return Answer(
                question_id=question.id,
                value=None,
                lane=Lane.NONE,
                needs_persona=True,
                note="sin atributo de perfil reconocible",
            )
        value = self.mapper.value_for(attribute)
        if value is None:
            if allow_missing or question.required:
                return None
            return Answer(
                question_id=question.id,
                value=None,
                lane=Lane.NONE,
                needs_persona=True,
                note=f"persona sin dato para {attribute}",
            )
        if question.options:
            option = self.mapper.resolve(attribute, question.options)
            if option is not None:
                return Answer(
                    question_id=question.id,
                    value=option,
                    lane=Lane.PROFILE,
                    confidence=1.0,
                    note=f"perfil:{attribute}={value}",
                )
            if allow_missing:
                return None
        return Answer(
            question_id=question.id,
            value=str(value),
            lane=Lane.PROFILE,
            confidence=1.0,
            note=f"perfil:{attribute}={value}",
        )

    # ---------------------------------------------------------------- lane 2

    def _rules_lane(self, question: Question) -> Answer:
        for rule in self.rules:
            if not rule.matches(question.prompt):
                continue
            value = self._resolve_rule(rule.resolver, question)
            if value is not None:
                return Answer(
                    question_id=question.id,
                    value=value,
                    lane=Lane.RULES,
                    confidence=0.8,
                    note=rule.note or rule.name,
                )
        fallback = self._deterministic_fallback(question)
        return Answer(
            question_id=question.id,
            value=fallback,
            lane=Lane.RULES,
            confidence=0.4,
            note="fallback determinista",
        )

    def _resolve_rule(self, resolver: str, question: Question) -> Any:
        pairs = self._option_pairs(question)
        if not pairs:
            return None
        if resolver == "scale_high":
            return self._numeric_option(pairs, high=True)
        if resolver == "scale_high_positive":
            return self._numeric_option(pairs, high=True, ceiling=0.8) or self._positive_option(pairs)
        if resolver == "scale_mid":
            return self._numeric_option(pairs, middle=True)
        if resolver == "occasional":
            return self._occasional_option(pairs)
        if resolver == "yes":
            return self._match_option(pairs, ("sí", "si", "yes"))
        if resolver == "no":
            return self._match_option(pairs, ("no",))
        if resolver == "agree":
            return self._positive_option(pairs)
        return None

    def _option_pairs(self, question: Question) -> list[tuple[str, str]]:
        """(label, value) pairs; the value is the real DOM value when available."""
        values = question.option_values
        pairs: list[tuple[str, str]] = []
        for index, label in enumerate(question.options):
            value = values[index] if index < len(values) else label
            pairs.append((label, value))
        return pairs

    def _numeric_option(
        self,
        pairs: list[tuple[str, str]],
        high: bool = False,
        middle: bool = False,
        ceiling: float | None = None,
    ) -> str | None:
        numeric = [(index, pair) for index, pair in enumerate(pairs) if _numeric_value(pair[1]) is not None]
        if not numeric:
            return None
        if middle:
            return numeric[len(numeric) // 2][1][0]
        if high:
            if ceiling is not None and len(numeric) > 1:
                target = max(1, int(round((len(numeric) - 1) * ceiling)))
                return numeric[target][1][0]
            return numeric[-1][1][0]
        return numeric[0][1][0]

    def _positive_option(self, pairs: list[tuple[str, str]]) -> str | None:
        return self._match_option(
            pairs,
            (
                "totalmente de acuerdo",
                "de acuerdo",
                "strongly agree",
                "agree",
                "satisfecho",
                "very satisfied",
                "excelente",
                "sí",
                "yes",
            ),
        )

    def _occasional_option(self, pairs: list[tuple[str, str]]) -> str | None:
        return self._match_option(pairs, ("ocasional", "algunas veces", "sometimes", "una vez", "once")) or self._match_option(
            pairs, ("2", "dos", "2 veces", "twice")
        )

    def _match_option(self, pairs: list[tuple[str, str]], needles: Sequence[str]) -> str | None:
        for label, value in pairs:
            haystack = normalize(f"{label} {value}")
            for needle in needles:
                if normalize(needle) in haystack:
                    return label
        return None

    def _deterministic_fallback(self, question: Question) -> Any:
        if question.kind is QuestionKind.MULTI:
            return [question.options[0]] if question.options else []
        if question.required:
            # A required question can never be left blank.
            return question.options[0] if question.options else ""
        if question.options:
            digest = hashlib.sha256(
                f"{self.persona.fingerprint()}|{question.id}".encode("utf-8")
            ).digest()
            index = digest[0] % len(question.options)
            return question.options[index]
        return ""

    # ---------------------------------------------------------------- lane 3

    async def _llm_lane(self, question: Question) -> Answer:
        summary = ", ".join(self.persona.non_demographic_values().get("interests", ()))
        prompt = build_open_text_prompt(question.prompt, summary, question.language)
        try:
            raw = await self.llm.complete(prompt, temperature=0.7, max_tokens=160)
        except Exception as exc:  # network/model failures must not kill the run
            return Answer(
                question_id=question.id,
                value="",
                lane=Lane.LLM,
                confidence=0.0,
                note=f"llm_error:{exc}",
            )
        text = _shorten(raw, question.language)
        if not text:
            return Answer(
                question_id=question.id,
                value="",
                lane=Lane.LLM,
                confidence=0.0,
                note="llm_empty",
            )
        return Answer(
            question_id=question.id,
            value=text,
            lane=Lane.LLM,
            confidence=0.6,
            note="llm",
        )


def _numeric_value(option: str) -> float | None:
    match = re.match(r"^\s*(-?\d+(?:[.,]\d+)?)\s*$", option or "")
    if not match:
        return None
    try:
        return float(match.group(1).replace(",", "."))
    except ValueError:
        return None


def _shorten(text: str, language: str) -> str:
    """Keep 1-2 sentences, in the survey language."""
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if not cleaned:
        return ""
    parts = re.split(r"(?<=[.!?])\s+", cleaned)
    sentences = [p for p in parts if p.strip()][:2]
    result = " ".join(sentences).strip()
    if language == "es" and result and result[0].isalpha() and result[0].isupper():
        result = result[0].lower() + result[1:] if result.split(" ")[0].isupper() else result
    return result[:600]
