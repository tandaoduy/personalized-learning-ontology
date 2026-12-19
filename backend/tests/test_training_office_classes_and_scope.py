import json
import shutil

import pytest
from rdflib import Graph, Literal, Namespace, RDF

from backend.app.app import app
from backend.app.config import Config
from backend.app.services.student_data_service import StudentDataService
from backend.app.services.training_office_service import TrainingOfficeService

BASE = Namespace("http://www.semanticweb.org/henrydao/ontologies/2025/7/TrainingProgramOntology#")


def _service_with_courses(tmp_path):
    graph = Graph()
    for code in ("INT101", "INT102"):
        node = BASE[code]
        graph.add((node, RDF.type, BASE.Course))
        graph.add((node, BASE.courseCode, Literal(code)))
        graph.add((node, BASE.courseName, Literal(code)))
        graph.add((node, BASE.credit, Literal(3.0)))
    graph.add((BASE["INT102"], BASE.hasPrerequisiteCourse, BASE["INT101"]))
    ontology = tmp_path / "ontology.rdf"
    graph.serialize(ontology, format="xml")
    return TrainingOfficeService(ontology, tmp_path / "data", tmp_path / "artifacts")


def test_course_archive_blocked_while_active_course_requires_it(tmp_path):
    service = _service_with_courses(tmp_path)
    with pytest.raises(ValueError, match="COURSE_IN_USE:INT102"):
        service.archive_course("admin", "INT101")


def test_course_archive_and_restore(tmp_path):
    service = _service_with_courses(tmp_path)
    assert service.archive_course("admin", "INT102")["archived"] is True
    assert service.archive_course("admin", "INT101")["archived"] is True
    assert service.restore_course("admin", "INT101")["archived"] is False
    actions = [row["action"] for row in json.loads(service.audit_path.read_text(encoding="utf-8"))]
    assert actions == ["course_archived", "course_archived", "course_restored"]


def test_assign_students_to_class_updates_source_and_audits(tmp_path):
    with open(Config.STUDENT_DATA_JSON, encoding="utf-8") as handle:
        source = json.load(handle)[:2]
    path = tmp_path / "students.json"
    path.write_text(json.dumps(source, ensure_ascii=False), encoding="utf-8")
    students = StudentDataService(str(path), str(tmp_path / "none.csv"))
    service = _service_with_courses(tmp_path)
    ids = [row["student_id"] for row in source]

    record = service.assign_students_to_class("admin", students, "70.TEST-1", ids)

    assert record["academic_class"] == "70.TEST-1"
    assert {students.get_student(i).academic_class for i in ids} == {"70.TEST-1"}
    service.assign_students_to_class("admin", students, "", ids[:1])
    assert students.get_student(ids[0]).academic_class == "Chưa xếp lớp"


def test_assign_students_rejects_bad_input(tmp_path):
    service = _service_with_courses(tmp_path)
    with pytest.raises(ValueError, match="INVALID_CLASS_CODE"):
        service.assign_students_to_class("admin", None, "<script>", ["SV001"])
    with pytest.raises(ValueError, match="STUDENT_IDS_REQUIRED"):
        service.assign_students_to_class("admin", None, "70.TEST-1", [])


@pytest.fixture
def advisor_client(monkeypatch):
    students = app.student_data_service.get_all_students()
    mine = students[0]
    other = next(s for s in students if s.academic_class != mine.academic_class)
    monkeypatch.setattr(app.training_office_service, "assignments",
                        lambda: [{"advisor_username": "CV_TEST", "academic_class": mine.academic_class}])
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["role"], sess["username"] = "advisor", "CV_TEST"
    return client, mine, other


def test_advisor_only_reads_students_of_assigned_classes(advisor_client):
    client, mine, other = advisor_client
    assert client.get(f"/api/students/{mine.student_id}").status_code == 200
    assert client.get(f"/api/students/{other.student_id}").status_code == 403
    assert client.get(f"/api/advisor/risk-analysis/{other.student_id}").status_code == 403
    assert client.post("/api/recommendations", json={"student_id": other.student_id}).status_code == 403


def test_advisor_student_list_is_filtered_by_class(advisor_client):
    client, mine, _ = advisor_client
    rows = client.get("/api/students").get_json()["data"]
    assert rows and {row["academic_class"] for row in rows} == {mine.academic_class}


