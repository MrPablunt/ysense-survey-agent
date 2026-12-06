from __future__ import annotations

from pathlib import Path

import pytest

from app.config import FAILS_DIR
from app.observer import Observer, html_to_text


def test_default_observer_writes_to_fixtures_fails() -> None:
    observer = Observer()

    assert observer.fails_dir == FAILS_DIR
    assert observer.fails_dir.name == "fails"
    assert observer.fails_dir.parent.name == "fixtures"


def test_html_to_text_strips_markup_and_scripts() -> None:
    html = "<html><head><style>.a{color:red}</style></head><body><script>var a=1;</script><p>Hola  mundo</p></body></html>"

    text = html_to_text(html)

    assert text == "Hola mundo"


@pytest.mark.anyio
async def test_snapshot_traverses_iframes(site, tmp_path: Path) -> None:
    from playwright.async_api import async_playwright

    observer = Observer(fails_dir=tmp_path / "fails")
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto(site.url("step1.html"))
        snapshot = await observer.snapshot(page)
        await browser.close()

    assert len(snapshot.frames) == 2
    assert snapshot.frames[0].frame_id == "f0"
    assert "demographics.html" in snapshot.frames[1].url
    assert "What is your age range?" in snapshot.frames[1].text


@pytest.mark.anyio
async def test_page_hash_changes_between_pages(site, tmp_path: Path) -> None:
    from playwright.async_api import async_playwright

    observer = Observer(fails_dir=tmp_path / "fails")
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto(site.url("survey_es.html"))
        first = (await observer.snapshot(page)).page_hash()
        await page.goto(site.url("step2.html"))
        second = (await observer.snapshot(page)).page_hash()
        await browser.close()

    assert first != second


@pytest.mark.anyio
async def test_page_hash_is_stable_for_same_page(site, tmp_path: Path) -> None:
    from playwright.async_api import async_playwright

    observer = Observer(fails_dir=tmp_path / "fails")
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto(site.url("survey_es.html"))
        first = (await observer.snapshot(page)).page_hash()
        second = (await observer.snapshot(page)).page_hash()
        await browser.close()

    assert first == second


@pytest.mark.anyio
async def test_capture_failure_writes_html_and_png(site, tmp_path: Path) -> None:
    from playwright.async_api import async_playwright

    fails = tmp_path / "fails"
    observer = Observer(fails_dir=fails)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto(site.url("error.html"))
        saved = await observer.capture_failure(page, "boom")
        await browser.close()

    kinds = {path.suffix for path in saved}
    assert kinds == {".html", ".png"}
    assert all(path.exists() and path.stat().st_size > 0 for path in saved)
    assert "boom" in next(p for p in saved if p.suffix == ".html").read_text(encoding="utf-8")


@pytest.mark.anyio
async def test_snapshot_tags_controls_with_stable_ids(site, tmp_path: Path) -> None:
    from playwright.async_api import async_playwright

    observer = Observer(fails_dir=tmp_path / "fails")
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto(site.url("survey_es.html"))
        snapshot = await observer.snapshot(page)
        await browser.close()

    assert "data-ys-id" in snapshot.main.html


@pytest.mark.anyio
async def test_snapshot_reuses_the_html_of_an_unchanged_page(site, tmp_path: Path) -> None:
    from playwright.async_api import async_playwright

    observer = Observer(fails_dir=tmp_path / "fails")
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto(site.url("survey_es.html"))
        first = await observer.snapshot(page)
        second = await observer.snapshot(page)
        await browser.close()

    assert second.main.html is first.main.html


@pytest.mark.anyio
async def test_snapshot_reflects_a_change_in_the_page(site, tmp_path: Path) -> None:
    from playwright.async_api import async_playwright

    observer = Observer(fails_dir=tmp_path / "fails")
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto(site.url("survey_es.html"))
        await observer.snapshot(page)
        await page.evaluate(
            """() => {
              const mark = document.createElement('p');
              mark.id = 'ys-marca';
              mark.textContent = 'cambio';
              document.body.appendChild(mark);
            }"""
        )
        snapshot = await observer.snapshot(page)
        await browser.close()

    assert "ys-marca" in snapshot.main.html
