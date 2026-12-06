from __future__ import annotations

import pytest

from app.models import Lane, Question, QuestionKind
from app.persona import Persona
from app.router import Router
from app.profile import detect_attribute


class RecordingLLM:
    def __init__(self, response: str = "Me gusta la rapidez del servicio.") -> None:
        self.response = response
        self.prompts: list[str] = []

    async def complete(self, prompt: str, **kwargs: object) -> str:
        self.prompts.append(prompt)
        return self.response


def make_question(
    name: str,
    prompt: str,
    kind: QuestionKind = QuestionKind.SINGLE,
    options: tuple[str, ...] = (),
    demographic: bool = False,
    language: str = "en",
) -> Question:
    return Question(
        id=f"f0:{name}:1",
        kind=kind,
        prompt=prompt,
        options=options,
        required=False,
        name=name,
        frame_id="f0",
        frame_url="https://survey.example.com/",
        selector=f'[name="{name}"]',
        control="text" if kind is QuestionKind.TEXT else "radio",
        is_demographic=demographic,
        language=language,
    )


@pytest.mark.anyio
async def test_demographics_come_from_persona_not_llm() -> None:
    llm = RecordingLLM()
    router = Router(Persona(age=34, gender="mujer"), llm=llm)
    question = make_question(
        "age",
        "¿Cuál es su edad?",
        QuestionKind.SINGLE,
        ("18-24", "25-34", "35-44"),
        demographic=True,
    )

    answer = await router.route(question)

    assert answer.lane is Lane.PROFILE
    assert answer.value == "25-34"
    assert llm.prompts == []


@pytest.mark.anyio
async def test_open_text_goes_to_llm_lane() -> None:
    llm = RecordingLLM()
    router = Router(Persona(), llm=llm)
    question = make_question("comments", "¿Qué podríamos mejorar?", QuestionKind.TEXT)

    answer = await router.route(question)

    assert answer.lane is Lane.LLM
    assert answer.value == "Me gusta la rapidez del servicio."
    assert len(llm.prompts) == 1


@pytest.mark.anyio
async def test_llm_prompt_carries_survey_language_and_limits() -> None:
    llm = RecordingLLM()
    router = Router(Persona(), llm=llm)
    question = make_question("comentarios", "¿Qué podríamos mejorar?", QuestionKind.TEXT, language="es")

    await router.route(question)

    prompt = llm.prompts[0]
    assert "español" in prompt.lower()
    assert "1-2 frases" in prompt


@pytest.mark.anyio
async def test_llm_answer_is_trimmed_to_two_sentences() -> None:
    llm = RecordingLLM("Uno. Dos. Tres. Cuatro.")
    router = Router(Persona(), llm=llm)
    question = make_question("comments", "Tell us more", QuestionKind.TEXT)

    answer = await router.route(question)

    assert answer.value == "Uno. Dos."


@pytest.mark.anyio
async def test_rules_lane_answers_scale_question() -> None:
    llm = RecordingLLM()
    router = Router(Persona(), llm=llm)
    question = make_question(
        "sat",
        "¿Qué tan satisfecho está con nuestro servicio?",
        QuestionKind.SCALE,
        ("1", "2", "3", "4", "5"),
    )

    answer = await router.route(question)

    assert answer.lane is Lane.RULES
    assert answer.value in {"4", "5"}
    assert llm.prompts == []


@pytest.mark.anyio
async def test_rules_lane_answers_yes_no_question() -> None:
    llm = RecordingLLM()
    router = Router(Persona(), llm=llm)
    question = make_question("buy", "¿Ha comprado nuestro producto?", QuestionKind.SINGLE, ("Sí", "No"))

    answer = await router.route(question)

    assert answer.lane is Lane.RULES
    assert answer.value == "Sí"
    assert llm.prompts == []


@pytest.mark.anyio
async def test_unknown_choice_is_answered_by_the_model() -> None:
    llm = RecordingLLM(response="B")
    router = Router(Persona(), llm=llm)
    question = make_question("mystery", "Choose the shape of a cloud", QuestionKind.SINGLE, ("A", "B", "C"))

    answer = await router.route(question)

    assert answer.lane is Lane.LLM
    assert answer.value == "B"
    assert llm.prompts


@pytest.mark.anyio
async def test_deterministic_fallback_is_stable() -> None:
    question = make_question("mystery", "Choose the shape of a cloud", QuestionKind.SINGLE, ("A", "B", "C"))
    router = Router(Persona())

    first = await router.route(question)
    second = await router.route(question)

    assert first.value == second.value