def test_advisor_without_assignment_sees_nothing(monkeypatch):
    monkeypatch.setattr(app.training_office_service, "assignments", lambda: [])
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["role"], sess["username"] = "advisor", "CV_NONE"
    assert client.get("/api/students").get_json()["data"] == []


def _program_service(tmp_path):
    graph = Graph()
    graph.add((BASE["P1"], RDF.type, BASE.TrainingProgram)); graph.add((BASE["P1"], BASE.programCode, Literal("P1")))
    graph.add((BASE["P2"], RDF.type, BASE.TrainingProgram)); graph.add((BASE["P2"], BASE.programCode, Literal("P2")))
    graph.add((BASE["P2"], BASE.isArchived, Literal(True)))
    graph.add((BASE["Class_65_A_1"], RDF.type, BASE.AcademicClass))
    for sid in ("SV_1", "SV_2"):
        graph.add((BASE[sid], BASE.belongsToAcademicClass, BASE["Class_65_A_1"]))
    graph.add((BASE["SV_3"], BASE.belongsToAcademicClass, BASE["Class_65_B_1"]))
    ontology = tmp_path / "ontology.rdf"
    graph.serialize(ontology, format="xml")
    return TrainingOfficeService(ontology, tmp_path / "data", tmp_path / "artifacts")


def test_apply_program_to_class_reaches_all_class_students_only(tmp_path):
    service = _program_service(tmp_path)
    record = service.apply_program_to_class("pdt", "P1", "65.A-1")
    assert record == {"program_id": "P1", "academic_class": "65.A-1", "students_updated": 2, "previous_program_id": None}
    graph = service._graph()
    followers = {str(s).split("#")[-1] for s in graph.subjects(BASE.followsTrainingProgram, BASE["P1"])}
    assert followers == {"Class_65_A_1", "SV_1", "SV_2"}
    assert service.assignments() == [] and json.loads(service.audit_path.read_text(encoding="utf-8"))[-1]["action"] == "program_applied_to_class"


def test_apply_program_also_moves_legacy_class_node_with_same_code(tmp_path):
    """Lớp nhập tay trong ontology với URI khác (#67.KHMT) không được để lại ở CTĐT cũ."""
    graph = Graph()
    for code in ("OLD", "NEW"):
        graph.add((BASE[code], RDF.type, BASE.TrainingProgram)); graph.add((BASE[code], BASE.programCode, Literal(code)))
    legacy = BASE["67.KHMT"]
    graph.add((legacy, RDF.type, BASE.AcademicClass)); graph.add((legacy, BASE.classCode, Literal("67.KHMT")))
    graph.add((legacy, BASE.followsTrainingProgram, BASE["OLD"]))
    graph.add((BASE["SV_9"], BASE.belongsToAcademicClass, legacy))
    ontology = tmp_path / "ontology.rdf"
    graph.serialize(ontology, format="xml")
    service = TrainingOfficeService(ontology, tmp_path / "data", tmp_path / "artifacts")

    record = service.apply_program_to_class("pdt", "NEW", "67.KHMT")
    assert record["previous_program_id"] == "OLD" and record["students_updated"] == 1
    assert service.program_detail("OLD")["classes_count"] == 0
    assert [c["name"] for c in service.program_detail("NEW")["classes"]] == ["67.KHMT"]
    assert service.class_program_name("67.KHMT") is not None


def test_apply_program_rejects_archived_unknown_class_and_bad_code(tmp_path):
    service = _program_service(tmp_path)
    with pytest.raises(ValueError, match="PROGRAM_ARCHIVED"):
        service.apply_program_to_class("pdt", "P2", "65.A-1")
    with pytest.raises(ValueError, match="CLASS_NOT_FOUND"):
        service.apply_program_to_class("pdt", "P1", "99.X-9")
    with pytest.raises(ValueError, match="INVALID_CLASS_CODE"):
        service.apply_program_to_class("pdt", "P1", "<x>")


def _role_client(role):
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["role"], sess["username"] = role, "tester"
    return client


def test_only_admin_can_assign_students_to_classes():
    body = {"academic_class": "70.T-1", "student_ids": ["SV001"]}
    resp = _role_client("training_office").put("/api/training-office/students/academic-class", json=body)
    assert resp.status_code == 403 and resp.get_json()["error"] == "ADMIN_ROLE_REQUIRED"
    assert _role_client("advisor").put("/api/training-office/students/academic-class", json=body).status_code == 403


