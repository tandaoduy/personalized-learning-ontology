"""Kiểm thử tool "rớt môn A thì ảnh hưởng môn nào" trên ontology thật, theo CTĐT của sinh viên."""
import pytest

from backend.app.config import Config
from backend.app.models.student import StudentProfile
from backend.app.qa import find_impacted_courses
from backend.app.services.ontology_evidence_service import EvidenceSourceError, OntologyEvidenceService
from backend.app.services.recommendation_engine import RecommendationEngine

PROGRAM_CLASSES = {"CNTT_2023": "65_TTMMT", "HTTTQL_2021": "65_TTQL",
                   "CNTT_CLC_2023": "65_CNTT_CLC", "KHMT_2026": "68_KHMT"}


@pytest.fixture(scope="module")
def engine():
    return RecommendationEngine(Config.ONTOLOGY_PATH)


@pytest.fixture(scope="module")
def service(engine):
    return OntologyEvidenceService(Config.ONTOLOGY_PATH, graph=engine.graph)


def student(cls, passed=(), specialization="Chưa chọn chuyên ngành", sid="QA_TEST"):
    return StudentProfile(student_id=sid, name="t", year_admitted=2023, major="CNTT", academic_class=cls,
                          specialization=specialization, passed_courses=list(passed))


@pytest.mark.parametrize("program_id,cls", PROGRAM_CLASSES.items())
def test_matches_engine_dependency_rules_for_every_course_in_program(engine, service, program_id, cls):
    """Tập môn bị ảnh hưởng (tiên quyết) == tập "được mở khóa" của engine, cho MỌI môn trong khung CTĐT."""
    st = student(cls)
    program = engine._program_for_profile(st)
    assert program["program_id"] == program_id
    checked = 0
    for code in sorted(program["courses"]):
        if code not in engine.course_data:
            continue
        result = find_impacted_courses(engine, service, st, code, service.ontology_version)
        assert result.program_id == program_id
        impacted = {c.code for c in result.direct + result.indirect}
        corequisite_only = {c.code for c in result.direct if c.relation == "corequisite"}
        _, unlocked = engine._dependency_sides(code, program, st)
        assert impacted - corequisite_only == unlocked, (code, sorted(impacted ^ unlocked))
        checked += 1
    assert checked > 40


def test_uses_student_program_not_whole_catalog(engine, service):
    """Hồi quy: lọc theo CTĐT từng cho 0 môn vì nhầm khung CTĐT với các nút ghi đè."""
    result = find_impacted_courses(engine, service, student("65_TTMMT"), "SOT315", service.ontology_version)
    assert result.program_id == "CNTT_2023" and len(result.all_codes) >= 10
    assert all(c.code in engine.program_curriculum_for(None, "65_TTMMT")["courses"] for c in result.direct + result.indirect)


def test_other_program_gives_its_own_answer(engine, service):
    a = find_impacted_courses(engine, service, student("65_TTMMT"), "SOT315", service.ontology_version)
    b = find_impacted_courses(engine, service, student("68_KHMT"), "SOT315", service.ontology_version)
    assert a.program_id != b.program_id
    assert set(a.all_codes) != set(b.all_codes)


def test_passed_courses_are_not_impacted_and_do_not_propagate(engine, service):
    base = find_impacted_courses(engine, service, student("65_TTMMT"), "SOT315", service.ontology_version)
    done = base.direct[0]
    result = find_impacted_courses(engine, service, student("65_TTMMT", passed=[done.code]), "SOT315",
                                   service.ontology_version)
    assert done.code not in result.all_codes and done.code in result.already_passed
    # Môn chỉ đến được qua `done` cũng không còn bị ảnh hưởng
    via_done = {c.code for c in base.direct + base.indirect if done.code in c.path[1:-1]}
    assert not (via_done & set(result.all_codes))


def test_every_impacted_course_has_ontology_evidence(engine, service):
    result = find_impacted_courses(engine, service, student("65_TTMMT"), "SOT315", service.ontology_version)
    assert result.evidence.query_id.startswith("Q_QA_DEPENDENTS") and result.evidence.ontology_version == service.ontology_version
    for course in result.direct + result.indirect:
        assert course.path[0] == "SOT315" and course.path[-1] == course.code and len(course.path) == course.depth + 1
        predicates = {t.predicate.split("#")[-1] for t in course.triples}
        assert "hasPrerequisiteCourse" in predicates or "programPrerequisite" in predicates
        assert predicates & {"hasRequiredCourse", "hasElectiveCourse"}  # môn thuộc khung CTĐT
    assert result.evidence.triples


def test_english_chain_edge_reports_constant_source(engine, service):
    result = find_impacted_courses(engine, service, student("68_KHMT"), "ENL6010", service.ontology_version)
    edge = next(c for c in result.direct if c.code == "ENL6013")
    assert any("ENL_COURSE_PREREQUISITES" in rule for rule in edge.rule_sources)


def test_deterministic(engine, service):
    a = find_impacted_courses(engine, service, student("65_TTMMT"), "SOT315", service.ontology_version)
    b = find_impacted_courses(engine, service, student("65_TTMMT"), "SOT315", service.ontology_version)
    assert a.evidence.evidence_id == b.evidence.evidence_id and a.all_codes == b.all_codes


def test_fails_closed(engine, service):
    with pytest.raises(EvidenceSourceError, match="STUDENT_PROGRAM_FRAMEWORK_MISSING"):
        find_impacted_courses(engine, service, student("Chưa xếp lớp", sid="NO_SUCH"), "SOT315", service.ontology_version)
    with pytest.raises(EvidenceSourceError, match="unknown"):
        find_impacted_courses(engine, service, student("65_TTMMT"), "ZZZ999", service.ontology_version)
    with pytest.raises(EvidenceSourceError, match="version"):
        find_impacted_courses(engine, service, student("65_TTMMT"), "SOT315", "sha256:stale")
