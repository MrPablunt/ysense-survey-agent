"""Self-correction for the survey pages.

Real survey platforms interleave screens that look like errors: a welcome
page with a "Begin" button, a consent banner, a countdown, a provider error
page, or a survey that only advances when Enter is pressed. This module
detects those situations and tries to move the survey forward instead of
giving up on the first hiccup.
"""

from __future__ import annotations

from typing import Any, Awaitable, Callable

from app.captcha import CaptchaSolver

LogHook = Callable[[str], None]
PromptHook = Callable[[str], Awaitable[bool]]

INTERSTITIAL_LABELS: tuple[str, ...] = (
    "begin survey",
    "start survey",
    "take survey",
    "continue to survey",
    "go to survey",
    "i agree",
    "i accept",
    "i consent",
    "agree and continue",
    "accept and continue",
    "continue",
    "siguiente",
    "continuar",
    "next",
    "begin",
    "start",
    "iniciar",
    "empezar",
    "empieza",
    "empecemos",
    "comenzar",
    "comience",
    "participar",
    "acepto",
    "de acuerdo",
)

SUBMIT_FALLBACK_LABELS: tuple[str, ...] = (
    "send my answers",
    "submit answers",
    "send answers",
    "enviar respuestas",
    "finalizar",
    "submit",
    "send",
    "done",
)

OVERLAY_LABELS: tuple[str, ...] = (
    "accept all",
    "accept cookies",
    "allow all",
    "aceptar todo",
    "permitir todas",
    "got it",
    "entendido",
)

COOKIE_SELECTORS: tuple[str, ...] = (
    "#cky-btn-accept",
    "button.cky-btn-accept",
    ".cky-btn-accept",
    "#CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll",
    "button.cc-btn-allow",
    "#onetrust-accept-btn-handler",
    "button[id*='accept-cookie' i]",
    "button[class*='cookie' i][class*='accept' i]",
)

SUBMIT_SELECTORS: tuple[str, ...] = (
    "button[type=submit]",
    "input[type=submit]",
    "button[aria-label*='submit' i]",
    "button[aria-label*='enviar' i]",
    "button[aria-label*='continue' i]",
)

CAPTCHA_MARKERS: tuple[str, ...] = (
    "captcha",
    "recaptcha",
    "hcaptcha",
    "verify you are human",
    "verifica que eres humano",
    "i am not a robot",
    "no soy un robot",
    "human verification",
    "type the characters",
    "characters you see in the image",
    "type the text in the image",
    "type what you see in the image",
    "escribe los caracteres",
    "escribe el siguiente código",
    "escribe el siguiente codigo",
    "write the code shown",
)

CAPTCHA_SELECTOR: str = (
    "input[name*='captcha' i], input[id*='captcha' i], input[placeholder*='captcha' i], "
    "[class*='captcha' i], [id*='captcha' i], img[src*='captcha' i], "
    "img[alt*='captcha' i], "
    "iframe[src*='recaptcha' i], iframe[src*='hcaptcha' i], "
    ".g-recaptcha, .h-captcha, [data-sitekey]"
)

EXPIRED_MARKERS: tuple[str, ...] = (
    "this survey is no longer available",
    "survey has expired",
    "encuesta ya no esta disponible",
    "no longer accepting responses",
)


