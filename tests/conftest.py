from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.persona import Persona  # noqa: E402
from app.store import Store  # noqa: E402
from tests.harness import FixtureSite  # noqa: E402


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def site() -> FixtureSite:
    with FixtureSite() as fixture_site:
        yield fixture_site


@pytest.fixture
def persona() -> Persona:
    return Persona()


@pytest.fixture
def store(tmp_path: Path) -> Store:
    instance = Store(tmp_path / "test.sqlite3")
    yield instance
    instance.close()


@pytest.fixture
def persona_id(store: Store, persona: Persona) -> int:
    return store.upsert_persona(persona)
