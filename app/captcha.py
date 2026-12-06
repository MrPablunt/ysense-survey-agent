"""Offline CAPTCHA handling for the PureSpectrum screener.

The screener shows a distorted image with a short code and asks the member to
type it. The image cannot be read from the DOM, so the solver saves it to disk
and waits for the characters to be written to a sibling text file. Any OCR
step (or a person) can then finish the challenge without the browser losing
the survey session.
"""

from __future__ import annotations

import asyncio
import base64
import re
import time
from pathlib import Path
from typing import Any, Callable

LogHook = Callable[[str], None]

CAPTCHA_IMAGE_SCRIPT = """
() => {
  const imgs = Array.from(document.querySelectorAll('img'));
  for (const img of imgs) {
    const alt = (img.alt || '').toLowerCase();
    const src = (img.src || '').toLowerCase();
    if (alt.includes('captcha') || src.includes('captcha')) {
      if (src.startsWith('data:image')) {
        return {src: img.src, alt: img.alt || ''};
      }
    }
  }
  return null;
}
"""

CAPTCHA_INPUT_SCRIPT = """
() => {
  const vis = (el) => el.getClientRects().length > 0 && !el.disabled && el.type !== 'hidden';
  const inputs = Array.from(document.querySelectorAll('input, textarea'));
  const text = inputs.filter((i) => vis(i) && (i.type === 'text' || i.tagName === 'TEXTAREA' || !i.type));
  const any = inputs.filter(vis);
  const target = text[0] || any[0];
  if (!target) return {ok: false, candidates: inputs.length};
  return {
    ok: true,
    tag: target.tagName.toLowerCase(),
    type: target.type || '',
    value: target.value || '',
    maxlength: target.maxLength && target.maxLength > 0 ? target.maxLength : 0,
    candidates: inputs.length,
  };
}
"""

NEXT_BUTTON_SELECTOR = (
    "button[aria-label*='next' i], button[aria-label*='go to' i], "
    "button[aria-label*='siguiente' i], button[aria-label*='continuar' i]"
)

CODE_RE = re.compile(r"[A-Za-z0-9]{3,12}")


class CaptchaSolver:
    """Solves the image challenge by handing the image to an external reader."""

    def __init__(
        self,
        directory: Path | str | None = None,
        timeout_s: float = 120.0,
        poll_s: float = 1.0,
        attempts: int = 2,
        log: LogHook | None = None,
    ) -> None:
        self.directory = Path(directory or "fixtures/captcha")
        self.timeout_s = timeout_s
        self.poll_s = poll_s
        self.attempts = attempts
        self.log = log or (lambda message: None)

    @property
    def image_path(self) -> Path:
        return self.directory / "pending.png"

    @property
    def request_path(self) -> Path:
        return self.directory / "pending.txt"

    @property
    def answer_path(self) -> Path:
        return self.directory / "answer.txt"

    async def solve(self, page: Any) -> str:
        """Type the challenge code; returns the code used or an empty string."""
        self.directory.mkdir(parents=True, exist_ok=True)
        for _ in range(self.attempts):
            image = await self._captcha_image(page)
            if not image:
                return ""
            if not self._write_image(image["src"]):
                return ""
            self.request_path.write_text(
                f"{self.image_path}\n{image.get('alt', '')}\n", encoding="utf-8"
            )
            self.log(f"CAPTCHA: imagen guardada en {self.image_path}")
            code = await self._await_answer()
            if not code:
                self.log("CAPTCHA: sin respuesta, la encuesta se omite")
                return ""
            self.log(f"CAPTCHA: código recibido '{code}'")
            if await self._type_code(page, code):
                self.log(f"CAPTCHA: código '{code}' escrito")
                if await self._wait_gone(page):
                    return code
                self.log("CAPTCHA: el código fue rechazado")
                continue
            return ""
        return ""

    async def _captcha_image(self, page: Any) -> dict[str, str] | None:
        for frame in list(page.frames):
            try:
                found = await frame.evaluate(CAPTCHA_IMAGE_SCRIPT)
            except Exception:
                continue
            if found:
                return found
        return None

    def _write_image(self, src: str) -> bool:
        if not src.startswith("data:image"):
            return False
        try:
            raw = base64.b64decode(src.split(",", 1)[1])
        except Exception:
            return False
        self.image_path.write_bytes(raw)
        return True

    async def _await_answer(self) -> str:
        deadline = time.monotonic() + self.timeout_s
        while time.monotonic() < deadline:
            if self.answer_path.exists():
                try:
                    raw = self.answer_path.read_text(encoding="utf-8").strip()
                except Exception:
                    raw = ""
                if raw:
                    match = CODE_RE.search(raw.replace(" ", ""))
                    self.answer_path.unlink(missing_ok=True)
                    if match:
                        return match.group(0)
            await asyncio.sleep(self.poll_s)
        return ""

    async def _type_code(self, page: Any, code: str) -> bool:
        target = await self._find_input(page)
        if target is None:
            self.log("CAPTCHA: no se encontró el campo de texto")
            return False
        frame, locator = target
        try:
            await locator.click(timeout=5000)
        except Exception:
            try:
                await locator.evaluate("el => el.click()")
            except Exception:
                self.log("CAPTCHA: el campo de texto no aceptó el foco")
                return False
        try:
            await locator.fill("")
        except Exception:
            pass
        for char in code:
            await locator.press_sequentially(char, delay=0)
        try:
            await locator.evaluate(
                "el => { el.dispatchEvent(new Event('input', {bubbles: true}));"
                " el.dispatchEvent(new Event('change', {bubbles: true})); }"
            )
        except Exception:
            pass
        await self._submit(page, frame)
        return True

    async def _find_input(self, page: Any, timeout_s: float = 15.0) -> tuple[Any, Any] | None:
        """The visible text field that belongs to the challenge."""
        deadline = time.monotonic() + timeout_s
        while True:
            for frame in list(page.frames):
                try:
                    info = await frame.evaluate(CAPTCHA_INPUT_SCRIPT)
                except Exception:
                    continue
                if not info.get("ok"):
                    continue
                selector = "textarea" if info.get("tag") == "textarea" else "input"
                locator = frame.locator(selector).first
                if await locator.count() == 0:
                    continue
                return frame, locator
            if time.monotonic() >= deadline:
                return None
            await page.wait_for_timeout(500)

    async def _submit(self, page: Any, frame: Any) -> None:
        try:
            button = frame.locator(NEXT_BUTTON_SELECTOR).first
            if await button.count():
                await button.click(timeout=5000)
                await page.wait_for_timeout(1500)
                return
        except Exception:
            pass
        try:
            locator = frame.locator("input:not([type=hidden]), textarea").first
            await locator.press("Enter", timeout=3000)
            await page.wait_for_timeout(1500)
        except Exception:
            pass

    async def _wait_gone(self, page: Any, timeout_s: float = 12.0) -> bool:
        """True when the challenge disappeared: the code was accepted."""
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if not await self._captcha_image(page):
                return True
            await page.wait_for_timeout(700)
        return False
