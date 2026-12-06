from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.config import PacingConfig
from app.executor import Executor
from app.models import Lane, TerminalState
from app.persona import Persona
from app.router import Router
from app.store import Store


class StubLLM:
    def __init__(self, response: str = "Todo bien, seguiría usando el servicio.") -> None:
        self.response = response
        self.calls: list[str] = []

    async def complete(self, prompt: str, **kwargs: object) -> str:
        self.calls.append(prompt)
        return self.response


@pytest.mark.anyio
async def test_agent_completes_a_survey(site, store: Store, persona: Persona, tmp_path: Path) -> None:
    from playwright.async_api import async_playwright

    from app.agent import SurveyAgent
    from app.observer import Observer

    llm = StubLLM()
    agent = SurveyAgent(
        persona=persona,
        store=store,
        observer=Observer(fails_dir=tmp_path / "fails"),
        router=Router(persona, llm=llm),
        executor=Executor(PacingConfig.fast()),
    )

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        result = await agent.run(page, site.url("survey_es.html"), "Encuesta ES")
        await browser.close()

    assert result.status is TerminalState.COMPLETE
    assert result.pages_visited >= 2

    responses = store.list_responses()
    assert len(responses) == 1
    assert responses[0]["status"] == TerminalState.COMPLETE.value

    lanes = {
        row["lane"]
        for row in store.conn.execute("SELECT lane FROM answer").fetchall()
    }
    assert Lane.PROFILE.value in lanes
    assert Lane.LLM.value in lanes


@pytest.mark.anyio
async def test_agent_demographics_are_not_asked_to_the_llm(site, store: Store, persona: Persona, tmp_path: Path) -> None:
    from playwright.async_api import async_playwright

    from app.agent import SurveyAgent
    from app.executor import Executor
    from app.observer import Observer

    llm = StubLLM()
    agent = SurveyAgent(
        persona=persona,
        store=store,
        observer=Observer(fails_dir=tmp_path / "fails"),
        router=Router(persona, llm=llm),
        executor=Executor(PacingConfig.fast()),
    )

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await agent.run(page, site.url("survey_es.html"), "Encuesta ES")
        await browser.close()

    # The LLM is consulted exactly once, for the open-text question only.
    assert len(llm.calls) == 1
    for prompt in llm.calls:
        assert "edad" not in prompt.lower()
        assert str(persona.zip_code) not in prompt


@pytest.mark.anyio
async def test_agent_detects_screen_out(site, store: Store, persona: Persona, tmp_path: Path) -> None:
    from playwright.async_api import async_playwright

    from app.agent import SurveyAgent
    from app.executor import Executor
    from app.observer import Observer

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
        result = await agent.run(page, site.url("screenout.html"), "Screenout")
        await browser.close()

    assert result.status is TerminalState.SCREEN_OUT


@pytest.mark.anyio
async def test_agent_detects_quota_full(site, store: Store, persona: Persona, tmp_path: Path) -> None:
    from playwright.async_api import async_playwright

    from app.agent import SurveyAgent
    from app.executor import Executor
    from app.observer import Observer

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
        result = await agent.run(page, site.url("quota.html"), "Quota")
        await browser.close()

    assert result.status is TerminalState.QUOTA_FULL


@pytest.mark.anyio
async def test_agent_detects_error_page(site, store: Store, persona: Persona, tmp_path: Path) -> None:
    from playwright.async_api import async_playwright

    from app.agent import SurveyAgent
    from app.executor import Executor
    from app.observer import Observer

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
        result = await agent.run(page, site.url("error.html"), "Error")
        await browser.close()

    assert result.status is TerminalState.ERROR


@pytest.mark.anyio
async def test_agent_stops_on_repeated_page_hash(site, store: Store, persona: Persona, tmp_path: Path) -> None:
    from playwright.async_api import async_playwright

    from app.agent import SurveyAgent
    from app.executor import Executor
    from app.observer import Observer

    fails = tmp_path / "fails"
    agent = SurveyAgent(
        persona=persona,
        store=store,
        observer=Observer(fails_dir=fails),
        router=Router(persona, llm=StubLLM()),
        executor=Executor(PacingConfig.fast()),
        max_repeat=2,
    )

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        result = await agent.run(page, site.url("loop.html"), "Loop")
        await browser.close()

    assert result.status is TerminalState.LOOP_DETECTED
    assert result.captures
    assert any(path.endswith(".html") for path in result.captures)
    assert any(path.endswith(".png") for path in result.captures)


