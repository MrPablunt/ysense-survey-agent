from __future__ import annotations

from app.persona import Persona
from app.profile import ProfileMapper, detect_attribute


def test_age_maps_into_bucket() -> None:
    mapper = ProfileMapper(Persona(age=34))

    assert mapper.resolve("age", ("18-24", "25-34", "35-44")) == "25-34"


def test_age_maps_to_open_ended_bucket() -> None:
    mapper = ProfileMapper(Persona(age=70))

    assert mapper.resolve("age", ("18-24", "25-34", "65+")) == "65+"


def test_gender_maps_with_synonyms() -> None:
    mapper = ProfileMapper(Persona(gender="mujer"))

    assert mapper.resolve("gender", ("Femenino", "Masculino", "Otro")) == "Femenino"


def test_gender_maps_english_options() -> None:
    mapper = ProfileMapper(Persona(gender="hombre"))

    assert mapper.resolve("gender", ("Female", "Male", "Other")) == "Male"


def test_education_maps_to_option() -> None:
    mapper = ProfileMapper(Persona(education="universitaria"))

    assert mapper.resolve("education", ("Primaria", "Secundaria", "Universitaria", "Posgrado")) == "Universitaria"


def test_zip_code_maps_exactly() -> None:
    mapper = ProfileMapper(Persona(zip_code="62320"))

    assert mapper.resolve("zip_code", ("62320", "62330")) == "62320"


def test_children_maps_numeric() -> None:
    mapper = ProfileMapper(Persona(children=2))

    assert mapper.resolve("children", ("Ninguno", "1", "2", "3+")) == "2"


def test_detect_attribute_priority() -> None:
    assert detect_attribute("¿Estado civil?", "x") == "marital_status"
    assert detect_attribute("Estado de México", "x") == "state"
    assert detect_attribute("¿Cuántos hijos tiene?", "x") == "children"
    assert detect_attribute("How do you feel today?", "x") is None
