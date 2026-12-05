from __future__ import annotations

import hashlib
import re
from typing import Iterable

from bs4 import BeautifulSoup, Tag

from app.languages import detect_html_lang, detect_language
from app.models import Question, QuestionKind
from app.observer import FrameSnapshot, PageSnapshot

DEMOGRAPHIC_PATTERNS = (
    r"\bage\b",
    r"\bages?\b",
    r"\bedad\b",
    r"\byears?\s+old\b",
    r"\bgender\b",
    r"\bsex\b",
    r"\bsexo\b",
    r"\bgenero\b",
    r"\bzip\b",
    r"\bpostal\b",
    r"\bc[oó]digo\s+postal\b",
    r"\bincome\b",
    r"\bingreso\b",
    r"\beducation\b",
    r"\beducaci[oó]n\b",
    r"\bhighest\s+level\b",
    r"\brace\b",
    r"\braza\b",
    r"\bethnic\b",
    r"\bmarital\b",
    r"\bestado\s+civil\b",
    r"\bchildren\b",
    r"\bkids\b",
    r"\bhijos\b",
    r"\bhousehold\s+size\b",
    r"\bdependents?\b",
    r"\bnationality\b",
    r"\bnacionalidad\b",
    r"\bpa[ií]s\b",
    r"\bcountry\b",
    r"\bnaci[oó]n\b",
    r"\bplace\s+of\s+birth\b",
    r"\blugar\s+de\s+nacimiento\b",
    r"\bwork\s+for\b",
    r"\btrabaja\s+para\b",
)

DEMOGRAPHIC_RE = re.compile("|".join(DEMOGRAPHIC_PATTERNS), re.I)

NUMERIC_RE = re.compile(r"^\s*(-?\d+(?:[.,]\d+)?)\s*$")


def _clean(text: str | None) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", text).strip()


