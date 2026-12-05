"""End-to-end GUI test: the app runs a real survey against the local demo site."""

from __future__ import annotations

import tkinter as tk

from app.gui import SurveyApp
from tests.harness import FixtureSite


def test_gui_runs_a_survey_end_to_end(site, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    root = tk.Tk()
    root.withdraw()
    app = SurveyApp(root)

    app.url_var.set(site.url("survey_es.html"))
    app.persona_vars["name"].set("Ana")
    app.persona_vars["age"].set("34")
    app.persona_vars["gender"].set("mujer")
    app.persona_vars["zip_code"].set("62320")
    app.persona_vars["country"].set("México")
    app.persona_vars["education"].set("universitaria")
    app.llm_base_var.set("")
    app._safe_float = lambda raw: 0.0  # type: ignore[method-assign]

    app._start()

    import time

    deadline = time.time() + 90
    while app.running and time.time() < deadline:
        root.update()
        time.sleep(0.1)
    root.update()

    rows = app.answers_tree.get_children()
    assert rows, "la GUI no registró respuestas"
    log = app.log.get("1.0", "end")
    assert "Completada" in log
    root.destroy()
