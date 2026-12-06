"""Driver for the ySense member panel.

The panel lists the surveys available to the logged-in member, each row
carrying the provider link that actually opens the survey:

    <tr href="<survey_link>" data-survey_id="..." data-survey_loi="..."
        data-survey_reward="...">
      <td class="provider1">CPX Research</td>
      <td class="surveyIdColumn"><span class="project"><var>12345</var></span></td>
      <td class="surveyLoiColumn"><var>15</var> min</td>
      <td class="reward"><div class="survey-button blue">$1.50</div></td>
    </tr>

The grid view uses the same data on `a.insurvey` elements.
"""

from __future__ import annotations

import asyncio
import base64
import re
import time
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import unquote

PANEL_URL = "https://www.ysense.com/surveys"
LOGIN_URL = "https://www.ysense.com/login"
LOGIN_COOKIE = "__urqm"

_NUMBER_RE = re.compile(r"(\d+(?:[.,]\d+)?)")
_MINUTES_RE = re.compile(r"(\d+)\s*min", re.I)

LogHook = Callable[[str], None]


@dataclass(frozen=True)
class PanelSurvey:
    """One survey offered by the panel."""

    title: str
    provider: str
    reward: str
    reward_value: float
    minutes: int | None
    url: str
    survey_id: str

    @property
    def label(self) -> str:
        bits = [self.provider or "Encuesta", self.title]
        if self.reward:
            bits.append(self.reward)
        if self.minutes:
            bits.append(f"{self.minutes} min")
        return " · ".join(b for b in bits if b)

    @property
    def minutes_per_dollar(self) -> float:
        if not self.reward_value or not self.minutes:
            return float("inf")
        return self.minutes / self.reward_value


EXTRACT_SCRIPT = """
() => {
  const out = [];
  const seen = new Set();
  const nodes = document.querySelectorAll(
    'tr.survey-link, a.insurvey, a[data-survey_id], div.insurveyw'
  );
  for (const el of nodes) {
    const anchor = el.tagName === 'A' ? el : el.querySelector('a[href]');
    const raw = (anchor && anchor.getAttribute('href')) || el.getAttribute('href') || '';
    if (!raw || raw.charAt(0) === '#') continue;
    let href = raw;
    try { href = new URL(raw, location.href).href; } catch (e) { href = raw; }
    const id = el.getAttribute('data-survey_id')
      || el.getAttribute('data-surveyid')
      || (anchor && (anchor.getAttribute('data-survey_id')
        || anchor.getAttribute('data-surveyid'))) || '';
    const key = id || href;
    if (seen.has(key)) continue;
    seen.add(key);
    const row = el.closest('tr') || el.closest('.insurveyw') || el;
    const pick = (sel) => {
      const node = row.querySelector(sel);
      return node ? (node.innerText || '').trim() : '';
    };
    const whole = (row.innerText || '').split('\\n').map(s => s.trim()).filter(Boolean);
    out.push({
      title: pick('.project') || pick('.router-name') || whole[0] || '',
      provider: pick('td.provider1') || pick('.provider2') || pick('.router-name') || '',
      reward: pick('.reward') || pick('.survey-button')
        || el.getAttribute('data-survey_reward') || el.getAttribute('data-payout') || '',
      loi: pick('.surveyLoiColumn') || el.getAttribute('data-survey_loi') || '',
      url: href,
      survey_id: id
    });
  }
  return out;
}
"""


def provider_url(url: str) -> str:
    """Direct provider link carried by the tile URL (base64 in ``slink``).

    ySense shows a "we found a better survey" modal instead of forwarding the
    member to the provider, so the panel link is decoded to reach the survey
    the member actually picked.
    """
    query = url.partition("?")[2]
    for chunk in query.split("&"):
        key, _, value = chunk.partition("=")
        if key.strip().lower() != "slink" or not value:
            continue
        raw = unquote(value)
        padded = raw + "=" * (-len(raw) % 4)
        try:
            decoded = base64.urlsafe_b64decode(padded).decode("utf-8", "replace")
        except Exception:
            continue
        if decoded.startswith("http"):
            return decoded
    return ""


def _parse_reward(text: str) -> float:
    match = _NUMBER_RE.search(text or "")
    if not match:
        return 0.0
    try:
        return float(match.group(1).replace(",", "."))
    except ValueError:
        return 0.0


def _parse_minutes(text: str) -> int | None:
    match = _MINUTES_RE.search(text or "")
    if match:
        return int(match.group(1))
    bare = _NUMBER_RE.search(text or "")
    return int(bare.group(1)) if bare else None


