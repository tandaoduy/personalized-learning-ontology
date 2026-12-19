"""Xem trước/khôi phục phiên bản ontology, tiến độ theo nhóm học phần, tổng hợp theo lớp cho cố vấn, và đã bỏ tự đăng ký."""
import io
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


def test_backups_live_in_one_sqlite_file(office):
    original = office.ontology_path.read_bytes()
    for code in ("Y", "X"):
        office.set_program_courses("office", "A", [{"course_code": code, "semester": 1, "block": "II.1"}])
    assert not office.legacy_version_dir.exists()  # không còn tạo file .rdf cho mỗi lần lưu
    first_save = office.list_versions()[1]  # mới nhất đứng trước: [0] là lần lưu thứ hai
    assert office.versions.get(first_save["version_id"]) == original and first_save["size_bytes"] == len(original)


def test_old_rdf_backups_still_restore(office):
    original = office.ontology_path.read_bytes()
    office.set_program_courses("office", "A", [{"course_code": "Y", "semester": 1, "block": "II.1"}])
    version_id = office.list_versions()[0]["version_id"]
    office.versions.path.unlink()
    assert office.list_versions() == []
    office.legacy_version_dir.mkdir(parents=True)
    (office.legacy_version_dir / f"{version_id}.rdf").write_bytes(original)
    assert [v["version_id"] for v in office.list_versions()] == [version_id]
    office.restore_version("office", version_id)
    assert office.ontology_path.read_bytes() == original


def test_failed_backup_keeps_ontology_untouched(office, monkeypatch):
    original = office.ontology_path.read_bytes()
    def fail(*args, **kwargs): raise OSError("disk full")
    monkeypatch.setattr(office.versions, "put", fail)
    with pytest.raises(OSError):
        office.set_program_courses("office", "A", [{"course_code": "Y", "semester": 1, "block": "II.1"}])
    assert office.ontology_path.read_bytes() == original


def test_version_store_limit_dedupe_and_corruption(tmp_path):
    import sqlite3
    from backend.app.services.ontology_version_store import OntologyVersionStore
    store = OntologyVersionStore(tmp_path / "v.sqlite3", max_versions=2)
    for name, data in (("1", b"a"), ("2", b"b"), ("3", b"b")):
        store.put(name, data)
    assert set(store.sizes()) == {"2", "3"} and store.get("1") is None and store.get("2") == store.get("3") == b"b"
    db = sqlite3.connect(store.path)
    assert db.execute("SELECT COUNT(*) FROM contents").fetchone()[0] == 1
    db.execute("UPDATE contents SET data = x'00'"); db.commit(); db.close()
    with pytest.raises(ValueError, match="VERSION_CORRUPTED"):
        store.get("3")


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
    xlsx_response = client.get("/api/advisor/class-summary.xlsx", query_string={"class": one})
    assert xlsx_response.status_code == 200 and xlsx_response.data[:2] == b"PK"
    from openpyxl import load_workbook
    sheet = load_workbook(io.BytesIO(xlsx_response.data)).active
    assert sheet.cell(row=4, column=1).value == "Mã sinh viên" and sheet.max_row - 4 == len(data["data"])
    assert client.get("/api/advisor/class-summary", query_string={"class": "99.KHONG-CO"}).status_code == 403


def test_class_summary_is_advisor_only():
    client = app.test_client()
    _login(client, "student", "SV365")
    assert client.get("/api/advisor/class-summary").status_code == 403


def test_self_registration_is_gone():
    client = app.test_client()
    assert client.get("/register").status_code == 404
    assert client.post("/api/auth/register", json={"role": "advisor", "username": "abc", "password": "Matkhau123"}).status_code in {404, 405}


# ---- Một học phần ở nhiều chuyên ngành (khối II.2) ----
def _spec_office(tmp_path):
    graph = Graph()
    for code in ("X", "Y"):
        node = BASE[code]
        graph.add((node, RDF.type, BASE.Course))
        graph.add((node, BASE.courseCode, Literal(code))); graph.add((node, BASE.courseName, Literal("Môn " + code)))
        graph.add((node, BASE.credit, Literal(3))); graph.add((node, BASE.openSemesterType, Literal(3)))
    for spec in ("SpecA", "SpecB"):
        graph.add((BASE[spec], RDF.type, BASE.Specialization))
        graph.add((BASE[spec], BASE.specializationName, Literal(spec)))
    path = tmp_path / "ontology.rdf"
    graph.serialize(path, format="xml")
    office = TrainingOfficeService(path, tmp_path / "data", tmp_path / "artifacts")
    office.create_program("office", "A", "CTĐT A")
    return office