def test_training_office_can_search_students_and_view_grades():
    client = _role_client("training_office")
    rows = client.get("/api/training-office/students").get_json()["data"]
    assert rows
    detail = client.get("/api/training-office/students/" + rows[0]["student_id"])
    assert detail.status_code == 200
    data = detail.get_json()["data"]
    assert data["grades"] and {"course_code", "grade", "status"} <= set(data["grades"][0])
    assert client.get("/api/training-office/students/NOPE999").status_code == 404
    assert _role_client("student").get("/api/training-office/students/SV001").status_code == 403


class _NoStudents:
    def get_all_students(self): return []


def _service_with_units_and_program(tmp_path):
    graph = Graph()
    for code in ("CTDT_A", "CTDT_B"):
        graph.add((BASE[code], RDF.type, BASE.TrainingProgram)); graph.add((BASE[code], BASE.programCode, Literal(code)))
        graph.add((BASE[code], BASE.programName, Literal("Chương trình " + code[-1])))
    ontology = tmp_path / "ontology.rdf"
    graph.serialize(ontology, format="xml")
    service = TrainingOfficeService(ontology, tmp_path / "data", tmp_path / "artifacts")
    service.ensure_units()
    return service


def test_create_class_requires_faculty_or_school_unit(tmp_path):
    service = _service_with_units_and_program(tmp_path)
    record = service.create_class("admin", "70.CNTT-1", "KhoaCNTT")
    assert record["unit_id"] == "KhoaCNTT"
    with pytest.raises(ValueError, match="CLASS_EXISTS"):
        service.create_class("admin", "70.cntt-1", "KhoaCNTT")
    with pytest.raises(ValueError, match="UNIT_NOT_ALLOWED"):
        service.create_class("admin", "70.TT-1", "TrungTamTDTT")
    with pytest.raises(ValueError, match="UNIT_REQUIRED"):
        service.create_class("admin", "70.X-1", "")
    with pytest.raises(ValueError, match="UNIT_NOT_FOUND"):
        service.create_class("admin", "70.X-1", "KhongCo")
    with pytest.raises(ValueError, match="INVALID_CLASS_CODE"):
        service.create_class("admin", "<x>", "KhoaCNTT")


def test_class_follows_one_program_but_program_serves_many_classes(tmp_path):
    service = _service_with_units_and_program(tmp_path)
    service.create_class("admin", "70.CNTT-1", "KhoaCNTT")
    service.create_class("admin", "70.CNTT-2", "KhoaCNTT")
    service.apply_program_to_class("admin", "CTDT_A", "70.CNTT-1")
    service.apply_program_to_class("admin", "CTDT_A", "70.CNTT-2")
    replaced = service.apply_program_to_class("admin", "CTDT_B", "70.CNTT-1")
    assert replaced["previous_program_id"] == "CTDT_A"
    by_class = {r["academic_class"]: r["program"]["program_id"] for r in service.list_classes(_NoStudents())}
    assert by_class == {"70.CNTT-1": "CTDT_B", "70.CNTT-2": "CTDT_A"}
    with pytest.raises(ValueError, match="CLASS_NOT_FOUND"):
        service.apply_program_to_class("admin", "CTDT_A", "70.KHONGCO-1")


def test_edit_and_lock_class(tmp_path):
    service = _service_with_units_and_program(tmp_path)
    service.create_class("admin", "70.CNTT-1", "KhoaCNTT")
    assert service.update_class("admin", _NoStudents(), "70.CNTT-1", "KhoaDuLich")["unit_id"] == "KhoaDuLich"
    with pytest.raises(ValueError, match="UNIT_NOT_ALLOWED"):
        service.update_class("admin", _NoStudents(), "70.CNTT-1", "TrungTamTDTT")
    with pytest.raises(ValueError, match="CLASS_NOT_FOUND"):
        service.update_class("admin", _NoStudents(), "70.NONE-1", "KhoaCNTT")
    service.set_class_locked("admin", "70.CNTT-1", True)
    assert service.list_classes(_NoStudents())[0]["locked"] is True
    with pytest.raises(ValueError, match="CLASS_LOCKED"):
        service.apply_program_to_class("admin", "CTDT_A", "70.CNTT-1")
    with pytest.raises(ValueError, match="CLASS_LOCKED"):
        service.assign_students_to_class("admin", None, "70.CNTT-1", ["SV1"])
    service.set_class_locked("admin", "70.CNTT-1", False)
    assert service.apply_program_to_class("admin", "CTDT_A", "70.CNTT-1")["program_id"] == "CTDT_A"


