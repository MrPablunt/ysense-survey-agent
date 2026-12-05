"""Local fixture site used by the test-suite (no network access)."""

from __future__ import annotations

import functools
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from app.normalizer import Normalizer
from app.observer import FrameSnapshot, PageSnapshot, html_to_text

SITE_DIR = Path(__file__).resolve().parent.parent / "demo" / "site"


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
