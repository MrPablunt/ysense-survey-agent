"""Flujo completo: panel -> login -> elegir encuesta -> responderla."""

from __future__ import annotations

import asyncio

import pytest

from app.agent import SurveyAgent
from app.config import PacingConfig
from app.executor import Executor
from app.models import TerminalState
from app.observer import Observer
from app.persona import Persona
from app.router import Router
from app.store import Store
from app.ysense import YSensePanel, choose_survey
from tests.test_panel import _panel, _sign_in


class StubLLM:
    async def complete(self, prompt: str, **kwargs: object) -> str:
        return "Todo bien, seguiría usando el servicio."


@pytest.mark.anyio
async def test_agent_finishes_the_survey_opened_from_the_panel(
    site, store: Store, persona: Persona, tmp_path
) -> None:
    from playwright.async_api import async_playwright

    agent = SurveyAgent(
        persona=persona,
        store=store,
        observer=Observer(fails_dir=tmp_path / "fails"),
        router=Router(persona, llm=StubLLM()),
        executor=Executor(PacingConfig.fast()),
    )

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        panel = _panel(page, site)

        typing = asyncio.create_task(_sign_in(page, site))
        assert await panel.request_login(timeout_s=25) is True
        await typing

        surveys = await panel.list_surveys(scrolls=1)
        target = choose_survey(surveys, "reward")
        assert target is not None

        opened = await panel.open_survey(target)
        result = await agent.run(opened, target.url, target.label, navigate=False)
        await browser.close()

    assert result.status is TerminalState.COMPLETE

    rows = store.conn.execute("SELECT question_id, lane FROM answer").fetchall()
    assert len(rows) >= 4
    lanes = {row["lane"] for row in rows}
    assert "profile" in lanes
    assert "rules" in lanes


@pytest.mark.anyio
async def test_agent_heals_the_interstitial_and_answers_the_survey(
    site, store: Store, persona: Persona, tmp_path
) -> None:
    """The survey opens with a welcome screen that only has a button."""
    from playwright.async_api import async_playwright

    agent = SurveyAgent(
        persona=persona,
        store=store,
        observer=Observer(fails_dir=tmp_path / "fails"),
        router=Router(persona, llm=StubLLM()),
        executor=Executor(PacingConfig.fast()),
    )

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto(site.url("panel/survey_cpx.html"))
        result = await agent.run(page, site.url("panel/survey_cpx.html"), "CPX")
        await browser.close()

    assert result.status is TerminalState.COMPLETE
    assert result.pages_visited >= 2
