from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator

from playwright.async_api import async_playwright

from app.config import BrowserConfig


@asynccontextmanager
async def persistent_chrome(config: BrowserConfig | None = None) -> AsyncIterator[Any]:
    """Launch a persistent Chrome profile (--user-data-dir), never headless by default."""
    config = config or BrowserConfig()
    Path(config.user_data_dir).mkdir(parents=True, exist_ok=True)
    playwright = await async_playwright().start()
    context = None
    try:
        try:
            context = await playwright.chromium.launch_persistent_context(
                user_data_dir=str(config.user_data_dir),
                headless=config.headless,
                channel=config.channel,
                args=config.chromium_args(),
                locale=config.locale,
                timezone_id=config.timezone_id,
                viewport={"width": config.viewport_width, "height": config.viewport_height},
                proxy={"server": config.proxy} if config.proxy else None,
                slow_mo=config.slow_mo,
                ignore_https_errors=True,
            )
        except Exception:
            if config.channel is None:
                raise
            context = await playwright.chromium.launch_persistent_context(
                user_data_dir=str(config.user_data_dir),
                headless=config.headless,
                channel=None,
                args=config.chromium_args(),
                locale=config.locale,
                timezone_id=config.timezone_id,
                viewport={"width": config.viewport_width, "height": config.viewport_height},
                proxy={"server": config.proxy} if config.proxy else None,
                slow_mo=config.slow_mo,
                ignore_https_errors=True,
            )
        await _reset_tabs(context)
        yield context
    finally:
        if context is not None:
            await context.close()
        await playwright.stop()


async def _reset_tabs(context: Any) -> None:
    """Leave a single blank tab behind.

    Chrome restores the tabs of the previous session, and the agent would
    then find the panel of ySense among them and answer it as if it were a
    survey.
    """
    for _ in range(2):
        await asyncio.sleep(0.7)
        pages = list(context.pages)
        for page in pages[1:]:
            try:
                await page.close()
            except Exception:
                pass
    pages = list(context.pages)
    if pages:
        try:
            await pages[0].goto("about:blank")
        except Exception:
            pass
