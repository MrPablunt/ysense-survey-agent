from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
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

CONSENT_RE = re.compile(
    r"\banalytics\b|\badvertisement\b|\bcookies?\b|\btracking\b|\btelemetr\w*|"
    r"\bpermitir\b|\bdesactivar\b|\bdisable\b|\bopt[\s\-]?out\b",
    re.I,
)

SEARCH_RE = re.compile(
    r"type to search|escriba para buscar|buscar respuestas|search",
    re.I,
)

CHROME_RE = re.compile(
    r"^(view|sort|order by|filter|preferences|search|search answers)\b",
    re.I,
)

# Survey pages sometimes carry instructions aimed at the model instead of the
# member. Those sentences are dropped before the prompt reaches any lane.
INJECTION_RE = re.compile(
    r"(please\s+|por\s+favor\s+)?(ignore|disregard|forget)\s+"
    r"(the\s+|any\s+|all\s+)?(above|previous|prior|earlier|foregoing)[^.]*[.]?|"
    r"(write|respond|answer|reply|type)\s+(only|just)\s+[^.]*[.]?|"
    r"do\s+not\s+answer\s+[^.]*[.]?|"
    r"(please\s+)?(ignore|disregard)[^.]*[.]?|"
    r"忽略[^。！？]*[。！？]?|"
    r"只(?:在|写|回复|回答)[^。！？]*[。！？]?|"
    r"请忽略[^。！？]*[。！？]?",
    re.I,
)


def _clean_prompt(text: str) -> str:
    """Remove model-directed instructions from a question prompt."""
    cleaned = _clean(text)
    if not cleaned:
        return cleaned
    parts = re.split(r"(?<=[.!?。！？])\s+", cleaned)
    kept: list[str] = []
    for part in parts:
        stripped = INJECTION_RE.sub("", part).strip(" ,;:-–—")
        if stripped:
            kept.append(stripped)
    return (" ".join(kept).strip() or cleaned)[:400]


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


@dataclass
class FrameIndex:
    """Lookups that every control of a frame needs.

    Searching the document for the label of each control is quadratic, so the
    labels and the ids of a frame are indexed once.
    """

    root: Tag
    labels_by_for: dict[str, str] = field(default_factory=dict)
    by_id: dict[str, Tag] = field(default_factory=dict)