class YSensePanel:
    """Opens the panel, waits for the member to sign in, lists the surveys."""

    def __init__(
        self,
        page: Any,
        log: LogHook | None = None,
        panel_url: str = PANEL_URL,
        login_url: str = LOGIN_URL,
    ) -> None:
        self.page = page
        self.log = log or (lambda message: None)
        self.panel_url = panel_url
        self.login_url = login_url

    # ------------------------------------------------------------------ login

    async def is_logged_in(self) -> bool:
        try:
            cookies = await self.page.context.cookies()
        except Exception:
            cookies = []
        if any(cookie.get("name") == LOGIN_COOKIE for cookie in cookies):
            return True
        try:
            return bool(
                await self.page.evaluate(
                    """() => {
                        const links = Array.from(document.querySelectorAll('a,button'));
                        const has = (re) => links.some(
                            a => re.test((a.innerText || '').trim())
                        );
                        if (has(/sign\\s?in|log\\s?in|iniciar\\s+sesi/i)) return false;
                        return has(/sign\\s?out|log\\s?out|logout|cerrar\\s+sesi[oó]n|my\\s+account|mi\\s+cuenta/i);
                    }"""
                )
            )
        except Exception:
            return False

    async def open_panel(self) -> None:
        await self.page.goto(self.panel_url, wait_until="domcontentloaded")
        await self._settle()

    async def request_login(
        self,
        ack: Any = None,
        timeout_s: float = 600.0,
        on_prompt: Callable[[], None] | None = None,
    ) -> bool:
        """Show the login page and wait until the member signs in.

        The credentials are typed by the member in the real browser window;
        the agent never sees them. It only watches for the session cookie
        that ySense sets after a successful sign in.
        """
        if await self.is_logged_in():
            return True
        await self.page.goto(self.login_url, wait_until="domcontentloaded")
        await self._settle()
        self.log("Abre Chrome e inicia sesión en ySense (usuario y contraseña).")
        if on_prompt is not None:
            on_prompt()
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if await self.is_logged_in():
                self.log("Sesión iniciada correctamente.")
                return True
            if ack is not None and ack.is_set():
                self.log("Sesión confirmada por el usuario.")
                return True
            await asyncio.sleep(1.5)
        self.log("No se detectó el inicio de sesión dentro del tiempo esperado.")
        return False

    # ------------------------------------------------------------------- list

    async def _survey_count(self) -> int:
        """Rows of the survey list that the panel has already rendered."""
        try:
            count = await self.page.evaluate(
                "() => document.querySelectorAll("
                "'tr.survey-link, a.insurvey, a[data-survey_id], div.insurveyw').length"
            )
        except Exception:
            return 0
        try:
            return int(count)
        except (TypeError, ValueError):
            return 0

    async def _wait_for_rows(self, minimum: int, timeout_s: float) -> bool:
        """Wait until the list grows past the rows already known."""
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if await self._survey_count() > minimum:
                return True
            await self.page.wait_for_timeout(400)
        return False

    async def _at_bottom(self) -> bool:
        """True when the page cannot scroll any further."""
        try:
            return bool(
                await self.page.evaluate(
                    "() => { const el = document.scrollingElement || document.body;"
                    " return el.scrollHeight - el.scrollTop - window.innerHeight < 200; }"
                )
            )
        except Exception:
            return True

    async def list_surveys(self, scrolls: int = 4) -> list[PanelSurvey]:
        """Read the rendered survey list, scrolling to load more entries."""
        count = await self._survey_count()
        if count == 0:
            await self._wait_for_rows(0, timeout_s=15.0)
            count = await self._survey_count()
        for _ in range(scrolls):
            if count == 0 or await self._at_bottom():
                break
            await self.page.evaluate(
                "() => window.scrollTo(0, document.body.scrollHeight)"
            )
            grew = await self._wait_for_rows(count, timeout_s=2.0)
            count = await self._survey_count()
            if not grew:
                break
        await self.page.wait_for_timeout(400)
        try:
            rows = await self.page.evaluate(EXTRACT_SCRIPT)
        except Exception:
            return []
        surveys: list[PanelSurvey] = []
        for row in rows:
            reward_text = str(row.get("reward") or "").strip()
            loi_text = str(row.get("loi") or "").strip()
            surveys.append(
                PanelSurvey(
                    title=str(row.get("title") or "").strip(),
                    provider=str(row.get("provider") or "").strip(),
                    reward=reward_text,
                    reward_value=_parse_reward(reward_text),
                    minutes=_parse_minutes(loi_text),
                    url=str(row.get("url") or "").strip(),
                    survey_id=str(row.get("survey_id") or "").strip(),
                )
            )
        surveys = [s for s in surveys if s.url]
        self.log(f"Encuestas disponibles en el panel: {len(surveys)}")
        return surveys

    # ------------------------------------------------------------------ open

    async def open_survey(self, survey: PanelSurvey) -> Any:
        """Open the survey and return the page that shows it.

        ySense intercepts the click on a tile and offers a different survey
        ("we found a better survey"), so the modal is accepted when it shows
        up: the member always answers the survey the panel hands over.
        """
        page = self.page
        direct = provider_url(survey.url)
        known = set(page.context.pages)
        handle = await self._find_row(survey)
        if handle is not None:
            try:
                await handle.click(timeout=6000)
            except Exception:
                pass
            await page.wait_for_timeout(1800)
            fresh = [p for p in page.context.pages if p not in known]
            if fresh:
                opened = fresh[-1]
                try:
                    await opened.wait_for_load_state("domcontentloaded")
                except Exception:
                    pass
                await opened.wait_for_timeout(2500)
                if not self._left_panel(opened.url):
                    self.log(f"Encuesta abierta en una pestaña nueva: {survey.label}")
                    return opened
                try:
                    await opened.close()
                except Exception:
                    pass
            if not self._left_panel(page.url):
                self.log(f"Encuesta abierta: {survey.label}")
                return page

        if await self._accept_recommendation(page):
            fresh = [p for p in page.context.pages if p not in known]
            await page.wait_for_timeout(2500)
            fresh = [p for p in page.context.pages if p not in known]
            if fresh:
                opened = fresh[-1]
                try:
                    await opened.wait_for_load_state("domcontentloaded")
                except Exception:
                    pass
                await opened.wait_for_timeout(2500)
                if not self._left_panel(opened.url):
                    self.log(f"Encuesta abierta por el panel: {survey.label}")
                    return opened
                try:
                    await opened.close()
                except Exception:
                    pass
            if not self._left_panel(page.url):
                self.log(f"Encuesta abierta por el panel: {survey.label}")
                return page

        # The panel keeps the member on its own page, so the provider link
        # carried by the tile is used directly.
        if direct:
            if await self._goto(page, direct):
                await self._settle(2000)
                if not self._left_panel(page.url):
                    self.log(f"Encuesta abierta por enlace del proveedor: {survey.label}")
                    return page

        if not survey.url:
            self.log(f"No se encontró la fila de «{survey.label}» y no hay enlace directo.")
            return page
        if await self._goto(page, survey.url):
            self.log(f"Encuesta abierta por enlace directo: {survey.label}")
        else:
            self.log(f"No se pudo abrir «{survey.label}».")
        return page

    async def _goto(self, page: Any, url: str) -> bool:
        """Navigate, tolerating the cancellations that click-trackers cause."""
        try:
            await page.goto(url, wait_until="domcontentloaded")
            return True
        except Exception:
            try:
                await page.wait_for_timeout(1500)
            except Exception:
                pass
            return not self._left_panel(page.url)

    async def _accept_recommendation(self, page: Any) -> bool:
        """Accept the survey the panel offers in place of the chosen one."""
        for frame in list(page.frames):
            for selector in (
                "button:has-text('Start survey')",
                "a:has-text('Start survey')",
            ):
                try:
                    locator = frame.locator(selector).first
                    if await locator.count() == 0:
                        continue
                    if not await locator.is_visible():
                        continue
                    await locator.click(timeout=4000)
                    self.log("Se acepta la encuesta que ofrece el panel.")
                    return True
                except Exception:
                    continue
        return False

    async def _find_row(self, survey: PanelSurvey) -> Any:
        """Locate the exact row of a survey, or nothing.

        The panel lists one row per survey; matching by ``data-survey_id`` is
        the only safe way to pick one, because any other row belongs to a
        different survey.
        """
        page = self.page
        if not survey.survey_id:
            return None
        selectors = (
            f'tr.survey-link[data-survey_id="{survey.survey_id}"]',
            f'a.insurvey[data-survey_id="{survey.survey_id}"]',
            f'a[data-survey_id="{survey.survey_id}"]',
            f'a[data-surveyid="{survey.survey_id}"]',
            f'[data-surveyid="{survey.survey_id}"] a[href]',
            f'[data-survey_id="{survey.survey_id}"]',
        )
        for selector in selectors:
            try:
                handle = await page.query_selector(selector)
            except Exception:
                handle = None
            if handle is not None:
                return handle
        return None

    def _left_panel(self, url: str) -> bool:
        """True when the browser is still showing the member panel."""
        current = (url or "").split("?")[0].split("#")[0].rstrip("/")
        target = self.panel_url.split("?")[0].rstrip("/")
        return current == target or current.startswith(target + "/")

    async def _settle(self, ms: int = 1500) -> None:
        try:
            await self.page.wait_for_load_state("domcontentloaded")
        except Exception:
            pass
        await self.page.wait_for_timeout(ms)


def choose_survey(
    surveys: list[PanelSurvey],
    criterion: str = "reward",
    exclude: set[str] | None = None,
) -> PanelSurvey | None:
    """Pick the survey that best matches the criterion."""
    skipped = exclude or set()
    pool = [s for s in surveys if s.url and s.survey_id not in skipped and s.url not in skipped]
    if not pool:
        return None
    if criterion == "fast":
        return min(pool, key=lambda s: (s.minutes or 999, -s.reward_value))
    if criterion == "first":
        return pool[0]
    return max(pool, key=lambda s: (s.reward_value, -(s.minutes or 999)))
