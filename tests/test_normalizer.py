from __future__ import annotations

from pathlib import Path

from app.normalizer import Normalizer
from app.observer import FrameSnapshot, PageSnapshot

FIXTURES = Path(__file__).parent / "fixtures" / "site"


def load_snapshot(name: str, url: str | None = None) -> PageSnapshot:
    html = (FIXTURES / name).read_text(encoding="utf-8")
    frame = FrameSnapshot(
        frame_id="f0",
        url=url or f"https://survey.example.com/{name}",
        name="",
        html=html,
        text="",
    )
    from app.observer import html_to_text

    frame = FrameSnapshot(
        frame_id=frame.frame_id,
        url=frame.url,
        name=frame.name,
        html=frame.html,
        text=html_to_text(frame.html),
    )
    return PageSnapshot(url=frame.url, title=name, frames=(frame,))


def test_single_choice_group_is_normalized() -> None:
    questions = Normalizer().to_questions(load_snapshot("survey_es.html"))
    satisaccion = next(q for q in questions if q.name == "satisfaccion")

    assert satisaccion.kind.value == "scale"
    assert satisaccion.control == "radio"
    assert satisaccion.options == (
        "Muy insatisfecho",
        "Insatisfecho",
        "Neutral",
        "Satisfecho",
        "Muy satisfecho",
    )
    assert satisaccion.required is False
    assert len(satisaccion.option_selectors) == 5


def test_demographic_questions_are_flagged() -> None:
    questions = Normalizer().to_questions(load_snapshot("survey_es.html"))
    by_name = {q.name: q for q in questions}

    assert by_name["pais"].is_demographic is True
    assert by_name["educacion"].is_demographic is True
    assert by_name["cp"].is_demographic is True
    assert by_name["satisfaccion"].is_demographic is False
    assert by_name["comentarios"].is_demographic is False


def test_open_text_question_is_text_kind() -> None:
    questions = Normalizer().to_questions(load_snapshot("survey_es.html"))
    comentarios = next(q for q in questions if q.name == "comentarios")

    assert comentarios.kind.value == "text"
    assert comentarios.options == ()
    assert "mejorar" in comentarios.prompt.lower()


def test_checkbox_group_is_multi() -> None:
    questions = Normalizer().to_questions(load_snapshot("step1.html"))
    canales = next(q for q in questions if q.name == "channels")

    assert canales.kind.value == "multi"
    assert canales.control == "checkbox"
    assert len(canales.options) == 4


def test_select_keeps_option_values() -> None:
    questions = Normalizer().to_questions(load_snapshot("step1.html"))
    pais = next(q for q in questions if q.name == "country")

    assert pais.control == "select"
    assert pais.option_values[1] == "Mexico"
    assert pais.options[0] == "Select one"
    assert pais.option_selectors == {}


def test_matrix_table_rows_become_scale_questions() -> None:
    questions = Normalizer().to_questions(load_snapshot("demographics.html"))
    matrix = [q for q in questions if q.kind.value == "matrix"]

    assert len(matrix) == 1
    assert matrix[0].prompt == "Value for money"
    assert matrix[0].options == ("1", "2", "3", "4", "5")
    assert matrix[0].is_demographic is False


def test_spanish_survey_language_is_detected() -> None:
    questions = Normalizer().to_questions(load_snapshot("survey_es.html"))

    assert all(q.language == "es" for q in questions)


def test_english_survey_language_is_detected() -> None:
    questions = Normalizer().to_questions(load_snapshot("step1.html"))

    assert all(q.language == "en" for q in questions)


def test_questions_are_stable_across_runs() -> None:
    first = Normalizer().to_questions(load_snapshot("survey_es.html"))
    second = Normalizer().to_questions(load_snapshot("survey_es.html"))

    assert [q.id for q in first] == [q.id for q in second]


def test_question_id_ignores_volatile_session_tokens() -> None:
    base = Normalizer().to_questions(load_snapshot("survey_es.html"))
    tokenized = Normalizer().to_questions(
        load_snapshot("survey_es.html", url="https://survey.example.com/survey_es.html?token=abc123&step=2")
    )

    by_name_base = {q.name: q.id for q in base}
    by_name_tokenized = {q.name: q.id for q in tokenized}

    assert by_name_base["cp"] != by_name_tokenized["cp"]


def test_question_id_is_stable_when_only_the_token_changes() -> None:
    first = Normalizer().to_questions(
        load_snapshot("survey_es.html", url="https://survey.example.com/survey_es.html?token=aaa")
    )
    second = Normalizer().to_questions(
        load_snapshot("survey_es.html", url="https://survey.example.com/survey_es.html?token=bbb")
    )

    assert {q.name: q.id for q in first} == {q.name: q.id for q in second}
