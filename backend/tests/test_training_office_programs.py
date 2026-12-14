import re
import pytest
from rdflib import Graph, Literal, Namespace, RDF
from backend.app.services.training_office_service import TrainingOfficeService

BASE = Namespace("http://www.semanticweb.org/henrydao/ontologies/2025/7/TrainingProgramOntology#")

def _service_with_program(tmp_path):
    ontology = tmp_path / "ontology.rdf"
    graph = Graph()
    
    # Program
    prog = BASE["IT_TrainingProgram"]
    graph.add((prog, RDF.type, BASE.TrainingProgram))
    graph.add((prog, BASE.programCode, Literal("IT_TrainingProgram")))
    graph.add((prog, BASE.programName, Literal("Chương trình đào tạo CNTT")))
    graph.add((prog, BASE.isArchived, Literal(False)))
    
    # Semesters & Courses
    sem1 = BASE["Semester1"]
    graph.add((sem1, RDF.type, BASE.Semester))
    
    c1 = BASE["INT101"]
    graph.add((c1, RDF.type, BASE.Course))
    graph.add((c1, RDF.type, BASE.CoreCourse))
    graph.add((c1, BASE.courseCode, Literal("INT101")))
    graph.add((c1, BASE.courseName, Literal("Lập trình cơ sở")))
    graph.add((c1, BASE.credit, Literal(3.0)))
    graph.add((c1, BASE.recommendedInSemester, sem1))
    
    # Enrolled class
    cls = BASE["Class_65_CNTT_1"]
    graph.add((cls, BASE.followsTrainingProgram, prog))

    graph.serialize(ontology, format="xml")
    return TrainingOfficeService(ontology, tmp_path / "data", tmp_path / "artifacts")

def test_list_and_detail_programs(tmp_path):
    srv = _service_with_program(tmp_path)
    progs = srv.list_programs()
    assert len(progs) == 1
    p = progs[0]
    assert p["program_id"] == "IT_TrainingProgram"
    assert p["classes_count"] == 1
    assert p["archived"] is False
    
    detail = srv.program_detail("IT_TrainingProgram")
    assert detail["program_id"] == "IT_TrainingProgram"
    assert detail["total_courses"] >= 1
    assert len(detail["semesters"]) == 8
    assert len(detail["classes"]) == 1

def test_program_archive_and_restore(tmp_path):
    srv = _service_with_program(tmp_path)
    # Archive
    srv.archive_program("test.admin", "IT_TrainingProgram")
    progs = srv.list_programs()
    assert progs[0]["archived"] is True
    
    # Restore
    srv.restore_program("test.admin", "IT_TrainingProgram")
    progs = srv.list_programs()
    assert progs[0]["archived"] is False

def _service_with_catalog(tmp_path):
    ontology = tmp_path / "ontology.rdf"
    graph = Graph()
    catalog = (("INT101", 3, BASE.CoreCourse), ("MAT101", 4, BASE.FoundationCourse),
               ("ELE201", 2, BASE.ElectiveCourse), ("PHY101", 3, BASE.FoundationCourse),
               ("SPEC1", 3, BASE.CoreCourse), ("SPEC2", 3, BASE.ElectiveCourse), ("SPEC3", 3, BASE.ElectiveCourse),
               ("HTTT1", 4, BASE.CoreCourse), ("GDTC1", 0, BASE.PhysicalEducationCourse),
               ("GDTC2", 0, BASE.PhysicalEducationCourse), ("GDTC3", 0, BASE.PhysicalEducationCourse),
               ("QP1", 3, BASE.Course))
    for code, credits, kind in catalog:
        node = BASE[code]
        graph.add((node, RDF.type, BASE.Course)); graph.add((node, RDF.type, kind))
        graph.add((node, BASE.courseCode, Literal(code))); graph.add((node, BASE.courseName, Literal(code)))
        graph.add((node, BASE.credit, Literal(credits)))
    for spec, name in (("CNPM", "Công nghệ phần mềm"), ("HTTT", "Hệ Thống Thông Tin")):
        graph.add((BASE[spec], RDF.type, BASE.Specialization)); graph.add((BASE[spec], BASE.specializationName, Literal(name)))
    graph.add((BASE.CNTT, RDF.type, BASE.Major)); graph.add((BASE.CNTT, BASE.majorName, Literal("Công nghệ thông tin")))
    graph.add((BASE.CNTT, BASE.hasSpecialization, BASE.CNPM)); graph.add((BASE.CNTT, BASE.hasSpecialization, BASE.HTTT))
    graph.add((BASE.KHMT, RDF.type, BASE.Major)); graph.add((BASE.KHMT, BASE.majorName, Literal("Khoa học máy tính")))
    graph.add((BASE.TTNT, RDF.type, BASE.Specialization)); graph.add((BASE.TTNT, BASE.specializationName, Literal("Trí tuệ nhân tạo")))
    graph.add((BASE.KHMT, BASE.hasSpecialization, BASE.TTNT))
    graph.add((BASE.Unit_KhoaCNTT, RDF.type, BASE.Unit)); graph.add((BASE.Unit_KhoaCNTT, BASE.unitName, Literal("Khoa Công nghệ thông tin")))
    graph.add((BASE.Unit_KhoaCNTT, BASE.unitType, Literal("Faculty")))
    graph.add((BASE.Unit_TrungTamTDTT, RDF.type, BASE.Unit)); graph.add((BASE.Unit_TrungTamTDTT, BASE.unitType, Literal("Center")))
    graph.add((BASE.Unit_BoMonCNPM, RDF.type, BASE.Unit)); graph.add((BASE.Unit_BoMonCNPM, BASE.isPartOfUnit, BASE.Unit_KhoaCNTT))
    graph.serialize(ontology, format="xml")
    return TrainingOfficeService(ontology, tmp_path / "data", tmp_path / "artifacts"), ontology