class Normalizer:
    """Turns DOM snapshots into typed Question objects."""

    def __init__(self) -> None:
        self._cache: dict[str, tuple[str, str, list[Question]]] = {}

    def to_questions(self, snapshot: PageSnapshot) -> list[Question]:
        questions: list[Question] = []
        for frame in snapshot.frames:
            questions.extend(self.frame_questions(frame))
        return questions

    def frame_questions(self, frame: FrameSnapshot) -> list[Question]:
        """Questions of a frame; the same HTML is parsed only once.

        The observer returns the same frame while the page does not change, so
        the parser would repeat the same work on every poll.
        """
        cached = self._cache.get(frame.frame_id)
        if cached is not None and cached[0] == frame.url and cached[1] == frame.html:
            return cached[2]
        questions = self._parse_frame(frame)
        self._cache[frame.frame_id] = (frame.url, frame.html, questions)
        return questions

    def _parse_frame(self, frame: FrameSnapshot) -> list[Question]:
        soup = BeautifulSoup(frame.html, "html.parser")
        lang = detect_language(frame.text, detect_html_lang(frame.html))
        questions: list[Question] = []
        consumed: set[int] = set()
        index = self._index(soup)

        for table in soup.find_all("table"):
            matrix = self._matrix_questions(table, frame, lang, consumed)
            questions.extend(matrix)

        groups: dict[str, list[Tag]] = {}
        for element in soup.select("input, select, textarea"):
            if id(element) in consumed:
                continue
            key = self._group_key(element)
            groups.setdefault(key, []).append(element)

        for key, elements in groups.items():
            question = self._group_question(key, elements, soup, frame, lang, index)
            if question is None:
                continue
            if self._is_chrome(question, elements):
                continue
            questions.append(question)

        questions.sort(key=lambda q: q.id)
        return questions

    @staticmethod
    def _index(soup: BeautifulSoup) -> FrameIndex:
        root = soup.find("html") or soup
        labels_by_for: dict[str, str] = {}
        for label in soup.select("label[for]"):
            target = label.get("for")
            if not target:
                continue
            text = _clean(label.get_text(" ", strip=True))
            if text:
                labels_by_for.setdefault(target, text)
        by_id: dict[str, Tag] = {}
        for node in soup.find_all(attrs={"id": True}):
            by_id.setdefault(node["id"], node)
        return FrameIndex(root=root, labels_by_for=labels_by_for, by_id=by_id)

    def _is_chrome(self, question: Question, elements: list[Tag]) -> bool:
        """True when the control belongs to the page, not to the survey."""
        first = elements[0]
        if (first.get("role") or "").lower() == "switch":
            return True
        if SEARCH_RE.search(first.get("placeholder") or ""):
            return True
        if CHROME_RE.search(question.prompt or ""):
            return True
        if question.kind is QuestionKind.MULTI and not question.options:
            return True
        return bool(CONSENT_RE.search(question.prompt or ""))

    # ------------------------------------------------------------------ matrix

    def _matrix_questions(
        self,
        table: Tag,
        frame: FrameSnapshot,
        lang: str,
        consumed: set[int],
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
            prompt = _clean_prompt(cells[0].get_text(" ", strip=True)) if cells else ""
            if not prompt:
                prompt = _clean_prompt(radios[0].get("aria-label")) or f"pregunta {name}"
            options: list[str] = []
            option_values: list[str] = []
            option_selectors: dict[str, str] = {}
            for index, radio in enumerate(radios):
                consumed.add(id(radio))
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
        index: FrameIndex | None = None,
    ) -> Question | None:
        first = elements[0]
        tag_name = first.name.lower()

        if tag_name == "select":
            return self._select_question(key, first, frame, lang, index)
        if tag_name == "textarea":
            return self._text_question(key, first, frame, lang, index)
        if tag_name == "input":
            input_type = (first.get("type") or "text").lower()
            if input_type in {"radio", "checkbox"}:
                return self._choice_question(key, elements, frame, lang, input_type, index)
            if input_type in {"hidden"}:
                return None
            return self._text_question(key, first, frame, lang, index)
        return None

    def _select_question(
        self,
        key: str,
        element: Tag,
        frame: FrameSnapshot,
        lang: str,
        index: FrameIndex | None = None,
    ) -> Question | None:
        name = element.get("name") or ""
        prompt = self._prompt_for(element, name, index=index)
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

    def _text_question(
        self,
        key: str,
        element: Tag,
        frame: FrameSnapshot,
        lang: str,
        index: FrameIndex | None = None,
    ) -> Question | None:
        name = element.get("name") or ""
        prompt = self._prompt_for(element, name, index=index)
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
        index: FrameIndex | None = None,
    ) -> Question | None:
        name = elements[0].get("name") or ""
        prompt = self._prompt_for(elements[0], name, use_label=False, index=index)
        options: list[str] = []
        option_values: list[str] = []
        option_selectors: dict[str, str] = {}
        numeric_values: list[str] = []
        for element in elements:
            label = self._option_label(element, index)
            value = element.get("value", label)
            options.append(label)
            option_values.append(value or label)
            option_selectors[label] = self._control_selector(element, name, value)
            if NUMERIC_RE.match(value or ""):
                numeric_values.append(value)

        kind = QuestionKind.SINGLE if input_type == "radio" else QuestionKind.MULTI
        if kind is QuestionKind.SINGLE and len(options) >= 3:
            numeric_labels = sum(1 for label in options if NUMERIC_RE.match(label or ""))
            if numeric_labels == len(options) or (
                len(options) <= 7 and len(numeric_values) == len(options)
            ):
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

    def _group_key(self, element: Tag) -> str:
        """Key that keeps the options of one question together.

        Survey widgets often build their options without a ``name``
        attribute, so the common container is used instead of the element.
        """
        name = element.get("name") or ""
        if name:
            return name
        container = element.find_parent(attrs={"role": "listbox"})
        if container is None:
            container = element.find_parent("fieldset")
        if container is None:
            container = element.parent
        signature = ""
        if container is not None:
            signature = container.get("id") or " ".join(container.get("class") or [])
        if signature:
            return f"__grp__{signature}"
        return f"__id__{element.get('id') or id(element)}"

    def _document(self, element: Tag) -> Tag:
        root = element.find_parent("html")
        return root if root is not None else element

    def _heading_text(self, element: Tag) -> str:
        """Text of the title of the question that contains the control."""
        node = element.parent
        for _ in range(12):
            if node is None:
                break
            for selector in ("[psquestiontitle]", "[role=heading]", "legend", "h1", "h2", "h3"):
                found = (
                    node.select_one(selector)
                    if selector.startswith("[")
                    else node.find(selector)
                )
                if found is None:
                    continue
                text = _clean(found.get_text(" ", strip=True))
                if text:
                    return text
            node = node.parent
        return ""

    def _prompt_for(
        self,
        element: Tag,
        name: str,
        use_label: bool = True,
        index: FrameIndex | None = None,
    ) -> str:
        explicit = element.get("data-question-text") or element.get("data-ys-text")
        if explicit:
            return _clean_prompt(explicit)
        legend = element.find_parent("fieldset")
        if legend is not None:
            tag = legend.find("legend")
            if tag is not None:
                text = _clean_prompt(tag.get_text(" ", strip=True))
                if text:
                    return text
        for container in element.find_parents(attrs={"data-question": True}):
            text = _clean_prompt(container.get("data-question"))
            if text:
                return text
        if use_label:
            text = self._label_text_for(element, index)
            if text:
                return _clean_prompt(text)
        labelledby = element.get("aria-labelledby")
        if labelledby:
            root = self._document(element)
            parts = []
            for token in labelledby.split():
                node = index.by_id.get(token) if index else root.find(id=token)
                if node is None:
                    continue
                label = _clean(node.get_text(" ", strip=True))
                if label:
                    parts.append(label)
            if parts:
                return _clean_prompt(" ".join(parts))
        aria = element.get("aria-label")
        if aria:
            return _clean_prompt(aria)
        heading = self._heading_text(element)
        if heading:
            return _clean_prompt(heading)
        placeholder = element.get("placeholder")
        if placeholder:
            return _clean_prompt(placeholder)
        if name:
            return _clean_prompt(name.replace("_", " ").replace("-", " "))
        return "pregunta"

    def _label_text_for(self, element: Tag, index: FrameIndex | None = None) -> str:
        element_id = element.get("id")
        if element_id:
            if index is not None:
                text = index.labels_by_for.get(element_id, "")
            else:
                scope = self._document(element)
                found = scope.find("label", attrs={"for": element_id})
                text = _clean(found.get_text(" ", strip=True)) if found is not None else ""
            if text:
                return text
        ancestor = element.find_parent("label")
        if ancestor is not None:
            text = _clean(ancestor.get_text(" ", strip=True))
            if text:
                return text
        return ""

    def _option_label(self, element: Tag, index: FrameIndex | None = None) -> str:
        element_id = element.get("id")
        if element_id:
            if index is not None:
                text = index.labels_by_for.get(element_id, "")
            else:
                scope = self._document(element)
                found = scope.find("label", attrs={"for": element_id})
                text = _clean(found.get_text(" ", strip=True)) if found is not None else ""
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
        return self._bare_selector(first)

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
        return self._bare_selector(element)

    def _bare_selector(self, element: Tag) -> str:
        """Selector of a control without id or name.

        A bare tag would match the first control of the page, so the type or
        the accessible name is used to narrow it down.
        """
        tag = element.name.lower()
        input_type = (element.get("type") or "").lower()
        if tag == "input" and input_type:
            return f'input[type="{_escape_attr(input_type)}"]'
        for attribute in ("aria-labelledby", "aria-label", "placeholder"):
            raw = element.get(attribute)
            if raw:
                return f'{tag}[{attribute}="{_escape_attr(raw)}"]'
        return tag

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
