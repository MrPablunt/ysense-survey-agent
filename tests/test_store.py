from __future__ import annotations

from pathlib import Path

from app.models import Answer, Lane, TerminalState
from app.persona import Persona
from app.store import Store


def test_persona_upsert_is_idempotent(store: Store, persona: Persona) -> None:
    first = store.upsert_persona(persona)
    second = store.upsert_persona(persona)

    assert first == second
    assert len(store.list_responses()) == 0


def test_persona_roundtrip(store: Store, persona: Persona) -> None:
    persona_id = store.upsert_persona(persona)

    loaded = store.get_persona(persona_id)

    assert loaded is not None
    assert loaded.age == persona.age
    assert loaded.zip_code == persona.zip_code


def test_survey_upsert_is_idempotent(store: Store) -> None:
    first = store.upsert_survey("Encuesta A", "https://survey.example.com/a")
    second = store.upsert_survey("Encuesta A", "https://survey.example.com/a")

    assert first == second
    assert len(store.list_surveys()) == 1


def test_response_lifecycle(store: Store, persona_id: int) -> None:
    survey_id = store.upsert_survey("Encuesta", "https://survey.example.com/x")
    response_id = store.start_response(survey_id, persona_id)
    answer = Answer(question_id="f0:q1:1", value="Sí", lane=Lane.PROFILE)
    store.record_answer(response_id, answer)
    store.finish_response(response_id, TerminalState.COMPLETE, answers={"f0:q1:1": "Sí"}, duration_ms=1200)

    response = store.get_response(response_id)
    assert response is not None
    assert response["status"] == TerminalState.COMPLETE.value
    assert response["duration_ms"] == 1200

    rows = store.conn.execute("SELECT * FROM answer WHERE response_id = ?", (response_id,)).fetchall()
    assert len(rows) == 1
    assert rows[0]["lane"] == Lane.PROFILE.value


def test_captures_are_persisted(store: Store, persona_id: int, tmp_path: Path) -> None:
    survey_id = store.upsert_survey("Encuesta", "https://survey.example.com/y")
    response_id = store.start_response(survey_id, persona_id)
    html = tmp_path / "fail.html"
    png = tmp_path / "fail.png"
    html.write_text("<html></html>", encoding="utf-8")
    png.write_bytes(b"\x89PNG")

    store.record_capture("html", html, "boom", response_id)
    store.record_capture("png", png, "boom", response_id)

    captures = store.list_captures(response_id)
    assert {c["kind"] for c in captures} == {"html", "png"}


def test_earnings_are_summed(store: Store, persona_id: int) -> None:
    survey_id = store.upsert_survey("Encuesta", "https://survey.example.com/z")
    response_id = store.start_response(survey_id, persona_id)
    store.record_earning(1.5, survey_id, response_id)
    store.record_earning(2.5, survey_id, response_id)

    assert store.total_earnings() == 4.0
    assert store.total_earnings("USD") == 4.0
    assert store.total_earnings("EUR") == 0.0


def test_batch_writes_reach_the_disk_only_on_commit(store: Store, persona_id: int) -> None:
    survey_id = store.upsert_survey("Encuesta", "https://survey.example.com/lote")
    response_id = store.start_response(survey_id, persona_id)

    store.begin()
    store.record_answer(response_id, Answer(question_id="f0:q1:1", value="Sí", lane=Lane.RULES))
    store.record_answer(response_id, Answer(question_id="f0:q2:1", value="No", lane=Lane.RULES))

    other = Store(store.path)
    pending = other.conn.execute(
        "SELECT COUNT(*) AS total FROM answer WHERE response_id = ?", (response_id,)
    ).fetchone()
    assert pending["total"] == 0

    store.commit()
    written = other.conn.execute(
        "SELECT COUNT(*) AS total FROM answer WHERE response_id = ?", (response_id,)
    ).fetchone()
    other.close()

    assert written["total"] == 2
