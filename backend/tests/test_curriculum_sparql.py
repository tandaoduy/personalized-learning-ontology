"""Truy vấn SPARQL kiểm tra khung CTĐT: khung do service tạo ra phải sạch, và mỗi kiểu
dữ liệu hỏng phải bị đúng truy vấn kiểm tra tương ứng phát hiện."""
import pytest
from rdflib import Literal, RDF

from backend.app.services.curriculum_sparql import BASE, CHECKS, run_checks, run_view
from backend.tests.test_training_office_programs import COURSES, INFO, SECTIONS, _create, _service_with_catalog


# Tiên quyết/song hành riêng của KHMT_2026 (ghi đè danh mục).
OVERRIDES = {
    "INT101": {"prerequisite_mode": "custom", "prerequisites": ["MAT101"]},
    "SPEC2": {"prerequisite_mode": "none", "corequisite_mode": "custom", "corequisites": ["SPEC3"]},
}


@pytest.fixture
def graph(tmp_path):
    srv, _ = _service_with_catalog(tmp_path)
    catalog = srv._graph()
    catalog.add((BASE.SPEC2, BASE.hasPrerequisiteCourse, BASE.SPEC1))   # danh mục: SPEC2 cần SPEC1
    catalog.add((BASE.SPEC1, BASE.hasPrerequisiteCourse, BASE.INT101))  # danh mục: SPEC1 cần INT101
    courses = [{**c, **OVERRIDES.get(c["course_code"], {})} for c in COURSES]
    _create(srv, "KHMT_2026", "Khoa học máy tính 2026", courses, SECTIONS)
    srv.create_program("office", "EMPTY", "CTĐT trống", INFO)
    return srv._graph()


def test_legacy_shared_curriculum_is_out_of_scope(tmp_path):
    """CTĐT cũ dùng Curriculum_IT (Semester1..8 chung, không có khung riêng) không bị báo lỗi nhầm."""
    srv, _ = _service_with_catalog(tmp_path)
    graph = srv._graph()
    graph.add((BASE.IT_TrainingProgram, RDF.type, BASE.TrainingProgram))
    graph.add((BASE.IT_TrainingProgram, BASE.hasCurriculum, BASE.Curriculum_IT))
    for n in range(1, 9):
        graph.add((BASE.Curriculum_IT, BASE.hasSemester, BASE[f"Semester{n}"]))
        graph.add((BASE[f"Semester{n}"], RDF.type, BASE.Semester))
        graph.add((BASE[f"Semester{n}"], BASE.semesterNumber, Literal(n)))
    graph.add((BASE.Semester1, BASE.hasCourse, BASE.INT101))
    assert violations(graph) == {}


def violations(graph):
    return {c["check_id"]: c["rows"] for c in run_checks(graph) if c["rows"]}


def test_service_generated_curriculum_passes_every_check(graph):
    assert violations(graph) == {}
    assert len(CHECKS) == 14


def test_views_show_programs_sections_courses_and_semesters(graph):
    programs = {r["code"]: r for r in run_view(graph, "programs")}
    assert programs["KHMT_2026"]["totalCredits"] == 16 and programs["KHMT_2026"]["sectionCount"] == 5
    assert programs["EMPTY"]["courseCount"] == 0

    sections = {(r["block"], r["specialization"]): r for r in run_view(graph, "sections", "KHMT_2026")}
    assert sections[("II.2", "CNPM")]["electiveRequirement"] == 3
    assert sections[("II.2", "CNPM")]["specializationName"] == "Công nghệ phần mềm"
    assert sections[("I.4", None)]["electiveUnit"] == "courses" and sections[("I.4", None)]["countsTowardTotal"] is False
    assert sections[("II.1", None)]["requiredCourseCount"] == 1 and sections[("II.1", None)]["electiveCourseCount"] == 2

    courses = {r["code"]: r for r in run_view(graph, "courses", "TrainingProgram_KHMT_2026")}
    assert len(courses) == 12
    assert (courses["SPEC2"]["block"], courses["SPEC2"]["kind"], courses["SPEC2"]["semester"]) == ("II.2", "elective", 5)
    assert courses["SPEC2"]["specializationName"] == "Công nghệ phần mềm"

    semesters = run_view(graph, "semesters", "KHMT_2026")
    assert [r["semester"] for r in semesters] == [1, 2, 3, 4, 5, 6]
    assert semesters[0]["requiredCredits"] == 7  # INT101 + MAT101, QP1 (I.4) không tính

    [info] = run_view(graph, "info", "KHMT_2026")
    assert (info["majorCode"], info["unitName"], info["level"], info["durationYears"], info["lastUpdated"]) == \
        ("7480201", "Khoa Công nghệ thông tin", "Đại học", 4, "2026-05")

    relations = {r["code"]: r for r in run_view(graph, "relations", "KHMT_2026")}
    assert (relations["SPEC2"]["prerequisiteMode"], relations["SPEC2"]["prerequisites"]) == ("none", "")
    assert relations["SPEC2"]["catalogPrerequisites"] == "SPEC1"
    assert (relations["SPEC2"]["corequisiteMode"], relations["SPEC2"]["corequisites"]) == ("custom", "SPEC3")
    assert (relations["INT101"]["prerequisiteMode"], relations["INT101"]["prerequisites"]) == ("custom", "MAT101")
    assert (relations["SPEC1"]["prerequisiteMode"], relations["SPEC1"]["prerequisites"]) == ("catalog", "INT101")

    with pytest.raises(ValueError, match="PROGRAM_NOT_FOUND"):
        run_view(graph, "courses", "NOPE")