def _create(srv, program_id, name, courses=None, sections=None):
    """Luồng mới: tạo CTĐT trống, sau đó Phòng Đào tạo thêm học phần."""
    srv.create_program("office", program_id, name, INFO)
    return {"curriculum": srv.set_program_courses("office", program_id, courses or [], sections)}


COURSES = [
    {"course_code": "INT101", "semester": 1, "block": "II.2"},
    {"course_code": "MAT101", "semester": 1, "block": "II.1"},
    {"course_code": "ELE201", "semester": 2, "block": "II.1"},                    # ElectiveCourse -> mặc định tự chọn
    {"course_code": "PHY101", "semester": 3, "block": "II.1", "kind": "elective"},
    {"course_code": "SPEC1", "semester": 5, "block": "II.2", "specialization": "CNPM"},
    {"course_code": "SPEC2", "semester": 5, "block": "II.2", "specialization": "CNPM"},
    {"course_code": "SPEC3", "semester": 6, "block": "II.2", "specialization": "CNPM"},
    {"course_code": "HTTT1", "semester": 5, "block": "II.2", "specialization": "HTTT", "kind": "required"},
    {"course_code": "QP1", "semester": 1, "block": "I.4", "kind": "required"},
    {"course_code": "GDTC1", "semester": 1, "block": "I.4", "kind": "elective"},
    {"course_code": "GDTC2", "semester": 2, "block": "I.4", "kind": "elective"},
    {"course_code": "GDTC3", "semester": 2, "block": "I.4", "kind": "elective"},
]
SECTIONS = [
    {"block": "II.1", "elective_required": 3},
    {"block": "II.2", "specialization": "CNPM", "elective_required": 3},
    {"block": "I.4", "elective_required": 2},                                          # mặc định theo số học phần
]


def test_program_structure_by_knowledge_block_and_totals(tmp_path):
    srv, ontology = _service_with_catalog(tmp_path)
    summary = _create(srv, "KHMT_2026", "Khoa học máy tính 2026", COURSES, SECTIONS)["curriculum"]
    by_id = {s["section_id"]: s for s in summary["sections"]}
    assert set(by_id) == {"I_4", "II_1", "II_2", "II_2_CNPM", "II_2_HTTT"}
    assert (by_id["II_1"]["required_credits"], by_id["II_1"]["elective_required"], by_id["II_1"]["elective_option_credits"]) == (4, 3, 5)
    assert by_id["I_4"]["elective_unit"] == "courses" and by_id["I_4"]["counts_toward_total"] is False
    assert by_id["II_2_CNPM"]["start_semester"] == 5
    # Chung: II.1 (4 + X3) + II.2 (3) = 10; CNPM: 3 + X3 = 6; HTTT: 4. I.4 không cộng.
    assert summary["common_credits"] == 10
    assert summary["totals_by_specialization"]["CNPM"]["total_credits"] == 16
    assert summary["totals_by_specialization"]["HTTT"]["total_credits"] == 14
    assert summary["total_credits"] == 16

    saved = Graph(); saved.parse(ontology, format="xml")
    program = BASE["TrainingProgram_KHMT_2026"]
    assert int(saved.value(program, BASE.totalCredits)) == 16
    section = BASE["CurriculumSection_KHMT_2026_II_2_CNPM"]
    assert (program, BASE.hasCurriculumSection, section) in saved
    assert str(saved.value(section, BASE.knowledgeBlock)) == "II.2"
    assert (section, BASE.forSpecialization, BASE.CNPM) in saved
    assert int(saved.value(section, BASE.electiveRequirement)) == 3
    assert {(section, BASE.hasElectiveCourse, BASE.SPEC2), (section, BASE.hasRequiredCourse, BASE.SPEC1)} <= set(saved)
    gdtc = BASE["CurriculumSection_KHMT_2026_I_4"]
    assert str(saved.value(gdtc, BASE.electiveRequirementUnit)) == "courses"
    sem1 = BASE["ProgramSemester_KHMT_2026_1"]
    assert int(saved.value(sem1, BASE.requiredCredits)) == 7  # INT101 + MAT101; QP1 (I.4) không tính

    detail = srv.program_detail("KHMT_2026")
    assert detail["has_own_curriculum"] is True and detail["total_courses"] == 12 and detail["total_credits"] == 16
    tree = {b["block"]: b for part in detail["knowledge_blocks"] for b in part["blocks"]}
    assert [s["section_id"] for s in tree["II.2"]["sections"]] == ["II_2", "II_2_CNPM", "II_2_HTTT"]
    assert tree["I.1"]["sections"] == []
    assert next(c for c in detail["semesters"][4]["courses"] if c["code"] == "SPEC1")["specialization"] == "CNPM"
    assert srv.list_programs()[0]["total_credits"] == 16


def test_same_course_can_be_required_in_one_program_and_elective_in_another(tmp_path):
    srv, _ = _service_with_catalog(tmp_path)
    _create(srv, "P1", "Một", [{"course_code": "INT101", "semester": 1, "block": "II.2", "kind": "required"}])
    _create(srv, "P2", "Hai", [{"course_code": "INT101", "semester": 5, "block": "II.2", "kind": "elective"}],
            [{"block": "II.2", "elective_required": 3}])
    assert srv.program_detail("P1")["semesters"][0]["courses"][0]["kind"] == "required"
    assert srv.program_detail("P2")["semesters"][4]["courses"][0]["kind"] == "elective"


def test_course_appears_once_per_program_but_in_many_programs(tmp_path):
    srv, _ = _service_with_catalog(tmp_path)
    duplicated = COURSES + [{"course_code": "int101", "semester": 3, "block": "II.1"}]
    with pytest.raises(ValueError, match="DUPLICATE_PROGRAM_COURSE:INT101"):
        _create(srv, "P1", "Một", duplicated, SECTIONS)
    assert srv.program_detail("P1")["total_courses"] == 0  # lỗi không để lại khung dở dang
    srv.delete_program("office", "P1")

    _create(srv, "P1", "Một", [{"course_code": "INT101", "semester": 1, "block": "II.2"}])
    _create(srv, "P2", "Hai", [{"course_code": "INT101", "semester": 5, "block": "II.2"}])
    assert srv.program_detail("P1")["semesters"][0]["courses"][0]["code"] == "INT101"
    assert srv.program_detail("P2")["semesters"][4]["courses"][0]["code"] == "INT101"


