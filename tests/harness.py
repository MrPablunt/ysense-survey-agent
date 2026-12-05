"""Local fixture site used by the test-suite (no network access)."""

from __future__ import annotations

import contextlib
import functools
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from app.normalizer import Normalizer
from app.observer import FrameSnapshot, PageSnapshot, html_to_text

SITE_DIR = Path(__file__).resolve().parent.parent / "demo" / "site"

_TK_ROOT = None


def _create_root():
    """One Tk interpreter for the whole session, with retries.

    Creating a Tcl interpreter re-reads the Tk library from disk, and on
    Windows that read sometimes fails transiently.
    """
    import tkinter as tk

    last: Exception | None = None
    for _ in range(3):
        try:
            root = tk.Tk()
            root.withdraw()
            return root
        except tk.TclError as exc:
            last = exc
            time.sleep(0.5)
    raise last  # type: ignore[misc]


def _shared_root():
    global _TK_ROOT
    if _TK_ROOT is None:
        _TK_ROOT = _create_root()
    return _TK_ROOT


@contextlib.contextmanager
def gui_app(tmp_path, monkeypatch):
    """Tk app ready for tests, torn down without leaking Tk objects."""
    from app.gui import SurveyApp

    monkeypatch.setenv("HOME", str(tmp_path))
    root = _shared_root()
    app = SurveyApp(root)
    try:
        yield app
    finally:
        thread = app.thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=30)
        app._release_tk_variables()
        root.protocol("WM_DELETE_WINDOW", lambda: None)
        for child in list(root.winfo_children()):
            child.destroy()


def load_snapshot(name: str, url: str | None = None) -> PageSnapshot:
    """Build a PageSnapshot from a fixture file (no browser needed)."""
    html = (SITE_DIR / name).read_text(encoding="utf-8")
    frame = FrameSnapshot(
        frame_id="f0",
        url=url or f"https://survey.example.com/{name}",
        name="",
        html=html,
        text=html_to_text(html),
    )
    return PageSnapshot(url=frame.url, title=name, frames=(frame,))


def load_questions(name: str) -> list:
    """Normalize a fixture file into typed Questions (no browser needed)."""
    return Normalizer().to_questions(load_snapshot(name))


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args: object) -> None:  # noqa: D102
        pass


class FixtureSite:
    """Serves tests/fixtures/site over 127.0.0.1 for browser tests."""

    def __init__(self, directory: Path | None = None) -> None:
        self.directory = Path(directory or SITE_DIR)
        handler = functools.partial(_QuietHandler, directory=str(self.directory))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        host, port = self.server.server_address[0], self.server.server_address[1]
        return f"http://{host}:{port}"

    def url(self, path: str) -> str:
        return f"{self.base_url}/{path.lstrip('/')}"

    def start(self) -> "FixtureSite":
        self.thread.start()
        return self

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def __enter__(self) -> "FixtureSite":
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.stop()