@pytest.mark.anyio
async def test_agent_answers_iframe_questions(site, store: Store, persona: Persona, tmp_path: Path) -> None:
    from playwright.async_api import async_playwright

    from app.agent import SurveyAgent
    from app.executor import Executor
    from app.observer import Observer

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
        await agent.run(page, site.url("step1.html"), "Step1")
        await browser.close()

    # The demographics live in an iframe: they must be answered from the persona.
    rows = store.conn.execute(
        "SELECT question_id, lane, value FROM answer WHERE question_id LIKE 'f1:%'"
    ).fetchall()
    assert rows, "no answers were recorded for the iframe frame"

    lanes = {row["lane"] for row in rows}
    assert Lane.PROFILE.value in lanes
    assert Lane.LLM.value not in lanes

    values = {json.loads(row["value"]) for row in rows if row["value"] is not None}
    assert "25-34" in values
    assert "Female" in values


@pytest.mark.anyio
async def test_agent_answers_a_question_repeated_in_the_next_page(
    site, store: Store, persona: Persona, tmp_path: Path
) -> None:
    """The answered set is cleared after a submit, so the next page is answered again."""
    from playwright.async_api import async_playwright

    from app.agent import SurveyAgent
    from app.executor import Executor
    from app.observer import Observer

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
        result = await agent.run(page, site.url("repeat_question.html"), "Repetida")
        await browser.close()

    assert result.status is TerminalState.COMPLETE

    rows = store.conn.execute("SELECT question_id, lane, value FROM answer").fetchall()
    assert len(rows) == 2
    assert len({row["question_id"] for row in rows}) == 1
    assert {row["lane"] for row in rows} == {Lane.PROFILE.value}


@pytest.mark.anyio
async def test_agent_handles_a_spa_with_one_question_per_page(
    site, store: Store, persona: Persona, tmp_path: Path
) -> None:
    """Real survey platforms render asynchronously and advance with a Continue button."""
    from playwright.async_api import async_playwright

    from app.agent import SurveyAgent
    from app.executor import Executor
    from app.observer import Observer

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
        result = await agent.run(page, site.url("spa_survey.html"), "SPA")
        await browser.close()

    assert result.status is TerminalState.COMPLETE
    assert result.pages_visited >= 3

    rows = store.conn.execute("SELECT question_id, lane FROM answer").fetchall()
    assert len(rows) == 3
    assert {row["lane"] for row in rows} == {Lane.RULES.value, Lane.PROFILE.value, Lane.LLM.value}


@pytest.mark.anyio
async def test_agent_waits_for_a_question_that_renders_late(
    site, store: Store, persona: Persona, tmp_path: Path
) -> None:
    """The provider mounts its form seconds after the page loads.

    The agent used to read the waiting screen as a survey without questions
    and to end with an error and nothing answered.
    """
    from playwright.async_api import async_playwright

    from app.agent import SurveyAgent
    from app.executor import Executor
    from app.observer import Observer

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
        result = await agent.run(page, site.url("late_question.html"), "Tardía")
        await browser.close()

    assert result.status is TerminalState.COMPLETE

    rows = store.conn.execute("SELECT question_id, lane, value FROM answer").fetchall()
    assert len(rows) == 1
    assert rows[0]["lane"] == Lane.LLM.value
    assert rows[0]["value"]

    reasons = {
        row["reason"]
        for row in store.conn.execute("SELECT reason FROM capture").fetchall()
    }
    assert "no_pending_questions" not in reasons


@pytest.mark.anyio
async def test_agent_does_not_count_an_answer_that_did_not_land(
    site, store: Store, persona: Persona, tmp_path: Path
) -> None:
    """A control that refuses the value is retried, not taken as answered."""
    from playwright.async_api import async_playwright

    from app.agent import SurveyAgent
    from app.executor import Executor
    from app.observer import Observer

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
        result = await agent.run(page, site.url("rejects_answer.html"), "Rechaza")
        await browser.close()

    reasons = {
        row["reason"]
        for row in store.conn.execute("SELECT reason FROM capture").fetchall()
    }
    assert "answer_not_applied" in reasons

    rows = store.conn.execute("SELECT question_id FROM answer").fetchall()
    # The question was routed twice: the first attempt and the retry.
    assert len(rows) == 2
    assert len({row["question_id"] for row in rows}) == 1
    assert "respuesta" in rows[0]["question_id"]