def test_set_program_courses_replaces_curriculum_and_recomputes(tmp_path):
    srv, _ = _service_with_catalog(tmp_path)
    _create(srv, "P1", "Một", COURSES, SECTIONS)
    summary = srv.set_program_courses("office", "P1", [{"course_code": "MAT101", "semester": 3, "block": "II.1"}])
    assert summary["total_credits"] == 4 and summary["course_count"] == 1 and len(summary["sections"]) == 1
    detail = srv.program_detail("P1")
    assert detail["total_courses"] == 1 and len(detail["sections"]) == 1
    assert [s["total_credits"] for s in detail["semesters"][:3]] == [0, 0, 4]


@pytest.mark.parametrize("courses, sections, error", [
    ([{"course_code": "NOPE", "semester": 1, "block": "I.1"}], None, "COURSE_NOT_FOUND_OR_AMBIGUOUS:NOPE"),
    ([{"course_code": "INT101", "semester": 0, "block": "I.1"}], None, "INVALID_SEMESTER:INT101"),
    ([{"course_code": "INT101", "semester": "1.5", "block": "I.1"}], None, "INVALID_SEMESTER:INT101"),
    ([{"course_code": "INT101", "semester": 1}], None, "INVALID_BLOCK:INT101"),
    ([{"course_code": "INT101", "semester": 1, "block": "III.1"}], None, "INVALID_BLOCK:INT101"),
    ([{"course_code": "INT101", "semester": 1, "block": "II.1", "specialization": "CNPM"}], None, "SPECIALIZATION_ONLY_IN_II2:INT101"),
    ([{"course_code": "INT101", "semester": 1, "block": "II.2", "specialization": "XYZ"}], None, "SPECIALIZATION_NOT_FOUND:XYZ"),
    ([{"course_code": "INT101", "semester": 1, "block": "I.1", "kind": "optional"}], None, "INVALID_COURSE_KIND:INT101"),
    ([{"course_code": "ELE201", "semester": 1, "block": "II.1"}], None, "ELECTIVE_REQUIREMENT_MISSING:II_1"),
    ([{"course_code": "INT101", "semester": 1, "block": "II.1"}], [{"block": "II.1", "elective_required": 3}],
     "ELECTIVE_REQUIREMENT_WITHOUT_COURSES:II_1"),
    ([{"course_code": "ELE201", "semester": 1, "block": "II.1"}], [{"block": "II.1", "elective_required": 3}],
     "ELECTIVE_REQUIREMENT_EXCEEDS_OPTIONS:II_1"),
    ([{"course_code": "GDTC1", "semester": 1, "block": "I.4", "kind": "elective"}], [{"block": "I.4", "elective_required": 2}],
     "ELECTIVE_REQUIREMENT_EXCEEDS_OPTIONS:I_4"),
    ([{"course_code": "GDTC1", "semester": 1, "block": "I.4", "kind": "elective"}], [{"block": "I.4", "elective_required": 0.5}],
     "INVALID_ELECTIVE_REQUIREMENT:I_4"),
    ([{"course_code": "ELE201", "semester": 1, "block": "II.1"}], [{"block": "II.1", "elective_required": 2, "elective_unit": "x"}],
     "INVALID_ELECTIVE_UNIT:II_1"),
    ([], [{"block": "II.1", "elective_required": 2}, {"block": "II.1", "elective_required": 2}], "DUPLICATE_SECTION:II_1"),
])
def test_invalid_program_courses_are_rejected(tmp_path, courses, sections, error):
    srv, _ = _service_with_catalog(tmp_path)
    srv.create_program("office", "P1", "Một")
    with pytest.raises(ValueError, match=error):
        srv.set_program_courses("office", "P1", courses, sections)


def test_program_course_routes_compute_totals(tmp_path, monkeypatch):
    from backend.app.app import app
    srv, _ = _service_with_catalog(tmp_path)
    monkeypatch.setattr(app, "training_office_service", srv)
    monkeypatch.setattr(app, "reload_ontology_services", lambda **kwargs: None)
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["role"], sess["username"] = "training_office", "office"

    missing = client.post("/api/training-office/programs", json={"program_id": "P1", "name": "Một"})
    assert missing.status_code == 400 and missing.get_json()["error"] == "PROGRAM_INFO_REQUIRED:unit_id"
    created = client.post("/api/training-office/programs", json={"program_id": "P1", "name": "Một", "info": INFO})
    assert created.status_code == 201
    assert created.get_json()["data"]["curriculum"]["course_count"] == 0  # CTĐT mới hoàn toàn trống
    filled = client.put("/api/training-office/programs/P1/courses", json={"courses": COURSES, "sections": SECTIONS})
    assert filled.status_code == 200 and filled.get_json()["data"]["total_credits"] == 16

    dup = client.put("/api/training-office/programs/P1/courses",
                     json={"courses": [{"course_code": "INT101", "semester": 1, "block": "I.1"},
                                       {"course_code": "INT101", "semester": 2, "block": "I.1"}]})
    assert dup.status_code == 400 and dup.get_json()["error"] == "DUPLICATE_PROGRAM_COURSE:INT101"
    assert client.put("/api/training-office/programs/NOPE/courses", json={"courses": []}).status_code == 404


