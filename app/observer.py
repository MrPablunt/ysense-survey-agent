from __future__ import annotations

import hashlib
import html as html_lib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_TAG_RE = re.compile(r"<[^>]+>")
_SCRIPT_RE = re.compile(r"<(script|style|noscript)[^>]*>.*?</\1>", re.S | re.I)
_WS_RE = re.compile(r"\s+")
_DIGITS_RE = re.compile(r"\d+")

_CONTROL_RE = re.compile(r"<(input|select|textarea)\b", re.I)
_VISIBLE_CONTROL_RE = re.compile(r"data-ys-visible", re.I)
_NAME_RE = re.compile(r"\bname\s*=\s*[\"']([^\"']+)[\"']", re.I)
_ID_RE = re.compile(r"\bid\s*=\s*[\"']([^\"']+)[\"']", re.I)


def html_to_text(html: str) -> str:
    stripped = _SCRIPT_RE.sub(" ", html or "")
    stripped = _TAG_RE.sub(" ", stripped)
    return _WS_RE.sub(" ", html_lib.unescape(stripped)).strip()


def visible_html(html: str) -> str:
    """HTML without script/style blocks.

    A survey bundle routinely contains markup strings inside its JavaScript, so
    searching the raw source reports controls that do not exist yet.
    """
    return _SCRIPT_RE.sub(" ", html or "")


def normalize_signature_text(text: str) -> str:
    """Normalize text for hashing: collapse whitespace and mask volatile numbers."""
    return _WS_RE.sub(" ", _DIGITS_RE.sub("#", (text or "").lower())).strip()


@dataclass(frozen=True)
class FrameSnapshot:
    frame_id: str
    url: str
    name: str
    html: str
    text: str

    def has_controls(self) -> bool:
        return bool(_CONTROL_RE.search(visible_html(self.html)))

    def has_visible_controls(self) -> bool:
        """True when a control is actually rendered on the page.

        Survey providers hide the whole form behind a welcome screen, so the
        markup exists long before the member can answer anything.
        """
        return bool(_VISIBLE_CONTROL_RE.search(self.html))


@dataclass(frozen=True)
class PageSnapshot:
    url: str
    title: str
    frames: tuple[FrameSnapshot, ...]

    @property
    def main(self) -> FrameSnapshot:
        return self.frames[0]

    @property
    def text(self) -> str:
        return " ".join(f.text for f in self.frames if f.text)

    def has_controls(self) -> bool:
        return any(f.has_controls() for f in self.frames)

    def has_visible_controls(self) -> bool:
        return any(f.has_visible_controls() for f in self.frames)

    def control_names(self) -> tuple[str, ...]:
        names: list[str] = []
        for frame in self.frames:
            names.extend(_NAME_RE.findall(visible_html(frame.html)))
        return tuple(sorted(set(names)))

    def page_hash(self) -> str:
        """Stable hash of the page structure + visible text (used for loop detection)."""
        parts: list[str] = []
        for frame in self.frames:
            path = frame.url.split("?")[0].split("#")[0]
            markup = visible_html(frame.html)
            controls = "|".join(sorted(set(_NAME_RE.findall(markup))))
            ids = "|".join(sorted(set(_ID_RE.findall(markup))))
            parts.append(f"{path}||{controls}||{ids}||{normalize_signature_text(frame.text)}")
        digest = hashlib.sha256("\n@@\n".join(parts).encode("utf-8")).hexdigest()
        return digest


class Observer:
    """Captures DOM snapshots (including nested iframes) and failure artifacts."""

    TAG_SCRIPT = """
    (prefix) => {
      if (!window.__ysDoc) {
        window.__ysDoc = Math.random().toString(36).slice(2);
        window.__ysCounter = 0;
        window.__ysMut = 0;
        window.__ysWatch = new MutationObserver((records) => {
          let changed = 0;
          for (const record of records) {
            if (record.type === 'attributes' && (
              record.attributeName === 'data-ys-id'
              || record.attributeName === 'data-ys-visible'
              || record.attributeName === 'data-ys-submit'
            )) continue;
            changed += 1;
          }
          window.__ysMut += changed;
        });
        window.__ysWatch.observe(document.documentElement, {
          childList: true, subtree: true, characterData: true, attributes: true
        });
      }
      window.__ysCounter = window.__ysCounter || 0;
      const nodes = document.querySelectorAll('input, select, textarea');
      let rendered = 0;
      let chars = 0;
      for (const node of nodes) {
        if (!node.getAttribute('data-ys-id')) {
          node.setAttribute('data-ys-id', prefix + '-ys-' + (window.__ysCounter++));
        }
        if (node.value) chars += String(node.value).length;
        if (node.getAttribute('type') === 'hidden') continue;
        if (node.getClientRects().length > 0) {
          if (node.getAttribute('data-ys-visible') !== '1') {
            node.setAttribute('data-ys-visible', '1');
          }
          rendered += 1;
        }
      }
      return {
        doc: window.__ysDoc,
        mut: window.__ysMut,
        controls: nodes.length,
        visible: rendered,
        chars: chars
      };
    }
    """

    def __init__(self, fails_dir: Path | None = None) -> None:
        from app.config import FAILS_DIR

        self.fails_dir = Path(fails_dir or FAILS_DIR)
        self.fails_dir.mkdir(parents=True, exist_ok=True)
        self._cache: dict[str, tuple[tuple[Any, ...], FrameSnapshot]] = {}

    async def snapshot(self, page: Any) -> PageSnapshot:
        frames: list[FrameSnapshot] = []
        for index, frame in enumerate(page.frames):
            signature: tuple[Any, ...] | None = None
            try:
                info = await frame.evaluate(self.TAG_SCRIPT, f"f{index}")
            except Exception:
                info = None
            if info:
                signature = (
                    info.get("doc", ""),
                    info.get("mut", 0),
                    info.get("controls", 0),
                    info.get("visible", 0),
                    info.get("chars", 0),
                    frame.url,
                )
            key = f"f{index}"
            cached = self._cache.get(key)
            if cached is not None and signature is not None and cached[0] == signature:
                # The frame did not change: its HTML is not fetched again.
                frames.append(cached[1])
                continue
            try:
                frame_html = await frame.content()
            except Exception:
                continue
            frame_snapshot = FrameSnapshot(
                frame_id=f"f{index}",
                url=frame.url or "",
                name=frame.name or "",
                html=frame_html,
                text=html_to_text(frame_html),
            )
            if signature is not None:
                self._cache[key] = (signature, frame_snapshot)
            frames.append(frame_snapshot)
        try:
            title = await page.title()
        except Exception:
            title = ""
        return PageSnapshot(url=page.url, title=title, frames=tuple(frames))

    async def capture_failure(self, page: Any, reason: str, prefix: str = "fail") -> list[Path]:
        """Save HTML + PNG of the current page into fixtures/fails/."""
        self.fails_dir.mkdir(parents=True, exist_ok=True)
        stamp = self._stamp()
        base = self.fails_dir / f"{prefix}_{stamp}"
        saved: list[Path] = []

        html_path = base.with_suffix(".html")
        try:
            html = await page.content()
        except Exception:
            html = ""
        html_path.write_text(
            f"<!-- reason: {reason} -->\n<!-- url: {page.url} -->\n{html}",
            encoding="utf-8",
        )
        saved.append(html_path)

        png_path = base.with_suffix(".png")
        try:
            await page.screenshot(path=str(png_path), full_page=True)
            saved.append(png_path)
        except Exception:
            pass
        return saved

    def _stamp(self) -> str:
        from datetime import datetime

        return datetime.now().strftime("%Y%m%d_%H%M%S_%f")
