from types import SimpleNamespace

from backend.app.services.student_profile_policy import (
    NO_SPECIALIZATION, lock_student_payload, program_specializations, specialization_choice_open)


class _Engine:
    def __init__(self, program): self.program = program
    def program_curriculum_for(self, student_id, academic_class=None): return self.program


def _student(**over):
    base = dict(student_id="SV1", name="An", year_admitted=2023, major="CNTT", academic_class="65.A-1",
                specialization=NO_SPECIALIZATION)
    return SimpleNamespace(**{**base, **over})


def test_specializations_come_from_the_class_program():
    program = {"courses": {"X": {"specialization": "CNPM", "specialization_name": "Công nghệ phần mềm"}, "Y": {"specialization": None}},
               "groups": {"g": {"specialization": "HTTT", "specialization_name": "Hệ thống thông tin"}}}
    assert program_specializations(_Engine(program), _student()) == ["Công nghệ phần mềm", "Hệ thống thông tin"]
    assert program_specializations(_Engine({"courses": {"Y": {"specialization": None}}, "groups": {}}), _student()) == []
    assert program_specializations(_Engine(None), _student()) == []  # lớp chưa có CTĐT


def test_specialization_opens_only_with_options_and_from_semester_four():
    assert not specialization_choice_open([], 6)
    assert not specialization_choice_open(["CNPM"], 3)
    assert specialization_choice_open(["CNPM"], 4)


def test_student_payload_keeps_locked_fields_and_specialization_rule():
    existing = _student(specialization="Công nghệ phần mềm")
    payload = {"student_id": "HACK", "name": "Hacker", "year_admitted": 1999, "major": "Khác", "academic_class": "99.X-1",
               "current_semester": 5, "study_goal": "học vượt", "specialization": "Hệ thống thông tin"}
    locked = lock_student_payload(payload, existing, [])  # CTĐT không có chuyên ngành
    assert (locked["student_id"], locked["name"], locked["year_admitted"], locked["major"], locked["academic_class"]) == \
        ("SV1", "An", 2023, "CNTT", "65.A-1")
    assert locked["current_semester"] == 5 and locked["study_goal"] == "học vượt"
    assert locked["specialization"] == "Công nghệ phần mềm"  # không đổi được khi chưa mở
    assert lock_student_payload({**payload, "current_semester": 2}, existing, ["CNPM"])["specialization"] == NO_SPECIALIZATION
    assert lock_student_payload(payload, existing, ["Hệ thống thông tin"])["specialization"] == "Hệ thống thông tin"


def test_legacy_program_uses_major_specializations_only_when_class_has_program():
    from rdflib import Graph, URIRef
    from backend.app.services.recommendation.constants import BASE_URI

    graph = Graph()
    graph.add((URIRef(BASE_URI + "Class_65_A_1"), URIRef(BASE_URI + "followsTrainingProgram"), URIRef(BASE_URI + "IT_TrainingProgram")))
    engine = SimpleNamespace(graph=graph, program_curriculum_for=lambda *a, **k: None,
                             major_specializations_map={"Công Nghệ Thông Tin": ["Hệ Thống Thông Tin", "Công nghệ phần mềm"]})
    assert program_specializations(engine, _student(major="Công Nghệ Thông Tin")) == ["Công nghệ phần mềm", "Hệ Thống Thông Tin"]
    assert program_specializations(engine, _student(academic_class="99.X-1")) == []  # lớp chưa có CTĐT