def test_program_view_page_is_read_only(tmp_path, monkeypatch):
    from backend.app.app import app
    srv, _ = _service_with_catalog(tmp_path)
    srv.create_program("office", "P1", "Một")
    monkeypatch.setattr(app, "training_office_service", srv)
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["role"], sess["username"] = "training_office", "office"
    view = client.get("/training-office/programs/P1/view")
    html = view.get_data(as_text=True)
    assert view.status_code == 200 and "data-program-view-page" in html
    assert "data-pce-save" not in html and "data-pc-add" not in html
    assert "data-pce-save" in client.get("/training-office/programs/P1").get_data(as_text=True)
    assert client.get("/training-office/programs/NOPE/view").status_code == 404
    with client.session_transaction() as sess:
        sess["role"] = "student"
    assert client.get("/training-office/programs/P1/view").status_code == 302


def test_new_program_is_empty(tmp_path):
    srv, _ = _service_with_catalog(tmp_path)
    srv.create_program("office", "P1", "Một")
    detail = srv.program_detail("P1")
    assert detail["has_own_curriculum"] is True
    assert (detail["total_courses"], detail["total_credits"], detail["sections"]) == (0, 0, [])
    assert [b["block"] for part in detail["knowledge_blocks"] for b in part["blocks"]] == \
        ["I.1", "I.2", "I.3", "I.4", "II.1", "II.2", "II.3"]
    assert srv.list_programs()[0]["course_count"] == 0


def test_delete_program_removes_its_curriculum_but_not_shared_ones(tmp_path):
    srv, ontology = _service_with_catalog(tmp_path)
    _create(srv, "P1", "Một", COURSES, SECTIONS)
    graph = srv._graph()
    legacy = BASE["TrainingProgram_OLD"]  # CTĐT cũ dùng chung khung với CTĐT khác
    for prog in (legacy, BASE["TrainingProgram_OTHER"]):
        graph.add((prog, RDF.type, BASE.TrainingProgram)); graph.add((prog, BASE.hasCurriculum, BASE.Curriculum_IT))
    graph.add((legacy, BASE.programCode, Literal("OLD")))

    record = srv.delete_program("office", "P1")
    assert record["removed_curricula"] == ["Curriculum_P1"]
    assert srv.delete_program("office", "OLD")["removed_curricula"] == []
    saved = Graph(); saved.parse(ontology, format="xml")
    leftovers = [s for s in saved.subjects() if re.search(r"(^|_)P1(_|$)", str(s).split("#")[-1])]
    assert leftovers == []  # CTĐT, khung, học kỳ, các phần khối kiến thức đều đã xóa
    assert (BASE["TrainingProgram_OTHER"], BASE.hasCurriculum, BASE.Curriculum_IT) in saved
    assert (BASE.INT101, BASE.courseCode, Literal("INT101")) in saved  # học phần trong danh mục vẫn còn
    with pytest.raises(ValueError, match="PROGRAM_NOT_FOUND"):
        srv.program_detail("P1")


def test_delete_program_refused_while_classes_follow_it(tmp_path):
    srv, _ = _service_with_catalog(tmp_path)
    srv.create_program("office", "P1", "Một")
    srv._graph().add((BASE.Class_70_T_1, BASE.followsTrainingProgram, BASE["TrainingProgram_P1"]))
    with pytest.raises(ValueError, match="PROGRAM_IN_USE:1"):
        srv.delete_program("office", "P1")


def test_delete_program_route(tmp_path, monkeypatch):
    from backend.app.app import app
    srv, _ = _service_with_catalog(tmp_path)
    monkeypatch.setattr(app, "training_office_service", srv)
    monkeypatch.setattr(app, "reload_ontology_services", lambda **kwargs: None)
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["role"], sess["username"] = "student", "sv"
    assert client.delete("/api/training-office/programs/P1/permanent").status_code == 403
    with client.session_transaction() as sess:
        sess["role"], sess["username"] = "training_office", "office"
    srv.create_program("office", "P1", "Một")
    assert client.delete("/api/training-office/programs/P1/permanent").status_code == 200
    assert client.delete("/api/training-office/programs/P1/permanent").status_code == 404


if __name__ == "__main__":
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as td:
        test_list_and_detail_programs(Path(td))
        test_program_archive_and_restore(Path(td))
    print("All program tests passed successfully!")


def test_program_editor_page_is_a_separate_page(monkeypatch):
    from backend.app.app import app
    program = {"program_id": "KHMT_2026", "name": "Khoa học máy tính 2026", "archived": False,
               "classes_count": 0, "students_count": 0}
    monkeypatch.setattr(app.training_office_service, "list_programs", lambda: [program])

    def client_as(role):
        client = app.test_client()
        with client.session_transaction() as sess:
            sess["role"], sess["username"] = role, "TEST"
        return client

    page = client_as("training_office").get("/training-office/programs/khmt_2026")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert 'data-program-editor-page data-program-id="KHMT_2026"' in html
    assert "data-pc-structure" in html and "program-editor-page.js" in html
    assert client_as("admin").get("/training-office/programs/KHMT_2026").status_code == 200
    assert client_as("training_office").get("/training-office/programs/NOPE").status_code == 404
    assert client_as("student").get("/training-office/programs/KHMT_2026").status_code == 302


def _with_catalog_prereq(srv, ontology):
    """Danh mục chung: SPEC2 cần INT101 (tiên quyết) và song hành với SPEC3."""
    graph = srv._graph()
    graph.add((BASE.SPEC2, BASE.hasPrerequisiteCourse, BASE.INT101))
    graph.add((BASE.SPEC2, BASE.corequisiteWith, BASE.SPEC3))
    return graph


