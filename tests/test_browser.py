from __future__ import annotations

from pathlib import Path

import pytest

from app.config import BrowserConfig


def test_default_browser_is_persistent_and_visible() -> None:
    config = BrowserConfig()

    assert config.headless is False
    assert config.user_data_dir.name == "chrome-profile"
    assert config.channel == "chrome"
    assert "--disable-blink-features=AutomationControlled" in config.chromium_args()


def test_proxy_is_passed_as_chromium_arg() -> None:
    config = BrowserConfig(proxy="http://127.0.0.1:8080")

    assert "--proxy-server=http://127.0.0.1:8080" in config.chromium_args()


@pytest.mark.anyio
async def test_persistent_context_uses_the_user_data_dir(tmp_path: Path) -> None:
    from app.browser import persistent_chrome

    profile = tmp_path / "profile"
    config = BrowserConfig(user_data_dir=profile, headless=True)

    async with persistent_chrome(config) as context:
        page = context.pages[0] if context.pages else await context.new_page()
        await page.goto("about:blank")

    assert profile.exists()
    assert any(profile.iterdir())


@pytest.mark.anyio
async def test_persistent_context_reuses_the_same_profile(site, tmp_path: Path) -> None:
    from app.browser import persistent_chrome

    profile = tmp_path / "profile"
    config = BrowserConfig(user_data_dir=profile, headless=True)

    async with persistent_chrome(config) as context:
        page = context.pages[0] if context.pages else await context.new_page()
        await page.goto(site.url("step1.html"))
        await page.evaluate("() => window.localStorage.setItem('ys-marker', '1')")

    async with persistent_chrome(config) as context:
        page = context.pages[0] if context.pages else await context.new_page()
        await page.goto(site.url("step1.html"))
        marker = await page.evaluate("() => window.localStorage.getItem('ys-marker')")

    assert marker == "1"