class Healer:
    """Tries to unblock a survey page and reports what it did."""

    def __init__(
        self,
        log: LogHook | None = None,
        prompt: PromptHook | None = None,
        solver: CaptchaSolver | None = None,
    ) -> None:
        self.log = log or (lambda message: None)
        self.prompt = prompt
        self.solver = solver or CaptchaSolver(log=self.log)

    async def heal(self, page: Any, reason: str = "") -> str:
        """Return a description of the recovery performed, or an empty string."""
        text = await self._page_text(page)

        if await self.captcha_present(page):
            # The solver works offline: it is tried before asking the member,
            # so a survey is never left waiting for a reply.
            code = await self.solver.solve(page)
            if code:
                return f"resolvió el CAPTCHA «{code}»"
            solved = await self._ask_user("Hay un CAPTCHA en la ventana de Chrome: resuélvelo.")
            if solved:
                return "CAPTCHA resuelto por el usuario"
            return ""
        if reason == "submit_failed":
            action = await self._click_label(page, SUBMIT_FALLBACK_LABELS)
            if action:
                return f"envió con «{action}»"

        action = await self.open_interstitial(page)
        if action:
            return f"continuó con «{action}»"

        action = await self._click_label(page, OVERLAY_LABELS)
        if action:
            return f"cerró el aviso «{action}»"

        action = await self._click_selector(page, COOKIE_SELECTORS)
        if action:
            return f"aceptó las cookies «{action}»"

        if reason in ("submit_failed", "stuck") and await self._press_enter(page):
            return "avanzó con Enter"

        if any(marker in text for marker in EXPIRED_MARKERS):
            return ""

        try:
            await page.reload(wait_until="domcontentloaded")
            await page.wait_for_timeout(1200)
            return "recargó la página"
        except Exception:
            return ""

    async def open_interstitial(self, page: Any) -> str:
        """Click the welcome/consent button that hides the real form."""
        action = await self._click_label(page, INTERSTITIAL_LABELS)
        if action:
            return action
        return await self._click_selector(page, SUBMIT_SELECTORS)

    async def captcha_present(self, page: Any) -> bool:
        """True when the page really asks the member to prove they are human.

        Only the challenge elements count: a page that merely mentions the
        word "captcha" is a normal survey and must not be stopped.
        """
        for frame in list(page.frames):
            try:
                found = await frame.evaluate(
                    "() => document.querySelectorAll(%r).length" % CAPTCHA_SELECTOR
                )
            except Exception:
                found = 0
            if found:
                return True
        text = await self._page_text(page)
        if not any(marker in text for marker in CAPTCHA_MARKERS):
            return False
        for frame in list(page.frames):
            try:
                boxes = await frame.evaluate(
                    "() => document.querySelectorAll("
                    "\"input:not([type=hidden]), textarea\").length"
                )
            except Exception:
                boxes = 0
            if boxes:
                return True
        return False

    async def _page_text(self, page: Any) -> str:
        try:
            return (await page.inner_text("body")).lower()
        except Exception:
            return ""

    async def _click_label(self, page: Any, labels: tuple[str, ...]) -> str:
        for label in labels:
            for frame in list(page.frames):
                for selector in (
                    f"button:has-text('{label}')",
                    f"a:has-text('{label}')",
                    f"[role=button]:has-text('{label}')",
                    f"input[type=submit][value*='{label}' i]",
                ):
                    try:
                        locator = frame.locator(selector).first
                        if await locator.count() == 0:
                            continue
                        if not await locator.is_visible():
                            continue
                        if not await locator.is_enabled():
                            continue
                        caption = label
                        try:
                            visible = " ".join((await locator.inner_text()).split())
                            if visible:
                                caption = visible
                        except Exception:
                            pass
                        try:
                            await locator.click(timeout=4000)
                        except Exception:
                            # A banner may cover the button: the DOM click works anyway.
                            await locator.evaluate("el => el.click()")
                        await page.wait_for_timeout(700)
                        self.log(f"Acción correctiva: clic en «{caption}»")
                        return caption
                    except Exception:
                        continue
        return ""

    async def _click_selector(self, page: Any, selectors: tuple[str, ...]) -> str:
        for frame in list(page.frames):
            for selector in selectors:
                try:
                    locator = frame.locator(selector).first
                    if await locator.count() == 0:
                        continue
                    if not await locator.is_visible():
                        continue
                    if not await locator.is_enabled():
                        continue
                    try:
                        await locator.click(timeout=4000)
                    except Exception:
                        await locator.evaluate("el => el.click()")
                    await page.wait_for_timeout(900)
                    self.log(f"Acción correctiva: clic en «{selector}»")
                    return selector
                except Exception:
                    continue
        return ""

    async def _press_enter(self, page: Any) -> bool:
        for frame in list(page.frames):
            try:
                controls = frame.locator(
                    "input:not([type=hidden]):not([type=radio]):not([type=checkbox]), textarea"
                )
                if await controls.count() == 0:
                    continue
                await controls.last.focus(timeout=3000)
                await controls.last.press("Enter", timeout=3000)
                await page.wait_for_timeout(700)
                self.log("Acción correctiva: pulsó Enter para avanzar")
                return True
            except Exception:
                continue
        return False

    async def _ask_user(self, message: str) -> bool:
        if self.prompt is None:
            return False
        try:
            return bool(await self.prompt(message))
        except Exception:
            return False
