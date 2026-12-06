"""Genera las capturas del manual (docs/capturas) ejecutando la app real.

Uso:  python tools/capture_gui.py
Requiere las dependencias de desarrollo (pytest, anyio, pillow).
"""

from __future__ import annotations

import asyncio
import ctypes
import sys
import threading
import time
from contextlib import asynccontextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

OUT_DIR = REPO_ROOT / "docs" / "capturas"
SITE_DIR = REPO_ROOT / "demo" / "site"
PORT = 8765


def serve_site() -> tuple[str, ThreadingHTTPServer]:
    handler = partial(SimpleHTTPRequestHandler, directory=str(SITE_DIR))
    server = ThreadingHTTPServer(("127.0.0.1", PORT), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{PORT}/survey_es.html", server


def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    class RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                    ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    rect = RECT()
    ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return rect.left, rect.top, rect.right, rect.bottom


def shoot(root, name: str) -> None:
    from PIL import ImageGrab

    root.update()
    root.deiconify()
    root.lift()
    root.attributes("-topmost", True)
    root.update()
    time.sleep(0.6)
    hwnd = ctypes.windll.user32.GetParent(root.winfo_id()) or root.winfo_id()
    ctypes.windll.user32.SetForegroundWindow(hwnd)
    time.sleep(0.4)
    left, top, right, bottom = window_rect(hwnd)
    image = ImageGrab.grab(bbox=(left, top, right, bottom))
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / name
    image.save(path)
    print(f"captura: {path}")


def find_notebook(root):
    from tkinter import ttk

    def walk(widget):
        if isinstance(widget, ttk.Notebook):
            return widget
        for child in widget.winfo_children():
            found = walk(child)
            if found is not None:
                return found
        return None

    return walk(root)


def install_panel_fake() -> None:
    """Point the panel at the local demo site so the capture is reproducible."""
    from app import gui as gui_module
    from app import ysense as ysense_module
    from app.ysense import YSensePanel

    class FixturePanel(YSensePanel):
        def __init__(self, page, log=None) -> None:
            super().__init__(
                page,
                log=log,
                panel_url=f"http://127.0.0.1:{PORT}/panel/surveys.html",
                login_url=f"http://127.0.0.1:{PORT}/panel/login.html",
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

    gui_module.persistent_chrome = fake_persistent_chrome
    ysense_module.YSensePanel = FixturePanel


def pump(root, app, timeout: float, until=None) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        root.update()
        if until is not None and until():
            return True
        if not app.running and until is None:
            return True
        time.sleep(0.1)
    root.update()
    return until is not None and until()


def main() -> None:
    import tkinter as tk

    from app.gui import SurveyApp
    from app.store import Store

    url, server = serve_site()
    install_panel_fake()

    root = tk.Tk()
    app = SurveyApp(root)
    app.store = Store(REPO_ROOT / "data" / "capture.sqlite3")

    root.deiconify()
    root.geometry("1180x780")
    root.update()

    app.url_var.set(url)
    app.survey_name_var.set("Encuesta demo")
    app.payout_var.set("2.50")
    app.llm_base_var.set("")
    app.typing_var.set("5")

    persona_fields = {
        "name": "Ana Ramírez",
        "age": "29",
        "gender": "mujer",
        "zip_code": "62320",
        "city": "Cuernavaca",
        "state": "Morelos",
        "country": "México",
        "education": "universitaria",
        "income_range": "medio",
        "household_size": "3",
        "children": "1",
        "marital_status": "casada",
        "years_studying": "14",
        "race_ethnicity": "mestiza",
        "religion": "ninguna",
    }
    for key, value in persona_fields.items():
        if key in app.persona_vars:
            app.persona_vars[key].set(value)
    app.languages_var.set("Spanish, English")
    app.interests_var.set("Technology, Travel, Food")

    notebook = find_notebook(root)

    # --- 1: panel de ySense con la lista de encuestas ---------------------
    app._start_panel()
    pump(root, app, 180, until=lambda: bool(app.panel_tree.get_children()))
    notebook.select(0)
    shoot(root, "01-pestana-panel.png")

    pump(root, app, 180, until=lambda: not app.running)
    shoot(root, "02-pestana-panel-resultado.png")

    # --- 2..4: las otras pestañas ----------------------------------------
    notebook.select(1)
    shoot(root, "03-pestana-encuesta.png")
    notebook.select(2)
    shoot(root, "04-pestana-ficha.png")
    notebook.select(3)
    shoot(root, "05-pestana-modelo.png")

    # --- 5..6: ejecución de una encuesta por URL --------------------------
    notebook.select(1)
    app.headless_var.set(True)
    app._start()

    deadline = time.monotonic() + 180
    shot_running = False
    while app.running and time.monotonic() < deadline:
        root.update()
        time.sleep(0.2)
        if not shot_running and len(app.log.get("1.0", "end-1c").splitlines()) > 3:
            shoot(root, "06-ejecucion.png")
            shot_running = True
    root.update()
    time.sleep(0.5)
    shoot(root, "07-respuestas.png")

    server.shutdown()
    root.destroy()


if __name__ == "__main__":
    main()
