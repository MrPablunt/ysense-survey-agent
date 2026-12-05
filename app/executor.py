from __future__ import annotations

import asyncio
import random
from typing import Any

from app.config import PacingConfig
from app.models import Answer, Question, QuestionKind


SUBMIT_LABELS = (
    "Continue",
    "Siguiente",
    "Continuar",
    "Next",
    "Enviar",
    "Submit",
    "Finalizar",
    "Done",
    "Guardar",
    "Save",
)


class Executor:
    """Performs answer actions on the page with gaussian pacing."""

    def __init__(self, pacing: PacingConfig | None = None, rng: random.Random | None = None) -> None:
        self.pacing = pacing or PacingConfig()
        self.rng = rng or random.Random()
        self.actions: list[str] = []
        self.submit_errors: list[str] = []

    # -------------------------------------------------------------- pacing

    def _delay(self, mu: float, sigma: float) -> float:
        delay = self.rng.gauss(mu, sigma)
        return max(self.pacing.min_delay, min(self.pacing.max_delay, delay))

    async def pace_click(self) -> float:
        delay = self._delay(self.pacing.click_mu, self.pacing.click_sigma)
        await asyncio.sleep(delay)
        return delay

    async def pace_type(self) -> float:
        delay = self._delay(self.pacing.typing_mu, self.pacing.typing_sigma)
        await asyncio.sleep(delay)
        return delay

    async def pace_select(self) -> float:
        delay = self._delay(self.pacing.select_mu, self.pacing.select_sigma)
        await asyncio.sleep(delay)
        return delay

    async def pace_submit(self) -> float:
        delay = self._delay(self.pacing.submit_mu, self.pacing.submit_sigma)
        await asyncio.sleep(delay)
        return delay

    # -------------------------------------------------------------- actions

    def _frame_for(self, page: Any, question: Question) -> Any:
        frames = page.frames
        try:
            index = int(question.frame_id.lstrip("f"))
        except ValueError:
            index = 0
        if 0 <= index < len(frames):
            return frames[index]
        return page.main_frame

    async def apply(self, page: Any, question: Question, answer: Answer) -> bool:
        if answer.value is None:
            self.actions.append(f"skip:{question.id}")
            return False
        if question.control == "select":
            return await self._fill_select(page, question, answer)
        if question.kind is QuestionKind.TEXT:
            return await self._fill_text(page, question, answer)
        if question.kind is QuestionKind.MULTI:
            return await self._fill_multi(page, question, answer)
        return await self._fill_single(page, question, answer)

    async def _fill_select(self, page: Any, question: Question, answer: Answer) -> bool:
        frame = self._frame_for(page, question)
        locator = frame.locator(question.selector).first
        label = str(answer.value)
        option_value = label
        if label in question.options:
            index = question.options.index(label)
            if index < len(question.option_values):
                option_value = question.option_values[index]
        await self.pace_select()
        await locator.select_option(value=option_value, timeout=5000)
        self.actions.append(f"select:{question.id}:{label}")
        return True

    async def _fill_single(self, page: Any, question: Question, answer: Answer) -> bool:
        frame = self._frame_for(page, question)
        option = str(answer.value)
        selector = question.option_selectors.get(option) or question.selector
        locator = frame.locator(selector).first
        try:
            await locator.scroll_into_view_if_needed(timeout=3000)
        except Exception:
            pass
        await self.pace_click()
        await locator.click(timeout=5000, force=True)
        self.actions.append(f"click:{question.id}:{option}")
        return True

    async def _fill_multi(self, page: Any, question: Question, answer: Answer) -> bool:
        frame = self._frame_for(page, question)
        values = answer.value if isinstance(answer.value, (list, tuple)) else [answer.value]
        clicked = False
        for value in values:
            label = str(value)
            selector = question.option_selectors.get(label)
            if not selector:
                continue
            locator = frame.locator(selector).first
            await self.pace_click()
            try:
                await locator.click(timeout=5000, force=True)
                clicked = True
                self.actions.append(f"check:{question.id}:{label}")
            except Exception:
                continue
        return clicked

    async def _fill_text(self, page: Any, question: Question, answer: Answer) -> bool:
        frame = self._frame_for(page, question)
        locator = frame.locator(question.selector).first
        text = str(answer.value)
        try:
            await locator.scroll_into_view_if_needed(timeout=3000)
        except Exception:
            pass
        await self.pace_click()
        await locator.click(timeout=5000, force=True)
        await locator.fill("")
        for char in text:
            await self.pace_type()
            await locator.press_sequentially(char, delay=0)
        self.actions.append(f"type:{question.id}:{len(text)}")
        return True

    async def submit(self, page: Any, selector: str | None = None) -> bool:
        await self.pace_submit()
        if selector:
            candidates = [selector]
        else:
            candidates = ["button[type=submit]", "input[type=submit]"]
            for label in SUBMIT_LABELS:
                candidates.append(f"button:has-text('{label}')")
                candidates.append(f"[role=button]:has-text('{label}')")
                candidates.append(f"a:has-text('{label}')")
        for candidate in candidates:
            if not candidate:
                continue
            locator = page.locator(candidate).first
            try:
                if await locator.count() == 0:
                    continue
                await locator.click(timeout=5000)
                self.actions.append(f"submit:{candidate}")
                return True
            except Exception as exc:
                self.submit_errors.append(f"{candidate}: {type(exc).__name__}: {exc}")
                continue
        return False