def _section(name):
    return BASE[f"CurriculumSection_KHMT_2026_{name}"]


def _set(graph, node, prop, value):
    graph.set((node, BASE[prop], Literal(value)))


CORRUPTIONS = {
    # check_id: cách làm hỏng dữ liệu
    "Q_CURR_CHECK_01": lambda g: g.add((_section("II_1"), BASE.hasRequiredCourse, BASE.INT101)),
    "Q_CURR_CHECK_02": lambda g: g.add((_section("II_1"), BASE.forSpecialization, BASE.CNPM)),
    "Q_CURR_CHECK_03": lambda g: (g.add((BASE.TrainingProgram_KHMT_2026, BASE.hasCurriculumSection, BASE.Extra)),
                                  g.add((BASE.Extra, RDF.type, BASE.CurriculumSection)),
                                  g.add((BASE.Extra, BASE.knowledgeBlock, Literal("II.1")))),
    "Q_CURR_CHECK_04": lambda g: _set(g, _section("II_1"), "requiredCredits", 99),
    "Q_CURR_CHECK_05": lambda g: g.remove((_section("II_2_CNPM"), BASE.electiveRequirement, None)),
    "Q_CURR_CHECK_06": lambda g: g.remove((BASE.ProgramSemester_KHMT_2026_1, BASE.hasRequiredCourse, BASE.INT101)),
    "Q_CURR_CHECK_07": lambda g: _set(g, _section("II_1"), "startSemester", 8),
    "Q_CURR_CHECK_08": lambda g: _set(g, BASE.ProgramSemester_KHMT_2026_2, "electiveOptionCredits", 50),
    "Q_CURR_CHECK_09": lambda g: _set(g, BASE.TrainingProgram_KHMT_2026, "totalCredits", 120),
    "Q_CURR_CHECK_10": lambda g: g.set((BASE.ELE201, BASE.isArchived, Literal(True))),
    # SPEC2 đã bỏ tiên quyết (mode none) nhưng vẫn còn một tiên quyết riêng.
    "Q_CURR_CHECK_11": lambda g: g.add((BASE.ProgramCourse_KHMT_2026_SPEC2, BASE.programPrerequisite, BASE.INT101)),
    # INT101 (riêng) cần MAT101; danh mục lại cho MAT101 cần INT101 -> vòng lặp.
    "Q_CURR_CHECK_12": lambda g: g.add((BASE.MAT101, BASE.hasPrerequisiteCourse, BASE.INT101)),
    "Q_CURR_CHECK_13": lambda g: (g.remove((BASE.TrainingProgram_KHMT_2026, BASE.majorCode, None)),
                                  _set(g, BASE.TrainingProgram_KHMT_2026, "lastUpdated", "05/2026")),
    # Khung còn phần chuyên ngành HTTT nhưng HTTT không còn là chuyên ngành của CTĐT.
    "Q_CURR_CHECK_14": lambda g: g.remove((BASE.TrainingProgram_KHMT_2026, BASE.hasProgramSpecialization, BASE.HTTT)),
}


@pytest.mark.parametrize("check_id", sorted(CORRUPTIONS))
def test_each_check_detects_its_corruption(graph, check_id):
    CORRUPTIONS[check_id](graph)
    found = violations(graph)
    assert check_id in found
    assert all(row.get("program") in (None, "TrainingProgram_KHMT_2026") for row in found[check_id])


def test_elective_requirement_larger_than_options_is_reported(graph):
    _set(graph, _section("I_4"), "electiveRequirement", 5)  # chỉ có 3 học phần GDTC
    rows = violations(graph)["Q_CURR_CHECK_05"]
    assert any("không hợp lệ" in r["problem"] for r in rows)
