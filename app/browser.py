from __future__ import annotations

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
        yield context
    finally:
        if context is not None:
            await context.close()
        await playwright.stop()
