from __future__ import annotations

from app.classifier import Classifier
from app.models import TerminalState
from tests.test_normalizer import load_snapshot


def test_complete_page_is_classified() -> None:
    state = Classifier().classify(load_snapshot("step2.html"))

    assert state is TerminalState.COMPLETE


def test_spanish_thanks_page_is_classified() -> None:
    state = Classifier().classify(load_snapshot("gracias.html"))

    assert state is TerminalState.COMPLETE


def test_screen_out_page_is_classified() -> None:
    state = Classifier().classify(load_snapshot("screenout.html"))

    assert state is TerminalState.SCREEN_OUT


def test_quota_full_page_is_classified() -> None:
    state = Classifier().classify(load_snapshot("quota.html"))

    assert state is TerminalState.QUOTA_FULL


def test_already_completed_survey_is_complete_not_quota() -> None:
    classifier = Classifier()

    assert classifier.classify_text("You have already completed this survey") is TerminalState.COMPLETE
    assert classifier.classify_text("Ya completaste esta encuesta") is TerminalState.COMPLETE


def test_complete_wins_over_screen_out_and_quota() -> None:
    classifier = Classifier()

    assert (
        classifier.classify_text("Thank you for your participation. The quota is full.")
        is TerminalState.COMPLETE
    )
    assert (
        classifier.classify_text("You are not eligible. Thank you for your participation.")
        is TerminalState.COMPLETE
    )


def test_screen_out_wins_over_quota() -> None:
    classifier = Classifier()

    assert (
        classifier.classify_text("You are not eligible. The quota has been reached.")
        is TerminalState.SCREEN_OUT
    )


def test_error_page_is_classified() -> None:
    state = Classifier().classify(load_snapshot("error.html"))

    assert state is TerminalState.ERROR


def test_active_survey_is_in_progress() -> None:
    state = Classifier().classify(load_snapshot("survey_es.html"))

    assert state is TerminalState.IN_PROGRESS


def test_empty_page_is_an_error() -> None:
    from app.observer import FrameSnapshot, PageSnapshot

    frame = FrameSnapshot(frame_id="f0", url="https://x/", name="", html="<html></html>", text="")
    snapshot = PageSnapshot(url="https://x/", title="", frames=(frame,))

    assert Classifier().classify(snapshot) is TerminalState.ERROR
