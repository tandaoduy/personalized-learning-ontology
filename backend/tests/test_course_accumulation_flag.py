"""Cờ "Không tính vào điểm trung bình tích lũy" của học phần (excludedFromAccumulation)."""
import json

import pytest
from rdflib import Graph, Literal, Namespace, RDF

from backend.app.services.recommendation.constants import is_excluded_from_accumulation
from backend.app.services.student_data_service import StudentDataService
from backend.app.services.training_office_service import TrainingOfficeService

BASE = Namespace("http://www.semanticweb.org/henrydao/ontologies/2025/7/TrainingProgramOntology#")


@pytest.fixture
def office(tmp_path):
    graph = Graph()
    for code, credit, kind in (("AAA101", 3, None), ("BBB101", 2, None), ("PE101", 0, BASE.PhysicalEducationCourse)):
        node = BASE[code]
        graph.add((node, RDF.type, BASE.Course))
        if kind: graph.add((node, RDF.type, kind))
        graph.add((node, BASE.courseCode, Literal(code)))
        graph.add((node, BASE.courseName, Literal(code)))
        graph.add((node, BASE.credit, Literal(credit)))
    graph.serialize(tmp_path / "ontology.rdf", format="xml")
    return TrainingOfficeService(tmp_path / "ontology.rdf", tmp_path / "data", tmp_path / "artifacts")


@pytest.fixture
def students(tmp_path):
    def attempt(code, grade, status="Đạt"):
        return {"course_code": code, "course_name": code, "grade": grade, "status": status,
                "semester_taken": 1, "attempt_number": 1, "grade_specified": True}
    rows = [
        {"student_id": "1", "name": "A", "total_credits_accumulated": 5, "gpa_accumulated": 7.2, "course_grades": [],
         "course_attempts": [attempt("AAA101", 8.0), attempt("BBB101", 6.0), attempt("PE101", 10.0)]},
        {"student_id": "2", "name": "B", "total_credits_accumulated": 2, "gpa_accumulated": 9.0, "course_grades": [],
         "course_attempts": [attempt("BBB101", 9.0)]},
    ]
    path = tmp_path / "students.json"
    path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return StudentDataService(str(path), str(tmp_path / "none.csv"))


def _totals(service):
    return {s.student_id: (s.total_credits_accumulated, s.gpa_accumulated) for s in service.get_all_students(force_reload=True)}


def test_declared_flag_overrides_defaults():
    assert is_excluded_from_accumulation("SOT301") and is_excluded_from_accumulation("X1", True)
    assert not is_excluded_from_accumulation("X1")
    assert is_excluded_from_accumulation("X1", False, Literal(True))
    assert not is_excluded_from_accumulation("SOT301", False, Literal(False))
    assert not is_excluded_from_accumulation("X1", True, False)


def test_flag_is_saved_in_ontology_and_kept_when_not_sent(office):
    office.list_courses()  # dựng danh mục ban đầu như khi mở trang Quản lý học phần
    saved = office.update_course("po", "AAA101", "AAA101", 3, [], [], excluded_from_accumulation=True)
    assert saved["excluded_from_accumulation"] is True and saved["credits"] == 3.0
    assert (BASE.AAA101, BASE.excludedFromAccumulation, Literal(True)) in Graph().parse(office.ontology_path)
    assert office.update_course("po", "AAA101", "Tên mới", 3, [], [])["excluded_from_accumulation"] is True
    assert {r["code"]: r["excluded_from_accumulation"] for r in office.list_courses()} == {
        "AAA101": True, "BBB101": False, "PE101": True}
    with pytest.raises(ValueError, match="INVALID_COURSE_DATA"):
        office.update_course("po", "AAA101", "AAA101", 3, [], [], excluded_from_accumulation="yes")


def test_create_course_accepts_flag(office):
    assert office.create_course("po", "NEW101", "Mới", 2, excluded_from_accumulation=True)["excluded_from_accumulation"] is True
    assert office.create_course("po", "NEW102", "Mới", 2)["excluded_from_accumulation"] is False


def test_toggling_flag_recalculates_only_students_who_passed_the_course(office, students):
    office.update_course("po", "AAA101", "AAA101", 3, [], [], excluded_from_accumulation=True)
    assert students.recalculate_accumulation("AAA101", office.accumulation_catalog()) == 1
    assert _totals(students) == {"1": (2, 6.0), "2": (2, 9.0)}

    office.update_course("po", "AAA101", "AAA101", 3, [], [], excluded_from_accumulation=False)
    assert students.recalculate_accumulation("AAA101", office.accumulation_catalog()) == 1
    assert _totals(students) == {"1": (5, 7.2), "2": (2, 9.0)}
