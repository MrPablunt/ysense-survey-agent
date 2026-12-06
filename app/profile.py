from __future__ import annotations

import difflib
import re
import unicodedata

from app.persona import Persona

# (regex sobre el prompt, atributo de la persona)
ATTRIBUTE_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"c[oó]digo\s+postal|\bzip\b|postal\s+code", "zip_code"),
    (r"estado\s+civil|marital", "marital_status"),
    (r"hijos?|children|\bkids?\b", "children"),
    (r"tama[nñ]o\s+(?:del\s+)?hogar|household\s+size|personas\s+en\s+el\s+hogar", "household_size"),
    (r"n[iú]mero\s+de\s+personas", "household_size"),
    (r"a[nñ]os\s+(?:de\s+)?estudio|years\s+(?:of\s+)?stud", "years_studying"),
    (r"\bedad\b|\bage\b|years\s+old|how\s+old\s+are\s+you|cu[aá]ntos\s+a[nñ]os", "age"),
    (r"\bsexo\b|\bsex\b|\bg[eé]nero\b|gender", "gender"),
    (r"ingreso|income|salario|salary|earnings", "income"),
    (r"educaci[oó]n|estudios|education|degree|studied|studies|schooling", "education"),
    (r"\braza\b|origen\s+étnico|ethnic|race", "race_ethnicity"),
    (r"religi[oó]n|religion", "religion"),
    (r"\bciudad\b|\bcity\b", "city"),
    (r"zona\s+metropolitana|metropolitan\s+area|\bmunicipality\b|municipio", "city"),
    (r"\bestado\b(?!.*civil)|\bstate\b", "state"),
    (r"pa[ií]s|\bcountry\b", "country"),
)

GENDER_SYNONYMS: dict[str, tuple[str, ...]] = {
    "mujer": ("mujer", "femenino", "femenina", "female", "woman", "women"),
    "hombre": ("hombre", "masculino", "masculina", "male", "man", "men"),
    "otro": ("otro", "otra", "other", "otro género"),
}

EDUCATION_SYNONYMS: dict[str, tuple[str, ...]] = {
    "primaria": ("primaria", "primario", "primary", "elementary", "secundaria baja"),
    "secundaria": ("secundaria", "secondary", "high school", "preparatoria", "bachiller"),
    "preparatoria": ("preparatoria", "bachiller", "high school"),
    "universitaria": (
        "universidad",
        "universitario",
        "universitaria",
        "university",
        "college",
        "licenciatura",
        "ingenier",
        "superior",
        "postgrado",
        "postgraduate",
        "maestr",
    ),
    "posgrado": ("postgrado", "postgraduate", "maestr", "doctorado", "phd"),
}

INCOME_SYNONYMS: dict[str, tuple[str, ...]] = {
    "bajo": ("bajo", "low", "menos de", "menor a", "inferior", "1,000", "2,000", "3,000", "sin ingreso"),
    "medio": ("medio", "middle", "medium", "4,000", "6,000", "8,000", "10,000", "promedio"),
    "alto": ("alto", "high", "más de", "mayor a", "superior a", "12,000", "15,000", "20,000", "30,000"),
}

MARITAL_SYNONYMS: dict[str, tuple[str, ...]] = {
    "soltero": ("soltero", "single", "unmarried", "never married"),
    "soltera": ("soltera", "single", "unmarried", "never married"),
    "casado": ("casado", "married"),
    "casada": ("casada", "married"),
    "unión libre": ("unión libre", "unmarried", "not married", "live-in", "living together"),
    "divorciado": ("divorciado", "divorced"),
    "divorciada": ("divorciada", "divorced"),
    "viudo": ("viudo", "widowed"),
    "viuda": ("viuda", "widowed"),
}

RANGE_RE = re.compile(r"(\d[\d,.]*)\s*(?:-|–|a|to)\s*(\d[\d,.]*)")
PLUS_RE = re.compile(r"(\d[\d,.]*)\s*\+")


