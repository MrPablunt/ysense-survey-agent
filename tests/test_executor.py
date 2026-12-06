from __future__ import annotations

import random
import statistics

import pytest

from app.config import PacingConfig
from app.executor import Executor
from app.models import Answer, Lane, QuestionKind
from tests.harness import load_questions


def question_from_fixture(name: str, fixture: str):
    return next(q for q in load_questions(fixture) if q.name == name)


def test_pacing_is_gaussian_around_mu() -> None:
    executor = Executor(PacingConfig(), rng=random.Random(1234))
    samples = [executor._delay(PacingConfig().click_mu, PacingConfig().click_sigma) for _ in range(2000)]

    assert statistics.mean(samples) == pytest.approx(0.90, abs=0.03)
    assert statistics.pstdev(samples) == pytest.approx(0.35, abs=0.03)


def test_pacing_is_clamped() -> None:
    executor = Executor(PacingConfig(), rng=random.Random(7))

    samples = [executor._delay(0.9, 0.35) for _ in range(5000)]

    assert min(samples) >= PacingConfig().min_delay
    assert max(samples) <= PacingConfig().max_delay


@pytest.mark.anyio
async def test_single_choice_is_clicked(site) -> None:
    from playwright.async_api import async_playwright

    executor = Executor(PacingConfig.fast())
    question = question_from_fixture("satisfaccion", "survey_es.html")

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto(site.url("survey_es.html"))
        await executor.apply(page, question, Answer(question.id, "Satisfecho", Lane.RULES))
        checked = await page.locator('[name="satisfaccion"]:checked').count()
        await browser.close()

    assert checked == 1


@pytest.mark.anyio
async def test_multi_choice_checks_several_boxes(site) -> None:
    from playwright.async_api import async_playwright

    executor = Executor(PacingConfig.fast())
    question = question_from_fixture("channels", "step1.html")

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto(site.url("step1.html"))
        await executor.apply(page, question, Answer(question.id, ["Web", "Mobile app"], Lane.RULES))
        checked = await page.locator('[name="channels"]:checked').count()
        await browser.close()

    assert checked == 2


@pytest.mark.anyio
async def test_select_is_applied(site) -> None:
    from playwright.async_api import async_playwright

    executor = Executor(PacingConfig.fast())
    question = question_from_fixture("country", "step1.html")

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto(site.url("step1.html"))
        await executor.apply(page, question, Answer(question.id, "Mexico", Lane.PROFILE))
        value = await page.locator('[name="country"]').input_value()
        await browser.close()

    assert value == "Mexico"


@pytest.mark.anyio
async def test_text_is_typed_letter_by_letter(site) -> None:
    from playwright.async_api import async_playwright

    executor = Executor(PacingConfig.fast())
    question = question_from_fixture("comments", "step1.html")

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto(site.url("step1.html"))
        await executor.apply(page, question, Answer(question.id, "Me gusta", Lane.LLM))
        value = await page.locator("#comments").input_value()
        await browser.close()

    assert value == "Me gusta"


@pytest.mark.anyio
async def test_iframe_question_is_answered_in_its_frame(site) -> None:
    from playwright.async_api import async_playwright

    executor = Executor(PacingConfig.fast())
    question = question_from_fixture("age", "demographics.html")
    question = type(question)(**{**question.__dict__, "frame_id": "f1"})

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto(site.url("step1.html"))
        await page.wait_for_timeout(300)
        await executor.apply(page, question, Answer(question.id, "25-34", Lane.PROFILE))
        checked = await page.frame_locator("iframe").locator('[name="age"]:checked').count()
        await browser.close()

    assert checked == 1


@pytest.mark.anyio
async def test_submit_clicks_the_button_and_advances(site) -> None:
    from playwright.async_api import async_playwright

    executor = Executor(PacingConfig.fast())

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto(site.url("step1.html"))
        submitted = await executor.submit(page)
        await browser.close()

    assert submitted is True
    assert executor.submit_errors == []
    assert any(action.startswith("submit:") for action in executor.actions)


@pytest.mark.anyio
async def test_submit_ignores_a_disabled_button(site) -> None:
    from playwright.async_api import async_playwright

    executor = Executor(PacingConfig.fast())

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto(site.url("late_question.html"))
        await page.wait_for_timeout(9000)
        disabled = await page.locator("#continuar").is_disabled()
        submitted = await executor.submit(page)
        await browser.close()

    assert disabled is True
    assert submitted is False
