"""Panel de ySense: login, listado de encuestas y apertura."""

from __future__ import annotations

import asyncio

import pytest

from app.ysense import YSensePanel, choose_survey


async def _sign_in(page, site) -> None:
    """Simula al miembro escribiendo su usuario y contraseña."""
    await page.wait_for_url("**/panel/login.html", timeout=20000)
    await page.wait_for_selector("#username", timeout=10000)
    await page.fill("#username", "member@example.com")
    await page.fill("#password", "secret")
    await page.click("button[type=submit]")
    await page.wait_for_timeout(800)


def _panel(page, site) -> YSensePanel:
    return YSensePanel(
        page,
        panel_url=site.url("panel/surveys.html"),
        login_url=site.url("panel/login.html"),
    )


@pytest.mark.anyio
async def test_panel_asks_for_the_login_when_the_member_is_signed_out(site) -> None:
    from playwright.async_api import async_playwright

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        panel = _panel(page, site)
        await panel.open_panel()
        assert await panel.is_logged_in() is False
        await browser.close()


@pytest.mark.anyio
async def test_panel_detects_the_login_and_lists_the_surveys(site) -> None:
    from playwright.async_api import async_playwright

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        panel = _panel(page, site)

        typing = asyncio.create_task(_sign_in(page, site))
        signed_in = await panel.request_login(timeout_s=25)
        await typing

        assert signed_in is True
        assert await panel.is_logged_in() is True

        surveys = await panel.list_surveys(scrolls=1)
        assert len(surveys) == 3

        cpx = next(s for s in surveys if s.survey_id == "7001")
        assert cpx.provider == "CPX Research"
        assert cpx.reward_value == 1.5
        assert cpx.minutes == 12
        assert cpx.url.endswith("survey_cpx.html")

        router = next(s for s in surveys if s.survey_id == "7003")
        assert router.provider == "Daily Survey Routers"
        await browser.close()


@pytest.mark.anyio
async def test_panel_opens_the_survey_that_was_chosen(site) -> None:
    from playwright.async_api import async_playwright

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        panel = _panel(page, site)

        typing = asyncio.create_task(_sign_in(page, site))
        await panel.request_login(timeout_s=25)
        await typing

        surveys = await panel.list_surveys(scrolls=1)
        target = choose_survey(surveys, "reward")
        assert target is not None
        assert target.survey_id == "7001"

        opened = await panel.open_survey(target)
        assert opened.url.endswith("survey_cpx.html")
        assert "consumer study" in (await opened.title()).lower()
        await browser.close()


def test_choose_survey_follows_the_criterion() -> None:
    from app.ysense import PanelSurvey

    surveys = [
        PanelSurvey("a", "CPX", "$1.50", 1.5, 12, "http://x/1", "1"),
        PanelSurvey("b", "Dynata", "$0.75", 0.75, 5, "http://x/2", "2"),
        PanelSurvey("c", "Router", "$0.40", 0.4, 8, "http://x/3", "3"),
    ]
    assert choose_survey(surveys, "reward").survey_id == "1"
    assert choose_survey(surveys, "fast").survey_id == "2"
    assert choose_survey(surveys, "first").survey_id == "1"
    assert choose_survey(surveys, "reward", exclude={"1"}).survey_id == "2"
    assert choose_survey(surveys, "reward", exclude={"1", "2", "3"}) is None


@pytest.mark.anyio
async def test_find_row_only_matches_the_requested_survey_id(site) -> None:
    from playwright.async_api import async_playwright

    from app.ysense import PanelSurvey

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        panel = _panel(page, site)
        await panel.open_panel()

        found = await panel._find_row(PanelSurvey("cpx", "CPX", "$1.50", 1.5, 12, "u", "7001"))
        assert found is not None

        missing = await panel._find_row(PanelSurvey("x", "X", "$1", 1.0, 5, "u", "9999"))
        assert missing is None

        without_id = await panel._find_row(PanelSurvey("x", "X", "$1", 1.0, 5, "u", ""))
        assert without_id is None
        await browser.close()


@pytest.mark.anyio
async def test_open_survey_does_not_open_another_survey_when_the_row_is_gone(site) -> None:
    from playwright.async_api import async_playwright

    from app.ysense import PanelSurvey

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        panel = _panel(page, site)
        await panel.open_panel()

        # The id does not exist in the panel and there is no direct link either.
        opened = await panel.open_survey(PanelSurvey("x", "X", "$1", 1.0, 5, "", "9999"))

        assert opened.url.endswith("panel/surveys.html")
        assert "survey_cpx" not in opened.url
        assert "survey_dynata" not in opened.url
        await browser.close()
