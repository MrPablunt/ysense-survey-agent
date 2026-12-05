from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from typing import Any


DEMOGRAPHIC_KEYS = frozenset(
    {
        "age",
        "gender",
        "sex",
        "zip_code",
        "city",
        "state",
        "country",
        "education",
        "income_range",
        "household_size",
        "children",
        "marital_status",
        "years_studying",
        "race_ethnicity",
        "religion",
    }
)


@dataclass
class Persona:
    """Deterministic profile. Every demographic answer comes from here."""

    name: str = "Panelista Demo"
    age: int = 34
    gender: str = "mujer"
    zip_code: str = "62320"
    city: str = "Cuernavaca"
    state: str = "Morelos"
    country: str = "México"
    education: str = "universitaria"
    income_range: str = "medio"
    household_size: int = 3
    children: int = 1
    marital_status: str = "casado"
    years_studying: int = 14
    race_ethnicity: str = "mestizo"
    religion: str = "sin religión"
    languages: tuple[str, ...] = ("español", "inglés")
    interests: tuple[str, ...] = ("tecnología", "viajes", "cocina")
    behavior_tags: tuple[str, ...] = ("comprador online", "usuario móvil")
    attributes: dict[str, Any] = field(default_factory=dict)

    def demographic_values(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("attributes", None)
        return {k: v for k, v in data.items() if k in DEMOGRAPHIC_KEYS}

    def non_demographic_values(self) -> dict[str, Any]:
        data = asdict(self)
        return {
            "interests": list(self.interests),
            "behavior_tags": list(self.behavior_tags),
            "languages": list(self.languages),
        }

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Persona":
        known = {f for f in cls.__dataclass_fields__}
        payload = {k: v for k, v in data.items() if k in known}
        for key in ("languages", "interests", "behavior_tags"):
            if key in payload and isinstance(payload[key], list):
                payload[key] = tuple(payload[key])
        return cls(**payload)

    def fingerprint(self) -> str:
        payload = "|".join(f"{k}={v}" for k, v in sorted(self.demographic_values().items()))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
