"""Xem trước/khôi phục phiên bản ontology, tiến độ theo nhóm học phần, tổng hợp theo lớp cho cố vấn, và đã bỏ tự đăng ký."""
import pytest
from rdflib import Graph, Literal, Namespace, RDF

from backend.app.app import app
from backend.app.services.training_office_service import TrainingOfficeService

BASE = Namespace("http://www.semanticweb.org/henrydao/ontologies/2025/7/TrainingProgramOntology#")


@pytest.fixture
def office(tmp_path):
    graph = Graph()
    for code in ("X", "Y", "Z"):
        node = BASE[code]
        graph.add((node, RDF.type, BASE.Course))
        graph.add((node, BASE.courseCode, Literal(code))); graph.add((node, BASE.courseName, Literal("Môn " + code)))
        graph.add((node, BASE.credit, Literal(3))); graph.add((node, BASE.openSemesterType, Literal(3)))
    path = tmp_path / "ontology.rdf"
    graph.serialize(path, format="xml")
    service = TrainingOfficeService(path, tmp_path / "data", tmp_path / "artifacts")
    service.create_program("office", "A", "CTĐT A")
    service.set_program_courses("office", "A", [{"course_code": "X", "semester": 1, "block": "II.1"}])
    return service


class FakeStudents:
    def get_all_students(self): return []


def test_preview_reports_diff_without_writing(office):
    before = office._hash()
    preview = office.preview_program_courses("A", [
        {"course_code": "X", "semester": 2, "block": "II.1"}, {"course_code": "Y", "semester": 1, "block": "II.1"}], None, FakeStudents())
    assert [c["code"] for c in preview["added"]] == ["Y"]
    assert preview["removed"] == []
    assert preview["changed"][0]["code"] == "X" and "học kỳ 1 → 2" in preview["changed"][0]["changes"][0]
    assert preview["course_count"] == {"before": 1, "after": 2}
    assert office._hash() == before  # xem trước không ghi ontology


def test_preview_rejects_duplicates_like_save(office):
    with pytest.raises(ValueError, match="DUPLICATE_PROGRAM_COURSE"):
        office.preview_program_courses("A", [{"course_code": "X", "semester": 1, "block": "II.1"},
                                             {"course_code": "X", "semester": 2, "block": "II.1"}], None, FakeStudents())


def test_restore_returns_to_earlier_version_and_is_undoable(office):
    original = office._hash()
    office.set_program_courses("office", "A", [{"course_code": "Y", "semester": 1, "block": "II.1"}])
    changed = office._hash()
    assert changed != original
    versions = office.list_versions()
    target = next(v for v in versions if v["action"] == "program_courses_updated")
    office.restore_version("office", target["version_id"])
    detail = office.program_detail("A")
    assert [c["code"] for sem in detail["semesters"] for c in sem["courses"]] == ["X"]
    assert any(v["action"] == "ontology_restored" for v in office.list_versions())  # tự nó cũng hoàn tác được


@pytest.mark.parametrize("bad", ["../etc/passwd", "x", "", "20260101T000000Z_" + "0" * 64])
def test_restore_rejects_unknown_or_malformed_ids(office, bad):
    with pytest.raises(ValueError, match="VERSION_NOT_FOUND"):
        office.restore_version("office", bad)


def _login(client, role, username):
    with client.session_transaction() as s:
        s["role"], s["username"], s["display_name"] = role, username, username


def test_student_sees_only_own_group_progress():
    client = app.test_client()
    _login(client, "student", "SV365")
    own = client.get("/api/students/SV365/progress")
    assert own.status_code == 200 and own.get_json()["data"]["available"] is True
    assert client.get("/api/students/SV202/progress").status_code == 403


def test_progress_requires_login():
    assert app.test_client().get("/api/students/SV365/progress").status_code == 401


def test_advisor_class_summary_is_scoped_and_exportable():
    client = app.test_client()
    _login(client, "advisor", "CV001")
    scoped = {r["academic_class"] for r in app.training_office_service.assignments() if r["advisor_username"] == "CV001"}
    assert scoped
    one = sorted(scoped)[0]
    data = client.get("/api/advisor/class-summary", query_string={"class": one}).get_json()
    assert data["success"] and all(r["academic_class"] == one for r in data["data"])
    priorities = [r["priority"] for r in data["data"]]
    assert priorities == sorted(priorities, reverse=True)
    csv_response = client.get("/api/advisor/class-summary.csv", query_string={"class": one})
    assert csv_response.status_code == 200 and csv_response.data.startswith("﻿".encode("utf-8"))
    assert client.get("/api/advisor/class-summary", query_string={"class": "99.KHONG-CO"}).status_code == 403


def test_class_summary_is_advisor_only():
    client = app.test_client()
    _login(client, "student", "SV365")
    assert client.get("/api/advisor/class-summary").status_code == 403


def test_self_registration_is_gone():
    client = app.test_client()
    assert client.get("/register").status_code == 404
    assert client.post("/api/auth/register", json={"role": "advisor", "username": "abc", "password": "Matkhau123"}).status_code in {404, 405}
