from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURES_DIR = REPO_ROOT / "fixtures"
HTML_DIR = FIXTURES_DIR / "html"
FAILS_DIR = FIXTURES_DIR / "fails"
DATA_DIR = REPO_ROOT / "data"
DEFAULT_DB_PATH = DATA_DIR / "ysense.sqlite3"


@dataclass(frozen=True)
class PacingConfig:
    """Gaussian pacing parameters (seconds)."""

    click_mu: float = 0.90
    click_sigma: float = 0.35
    typing_mu: float = 0.09
    typing_sigma: float = 0.035
    typing_chunk: int = 6
    select_mu: float = 0.80
    select_sigma: float = 0.30
    submit_mu: float = 1.40
    submit_sigma: float = 0.50
    min_delay: float = 0.05
    max_delay: float = 4.00

    @classmethod
    def fast(cls) -> "PacingConfig":
        return cls(
            click_mu=0.01,
            click_sigma=0.004,
            typing_mu=0.001,
            typing_sigma=0.0004,
            typing_chunk=12,
            select_mu=0.01,
            select_sigma=0.004,
            submit_mu=0.01,
            submit_sigma=0.004,
            min_delay=0.0,
            max_delay=0.05,
        )


@dataclass(frozen=True)
class BrowserConfig:
    """Persistent Chrome profile settings (never headless by default)."""

    user_data_dir: Path = DATA_DIR / "chrome-profile"
    headless: bool = False
    channel: str | None = "chrome"
    locale: str = "es-MX"
    timezone_id: str = "America/Mexico_City"
    viewport_width: int = 1360
    viewport_height: int = 900
    proxy: str | None = None
    slow_mo: float = 0.0
    extra_args: tuple[str, ...] = (
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-blink-features=AutomationControlled",
        "--disable-features=Translate,AcceptCHFrame",
    )

    def chromium_args(self) -> list[str]:
        args = [
            "--window-size={0},{1}".format(self.viewport_width, self.viewport_height),
            *self.extra_args,
        ]
        if self.proxy:
            args.append(f"--proxy-server={self.proxy}")
        return args
