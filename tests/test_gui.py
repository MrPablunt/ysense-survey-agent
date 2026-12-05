"""Headless smoke test of the Tkinter UI: builds the widgets and exercises the form logic."""

from __future__ import annotations

import tkinter as tk

from app.gui import SurveyApp


def test_gui_builds_and_maps_the_persona(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    root = tk.Tk()
    root.withdraw()
    app = SurveyApp(root)

    app.url_var.set("https://example.com/survey/1")
    app.persona_vars["name"].set("Ana")
    app.persona_vars["age"].set("41")
    app.persona_vars["gender"].set("mujer")
    app.persona_vars["zip_code"].set("62320")
    app.languages_var.set("español, inglés")
    app.interests_var.set("cine, música")

    persona = app._build_persona()

    assert persona.name == "Ana"
    assert persona.age == 41
    assert persona.gender == "mujer"
    assert persona.zip_code == "62320"
    assert persona.languages == ("español", "inglés")
    assert persona.interests == ("cine", "música")

    root.destroy()


def test_gui_logs_and_answers_are_rendered(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    root = tk.Tk()
    root.withdraw()
    app = SurveyApp(root)

    app._handle_event("page", {"index": 1, "title": "Encuesta", "url": "u", "frames": 2, "controls": 5})
    app._handle_event("answer", {"prompt": "¿Qué tan satisfecho?", "value": "Satisfecho", "lane": "rules"})
    app._handle_event("finished", {"status": "complete", "answers": 3, "duration_ms": 1200})

    log = app.log.get("1.0", "end")
    assert "Página 1" in log
    assert "¿Qué tan satisfecho?" in log
    assert "Completada" in log
    assert "3 respuestas" in log

    root.destroy()


def test_gui_shows_the_answer_note(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    root = tk.Tk()
    root.withdraw()
    app = SurveyApp(root)

    app._handle_event(
        "answer",
        {"prompt": "¿Por qué?", "value": "", "lane": "llm", "note": "llm_error:ConnectError"},
    )

    log = app.log.get("1.0", "end")
    assert "nota: llm_error" in log

    root.destroy()


def test_gui_probe_reports_unreachable_model(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    root = tk.Tk()
    root.withdraw()
    app = SurveyApp(root)

    app.llm_base = "http://127.0.0.1:9/v1"
    import asyncio

    asyncio.run(app._probe_llm())
    messages = [payload for kind, payload in app.events.queue if kind == "log"]
    assert any("NO disponible" in text for text, _tag in messages)

    root.destroy()
