from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.cli import load_persona
from app.config import BrowserConfig
from app.persona import Persona
from app.store import Store


def test_persona_is_loaded_from_json(tmp_path: Path) -> None:
    path = tmp_path / "persona.json"
    path.write_text(json.dumps({"name": "Ana", "age": 41, "city": "Puebla"}), encoding="utf-8")

    persona = load_persona(str(path))

    assert isinstance(persona, Persona)
    assert persona.name == "Ana"
    assert persona.age == 41
    assert persona.city == "Puebla"


def test_persona_defaults_when_no_file_is_given() -> None:
    persona = load_persona(None)

    assert isinstance(persona, Persona)
    assert persona.fingerprint() == Persona().fingerprint()


@pytest.mark.anyio
async def test_cli_answers_a_survey_and_reports_the_status(site, tmp_path: Path) -> None:
    from app import cli

    db = tmp_path / "cli.sqlite3"
    args = cli.argparse.Namespace(
        urls=[site.url("survey_es.html")],
        persona=None,
        db=str(db),
        payout=1.25,
        max_pages=10,
        headless=True,
        no_llm=True,
        panel=False,
        criterion="reward",
        max_surveys=3,
    )
    config = BrowserConfig(user_data_dir=tmp_path / "profile", headless=True)

    exit_code = await cli.main_async(args, browser_config=config)

    assert exit_code == 0
    with Store(db) as store:
        responses = store.list_responses()
        assert responses[0]["status"] == "complete"
        assert store.total_earnings() == 1.25