def test_prerequisites_are_per_program_and_override_the_catalog(tmp_path):
    srv, ontology = _service_with_catalog(tmp_path)
    _with_catalog_prereq(srv, ontology)
    # CTĐT A: SPEC2 bắt buộc, dùng tiên quyết chung. CTĐT B: SPEC2 tự chọn, không có tiên quyết, song hành riêng.
    _create(srv, "A_2026", "A", [{"course_code": "INT101", "semester": 1, "block": "II.2"},
                                 {"course_code": "SPEC2", "semester": 3, "block": "II.2", "kind": "required"}])
    _create(srv, "B_2026", "B", [
        {"course_code": "SPEC2", "semester": 3, "block": "II.2", "kind": "elective", "prerequisite_mode": "none",
         "corequisite_mode": "custom", "corequisites": ["MAT101"]},
        {"course_code": "MAT101", "semester": 3, "block": "II.1"}],
        [{"block": "II.2", "elective_required": 3}])

    a = {c["code"]: c for s in srv.program_detail("A_2026")["semesters"] for c in s["courses"]}["SPEC2"]
    b = {c["code"]: c for s in srv.program_detail("B_2026")["semesters"] for c in s["courses"]}["SPEC2"]
    assert (a["kind"], a["prerequisite_mode"], a["prerequisites"], a["corequisites"]) == ("required", "catalog", ["INT101"], ["SPEC3"])
    assert (b["kind"], b["prerequisite_mode"], b["prerequisites"]) == ("elective", "none", [])
    assert (b["corequisite_mode"], b["corequisites"], b["catalog_prerequisites"]) == ("custom", ["MAT101"], ["INT101"])

    graph = Graph().parse(ontology)
    rule = BASE.ProgramCourse_B_2026_SPEC2
    assert (BASE.TrainingProgram_B_2026, BASE.hasProgramCourse, rule) in graph
    assert (rule, BASE.ofCourse, BASE.SPEC2) in graph and (rule, BASE.prerequisiteMode, Literal("none")) in graph
    assert (rule, BASE.programCorequisite, BASE.MAT101) in graph
    assert (BASE.SPEC2, BASE.hasPrerequisiteCourse, BASE.INT101) in graph       # danh mục chung không đổi
    assert not list(graph.objects(BASE.TrainingProgram_A_2026, BASE.hasProgramCourse))  # không ghi đè thì không có nút

    # Quay về "theo danh mục" thì nút ghi đè bị gỡ.
    srv.set_program_courses("office", "B_2026", [{"course_code": "SPEC2", "semester": 3, "block": "II.2", "kind": "required"}])
    assert not list(Graph().parse(ontology).subjects(RDF.type, BASE.ProgramCourse))


@pytest.mark.parametrize("override, error", [
    ({"prerequisite_mode": "custom", "prerequisites": ["NOPE"]}, "PREREQUISITE_NOT_FOUND:INT101,NOPE"),
    ({"prerequisite_mode": "custom", "prerequisites": ["INT101"]}, "PREREQUISITE_SELF:INT101"),
    ({"prerequisite_mode": "custom", "prerequisites": ["SPEC2"]}, "PREREQUISITE_CYCLE:INT101"),   # SPEC2 cần INT101
    ({"prerequisite_mode": "maybe"}, "INVALID_PREREQUISITE_MODE:INT101"),
    ({"corequisite_mode": "custom", "corequisites": ["INT101"]}, "COREQUISITE_SELF:INT101"),
    ({"prerequisite_mode": "custom", "prerequisites": ["MAT101"], "corequisite_mode": "custom", "corequisites": ["MAT101"]},
     "PREREQUISITE_COREQUISITE_CONFLICT:INT101,MAT101"),
])
def test_program_prerequisite_override_is_validated(tmp_path, override, error):
    srv, ontology = _service_with_catalog(tmp_path)
    _with_catalog_prereq(srv, ontology)
    srv.create_program("office", "A_2026", "A")
    before = ontology.read_bytes()
    with pytest.raises(ValueError, match=re.escape(error)):
        srv.set_program_courses("office", "A_2026", [{"course_code": "INT101", "semester": 1, "block": "II.2", **override}])
    assert ontology.read_bytes() == before


def test_custom_prerequisite_list_and_delete_program_removes_rules(tmp_path):
    srv, ontology = _service_with_catalog(tmp_path)
    _create(srv, "A_2026", "A", [{"course_code": "INT101", "semester": 2, "block": "II.2", "prerequisite_mode": "custom",
                                  "prerequisites": "MAT101, PHY101"},
                                 {"course_code": "QP1", "semester": 1, "block": "I.4", "prerequisite_mode": "custom", "prerequisites": []}])
    detail = {c["code"]: c for s in srv.program_detail("A_2026")["semesters"] for c in s["courses"]}
    assert detail["INT101"]["prerequisites"] == ["MAT101", "PHY101"]
    assert detail["QP1"]["prerequisite_mode"] == "none"                     # danh sách riêng rỗng = không có tiên quyết
    with pytest.raises(ValueError, match="COURSE_IN_USE:INT101"):            # đang là tiên quyết riêng của CTĐT A
        srv.archive_course("office", "MAT101")
    srv.delete_program("office", "A_2026")
    graph = Graph().parse(ontology)
    assert not list(graph.subjects(RDF.type, BASE.ProgramCourse)) and not list(graph.subjects(BASE.ofCourse, None))


# Mục I "Thông tin chung về chương trình" của văn bản CTĐT.
INFO = {"unit_id": "KhoaCNTT", "major_id": "CNTT", "major_code": "7480201",
        "name_en": "Special Information Technology Programme", "level": "Đại học", "study_mode": "Chính quy",
        "duration_years": "4", "language": "Tiếng Việt", "degree_name": "Cử nhân Công nghệ thông tin",
        "degree_name_en": "Bachelor of Information Technology", "last_updated": "05/2026",
        "specializations": ["CNPM", "HTTT"]}


