"""Autocorrección ante pantallas que parecen errores."""

from __future__ import annotations

import pytest

from app.healer import Healer


@pytest.mark.anyio
async def test_healer_clicks_the_button_that_unblocks_the_survey(site) -> None:
    from playwright.async_api import async_playwright

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto(site.url("panel/survey_stuck.html"))

        healer = Healer()
        action = await healer.heal(page, "error")

        assert "Begin Survey" in action
        assert page.url.endswith("survey_cpx.html")
        await browser.close()


@pytest.mark.anyio
async def test_healer_advances_a_page_with_a_submit_button(site) -> None:
    from playwright.async_api import async_playwright

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto(site.url("panel/survey_dynata.html"))

        healer = Healer()
        action = await healer.heal(page, "error")

        assert "button[type=submit]" in action
        assert "gracias_dynata.html" in page.url
        await browser.close()


@pytest.mark.anyio
async def test_healer_asks_the_member_to_solve_a_captcha(site) -> None:
    from playwright.async_api import async_playwright

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto(site.url("panel/survey_captcha.html"))

        asked: list[str] = []

        async def prompt(message: str) -> bool:
            asked.append(message)
            return True

        healer = Healer(prompt=prompt)
        action = await healer.heal(page, "error")

        assert asked, "el sanador debe avisar al usuario"
        assert "CAPTCHA" in action
        await browser.close()