def test_class_units_are_top_level_faculty_or_school_only(tmp_path):
    service = _service_with_units_and_program(tmp_path)
    ids = {u["id"] for u in service.class_unit_options()}
    assert {"KhoaCNTT", "TruongKTCN"} <= ids
    assert not ids & {"KhoaCoKhi", "BoMonToan", "TrungTamTDTT"}
    with pytest.raises(ValueError, match="UNIT_NOT_ALLOWED"):
        service.create_class("admin", "70.CK-1", "KhoaCoKhi")


def test_class_has_cohort(tmp_path):
    service = _service_with_units_and_program(tmp_path)
    year_cohort = service.max_cohort() - 1
    record = service.create_class("admin", "CLASS-A", "KhoaCNTT", year_cohort)
    assert record["cohort"] == year_cohort
    assert service.create_class("admin", "66.CNTT-1", "KhoaCNTT")["cohort"] == 66  # suy ra từ mã lớp
    with pytest.raises(ValueError, match="INVALID_COHORT"):
        service.create_class("admin", "CLASS-B", "KhoaCNTT", 999)
    with pytest.raises(ValueError, match="COHORT_REQUIRED"):
        service.create_class("admin", "CLASS-C", "KhoaCNTT")
    assert service.update_class("admin", _NoStudents(), "CLASS-A", "KhoaCNTT", 65)["cohort"] == 65
    assert {r["academic_class"]: r["cohort"] for r in service.list_classes(_NoStudents())} == {"CLASS-A": 65, "66.CNTT-1": 66}


def test_class_program_name_is_vietnamese_only(tmp_path):
    service = _service_with_units_and_program(tmp_path)
    graph = service._graph()
    graph.set((BASE["CTDT_A"], BASE.programName, Literal("Công nghệ thông tin đặc biệt (Special Information Technology Programme)")))
    graph.set((BASE["CTDT_B"], BASE.programName, Literal("Công nghệ thông tin (Công nghệ phần mềm, Hệ thống thông tin)")))
    service.create_class("admin", "70.CLC-1", "KhoaCNTT", 69); service.create_class("admin", "70.IT-1", "KhoaCNTT", 69)
    service.apply_program_to_class("admin", "CTDT_A", "70.CLC-1"); service.apply_program_to_class("admin", "CTDT_B", "70.IT-1")
    assert service.class_program_name("70.CLC-1") == "Công nghệ thông tin đặc biệt"
    assert service.class_program_name("70.IT-1") == "Công nghệ thông tin (Công nghệ phần mềm, Hệ thống thông tin)"
    assert service.class_program_name("70.NONE-1") is None


def test_advisor_scope_ignores_case_typed_at_login(monkeypatch, tmp_path):
    """Gõ "cv_test" khi tài khoản là "CV_TEST" vẫn phải thấy lớp được phân công."""
    from backend.app.routes import auth_routes
    from werkzeug.security import generate_password_hash
    path = tmp_path / "accounts.json"
    path.write_text(json.dumps({"accounts": [{"username": "CV_TEST", "password_hash": generate_password_hash("Abcdefg1"),
                                              "role": "advisor", "status": "approved"}]}), encoding="utf-8")
    monkeypatch.setattr(auth_routes, "ACCOUNTS_PATH", path)
    mine = next(s for s in app.student_data_service.get_all_students() if s.academic_class)
    monkeypatch.setattr(app.training_office_service, "assignments",
                        lambda: [{"advisor_username": "CV_TEST", "academic_class": mine.academic_class}])
    client = app.test_client()
    login = client.post("/api/auth/login", json={"username": "cv_test", "password": "Abcdefg1"})
    assert login.status_code == 200 and login.get_json()["data"]["username"] == "CV_TEST"
    rows = client.get("/api/students").get_json()["data"]
    assert rows and {row["academic_class"] for row in rows} == {mine.academic_class}