def test_program_general_information_is_stored_in_ontology(tmp_path):
    srv, ontology = _service_with_catalog(tmp_path)
    srv.create_program("office", "CNTT_DB_2026", "Công nghệ thông tin đặc biệt", INFO)
    info = srv.program_detail("CNTT_DB_2026")["info"]
    assert (info["unit"]["name"], info["major_name"], info["major_code"]) == ("Khoa Công nghệ thông tin", "Công nghệ thông tin", "7480201")
    assert (info["level"], info["level_en"], info["study_mode_en"], info["language_en"]) == \
        ("Đại học", "Undergraduate", "Full time", "Vietnamese")
    assert (info["duration_years"], info["semester_limit"], info["last_updated"]) == (4, 8, "2026-05")
    assert info["degree_name_en"] == "Bachelor of Information Technology"

    graph = Graph().parse(ontology)
    node = BASE.TrainingProgram_CNTT_DB_2026
    assert (node, BASE.managedByUnit, BASE.Unit_KhoaCNTT) in graph and (node, BASE.forMajor, BASE.CNTT) in graph
    assert str(graph.value(node, BASE.majorCode)) == "7480201" and str(graph.value(node, BASE.lastUpdated)) == "2026-05"
    # Mã ngành đã dùng được gợi ý lại khi tạo CTĐT khác cùng ngành.
    assert next(m for m in srv.program_form_options()["majors"] if m["id"] == "CNTT")["code"] == "7480201"


@pytest.mark.parametrize("field, value, error", [
    ("unit_id", "", "PROGRAM_INFO_REQUIRED:unit_id"),
    ("unit_id", "KhoaKhac", "INVALID_PROGRAM_INFO:unit_id"),
    ("major_id", "XYZ", "INVALID_PROGRAM_INFO:major_id"),
    ("major_code", "74802", "INVALID_PROGRAM_INFO:major_code"),
    ("level", "Phổ thông", "INVALID_PROGRAM_INFO:level"),
    ("level", "Cao đẳng", "INVALID_PROGRAM_INFO:level"),          # chỉ Đại học / Sau đại học
    ("study_mode", "Từ xa", "INVALID_PROGRAM_INFO:study_mode"),   # chỉ Chính quy / Vừa làm vừa học
    ("unit_id", "BoMonCNPM", "INVALID_PROGRAM_INFO:unit_id"),     # bộ môn: không phải cấp khoa/trường
    ("unit_id", "TrungTamTDTT", "INVALID_PROGRAM_INFO:unit_id"),  # trung tâm: không quản lý CTĐT
    ("duration_years", "4.3", "INVALID_PROGRAM_INFO:duration_years"),
    ("duration_years", "7", "INVALID_PROGRAM_INFO:duration_years"),
    ("language", "Tiếng Pháp", "INVALID_PROGRAM_INFO:language"),
    ("degree_name", " ", "PROGRAM_INFO_REQUIRED:degree_name"),
    ("last_updated", "13/2026", "INVALID_PROGRAM_INFO:last_updated"),
])
def test_invalid_program_information_is_rejected(tmp_path, field, value, error):
    srv, ontology = _service_with_catalog(tmp_path)
    with pytest.raises(ValueError, match=re.escape(error)):
        srv.create_program("office", "P1", "Một", {**INFO, field: value})
    assert not list(Graph().parse(ontology).subjects(RDF.type, BASE.TrainingProgram))


def test_training_duration_limits_recommended_semesters(tmp_path):
    srv, _ = _service_with_catalog(tmp_path)
    srv.create_program("office", "P1", "Một", {**INFO, "duration_years": "3.5"})          # 7 học kỳ
    with pytest.raises(ValueError, match="INVALID_SEMESTER:INT101"):
        srv.set_program_courses("office", "P1", [{"course_code": "INT101", "semester": 8, "block": "II.2"}])
    srv.set_program_courses("office", "P1", [{"course_code": "INT101", "semester": 7, "block": "II.2"}])
    with pytest.raises(ValueError, match="DURATION_TOO_SHORT:7"):                         # 3 năm = 6 học kỳ
        srv.update_program("office", "P1", "Một", {**INFO, "duration_years": "3"})
    srv.update_program("office", "P1", "Một (sửa)", {**INFO, "duration_years": "4", "study_mode": "Vừa làm vừa học"})
    detail = srv.program_detail("P1")
    assert (detail["name"], detail["info"]["study_mode"], detail["info"]["semester_limit"]) == ("Một (sửa)", "Vừa làm vừa học", 8)
    srv.update_program("office", "P1", "Chỉ đổi tên")                                       # không gửi info: giữ nguyên
    assert srv.program_detail("P1")["info"]["duration_years"] == 4


def test_levels_modes_and_units_are_unified(tmp_path):
    srv, _ = _service_with_catalog(tmp_path)
    options = srv.program_form_options()
    assert [o["value"] for o in options["levels"]] == ["Đại học", "Sau đại học"]
    assert [o["value"] for o in options["study_modes"]] == ["Chính quy", "Vừa làm vừa học"]
    assert [u["id"] for u in options["units"]] == ["KhoaCNTT"]                # không bộ môn, không trung tâm
    assert srv.course_form_options()["levels"] == ["Đại học", "Sau đại học"]  # cùng danh mục cho học phần