def strip_accents(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in normalized if not unicodedata.combining(ch))


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", strip_accents(text or "").lower()).strip()


def _numbers(text: str) -> list[float]:
    values = []
    for chunk in re.split(r"[^\d.,]+", text or ""):
        chunk = chunk.strip()
        if not chunk:
            continue
        try:
            values.append(float(chunk.replace(",", "")))
        except ValueError:
            continue
    return values


def parse_bucket(label: str) -> tuple[float, float] | None:
    """Extract an inclusive numeric range from an option label like '25-34' or '65+'."""
    match = RANGE_RE.search(label or "")
    if match:
        low = float(match.group(1).replace(",", ""))
        high = float(match.group(2).replace(",", ""))
        return (min(low, high), max(low, high))
    match = PLUS_RE.search(label or "")
    if match:
        low = float(match.group(1).replace(",", ""))
        return (low, low * 10)
    values = _numbers(label)
    if len(values) == 1:
        return (values[0], values[0])
    return None


DEMOGRAPHIC_ATTRIBUTES = frozenset(
    {
        "age",
        "gender",
        "sex",
        "zip_code",
        "city",
        "state",
        "country",
        "education",
        "income",
        "household_size",
        "children",
        "marital_status",
        "years_studying",
        "race_ethnicity",
        "religion",
    }
)


def _contains_word(text: str, needles: tuple[str, ...]) -> bool:
    """Word-boundary match so 'male' does not match 'female'."""
    for needle in needles:
        pattern = rf"(?:^|\s|\b){re.escape(normalize(needle))}(?:$|\s|\b)"
        if re.search(pattern, text, re.I):
            return True
    return False


def detect_attribute(question_prompt: str, name: str) -> str | None:
    haystack = normalize(f"{question_prompt} {name}")
    for pattern, attribute in ATTRIBUTE_PATTERNS:
        if re.search(pattern, haystack, re.I):
            return attribute
    return None