def test_advisor_cannot_update_student_profile(monkeypatch):
    """Cố vấn chỉ xem hồ sơ; cả API lẫn trang sửa đều bị chặn kể cả với sinh viên lớp mình."""
    mine = next(s for s in app.student_data_service.get_all_students() if s.academic_class)
    monkeypatch.setattr(app.training_office_service, "assignments",
                        lambda: [{"advisor_username": "CV_TEST", "academic_class": mine.academic_class}])
    monkeypatch.setattr(app.student_data_service, "update_student", lambda *a, **k: pytest.fail("không được ghi hồ sơ"))
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["role"], sess["username"] = "advisor", "CV_TEST"
    assert client.put(f"/api/students/{mine.student_id}", json={"name": "X"}).status_code == 403
    for url in (f"/advisor/student-editor?id={mine.student_id}", f"/students/{mine.student_id}/edit"):
        resp = client.get(url)
        assert resp.status_code == 302 and resp.headers["Location"].endswith(f"/advisor/profile?id={mine.student_id}")
    assert "Cập nhật hồ sơ" not in client.get("/advisor/profile").get_data(as_text=True)


def test_advisor_plan_page_shares_student_workspace(monkeypatch):
    """Trang sinh kế hoạch của cố vấn dùng chung khu vực với sinh viên và chỉ mở cho sinh viên lớp mình."""
    students = [s for s in app.student_data_service.get_all_students() if s.academic_class]
    mine = students[0]
    other = next((s for s in students if s.academic_class != mine.academic_class), None)
    monkeypatch.setattr(app.training_office_service, "assignments",
                        lambda: [{"advisor_username": "CV_TEST", "academic_class": mine.academic_class}])
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["role"], sess["username"] = "advisor", "CV_TEST"
    page = client.get(f"/advisor/scenarios?id={mine.student_id}").get_data(as_text=True)
    assert f'data-student-id="{mine.student_id}"' in page and 'data-viewer="advisor"' in page
    assert 'id="btnGeneratePlan"' in page and "js/student/plan.js" in page
    empty = client.get("/advisor/scenarios").get_data(as_text=True)
    assert "Chờ chọn sinh viên" in empty and 'id="btnGeneratePlan"' not in empty
    # Trang chốt kế hoạch chỉ đi từ trang Sinh kế hoạch, không có lối vào ở trang chủ.
    assert client.get("/advisor/consultation").location.endswith("/advisor/scenarios")
    assert 'id="consultationPlanBody"' in client.get(f"/advisor/consultation?id={mine.student_id}").get_data(as_text=True)
    assert "/advisor/consultation" not in client.get("/advisor").get_data(as_text=True)
    if other:
        assert client.get(f"/advisor/scenarios?id={other.student_id}").status_code == 302


def test_every_page_has_breadcrumb_and_banner():
    """Mọi trang trừ trang chủ đều có breadcrumb; trang chức năng có thêm banner đầu trang."""
    program = app.training_office_service.list_programs()[0]["program_id"]
    pages = {
        "student": ["/student", "/student/profile", "/student/history", "/student/plan", "/student/program", "/account", "/students"],
        "advisor": ["/advisor", "/advisor/students", "/advisor/at-risk", "/advisor/profile", "/advisor/student-editor",
                    "/advisor/scenarios", "/advisor/programs", "/advisor/reports"],
        "training_office": ["/training-office", *(f"/training-office/{w}" for w in
                            ("relations", "programs", "students", "classes", "assignments")),
                            f"/training-office/programs/{program}", f"/training-office/programs/{program}/view"],
        "admin": ["/admin", *(f"/admin/{s}" for s in ("students", "advisors", "training-office", "classes"))],
    }
    for role, paths in pages.items():
        client = app.test_client()
        with client.session_transaction() as sess:
            sess["role"], sess["username"] = role, "TEST"
        for path in paths:
            response = client.get(path)
            html = response.get_data(as_text=True)
            assert response.status_code == 200, path
            is_home = path in {"/student", "/advisor", "/training-office", "/admin"}
            assert html.count('aria-label="Breadcrumb"') == (0 if is_home else 1), path
            if path not in {"/student", "/advisor", "/training-office", "/admin"}:  # các trang chủ này đã có ảnh băng rôn
                assert 'class="page-hero' in html or 'class="agent-hero' in html, path


def test_home_urls_do_not_expose_dashboard():
    """Trang chủ dùng /student và /advisor; đường dẫn cũ chuyển hướng sang đường dẫn mới."""
    for role, home in (("student", "/student"), ("advisor", "/advisor")):
        client = app.test_client()
        with client.session_transaction() as sess:
            sess["role"], sess["username"] = role, "TEST"
        assert client.get("/").headers["Location"].endswith(home)
        assert client.get(f"{home}/dashboard").headers["Location"].endswith(home)
        assert client.get(home).status_code == 200