def test_zero_credit_courses_keep_their_own_credits_in_the_program(tmp_path):
    """GDTC, GDQP-AN, Nhập môn ngành: ontology ghi 0 TC, khung CTĐT dùng TC vốn có."""
    _, ontology = _service_with_catalog(tmp_path)
    graph = Graph(); graph.parse(ontology, format="xml")
    for code, kind in (("SOT301", BASE.FoundationCourse), ("QPAD011", BASE.GeneralEducationCourse), ("QPAD02", BASE.GeneralEducationCourse)):
        node = BASE[code]
        graph.add((node, RDF.type, BASE.Course)); graph.add((node, RDF.type, kind))
        graph.add((node, BASE.courseCode, Literal(code))); graph.add((node, BASE.courseName, Literal(code)))
        graph.add((node, BASE.credit, Literal(0)))
    graph.serialize(ontology, format="xml")
    srv = TrainingOfficeService(ontology, tmp_path / "data2", tmp_path / "artifacts2")

    catalog = {row["code"]: row for row in srv.list_courses()}
    assert (catalog["SOT301"]["credits"], catalog["SOT301"]["program_credits"]) == (0, 1)
    assert (catalog["QPAD011"]["program_credits"], catalog["QPAD02"]["program_credits"], catalog["GDTC1"]["program_credits"]) == (3, 2, 1)
    assert catalog["INT101"]["program_credits"] == 3

    _create(srv, "CTDT_TC", "CTĐT tín chỉ", [
        {"course_code": "SOT301", "semester": 1, "block": "II.1", "kind": "required"},
        {"course_code": "QPAD011", "semester": 1, "block": "I.4", "kind": "required"},
        {"course_code": "GDTC1", "semester": 2, "block": "I.4", "kind": "elective"},
    ], [{"block": "I.4", "elective_required": 1}])
    detail = srv.program_detail("CTDT_TC")
    items = {c["code"]: c for sem in detail["semesters"] for c in sem["courses"]}
    assert (items["SOT301"]["credits"], items["SOT301"]["catalog_credits"]) == (1, 0)
    assert (items["QPAD011"]["credits"], items["GDTC1"]["credits"]) == (3, 1)
    assert detail["total_credits"] == 1   # SOT301 tính; khối I.4 không cộng vào tổng
    saved = Graph(); saved.parse(ontology, format="xml")
    assert float(saved.value(BASE.SOT301, BASE.credit)) == 0   # ontology giữ nguyên 0 TC



def test_program_specializations_are_chosen_when_creating_and_limit_the_courses(tmp_path):
    """Khi tạo CTĐT chọn chuyên ngành (của ngành) hoặc tạo mới; khung chỉ nhận học phần của các chuyên ngành đó."""
    srv, ontology = _service_with_catalog(tmp_path)
    srv.create_program("office", "CNTT_X", "CNTT", {**INFO, "specializations": ["CNPM"],
                                                     "new_specializations": [{"id": "attt", "name": "An toàn thông tin"}]})
    detail = srv.program_detail("CNTT_X")
    assert {s["id"] for s in detail["specialization_options"]} == {"CNPM", "ATTT"}
    assert [s["id"] for s in detail["info"]["specializations"]] == ["ATTT", "CNPM"]   # theo tên
    saved = Graph(); saved.parse(ontology, format="xml")
    assert (BASE.CNTT, BASE.hasSpecialization, BASE.ATTT) in saved
    assert (BASE.ATTT, RDF.type, BASE.Specialization) in saved
    assert (BASE.TrainingProgram_CNTT_X, BASE.hasProgramSpecialization, BASE.ATTT) in saved
    assert {m["id"]: [x["id"] for x in m["specializations"]] for m in srv.program_form_options()["majors"]}["CNTT"] == ["ATTT", "CNPM", "HTTT"]

    with pytest.raises(ValueError, match="SPECIALIZATION_NOT_IN_PROGRAM:HTTT"):   # HTTT thuộc ngành nhưng không chọn
        srv.set_program_courses("office", "CNTT_X", [{"course_code": "HTTT1", "semester": 5, "block": "II.2", "specialization": "HTTT"}])
    srv.set_program_courses("office", "CNTT_X", [{"course_code": "SPEC1", "semester": 5, "block": "II.2", "specialization": "ATTT"}])
    # Không bỏ được chuyên ngành còn học phần trong khung.
    with pytest.raises(ValueError, match="SPECIALIZATION_IN_USE:ATTT"):
        srv.update_program("office", "CNTT_X", "CNTT", {**INFO, "specializations": ["CNPM"]})
    srv.update_program("office", "CNTT_X", "CNTT", {**INFO, "specializations": ["ATTT"]})
    assert {s["id"] for s in srv.program_detail("CNTT_X")["specialization_options"]} == {"ATTT"}


@pytest.mark.parametrize("info, error", [
    ({"specializations": ["TTNT"]}, "SPECIALIZATION_NOT_IN_MAJOR:TTNT"),          # chuyên ngành của ngành KHMT
    ({"specializations": ["NOPE"]}, "SPECIALIZATION_NOT_FOUND:NOPE"),
    ({"new_specializations": [{"id": "CNPM", "name": "Khác"}]}, "SPECIALIZATION_ID_TAKEN:CNPM"),
    ({"new_specializations": [{"id": "CNPM2", "name": "công nghệ phần mềm"}]}, "SPECIALIZATION_NAME_TAKEN"),
    ({"new_specializations": [{"id": "1X", "name": "Mới"}]}, "INVALID_SPECIALIZATION_ID:1X"),
    ({"new_specializations": [{"id": "MOI", "name": " "}]}, "SPECIALIZATION_NAME_REQUIRED"),
])
def test_invalid_program_specializations_are_rejected(tmp_path, info, error):
    srv, _ = _service_with_catalog(tmp_path)
    with pytest.raises(ValueError, match=error):
        srv.create_program("office", "BAD", "Bad", {**INFO, "specializations": [], **info})


def test_new_major_can_be_created_with_the_program(tmp_path):
    """Ngành chưa có trong danh sách: nhập tên và mã ngay trong form tạo CTĐT."""
    srv, ontology = _service_with_catalog(tmp_path)
    info = {**INFO, "major_id": "", "major_code": "7480103", "new_major": {"id": "ktpm", "name": " Kỹ thuật  phần mềm "},
            "specializations": [], "new_specializations": [{"id": "KTUD", "name": "Kỹ thuật ứng dụng"}]}
    srv.create_program("office", "KTPM_2026", "Kỹ thuật phần mềm", info)
    saved = Graph().parse(ontology)
    assert (BASE.KTPM, RDF.type, BASE.Major) in saved and str(saved.value(BASE.KTPM, BASE.majorName)) == "Kỹ thuật phần mềm"
    assert (BASE.TrainingProgram_KTPM_2026, BASE.forMajor, BASE.KTPM) in saved
    assert (BASE.KTPM, BASE.hasSpecialization, BASE.KTUD) in saved
    assert srv.program_detail("KTPM_2026")["info"]["major_name"] == "Kỹ thuật phần mềm"
    option = next(m for m in srv.program_form_options()["majors"] if m["id"] == "KTPM")   # lần sau chọn lại được
    assert (option["name"], option["code"]) == ("Kỹ thuật phần mềm", "7480103")
    # Sửa CTĐT cũng thêm được ngành mới.
    srv.update_program("office", "KTPM_2026", "X", {**info, "new_specializations": [], "new_major": {"id": "HTTTQL", "name": "Hệ thống thông tin quản lý"}})
    assert srv.program_detail("KTPM_2026")["info"]["major_id"] == "HTTTQL"


