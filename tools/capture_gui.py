"""Genera las capturas del manual (docs/capturas) ejecutando la app real.

Uso:  python tools/capture_gui.py
Requiere las dependencias de desarrollo (pytest, anyio, pillow).
"""

from __future__ import annotations

import ctypes
import sys
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

OUT_DIR = REPO_ROOT / "docs" / "capturas"
SITE_DIR = REPO_ROOT / "demo" / "site"


def serve_site() -> tuple[str, ThreadingHTTPServer]:
    handler = partial(SimpleHTTPRequestHandler, directory=str(SITE_DIR))
    server = ThreadingHTTPServer(("127.0.0.1", 8765), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:8765/survey_es.html", server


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


def main() -> None:
    import tkinter as tk

    from app.gui import SurveyApp
    from app.store import Store

    url, server = serve_site()
    root = tk.Tk()
    app = SurveyApp(root)
    app.store = Store(REPO_ROOT / "data" / "capture.sqlite3")

    root.deiconify()
    root.geometry("1180x780")
    root.update()

    app.url_var.set(url)
    app.survey_name_var.set("Encuesta demo")
    app.payout_var.set("2.50")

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
    notebook.select(0)
    shoot(root, "01-pestana-encuesta.png")
    notebook.select(1)
    shoot(root, "02-pestana-ficha.png")
    notebook.select(2)
    shoot(root, "03-pestana-modelo.png")

    notebook.select(0)
    app.headless_var.set(True)
    app._start()

    deadline = time.monotonic() + 180
    shot_running = False
    while app.running and time.monotonic() < deadline:
        root.update()
        time.sleep(0.2)
        if not shot_running and len(app.log.get("1.0", "end-1c").splitlines()) > 3:
            shoot(root, "04-ejecucion.png")
            shot_running = True
    root.update()
    time.sleep(0.5)
    shoot(root, "05-respuestas.png")

    server.shutdown()
    root.destroy()


if __name__ == "__main__":
    main()