@pytest.mark.parametrize("role, parent", [("training_office", "Tra cứu sinh viên"), ("admin", "Xếp lớp sinh viên")])
def test_grades_open_on_their_own_printable_page(role, parent):
    client = _role_client(role)
    student = app.student_data_service.get_all_students()[0]
    response = client.get(f"/training-office/students/{student.student_id}")
    html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert f'data-student-id="{student.student_id}"' in html and 'id="printTranscriptBtn"' in html
    assert parent in html and "Bảng điểm sinh viên" in html
    assert client.get("/training-office/students/NOPE999").status_code == 404
    for other in ("student", "advisor"):      # sinh viên, cố vấn xem điểm ở trang riêng của mình
        assert _role_client(other).get(f"/training-office/students/{student.student_id}").status_code == 302


def _embedded_program(html):
    import json
    import re
    match = re.search(r'<script type="application/json" data-pv-data>(.*?)</script>', html, re.S)
    return json.loads(match.group(1)) if match else None


def test_student_sees_only_own_program():
    service = app.training_office_service
    student = next(s for s in app.student_data_service.get_all_students()
                   if service.student_program_id(s.student_id, s.academic_class))
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["role"], sess["username"] = "student", student.student_id
    html = client.get("/student/program").get_data(as_text=True)
    detail = _embedded_program(html)
    assert detail["program_id"] == service.student_program_id(student.student_id, student.academic_class)
    assert not {"classes", "classes_count", "students_count"} & set(detail)
    assert "data-pce-save" not in html and "data-pc-add" not in html
    assert 'href="/student/program"' in client.get("/student").get_data(as_text=True)
    assert client.get("/advisor/programs").status_code == 302
    assert client.get(f"/api/training-office/programs/{detail['program_id']}").status_code == 403
    # Không có CTĐT thì báo rõ, không lấy CTĐT khác thay thế.
    with client.session_transaction() as sess:
        sess["username"] = "KHONG_TON_TAI"
    html = client.get("/student/program").get_data(as_text=True)
    assert _embedded_program(html) is None and "chưa được gán chương trình đào tạo" in html


def test_advisor_sees_all_programs_own_classes_first(monkeypatch):
    service = app.training_office_service
    ids = [p["program_id"] for p in service.list_programs()]
    own = ids[-1]
    monkeypatch.setattr(service, "class_program",
                        lambda c: {"program_id": own, "name": own} if c == "LOP_A" else None)
    assigned = ["LOP_A", "LOP_CHUA_GAN"]
    monkeypatch.setattr(service, "assignments",
                        lambda: [{"advisor_username": "CV_TEST", "academic_class": c} for c in assigned])
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["role"], sess["username"] = "advisor", "CV_TEST"
    html = client.get("/advisor/programs").get_data(as_text=True)
    assert _embedded_program(html)["program_id"] == own  # CTĐT của lớp phụ trách mở sẵn
    assert html.count('class="pv-tab"') == len(ids) and "LOP_CHUA_GAN" in html
    for program_id in ids:
        detail = _embedded_program(client.get(f"/advisor/programs?id={program_id}").get_data(as_text=True))
        assert detail["program_id"] == program_id and "students_count" not in detail
    assert client.get("/advisor/programs?id=KHONG_CO").status_code == 302
    assert client.get(f"/api/training-office/programs/{own}").status_code == 403  # vẫn chỉ xem
    assert 'href="/advisor/programs"' in client.get("/advisor").get_data(as_text=True)
    # Chưa được phân công lớp nào vẫn xem được mọi CTĐT.
    monkeypatch.setattr(service, "assignments", lambda: [])
    assert client.get("/advisor/programs").get_data(as_text=True).count('class="pv-tab"') == len(ids)


def test_student_cannot_pick_another_program():
    """Sinh viên chỉ xem CTĐT của lớp mình, tham số ?id= không có tác dụng."""
    service = app.training_office_service
    student = next(s for s in app.student_data_service.get_all_students() if service.class_program(s.academic_class))
    own = service.class_program(student.academic_class)["program_id"]
    other = next(p["program_id"] for p in service.list_programs() if p["program_id"] != own)
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["role"], sess["username"] = "student", student.student_id
    html = client.get(f"/student/program?id={other}").get_data(as_text=True)
    assert _embedded_program(html)["program_id"] == own and other not in html