class ProfileMapper:
    """Maps a persona attribute onto one of the option labels offered by a question."""

    def __init__(self, persona: Persona) -> None:
        self.persona = persona

    def value_for(self, attribute: str) -> object:
        if attribute == "income":
            return self.persona.income_range
        if attribute == "education":
            return self.persona.education
        if attribute == "gender":
            return self.persona.gender
        return getattr(self.persona, attribute, None)

    def resolve(self, attribute: str, options: tuple[str, ...]) -> str | None:
        if not options:
            return None
        value = self.value_for(attribute)
        if value is None:
            return None

        if attribute == "age" and isinstance(value, (int, float)):
            return self._resolve_age(float(value), options)
        if attribute == "children" and isinstance(value, (int, float)) and float(value) == 0:
            empty = self._resolve_empty(options)
            if empty:
                return empty
        if attribute in {"children", "household_size", "years_studying"} and isinstance(value, (int, float)):
            numeric = self._resolve_numeric(float(value), options)
            if numeric:
                return numeric
        if attribute == "zip_code":
            match = self._resolve_text(str(value), options)
            if match:
                return match
            return None
        if attribute == "city":
            geo = self._resolve_geo(options)
            if geo:
                return geo

        synonyms = self._synonyms_for(attribute, str(value))
        if synonyms:
            for option in options:
                if _contains_word(normalize(option), synonyms):
                    return option
        if attribute == "income":
            bracket = self._resolve_income_bracket(str(value), options)
            if bracket:
                return bracket
        match = self._resolve_text(str(value), options)
        if match:
            return match
        return self._closest_option(str(value), options)

    def _resolve_geo(self, options: tuple[str, ...]) -> str | None:
        """Place questions: the option that names the member's city or state."""
        city = normalize(self.persona.city or "")
        state = normalize(self.persona.state or "")
        zip_code = normalize(self.persona.zip_code or "")
        if city:
            for option in options:
                if city in normalize(option):
                    return option
        if state:
            for option in options:
                if state in normalize(option):
                    return option
        if zip_code:
            prefix = zip_code[:3]
            for option in options:
                if prefix in normalize(option):
                    return option
        return None

    def _resolve_income_bracket(self, value: str, options: tuple[str, ...]) -> str | None:
        """Match a low/medium/high income onto a list of numeric brackets."""
        level = normalize(value)
        if level in {"bajo", "low", "inferior"}:
            wanted = "low"
        elif level in {"alto", "high", "superior"}:
            wanted = "high"
        elif level in {"medio", "medium", "middle", "promedio"}:
            wanted = "middle"
        else:
            return None
        brackets = [(option, parse_bucket(option)) for option in options]
        numeric = [(option, bucket) for option, bucket in brackets if bucket]
        if len(numeric) < 2:
            return None
        if wanted == "low":
            return min(numeric, key=lambda pair: pair[1][0])[0]
        if wanted == "high":
            return max(numeric, key=lambda pair: pair[1][1])[0]
        ordered = sorted(numeric, key=lambda pair: pair[1][0])
        return ordered[len(ordered) // 2][0]

    def _closest_option(self, value: str, options: tuple[str, ...]) -> str | None:
        normalized_value = normalize(value)
        candidates = [option for option in options if normalize(option)]
        if not candidates:
            return None
        matches = difflib.get_close_matches(
            normalized_value, [normalize(option) for option in candidates], n=1, cutoff=0.6
        )
        if not matches:
            return None
        return candidates[[normalize(option) for option in candidates].index(matches[0])]

    def _synonyms_for(self, attribute: str, value: str) -> tuple[str, ...]:
        normalized_value = normalize(value)
        if attribute == "gender":
            for key, words in GENDER_SYNONYMS.items():
                if normalize(key) == normalized_value:
                    return words
            return (value,)
        if attribute == "education":
            for key, words in EDUCATION_SYNONYMS.items():
                if normalize(key) == normalized_value:
                    return words
            return (value,)
        if attribute == "income":
            for key, words in INCOME_SYNONYMS.items():
                if normalize(key) == normalized_value:
                    return words
            return (value,)
        if attribute == "marital_status":
            for key, words in MARITAL_SYNONYMS.items():
                if normalize(key) == normalized_value:
                    return words
            return (value,)
        return (value,)

    def _resolve_age(self, age: float, options: tuple[str, ...]) -> str | None:
        for option in options:
            bucket = parse_bucket(option)
            if bucket and bucket[0] <= age <= bucket[1]:
                return option
        numeric = self._resolve_numeric(age, options)
        return numeric

    def _resolve_empty(self, options: tuple[str, ...]) -> str | None:
        """The option that means 'no children' / 'none of them'."""
        for option in options:
            if re.search(
                r"no children|none of|no kids|not applicable|n/?a|childless|"
                r"do not have|dont have|without children|0 children|no dependents",
                normalize(option),
            ):
                return option
        return None

    def _resolve_numeric(self, value: float, options: tuple[str, ...]) -> str | None:
        exact = None
        nearest: tuple[float, str] | None = None
        for option in options:
            bucket = parse_bucket(option)
            if not bucket:
                continue
            if bucket[0] == bucket[1] and abs(bucket[0] - value) < 0.001:
                exact = option
            if bucket[0] <= value <= bucket[1]:
                return option
            distance = min(abs(value - bucket[0]), abs(value - bucket[1]))
            if nearest is None or distance < nearest[0]:
                nearest = (distance, option)
        if exact:
            return exact
        return nearest[1] if nearest else None

    def _resolve_text(self, value: str, options: tuple[str, ...]) -> str | None:
        normalized_value = normalize(value)
        if not normalized_value:
            return None
        for option in options:
            if normalize(option) == normalized_value:
                return option
        for option in options:
            if normalized_value in normalize(option):
                return option
        return None
