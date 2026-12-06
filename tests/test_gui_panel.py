"""The GUI panel tab: sign in, list the surveys, pick one and answer it."""

from __future__ import annotations

import asyncio
import time
from contextlib import asynccontextmanager

from app import gui as gui_module
from app import ysense as ysense_module
from app.ysense import YSensePanel
from tests.harness import gui_app


def _make_fakes(site, monkeypatch):
    """Point the panel at the local fixture site and auto-sign the member in."""

    class FixturePanel(YSensePanel):
        def __init__(self, page, log=None) -> None:
            super().__init__(
                page,
                log=log,
                panel_url=site.url("panel/surveys.html"),
                login_url=site.url("panel/login.html"),
            )

    @asynccontextmanager
    async def fake_persistent_chrome(config=None):
        from playwright.async_api import async_playwright

        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            page = await browser.new_page()

            async def signer() -> None:
                try:
                    await page.wait_for_url("**/panel/login.html", timeout=40000)
                    await page.wait_for_selector("#username", timeout=10000)
                    await page.fill("#username", "member@example.com")
                    await page.fill("#password", "secret")
                    await page.click("button[type=submit]")
                except Exception:
                    pass

            task = asyncio.create_task(signer())

            class Context:
                pages = [page]

            yield Context()
            task.cancel()
            await browser.close()

    monkeypatch.setattr(gui_module, "persistent_chrome", fake_persistent_chrome)
    monkeypatch.setattr(ysense_module, "YSensePanel", FixturePanel)


def test_gui_panel_signs_in_lists_and_answers(tmp_path, monkeypatch, site) -> None:
    with gui_app(tmp_path, monkeypatch) as app:
        _make_fakes(site, monkeypatch)
        app.llm_base_var.set("")
        app.criterion_var.set("Mejor pago")
        app.typing_var.set("1")

        app._start_panel()

        deadline = time.monotonic() + 150
        while time.monotonic() < deadline and app.running:
            app.root.update()
            time.sleep(0.05)
        app.root.update()

        rows = app.panel_tree.get_children()
        assert rows, "el panel no llenó la lista de encuestas"

        values = app.panel_tree.item(rows[0], "values")
        assert values[0] == "CPX Research"
        assert values[2] == "$1.50"

        log = app.log.get("1.0", "end")
        assert "Encuesta elegida" in log
        assert "Estado final: Completada" in log
        assert app.status_var.get() == "Terminó: Completada"


def test_gui_panel_lists_the_survey_the_member_selected(tmp_path, monkeypatch, site) -> None:
    with gui_app(tmp_path, monkeypatch) as app:
        _make_fakes(site, monkeypatch)
        app.llm_base_var.set("")
        app.typing_var.set("1")

        app._start_panel()

        deadline = time.monotonic() + 150
        while time.monotonic() < deadline and app.running:
            app.root.update()
            time.sleep(0.05)
        app.root.update()

        rows = app.panel_tree.get_children()
        assert rows
        target = next(
            row for row in rows if app.panel_tree.item(row, "values")[0] == "Dynata REX"
        )
        app.panel_tree.selection_set(target)
        app._start_panel_selected()

        deadline = time.monotonic() + 150
        while time.monotonic() < deadline and app.running:
            app.root.update()
            time.sleep(0.05)
        app.root.update()

        log = app.log.get("1.0", "end")
        assert "Encuesta elegida: Dynata REX" in log
        assert "Estado final: Completada" in log