def _escape_attr(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _is_demographic(text: str) -> bool:
    return bool(DEMOGRAPHIC_RE.search(text or ""))


VOLATILE_QUERY_KEYS = frozenset(
    {
        "token",
        "sessionid",
        "session_id",
        "sid",
        "ts",
        "t",
        "rid",
        "r",
        "_t",
        "nocache",
        "cb",
        "rand",
        "referrer",
    }
)


def stable_url(url: str) -> str:
    """URL without volatile query parameters, so ids survive session tokens."""
    if not url:
        return ""
    path, _, query = url.partition("?")
    path = path.split("#")[0]
    if not query:
        return path
    pairs = []
    for chunk in query.split("&"):
        if not chunk:
            continue
        key, _, value = chunk.partition("=")
        if key.strip().lower() in VOLATILE_QUERY_KEYS:
            continue
        pairs.append(f"{key}={value}")
    pairs.sort()
    return path + ("?" + "&".join(pairs) if pairs else "")


class Normalizer:
    """Turns DOM snapshots into typed Question objects."""

    def to_questions(self, snapshot: PageSnapshot) -> list[Question]:
        questions: list[Question] = []
        for frame in snapshot.frames:
            questions.extend(self.frame_questions(frame))
        return questions

    def frame_questions(self, frame: FrameSnapshot) -> list[Question]:
        soup = BeautifulSoup(frame.html, "html.parser")
        lang = detect_language(frame.text, detect_html_lang(frame.html))
        questions: list[Question] = []
        consumed: list[Tag] = []

        for table in soup.find_all("table"):
            matrix = self._matrix_questions(table, frame, lang, consumed)
            questions.extend(matrix)

        groups: dict[str, list[Tag]] = {}
        for element in soup.select("input, select, textarea"):
            if any(seen is element for seen in consumed):
                continue
            name = element.get("name") or ""
            key = name or f"__id__{element.get('id') or id(element)}"
            groups.setdefault(key, []).append(element)

        for key, elements in groups.items():
            question = self._group_question(key, elements, soup, frame, lang)
            if question is not None:
                questions.append(question)

        questions.sort(key=lambda q: q.id)
        return questions

    # ------------------------------------------------------------------ matrix

    def _matrix_questions(
        self,
        table: Tag,
        frame: FrameSnapshot,
        lang: str,
        consumed: list[Tag],
    ) -> list[Question]:
        rows = table.find_all("tr")
        if len(rows) < 2:
            return []
        header_cells = rows[0].find_all(["th", "td"])
        if len(header_cells) < 2:
            return []
        column_headers = [_clean(c.get_text(" ", strip=True)) for c in header_cells[1:]]
        if not any(header for header in column_headers):
            return []
        if not table.select("input[type=radio]"):
            return []

        questions: list[Question] = []
        for row in rows[1:]:
            radios = row.find_all("input", attrs={"type": "radio"})
            if not radios:
                continue
            name = radios[0].get("name") or ""
            cells = row.find_all(["th", "td"])
            prompt = _clean(cells[0].get_text(" ", strip=True)) if cells else ""
            if not prompt:
                prompt = _clean(radios[0].get("aria-label")) or f"pregunta {name}"
            options: list[str] = []
            option_values: list[str] = []
            option_selectors: dict[str, str] = {}
            for index, radio in enumerate(radios):
                consumed.append(radio)
                label = column_headers[index] if index < len(column_headers) else _clean(radio.get("value"))
                options.append(label)
                option_values.append(radio.get("value", label))
                option_selectors[label] = self._control_selector(radio, name, label)
            question_id = self._question_id(frame.frame_id, name, prompt, frame.url)
            questions.append(
                Question(
                    id=question_id,
                    kind=QuestionKind.MATRIX,
                    prompt=prompt,
                    options=tuple(options),
                    required=self._required(radios[0]),
                    name=name,
                    frame_id=frame.frame_id,
                    frame_url=frame.url,
                    selector=self._group_selector(radios, name),
                    control="radio",
                    option_selectors=option_selectors,
                    option_values=tuple(option_values),
                    is_demographic=_is_demographic(prompt) or _is_demographic(name),
                    language=lang,
                    raw_html=str(row)[:2000],
                )
            )
        return questions

    # ------------------------------------------------------------------ groups

    def _group_question(
        self,
        key: str,
        elements: list[Tag],
        soup: BeautifulSoup,
        frame: FrameSnapshot,
        lang: str,
    ) -> Question | None:
        first = elements[0]
        tag_name = first.name.lower()

        if tag_name == "select":
            return self._select_question(key, first, frame, lang)
        if tag_name == "textarea":
            return self._text_question(key, first, frame, lang)
        if tag_name == "input":
            input_type = (first.get("type") or "text").lower()
            if input_type in {"radio", "checkbox"}:
                return self._choice_question(key, elements, frame, lang, input_type)
            if input_type in {"hidden"}:
                return None
            return self._text_question(key, first, frame, lang)
        return None

    def _select_question(self, key: str, element: Tag, frame: FrameSnapshot, lang: str) -> Question | None:
        name = element.get("name") or ""
        prompt = self._prompt_for(element, name)
        options = []
        option_values: list[str] = []
        for option in element.find_all("option"):
            label = _clean(option.get_text(" ", strip=True))
            value = option.get("value", label)
            if not label and not value:
                continue
            options.append(label or value)
            option_values.append(value or label)
        if not options:
            return None
        return Question(
            id=self._question_id(frame.frame_id, name, prompt, frame.url),
            kind=QuestionKind.SINGLE,
            prompt=prompt,
            options=tuple(options),
            required=self._required(element),
            name=name,
            frame_id=frame.frame_id,
            frame_url=frame.url,
            selector=self._control_selector(element, name, prompt),
            control="select",
            option_values=tuple(option_values),
            is_demographic=_is_demographic(prompt) or _is_demographic(name),
            language=lang,
            raw_html=str(element)[:2000],
        )

    def _text_question(self, key: str, element: Tag, frame: FrameSnapshot, lang: str) -> Question | None:
        name = element.get("name") or ""
        prompt = self._prompt_for(element, name)
        return Question(
            id=self._question_id(frame.frame_id, name, prompt, frame.url),
            kind=QuestionKind.TEXT,
            prompt=prompt,
            options=(),
            required=self._required(element),
            name=name,
            frame_id=frame.frame_id,
            frame_url=frame.url,
            selector=self._control_selector(element, name, prompt),
            control="text",
            option_selectors={},
            is_demographic=_is_demographic(prompt) or _is_demographic(name),
            language=lang,
            raw_html=str(element)[:2000],
        )

    def _choice_question(
        self,
        key: str,
        elements: list[Tag],
        frame: FrameSnapshot,
        lang: str,
        input_type: str,
    ) -> Question | None:
        name = elements[0].get("name") or ""
        prompt = self._prompt_for(elements[0], name)
        options: list[str] = []
        option_values: list[str] = []
        option_selectors: dict[str, str] = {}
        numeric_values: list[str] = []
        for element in elements:
            label = self._option_label(element)
            value = element.get("value", label)
            options.append(label)
            option_values.append(value or label)
            option_selectors[label] = self._control_selector(element, name, value)
            if NUMERIC_RE.match(value or ""):
                numeric_values.append(value)

        kind = QuestionKind.SINGLE if input_type == "radio" else QuestionKind.MULTI
        if kind is QuestionKind.SINGLE and len(options) >= 3 and len(numeric_values) == len(options):
            kind = QuestionKind.SCALE
        return Question(
            id=self._question_id(frame.frame_id, name, prompt, frame.url),
            kind=kind,
            prompt=prompt,
            options=tuple(options),
            required=self._required(elements[0]),
            name=name,
            frame_id=frame.frame_id,
            frame_url=frame.url,
            selector=self._group_selector(elements, name),
            control=input_type,
            option_selectors=option_selectors,
            option_values=tuple(option_values),
            is_demographic=_is_demographic(prompt) or _is_demographic(name),
            language=lang,
            raw_html="".join(str(e) for e in elements)[:2000],
        )

    # ------------------------------------------------------------------ helpers

    def _prompt_for(self, element: Tag, name: str) -> str:
        explicit = element.get("data-question-text") or element.get("data-ys-text")
        if explicit:
            return _clean(explicit)
        legend = element.find_parent("fieldset")
        if legend is not None:
            tag = legend.find("legend")
            if tag is not None:
                text = _clean(tag.get_text(" ", strip=True))
                if text:
                    return text
        for container in element.find_parents(attrs={"data-question": True}):
            text = _clean(container.get("data-question"))
            if text:
                return text
        text = self._label_text_for(element)
        if text:
            return text
        aria = element.get("aria-label")
        if aria:
            return _clean(aria)
        placeholder = element.get("placeholder")
        if placeholder:
            return _clean(placeholder)
        if name:
            return _clean(name.replace("_", " ").replace("-", " "))
        return "pregunta"

    def _label_text_for(self, element: Tag) -> str:
        element_id = element.get("id")
        if element_id:
            label = element.find_parent("form")
            scope = label if label is not None else element
            found = scope.find("label", attrs={"for": element_id})
            if found is not None:
                text = _clean(found.get_text(" ", strip=True))
                if text:
                    return text
        ancestor = element.find_parent("label")
        if ancestor is not None:
            text = _clean(ancestor.get_text(" ", strip=True))
            if text:
                return text
        return ""

    def _option_label(self, element: Tag) -> str:
        element_id = element.get("id")
        if element_id:
            scope = element.find_parent("form") or element
            found = scope.find("label", attrs={"for": element_id})
            if found is not None:
                text = _clean(found.get_text(" ", strip=True))
                if text:
                    return text
        ancestor = element.find_parent("label")
        if ancestor is not None:
            text = _clean(ancestor.get_text(" ", strip=True))
            if text:
                return text
        aria = element.get("aria-label")
        if aria:
            return _clean(aria)
        value = element.get("value")
        return _clean(value) if value else ""

    def _required(self, element: Tag) -> bool:
        if element.has_attr("required"):
            return True
        if (element.get("aria-required") or "").lower() == "true":
            return True
        return False

    def _group_selector(self, elements: list[Tag], name: str) -> str:
        """Selector that matches any control of the group."""
        first = elements[0]
        ys_id = first.get("data-ys-id")
        if ys_id:
            return f'[data-ys-id="{_escape_attr(ys_id)}"]'
        element_id = first.get("id")
        if element_id:
            return f'#{_escape_attr(element_id)}'
        if name:
            return f'[name="{_escape_attr(name)}"]'
        return "input"

    def _control_selector(self, element: Tag, name: str, value: str | None = None) -> str:
        ys_id = element.get("data-ys-id")
        if ys_id:
            return f'[data-ys-id="{_escape_attr(ys_id)}"]'
        element_id = element.get("id")
        if element_id:
            return f'#{_escape_attr(element_id)}'
        if name:
            base = f'[name="{_escape_attr(name)}"]'
            raw_value = element.get("value")
            if raw_value is None and value is not None:
                raw_value = value
            if raw_value is not None:
                return f'{base}[value="{_escape_attr(raw_value)}"]'
            return base
        return "input"

    def _question_id(self, frame_id: str, name: str, prompt: str, url: str = "") -> str:
        digest = hashlib.sha1(
            f"{frame_id}|{stable_url(url)}|{name}|{prompt}".encode("utf-8")
        ).hexdigest()[:10]
        return f"{frame_id}:{name or 'q'}:{digest}"


def questions_by_name(questions: Iterable[Question]) -> dict[str, list[Question]]:
    grouped: dict[str, list[Question]] = {}
    for question in questions:
        grouped.setdefault(question.name, []).append(question)
    return grouped