@pytest.mark.parametrize("major, error", [
    ({"id": "MOI", "name": " "}, "MAJOR_NAME_REQUIRED"),
    ({"id": "1X", "name": "Mới"}, "INVALID_MAJOR_ID:1X"),
    ({"id": "CNTT", "name": "Mới"}, "MAJOR_ID_TAKEN:CNTT"),
    ({"id": "CNPM", "name": "Mới"}, "MAJOR_ID_TAKEN:CNPM"),                    # mã đang là chuyên ngành
    ({"id": "MOI", "name": "công nghệ THÔNG TIN"}, "MAJOR_NAME_TAKEN"),
    ("MOI", "INVALID_PROGRAM_INFO:major_id"),
])
def test_invalid_new_major_is_rejected(tmp_path, major, error):
    srv, ontology = _service_with_catalog(tmp_path)
    before = ontology.read_bytes()
    with pytest.raises(ValueError, match=error):
        srv.create_program("office", "BAD", "Bad", {**INFO, "specializations": [], "new_major": major})
    with pytest.raises(ValueError, match="SPECIALIZATION_ID_TAKEN:MOI"):       # ngành và chuyên ngành mới trùng mã
        srv.create_program("office", "BAD", "Bad", {**INFO, "specializations": [], "new_major": {"id": "MOI", "name": "Mới"},
                                                    "new_specializations": [{"id": "MOI", "name": "Mới"}]})
    assert ontology.read_bytes() == before


def test_program_without_specializations_offers_none(tmp_path):
    """CTĐT không có chuyên ngành: khối II.2 chỉ có phần chung của ngành."""
    srv, _ = _service_with_catalog(tmp_path)
    srv.create_program("office", "NOSPEC", "Không chuyên ngành", {**INFO, "specializations": []})
    assert srv.program_detail("NOSPEC")["specialization_options"] == []
    with pytest.raises(ValueError, match="SPECIALIZATION_NOT_IN_PROGRAM:CNPM"):
        srv.set_program_courses("office", "NOSPEC", [{"course_code": "SPEC1", "semester": 5, "block": "II.2", "specialization": "CNPM"}])
    assert {s["id"] for s in srv.specialization_options()} == {"CNPM", "HTTT", "TTNT"}   # không lọc khi không chỉ CTĐT


def test_delete_course_only_when_nothing_references_it(tmp_path):
    srv, ontology = _service_with_catalog(tmp_path)
    graph = srv._graph()
    graph.add((BASE.SPEC2, BASE.hasPrerequisiteCourse, BASE.SPEC1))
    graph.add((BASE.ATT1, BASE.attemptForCourse, BASE.PHY101))           # lịch sử học
    _create(srv, "P1", "P1", [{"course_code": "INT101", "semester": 1, "block": "II.2"}])

    def refs(code):
        with pytest.raises(ValueError) as info:
            srv.delete_course("office", code)
        assert str(info.value).startswith("COURSE_REFERENCED:")
        return str(info.value)

    assert "prerequisite=SPEC2" in refs("SPEC1")
    assert "curriculum=P1" in refs("INT101")
    assert "history=1" in refs("PHY101")

    record = srv.delete_course("office", "HTTT1")
    assert record["course_code"] == "HTTT1"
    saved = Graph(); saved.parse(ontology, format="xml")
    assert not list(saved.predicate_objects(BASE.HTTT1))
    assert "HTTT1" not in {row["code"] for row in srv.list_courses()}
    with pytest.raises(ValueError, match="COURSE_NOT_FOUND"):
        srv.delete_course("office", "HTTT1")


def test_delete_course_route(tmp_path, monkeypatch):
    from backend.app.app import app
    import backend.app.routes.training_office_routes as routes
    srv, _ = _service_with_catalog(tmp_path)
    monkeypatch.setattr(routes, "_service", lambda: srv)
    monkeypatch.setattr(routes, "_reload", lambda: None)
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["role"] = "training_office"; sess["username"] = "office"
    assert client.post("/api/training-office/courses/HTTT1/delete").status_code == 200
    assert client.post("/api/training-office/courses/HTTT1/delete").status_code == 404


def test_course_names_allow_letters_digits_and_a_few_symbols(tmp_path):
    srv, ontology = _service_with_catalog(tmp_path)
    for i, name in enumerate(("Toán 1", "Kỹ thuật lập trình (2LT + 1LT)", "Thực hành [A/B] - nhóm_2", "Tiếng Anh A2.1", "STARTUP & INNOVATION")):
        assert srv.create_course("office", f"NEW10{i}", name, 3, name_en=name)["name"] == name
    before = ontology.read_bytes()
    for bad in ("Toán @1", "Toán <b>", "Toán #", "Toán 1!", "123", "(--)"):
        with pytest.raises(ValueError, match="^INVALID_COURSE_NAME$"):
            srv.create_course("office", "BAD101", bad, 3)
        with pytest.raises(ValueError, match="^INVALID_COURSE_NAME_EN$"):
            srv.create_course("office", "BAD101", "Toán", 3, name_en=bad)
        with pytest.raises(ValueError, match="^INVALID_COURSE_NAME$"):
            srv.update_course("office", "INT101", bad, 3, [], [])
        with pytest.raises(ValueError, match="^INVALID_COURSE_NAME_EN$"):
            srv.update_course("office", "INT101", "Toán", 3, [], [], name_en=bad)
    assert ontology.read_bytes() == before