def test_same_course_required_in_one_specialization_and_elective_in_another(tmp_path):
    office = _spec_office(tmp_path)
    courses = [{"course_code": "X", "semester": 3, "block": "II.2", "specialization": "SpecA", "kind": "required"},
               {"course_code": "X", "semester": 3, "block": "II.2", "specialization": "SpecB", "kind": "elective"},
               {"course_code": "Y", "semester": 1, "block": "II.1"}]
    office.set_program_courses("office", "A", courses, [{"block": "II.2", "specialization": "SpecB", "elective_required": 3}])
    detail = office.program_detail("A")
    rows = [(c["code"], c["specialization"], c["kind"]) for sem in detail["semesters"] for c in sem["courses"] if c["code"] == "X"]
    assert sorted(rows) == [("X", "SpecA", "required"), ("X", "SpecB", "elective")]
    assert detail["total_courses"] == 3


def test_same_course_in_two_blocks_or_without_specialization_is_still_rejected(tmp_path):
    office = _spec_office(tmp_path)
    twice = [{"course_code": "X", "semester": 1, "block": "II.1"}, {"course_code": "X", "semester": 1, "block": "II.2", "specialization": "SpecA"}]
    with pytest.raises(ValueError, match="DUPLICATE_PROGRAM_COURSE"):
        office.set_program_courses("office", "A", twice)
    same_spec = [{"course_code": "X", "semester": 1, "block": "II.2", "specialization": "SpecA"},
                 {"course_code": "X", "semester": 1, "block": "II.2", "specialization": "SpecA", "kind": "elective"}]
    with pytest.raises(ValueError, match="DUPLICATE_PROGRAM_COURSE"):
        office.set_program_courses("office", "A", same_spec)


def test_specialization_rows_must_share_semester(tmp_path):
    office = _spec_office(tmp_path)
    rows = [{"course_code": "X", "semester": 3, "block": "II.2", "specialization": "SpecA"},
            {"course_code": "X", "semester": 4, "block": "II.2", "specialization": "SpecB"}]
    with pytest.raises(ValueError, match="SPECIALIZATION_SEMESTER_MISMATCH"):
        office.set_program_courses("office", "A", rows)


def test_engine_resolves_course_kind_by_student_specialization(tmp_path):
    from types import SimpleNamespace
    from backend.app.services.recommendation_engine import RecommendationEngine
    office = _spec_office(tmp_path)
    office.set_program_courses("office", "A", [
        {"course_code": "X", "semester": 3, "block": "II.2", "specialization": "SpecA", "kind": "required"},
        {"course_code": "X", "semester": 3, "block": "II.2", "specialization": "SpecB", "kind": "elective"}],
        [{"block": "II.2", "specialization": "SpecB", "elective_required": 3}])
    graph = office._graph()
    graph.add((BASE["SV_S1"], BASE.followsTrainingProgram, BASE["TrainingProgram_A"]))
    graph.serialize(office.ontology_path, format="xml")
    (tmp_path / "ontology.rdf.graph.pkl").unlink(missing_ok=True)
    engine = RecommendationEngine(str(office.ontology_path), max_credits=27, min_credits=1)

    def entry(spec):
        student = SimpleNamespace(student_id="S1", academic_class=None, specialization=spec)
        return engine._program_for_profile(student)["courses"]["X"]
    assert (entry("SpecA")["kind"], entry("SpecA")["specialization"]) == ("required", "SpecA")
    assert (entry("SpecB")["kind"], entry("SpecB")["specialization"]) == ("elective", "SpecB")


def test_classes_declared_only_in_ontology_are_listed(tmp_path):
    office = _spec_office(tmp_path)
    graph = office._graph()
    node = BASE["Class_65_HTTT"]
    graph.add((node, RDF.type, BASE.AcademicClass)); graph.add((node, BASE.classCode, Literal("65.HTTT")))
    rows = {r["academic_class"]: r for r in office.list_classes(FakeStudents())}
    assert rows["65.HTTT"]["student_count"] == 0 and rows["65.HTTT"]["registered"] is False