@pytest.mark.anyio
async def test_llm_failure_does_not_break_the_run() -> None:
    class BrokenLLM:
        async def complete(self, prompt: str, **kwargs: object) -> str:
            raise RuntimeError("model down")

    router = Router(Persona(), llm=BrokenLLM())
    question = make_question("comments", "Tell us more", QuestionKind.TEXT)

    answer = await router.route(question)

    assert answer.lane is Lane.LLM
    assert answer.value
    assert router.last_llm_error.startswith("llm_error")


@pytest.mark.anyio
async def test_open_text_demographic_is_answered_from_persona() -> None:
    llm = RecordingLLM()
    router = Router(Persona(age=34), llm=llm)
    question = make_question("q1", "¿Cuántos años tiene?", QuestionKind.TEXT, demographic=True)

    answer = await router.route(question)

    assert answer.lane is Lane.PROFILE
    assert answer.value == "34"
    assert llm.prompts == []


@pytest.mark.anyio
async def test_open_text_with_demographic_attribute_never_reaches_llm() -> None:
    llm = RecordingLLM()
    router = Router(Persona(zip_code="62320"), llm=llm)
    question = make_question("cp", "Escriba su código postal", QuestionKind.TEXT, demographic=False)

    answer = await router.route(question)

    assert answer.lane is Lane.PROFILE
    assert answer.value == "62320"
    assert llm.prompts == []


@pytest.mark.anyio
async def test_llm_prompt_never_exposes_demographic_values() -> None:
    llm = RecordingLLM()
    persona = Persona(age=34, zip_code="62320", city="Cuernavaca")
    router = Router(persona, llm=llm)
    question = make_question("comments", "¿Qué podríamos mejorar?", QuestionKind.TEXT)

    await router.route(question)

    prompt = llm.prompts[0]
    assert "62320" not in prompt
    assert "Cuernavaca" not in prompt
    assert "34" not in prompt


@pytest.mark.anyio
async def test_rules_lane_answers_value_for_money_matrix() -> None:
    llm = RecordingLLM()
    router = Router(Persona(), llm=llm)
    question = make_question(
        "matrix_value",
        "Value for money",
        QuestionKind.MATRIX,
        ("1", "2", "3", "4", "5"),
    )
    question = Question(
        **{
            **question.__dict__,
            "option_values": ("1", "2", "3", "4", "5"),
        }
    )

    answer = await router.route(question)

    assert answer.lane is Lane.RULES
    assert answer.value in {"4", "5"}
    assert llm.prompts == []


def test_detect_attribute_maps_prompts() -> None:
    assert detect_attribute("¿Cuál es su edad?", "q1") == "age"
    assert detect_attribute("What is your gender?", "q2") == "gender"
    assert detect_attribute("ZIP code", "q3") == "zip_code"
    assert detect_attribute("How satisfied are you?", "q4") is None


def _required(question: Question) -> Question:
    return Question(**{**question.__dict__, "required": True})


@pytest.mark.anyio
async def test_required_demographic_without_persona_data_falls_to_the_rules_lane() -> None:
    llm = RecordingLLM()
    router = Router(Persona(age=None), llm=llm)
    question = _required(
        make_question(
            "age",
            "¿Cuál es su edad?",
            QuestionKind.SINGLE,
            ("18-24", "25-34", "35-44"),
            demographic=True,
        )
    )

    answer = await router.route(question)

    assert answer.lane is Lane.RULES
    assert answer.value == "18-24"
    assert llm.prompts == []


@pytest.mark.anyio
async def test_required_open_text_demographic_without_data_never_reaches_the_llm() -> None:
    llm = RecordingLLM()
    router = Router(Persona(age=None), llm=llm)
    question = _required(
        make_question("q1", "¿Cuántos años tiene?", QuestionKind.TEXT)
    )

    answer = await router.route(question)

    assert answer.lane is Lane.RULES
    assert answer.value == ""
    assert llm.prompts == []


@pytest.mark.anyio
async def test_optional_demographic_without_persona_data_is_answered_by_the_rules() -> None:
    llm = RecordingLLM()
    router = Router(Persona(age=None), llm=llm)
    question = make_question(
        "age",
        "¿Cuál es su edad?",
        QuestionKind.SINGLE,
        ("18-24", "25-34", "35-44"),
        demographic=True,
    )

    answer = await router.route(question)

    assert answer.lane is Lane.RULES
    assert answer.value in {"18-24", "25-34", "35-44"}
    assert llm.prompts == []


@pytest.mark.anyio
async def test_optional_open_text_demographic_without_data_asks_for_the_persona() -> None:
    llm = RecordingLLM()
    router = Router(Persona(age=None), llm=llm)
    question = make_question("q1", "¿Cuántos años tiene?", QuestionKind.TEXT)

    answer = await router.route(question)

    assert answer.lane is Lane.NONE
    assert answer.needs_persona is True
    assert llm.prompts == []
