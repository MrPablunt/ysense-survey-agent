from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from app.classifier import Classifier
from app.config import PacingConfig
from app.executor import Executor
from app.healer import CAPTCHA_MARKERS, Healer
from app.models import Answer, Lane, Question, QuestionKind, TerminalState
from app.normalizer import Normalizer
from app.observer import Observer
from app.persona import Persona
from app.router import Router
from app.store import Store


@dataclass
class SurveyResult:
    status: TerminalState
    answers: list[Answer] = field(default_factory=list)
    pages_visited: int = 0
    captures: list[str] = field(default_factory=list)
    duration_ms: int = 0
    response_id: int | None = None


EventHook = Callable[[str, dict[str, Any]], None]

_CAPTCHA_PROMPT_RE = re.compile(
    "|".join(re.escape(marker) for marker in CAPTCHA_MARKERS),
    re.I,
)

# A page with less text than this is still loading, not a finished screen.
MIN_READY_TEXT = 40


def _host_of(url: str) -> str:
    return urlparse(url).netloc.lower()


class SurveyAgent:
    """Drives a single ySense survey: observe -> classify -> route -> execute."""

    def __init__(
        self,
        persona: Persona,
        store: Store,
        observer: Observer | None = None,
        normalizer: Normalizer | None = None,
        router: Router | None = None,
        executor: Executor | None = None,
        classifier: Classifier | None = None,
        pacing: PacingConfig | None = None,
        max_pages: int = 40,
        max_repeat: int = 2,
        max_heals: int = 4,
        max_answer_tries: int = 2,
        payout: float = 0.0,
        on_event: EventHook | None = None,
        healer: Healer | None = None,
        should_stop: Callable[[], bool] | None = None,
        panel_host: str = "",
    ) -> None:
        self.persona = persona
        self.store = store
        self.observer = observer or Observer()
        self.normalizer = normalizer or Normalizer()
        self.router = router or Router(persona)
        self.executor = executor or Executor(pacing)
        self.classifier = classifier or Classifier()
        self.max_pages = max_pages
        self.max_repeat = max_repeat
        self.max_heals = max_heals
        self.max_answer_tries = max_answer_tries
        self.payout = payout
        self.on_event = on_event
        self.healer = healer or Healer()
        self.should_stop = should_stop or (lambda: False)
        self.panel_host = panel_host.lower()

    def _emit(self, kind: str, **payload: Any) -> None:
        if self.on_event is None:
            return
        try:
            self.on_event(kind, payload)
        except Exception:
            pass

    async def run(
        self,
        page: Any,
        url: str,
        survey_name: str = "",
        navigate: bool = True,
    ) -> SurveyResult:
        started = time.monotonic()
        survey_id = self.store.upsert_survey(survey_name or url, url)
        persona_id = self.store.upsert_persona(self.persona)
        response_id = self.store.start_response(survey_id, persona_id)
        # One transaction for the whole survey: each answer would otherwise
        # pay the disk latency of its own commit.
        self.store.begin()

        result = SurveyResult(status=TerminalState.IN_PROGRESS, response_id=response_id)
        seen_hashes: dict[str, int] = {}
        # Preguntas cuya respuesta quedó confirmada en la página.
        answered_ids: set[str] = set()
        # Preguntas respondidas en toda la encuesta, para el reporte final.
        confirmed_ids: set[str] = set()
        # Preguntas sin respuesta posible (no se pueden volver a preguntar).
        skipped_ids: set[str] = set()
        # Intentos fallidos por pregunta.
        failures: dict[str, int] = {}
        known_pages = set(page.context.pages)
        heals = 0
        pages = 0

        try:
            if navigate:
                await page.goto(url, wait_until="domcontentloaded")

            while pages < self.max_pages:
                if self.should_stop():
                    result.status = TerminalState.STOPPED
                    break
                snapshot, page = await self._wait_ready(page, known_pages)
                pages += 1
                result.pages_visited = pages
                self._emit(
                    "page",
                    index=pages,
                    url=snapshot.url,
                    title=snapshot.title,
                    frames=len(snapshot.frames),
                    controls=len(snapshot.control_names()),
                )
                state = self.classifier.classify(snapshot)
                self._emit("state", state=state.value)

                page_hash = snapshot.page_hash()

                if state is TerminalState.IN_PROGRESS:
                    seen_hashes[page_hash] = seen_hashes.get(page_hash, 0) + 1
                    if seen_hashes[page_hash] > self.max_repeat:
                        if heals < self.max_heals:
                            action = await self.healer.heal(page, "stuck")
                            if action:
                                heals += 1
                                self._emit("heal", action=action)
                                page = await self._follow_new_tab(page, known_pages)
                                continue
                        result.status = TerminalState.LOOP_DETECTED
                        result.captures.extend(
                            await self._capture(page, response_id, "loop_detected")
                        )
                        break

                if state is TerminalState.ERROR:
                    if heals < self.max_heals:
                        action = await self.healer.heal(page, "error")
                        if action:
                            heals += 1
                            self._emit("heal", action=action)
                            page = await self._follow_new_tab(page, known_pages)
                            continue
                    result.status = TerminalState.ERROR
                    result.captures.extend(
                        await self._capture(page, response_id, "error_page")
                    )
                    break

                if state is not TerminalState.IN_PROGRESS:
                    result.status = state
                    break

                if self.panel_host and _host_of(snapshot.url) == self.panel_host:
                    # The provider sent the browser back to the panel: the
                    # survey is over and the panel is not a survey page.
                    self._emit("left_provider", url=snapshot.url)
                    result.status = TerminalState.LEFT_PROVIDER
                    break

                questions = self.normalizer.to_questions(snapshot)
                pending = [
                    q
                    for q in questions
                    if q.id not in answered_ids and q.id not in skipped_ids
                ]
                captcha = await self.healer.captcha_present(page) or any(
                    q.kind is QuestionKind.TEXT
                    and _CAPTCHA_PROMPT_RE.search(q.prompt or "")
                    for q in pending
                )
                if captcha:
                    # The challenge is solved offline by the captcha solver; when
                    # it cannot be solved the survey is skipped, not blocking
                    # the member with a message to answer.
                    self._emit("captcha", prompt="código de verificación")
                    action = await self.healer.heal(page, "captcha")
                    if action:
                        self._emit("heal", action=action)
                        page = await self._follow_new_tab(page, known_pages)
                        continue
                    result.status = TerminalState.ERROR
                    result.captures.extend(
                        await self._capture(page, response_id, "captcha")
                    )
                    break

                if not questions:
                    # La página todavía no muestra preguntas: el proveedor las
                    # renderiza después. Se espera en vez de darla por perdida.
                    snapshot, page, questions = await self._wait_questions(page, known_pages)
                    pending = [
                        q
                        for q in questions
                        if q.id not in answered_ids and q.id not in skipped_ids
                    ]
                    if not questions:
                        state = self.classifier.classify(snapshot)
                        if state is not TerminalState.IN_PROGRESS:
                            result.status = state
                            break

                self._emit("questions", total=len(questions), pending=len(pending))
                if not pending:
                    if heals < self.max_heals:
                        answered_ids.clear()
                        skipped_ids.clear()
                        action = await self.healer.heal(page, "no_questions")
                        if action:
                            heals += 1
                            self._emit("heal", action=action)
                            page = await self._follow_new_tab(page, known_pages)
                            continue
                    result.status = TerminalState.ERROR
                    reason = "no_questions" if not questions else "no_pending_questions"
                    result.captures.extend(
                        await self._capture(page, response_id, reason)
                    )
                    break

                for question in pending:
                    answer = await self.router.route(question)
                    result.answers.append(answer)
                    self.store.record_answer(response_id, answer)
                    self._emit(
                        "answer",
                        question_id=question.id,
                        prompt=question.prompt,
                        lane=answer.lane.value,
                        value=answer.value,
                        note=answer.note,
                    )
                    if answer.lane is Lane.NONE or answer.value is None:
                        skipped_ids.add(question.id)
                        continue
                    if await self._answer(page, question, answer, result, response_id):
                        answered_ids.add(question.id)
                        confirmed_ids.add(question.id)
                        failures.pop(question.id, None)
                    else:
                        failures[question.id] = failures.get(question.id, 0) + 1
                        self._emit(
                            "answer_failed",
                            prompt=question.prompt,
                            tries=failures[question.id],
                        )

                broken = [q for q in pending if q.id in failures]
                if broken:
                    # Alguna respuesta no quedó en la página: no se envía nada
                    # todavía, se reintenta antes de abandonar la encuesta.
                    if max(failures[q.id] for q in broken) < self.max_answer_tries:
                        await page.wait_for_timeout(1000)
                        continue
                    for question in broken:
                        result.captures.extend(
                            await self._capture(page, response_id, "answer_not_applied")
                        )
                        if question.required:
                            result.status = TerminalState.ERROR
                            break
                        skipped_ids.add(question.id)
                    if result.status is TerminalState.ERROR:
                        break

                submitted = await self.executor.submit(page)
                page = await self._follow_new_tab(page, known_pages)
                self._emit("submit", ok=submitted, errors=list(self.executor.submit_errors))
                if not submitted:
                    detail = await self._page_text(page)
                    if detail:
                        self._emit("log", text=f"La página dice: {detail}", lane="none")
                    if heals < self.max_heals:
                        # The page was not advanced: the answers are dropped so
                        # the retry answers them again, and the repeat counter is
                        # reset because this is not a loop.
                        answered_ids.clear()
                        skipped_ids.clear()
                        failures.clear()
                        seen_hashes[page_hash] = 1
                        action = await self.healer.heal(page, "submit_failed")
                        if action:
                            heals += 1
                            self._emit("heal", action=action)
                            continue
                    result.status = TerminalState.ERROR
                    result.captures.extend(
                        await self._capture(page, response_id, "submit_failed")
                    )
                    break
                # The next page may repeat the same question ids, so the
                # answered set starts empty again.
                answered_ids.clear()
                skipped_ids.clear()
                failures.clear()
                # The answers of the finished page are already safe on disk.
                self.store.flush()
                await page.wait_for_timeout(600)
            else:
                result.status = TerminalState.ERROR
                result.captures.extend(
                    await self._capture(page, response_id, "max_pages_reached")
                )
        except Exception as exc:
            result.status = TerminalState.ERROR
            result.captures.extend(
                await self._capture(page, response_id, f"exception:{exc}")
            )

        duration_ms = int((time.monotonic() - started) * 1000)
        result.duration_ms = duration_ms
        try:
            self.store.finish_response(
                response_id,
                result.status,
                answers={
                    a.question_id: a.value
                    for a in result.answers
                    if a.question_id in confirmed_ids
                },
                duration_ms=duration_ms,
                meta={"pages_visited": result.pages_visited},
            )
            if result.status is TerminalState.COMPLETE:
                self.store.record_earning(self.payout, survey_id, response_id)
        finally:
            self.store.commit()
        self._emit(
            "finished",
            status=result.status.value,
            pages=result.pages_visited,
            answers=len(confirmed_ids),
            duration_ms=duration_ms,
            captures=len(result.captures),
        )
        return result

    async def _wait_questions(
        self,
        page: Any,
        known_pages: set[Any],
        tries: int = 3,
        wait_s: float = 2.0,
    ) -> tuple[Any, Any, list[Question]]:
        """Wait until the provider renders the questions of the page.

        A survey platform builds its form asynchronously, so a page without
        questions is normal for the first seconds and not a failure.
        """
        snapshot = await self.observer.snapshot(page)
        questions: list[Question] = []
        for _ in range(tries):
            await page.wait_for_timeout(int(wait_s * 1000))
            snapshot, page = await self._wait_ready(page, known_pages, timeout_s=15.0)
            questions = self.normalizer.to_questions(snapshot)
            if questions:
                return snapshot, page, questions
        return snapshot, page, questions

    async def _answer(
        self,
        page: Any,
        question: Question,
        answer: Answer,
        result: SurveyResult,
        response_id: int,
    ) -> bool:
        """Write the answer and confirm that the page really shows it.

        The question is only counted as answered when the page holds the
        value, otherwise a silent failure would look like a done survey.
        """
        for _ in range(self.max_answer_tries):
            try:
                await self.executor.apply(page, question, answer)
            except Exception as exc:
                result.captures.extend(
                    await self._capture(page, response_id, f"action_error:{exc}")
                )
                continue
            if await self.executor.verify(page, question, answer):
                return True
            if await self.executor.repair(page, question, answer):
                self._emit("repair", prompt=question.prompt, value=str(answer.value))
                return True
            self._emit(
                "repair",
                prompt=question.prompt,
                value=str(answer.value),
                failed=True,
            )
        return False

    async def _wait_ready(
        self,
        page: Any,
        known_pages: set[Any] | None = None,
        timeout_s: float = 45.0,
        grace_s: float = 12.0,
    ) -> tuple[Any, Any]:
        """Wait until the page really shows answerable controls.

        Survey platforms render their questions asynchronously, so a blank page
        right after the navigation is normal, not an error. A welcome screen
        that hides the form behind a button is normal too: the healer opens it.
        """
        if known_pages is None:
            known_pages = set(page.context.pages)
        started = time.monotonic()
        deadline = started + timeout_s
        interstitials = 0
        snapshot = await self.observer.snapshot(page)
        while True:
            state = self.classifier.classify(snapshot)
            if state in (
                TerminalState.COMPLETE,
                TerminalState.SCREEN_OUT,
                TerminalState.QUOTA_FULL,
                TerminalState.LOOP_DETECTED,
            ):
                return snapshot, page
            now = time.monotonic()
            if snapshot.has_visible_controls():
                questions = self.normalizer.to_questions(snapshot)
                if questions:
                    return snapshot, page
                # The form is on the page but its questions are still rendering.
                if now - started > 8 and interstitials < 3:
                    interstitials += 1
                    action = await self.healer.open_interstitial(page)
                    if action:
                        self._emit("heal", action=f"continuó con «{action}»")
                        page = await self._follow_new_tab(page, known_pages)
                        snapshot = await self.observer.snapshot(page)
                        continue
            elif snapshot.has_controls() and interstitials < 3 and now - started > 8:
                interstitials += 1
                action = await self.healer.open_interstitial(page)
                if action:
                    self._emit("heal", action=f"continuó con «{action}»")
                    page = await self._follow_new_tab(page, known_pages)
                    snapshot = await self.observer.snapshot(page)
                    continue
            text = snapshot.text.strip()
            if (
                len(text) >= MIN_READY_TEXT
                and not snapshot.has_visible_controls()
                and now - started >= grace_s
            ):
                # A screen with text only: it is handed to the classifier,
                # which decides whether the survey is over.
                return snapshot, page
            if now >= deadline:
                return snapshot, page
            await page.wait_for_timeout(700)
            snapshot = await self.observer.snapshot(page)

    async def _follow_new_tab(self, page: Any, known_pages: set[Any]) -> Any:
        """Some providers open the survey in a new tab; follow the newest one."""
        fresh = [p for p in page.context.pages if p not in known_pages]
        if not fresh:
            return page
        opened = fresh[-1]
        known_pages.update(page.context.pages)
        if self.panel_host and _host_of(opened.url) == self.panel_host:
            # The provider bounced back to the panel: that tab is not a survey.
            return page
        try:
            await opened.wait_for_load_state("domcontentloaded")
        except Exception:
            pass
        await opened.wait_for_timeout(1500)
        self._emit("page", index=-1, url=opened.url, title="", frames=0, controls=0)
        return opened

    async def _page_text(self, page: Any, limit: int = 240) -> str:
        try:
            text = await page.inner_text("body")
        except Exception:
            return ""
        return " ".join(text.split())[:limit]

    async def _capture(self, page: Any, response_id: int, reason: str) -> list[str]:
        paths = await self.observer.capture_failure(page, reason)
        saved: list[str] = []
        for path in paths:
            kind = "png" if path.suffix.lower() == ".png" else "html"
            self.store.record_capture(kind, path, reason, response_id)
            saved.append(str(path))
        return saved
