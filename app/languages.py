from __future__ import annotations

import re

SPANISH_MARKERS = (
    "¿",
    "cómo",
    "usted",
    "cuál",
    "cuántos",
    "gracias",
    "encuesta",
    "opción",
    "sexo",
    "edad",
    "código postal",
)

ENGLISH_MARKERS = (
    "how ",
    "what ",
    "which ",
    "survey",
    "please",
    "option",
    "gender",
    "age",
    "zip code",
    "thank you",
)

LANGUAGE_NAMES = {
    "es": "español",
    "en": "English",
    "pt": "português",
    "fr": "français",
}


def detect_language(text: str, html_lang: str | None = None) -> str:
    """Detect the survey language; explicit html lang wins."""
    if html_lang:
        code = html_lang.strip().lower().split("-")[0]
        if code in LANGUAGE_NAMES:
            return code
    sample = (text or "").lower()
    es_hits = sum(sample.count(marker) for marker in SPANISH_MARKERS)
    en_hits = sum(sample.count(marker) for marker in ENGLISH_MARKERS)
    if es_hits == en_hits:
        return "en"
    return "es" if es_hits > en_hits else "en"


def language_name(code: str) -> str:
    return LANGUAGE_NAMES.get(code, code)


def detect_html_lang(html: str) -> str | None:
    match = re.search(r"<html[^>]*\blang\s*=\s*[\"']([^\"']+)[\"']", html or "", re.I)
    return match.group(1) if match else None
