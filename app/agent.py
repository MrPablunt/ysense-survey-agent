from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from app.classifier import Classifier
from app.config import PacingConfig
from app.executor import Executor
from app.healer import Healer
from app.models import Answer, Lane, Question, TerminalState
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
        payout: float = 0.0,
        on_event: EventHook | None = None,
        healer: Healer | None = None,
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
        self.payout = payout
        self.on_event = on_event
        self.healer = healer or Healer()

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

        result = SurveyResult(status=TerminalState.IN_PROGRESS, response_id=response_id)
        seen_hashes: dict[str, int] = {}
        answered_ids: set[str] = set()
        heals = 0
        pages = 0

        try:
            if navigate:
                await page.goto(url, wait_until="domcontentloaded")

            while pages < self.max_pages:
                snapshot = await self._wait_ready(page)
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

                if state is TerminalState.IN_PROGRESS:
                    page_hash = snapshot.page_hash()
                    seen_hashes[page_hash] = seen_hashes.get(page_hash, 0) + 1
                    if seen_hashes[page_hash] >= self.max_repeat:
                        if heals < self.max_heals:
                            action = await self.healer.heal(page, "stuck")
                            if action:
                                heals += 1
                                self._emit("heal", action=action)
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
                            continue
                    result.status = TerminalState.ERROR
                    result.captures.extend(
                        await self._capture(page, response_id, "error_page")
                    )
                    break

                if state is not TerminalState.IN_PROGRESS:
                    result.status = state
                    break

                questions = self.normalizer.to_questions(snapshot)
                pending = [q for q in questions if q.id not in answered_ids]
                self._emit("questions", total=len(questions), pending=len(pending))
                if not pending:
                    if heals < self.max_heals:
                        action = await self.healer.heal(page, "no_questions")
                        if action:
                            heals += 1
                            self._emit("heal", action=action)
                            continue
                    result.status = TerminalState.ERROR
                    result.captures.extend(
                        await self._capture(page, response_id, "no_pending_questions")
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
                        continue
                    try:
                        await self.executor.apply(page, question, answer)
                    except Exception as exc:
                        result.captures.extend(
                            await self._capture(page, response_id, f"action_error:{exc}")
                        )
                    answered_ids.add(question.id)

                submitted = await self.executor.submit(page)
                self._emit("submit", ok=submitted, errors=list(self.executor.submit_errors))
                if not submitted:
                    detail = await self._page_text(page)
                    if detail:
                        self._emit("log", text=f"La página dice: {detail}", lane="none")
                    if heals < self.max_heals:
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
        self.store.finish_response(
            response_id,
            result.status,
            answers={a.question_id: a.value for a in result.answers},
            duration_ms=duration_ms,
            meta={"pages_visited": result.pages_visited},
        )
        if result.status is TerminalState.COMPLETE:
            self.store.record_earning(self.payout, survey_id, response_id)
        self._emit(
            "finished",
            status=result.status.value,
            pages=result.pages_visited,
            answers=len(result.answers),
            duration_ms=duration_ms,
            captures=len(result.captures),
        )
        return result

    async def _wait_ready(self, page: Any, timeout_s: float = 25.0, grace_s: float = 3.0) -> Any:
        """Wait until the page really shows answerable controls.

        Survey platforms render their questions asynchronously, so a blank page
        right after the navigation is normal, not an error. A welcome screen
        that hides the form behind a button is normal too: the healer opens it.
        """
        deadline = time.monotonic() + timeout_s
        text_seen_at: float | None = None
        interstitials = 0
        snapshot = await self.observer.snapshot(page)
        while True:
            if snapshot.has_visible_controls():
                return snapshot
            if snapshot.has_controls() and interstitials < 3:
                interstitials += 1
                action = await self.healer.open_interstitial(page)
                if action:
                    self._emit("heal", action=f"continuó con «{action}»")
                    snapshot = await self.observer.snapshot(page)
                    continue
            state = self.classifier.classify(snapshot)
            if state in (
                TerminalState.COMPLETE,
                TerminalState.SCREEN_OUT,
                TerminalState.QUOTA_FULL,
                TerminalState.LOOP_DETECTED,
            ):
                return snapshot
            now = time.monotonic()
            if snapshot.text.strip():
                if text_seen_at is None:
                    text_seen_at = now
                elif now - text_seen_at >= grace_s:
                    return snapshot
            else:
                text_seen_at = None
            if now >= deadline:
                return snapshot
            await page.wait_for_timeout(500)
            snapshot = await self.observer.snapshot(page)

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
