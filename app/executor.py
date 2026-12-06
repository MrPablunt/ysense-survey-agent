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

    async def _locate(
        self, page: Any, question: Question, selector: str | None = None
    ) -> tuple[Any, Any]:
        """The frame and the control that really hold the answer.

        Providers reload their iframes, so the frame index taken from the
        snapshot can be stale. The control is looked up in every frame and the
        first match wins.
        """
        target = selector or question.selector
        frame = self._frame_for(page, question)
        try:
            if await frame.locator(target).count() > 0:
                return frame, frame.locator(target).first
        except Exception:
            pass
        for other in page.frames:
            if other is frame:
                continue
            try:
                if await other.locator(target).count() > 0:
                    return other, other.locator(target).first
            except Exception:
                continue
        return frame, frame.locator(target).first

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
        frame, locator = await self._locate(page, question)
        label = str(answer.value)
        option_value = label
        if label in question.options:
            index = question.options.index(label)
            if index < len(question.option_values):
                option_value = question.option_values[index]
        await self.pace_select()
        try:
            await locator.select_option(value=option_value, timeout=5000)
        except Exception:
            await self._reveal(locator)
            try:
                await locator.select_option(value=option_value, timeout=5000)
            except Exception:
                await self._set_value(locator, option_value)
        self.actions.append(f"select:{question.id}:{label}")
        return True

    async def _fill_single(self, page: Any, question: Question, answer: Answer) -> bool:
        option = str(answer.value)
        selector = question.option_selectors.get(option) or question.selector
        frame, locator = await self._locate(page, question, selector)
        await self.pace_click()
        if not await self._click_control(frame, locator):
            raise RuntimeError(f"no se pudo activar la opción {option!r}")
        self.actions.append(f"click:{question.id}:{option}")
        return True

    async def _fill_multi(self, page: Any, question: Question, answer: Answer) -> bool:
        values = answer.value if isinstance(answer.value, (list, tuple)) else [answer.value]
        clicked = False
        for value in values:
            label = str(value)
            selector = question.option_selectors.get(label)
            if not selector:
                continue
            frame, locator = await self._locate(page, question, selector)
            await self.pace_click()
            if await self._click_control(frame, locator):
                clicked = True
                self.actions.append(f"check:{question.id}:{label}")
        return clicked

    async def _click_control(self, frame: Any, locator: Any, timeout: int = 5000) -> bool:
        """Click a control that the site may render off-screen.

        Custom switches and styled radios keep the real input hidden outside
        the viewport, so a plain click raises "element is outside of the
        viewport". The visible label is tried next, and finally the DOM click
        event is dispatched directly.
        """
        try:
            await locator.scroll_into_view_if_needed(timeout=3000)
        except Exception:
            pass
        try:
            await locator.click(timeout=timeout, force=True)
            return True
        except Exception:
            pass
        element_id = ""
        try:
            element_id = await locator.get_attribute("id") or ""
        except Exception:
            pass
        if element_id:
            try:
                label = frame.locator(f'label[for="{element_id}"]').first
                if await label.count() > 0:
                    await label.scroll_into_view_if_needed(timeout=3000)
                    await label.click(timeout=timeout)
                    return True
            except Exception:
                pass
        try:
            await locator.evaluate("el => el.click()")
            return True
        except Exception:
            return False

    async def _fill_text(self, page: Any, question: Question, answer: Answer) -> bool:
        frame, locator = await self._locate(page, question)
        text = str(answer.value)
        try:
            await locator.scroll_into_view_if_needed(timeout=3000)
        except Exception:
            pass
        await self.pace_click()
        if not await self._click_control(frame, locator):
            await self._reveal(locator)
        try:
            if await locator.input_value(timeout=2000):
                await locator.fill("")
        except Exception:
            pass
        typed = True
        for char in text:
            await self.pace_type()
            try:
                await locator.press_sequentially(char, delay=0)
            except Exception:
                typed = False
                break
        if not typed:
            await self._set_value(locator, text)
        await self._sync_field(locator)
        self.actions.append(f"type:{question.id}:{len(text)}")
        return True

    async def _reveal(self, locator: Any) -> None:
        """Make a control that the site keeps hidden interactable."""
        try:
            await locator.evaluate(
                """el => {
                    const style = el.style;
                    style.setProperty('display', 'block', 'important');
                    style.setProperty('visibility', 'visible', 'important');
                    style.setProperty('opacity', '0.01', 'important');
                    style.setProperty('position', 'fixed', 'important');
                    style.setProperty('left', '0', 'important');
                    style.setProperty('top', '0', 'important');
                    style.setProperty('width', '12px', 'important');
                    style.setProperty('height', '12px', 'important');
                    style.setProperty('pointer-events', 'none', 'important');
                    style.setProperty('z-index', '1', 'important');
                }"""
            )
        except Exception:
            pass

    async def _set_value(self, locator: Any, value: str) -> None:
        """Write the value from the DOM when the site refuses the keyboard."""
        try:
            await locator.evaluate(
                """(el, value) => {
                    let proto = HTMLInputElement.prototype;
                    if (el instanceof HTMLSelectElement) proto = HTMLSelectElement.prototype;
                    else if (el instanceof HTMLTextAreaElement) proto = HTMLTextAreaElement.prototype;
                    const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
                    setter.call(el, value);
                    el.dispatchEvent(new Event('input', {bubbles: true}));
                    el.dispatchEvent(new Event('change', {bubbles: true}));
                }""",
                value,
            )
        except Exception:
            pass

    async def _sync_field(self, locator: Any) -> None:
        """Tell the page that the field really changed.

        Some frameworks only watch the model and not the DOM, so the "next"
        button stays disabled until the value reaches them.
        """
        try:
            await locator.evaluate(
                """el => {
                    el.dispatchEvent(new Event('input', {bubbles: true}));
                    el.dispatchEvent(new Event('change', {bubbles: true}));
                }"""
            )
        except Exception:
            pass

    # ------------------------------------------------------------- repairing

    async def verify(self, page: Any, question: Question, answer: Answer) -> bool:
        """True when the page really shows the chosen answer."""
        if answer.value is None:
            return True
        frame, locator = await self._locate(page, question)
        try:
            if question.control == "select":
                current = await locator.input_value(timeout=2000)
                return str(current) == str(self._expected_value(question, answer))
            if question.kind is QuestionKind.TEXT:
                current = await locator.input_value(timeout=2000)
                return self._text_matches(str(current), str(answer.value))
            for value in self._chosen_values(answer):
                selector = question.option_selectors.get(value)
                if not selector:
                    continue
                _, option = await self._locate(page, question, selector)
                if not await option.is_checked(timeout=2000):
                    return False
            return True
        except Exception:
            return False

    async def repair(self, page: Any, question: Question, answer: Answer) -> bool:
        """Re-apply an answer that the page did not register."""
        if answer.value is None:
            return False
        frame, locator = await self._locate(page, question)
        try:
            if question.control == "select":
                await locator.select_option(value=self._expected_value(question, answer), timeout=4000)
            elif question.kind is QuestionKind.TEXT:
                await locator.click(timeout=3000, force=True)
                await locator.fill(str(answer.value))
                await self._sync_field(locator)
            else:
                for value in self._chosen_values(answer):
                    selector = question.option_selectors.get(value)
                    if not selector:
                        continue
                    _, option = await self._locate(page, question, selector)
                    element_id = await option.get_attribute("id") or ""
                    if element_id:
                        label = frame.locator(f'label[for="{element_id}"]').first
                        if await label.count() > 0:
                            await label.click(timeout=4000, force=True)
                            continue
                    await option.click(timeout=4000, force=True)
        except Exception:
            return False
        return await self.verify(page, question, answer)

    @staticmethod
    def _text_matches(current: str, expected: str) -> bool:
        """True when the field really holds the answer.

        The site may trim the text or add its own punctuation, so a truncated
        version counts, but an empty field never does.
        """
        actual = " ".join(current.split()).strip().lower()
        wanted = " ".join(expected.split()).strip().lower()
        if not actual:
            return False
        if actual == wanted:
            return True
        if len(actual) >= 8 and wanted.startswith(actual[:24]):
            return True
        return len(wanted) >= 8 and actual.startswith(wanted[:24])

    @staticmethod
    def _chosen_values(answer: Answer) -> list[str]:
        if isinstance(answer.value, (list, tuple)):
            return [str(value) for value in answer.value]
        return [str(answer.value)]

    @staticmethod
    def _expected_value(question: Question, answer: Answer) -> str:
        label = str(answer.value)
        if label in question.options:
            index = question.options.index(label)
            if index < len(question.option_values):
                return question.option_values[index]
        return label

    async def _signature(self, page: Any) -> str:
        """Structure of the page: it changes when the survey really advances."""
        parts: list[str] = []
        for frame in page.frames:
            try:
                markup = await frame.evaluate(
                    "() => Array.from(document.querySelectorAll('input,select,textarea,button'))"
                    ".map(n => (n.id || '') + '|' + (n.name || '') + '|' + (n.type || ''))"
                    ".sort().join(',')"
                )
            except Exception:
                markup = ""
            try:
                text = await frame.evaluate(
                    "() => (document.body ? document.body.innerText : '').slice(0, 150)"
                )
            except Exception:
                text = ""
            parts.append(f"{markup}||{' '.join((text or '').split())[:150]}")
        return f"{page.url}|" + "|".join(parts)

    async def submit(self, page: Any, selector: str | None = None) -> bool:
        """Advance the survey and confirm that the page really changed."""
        await self.pace_submit()
        frames = [page.main_frame] + [f for f in page.frames if f != page.main_frame]
        for frame in frames:
            candidates: list[str] = []
            if selector:
                candidates.append(selector)
            for label in SUBMIT_LABELS:
                candidates.append(f"button:has-text('{label}')")
                candidates.append(f"[role=button]:has-text('{label}')")
            candidates.extend(["button[type=submit]", "input[type=submit]"])
            for candidate in candidates:
                try:
                    locator = frame.locator(candidate).first
                    if await locator.count() == 0:
                        continue
                    if not await locator.is_visible():
                        continue
                    if not await locator.is_enabled():
                        continue
                except Exception:
                    continue
                before = await self._signature(page)
                pages_before = len(getattr(page.context, "pages", []) or [])
                try:
                    await locator.click(timeout=2500)
                except Exception as exc:
                    self.submit_errors.append(f"{candidate}: {type(exc).__name__}")
                    continue
                await page.wait_for_timeout(900)
                after = await self._signature(page)
                pages_after = len(getattr(page.context, "pages", []) or [])
                if after != before or pages_after != pages_before:
                    self.actions.append(f"submit:{candidate}")
                    self.submit_errors.clear()
                    return True
                self.submit_errors.append(f"{candidate}: la página no avanzó")
        return False
