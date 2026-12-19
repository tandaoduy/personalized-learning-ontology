"""Bậc tiếng Anh ngoài CTĐT được gợi ý học bổ sung khi nó chặn học phần tiếng Anh của CTĐT."""
from types import SimpleNamespace

import pytest
from rdflib import Graph, Literal, Namespace, RDF

from backend.app.models.student import StudentProfile
from backend.app.schemas import CandidateCourse, CandidatePlan, KnowledgeVersion
from backend.app.services.recommendation.constants import ENGLISH_LEVEL_CHAINS
from backend.app.services.recommendation_engine import RecommendationEngine
from backend.app.services.training_office_service import TrainingOfficeService
from backend.app.validation.rules import curriculum_membership

BASE = Namespace("http://www.semanticweb.org/henrydao/ontologies/2025/7/TrainingProgramOntology#")
FLS, ENL = ENGLISH_LEVEL_CHAINS


def make_engine(tmp_path, program_courses):
    graph = Graph()
    for code, credit in [*((c, 4) for c in FLS), *((c, 3) for c in ENL), ("OTHER", 3), ("OUT", 3)]:
        node = BASE[code]
        for predicate, value in ((BASE.courseCode, code), (BASE.courseName, code), (BASE.credit, credit), (BASE.openSemesterType, 3)):
            graph.add((node, predicate, Literal(value)))
        graph.add((node, RDF.type, BASE.Course))
    ontology = tmp_path / "ontology.rdf"
    graph.serialize(ontology, format="xml")
    office = TrainingOfficeService(ontology, tmp_path / "data", tmp_path / "artifacts")
    office.create_program("office", "P1", "CTĐT thử")
    office.set_program_courses("office", "P1", [{"course_code": c, "semester": s, "block": "II.1"} for c, s in program_courses], [])
    graph = office._graph()
    graph.add((BASE.SV_T1, BASE.belongsToAcademicClass, BASE.Class_T))
    graph.add((BASE.Class_T, BASE.followsTrainingProgram, BASE.TrainingProgram_P1))
    graph.serialize(ontology, format="xml")
    (tmp_path / "ontology.rdf.graph.pkl").unlink(missing_ok=True)
    return RecommendationEngine(str(ontology), max_credits=27, min_credits=1)


@pytest.fixture
def fls(tmp_path): return make_engine(tmp_path, [("FLS314", 1), ("FLS315", 3), ("OTHER", 1)])


@pytest.fixture
def enl(tmp_path): return make_engine(tmp_path, [("ENL6010", 1), ("ENL6013", 3), ("OTHER", 1)])


def english(engine, passed=(), failed=()):
    profile = StudentProfile(student_id="T1", name="SV thử", year_admitted=2024, major="X", current_semester=4,
                             passed_courses=list(passed), failed_courses=list(failed), study_goal="đúng hạn")
    eligible, *_ = engine.get_eligible_courses(profile)
    assert "OUT" not in {c.code for c in eligible}   # chỉ bậc tiếng Anh được vượt rào CTĐT
    return {c.code: c for c in eligible if c.code in FLS + ENL}


def test_fls_chain_is_suggested_one_level_at_a_time(fls):
    for i, expected in enumerate(FLS):
        assert set(english(fls, FLS[:i])) == {expected}
    assert english(fls, FLS) == {}


def test_enl_chain_is_suggested_one_level_at_a_time(enl):
    for i, expected in enumerate(ENL):
        found = english(enl, ENL[:i])
        assert set(found) == {expected}
        assert found[expected].credits == 3   # tín chỉ ENL theo ontology, không bị ép về 4


def test_reason_marks_supplementary_course_and_program_is_untouched(fls):
    course = english(fls, FLS[:2])["FLS313"]
    assert any("học phần điều kiện (ngoài CTĐT)" in r and "FLS314" in r for r in course.reasons)
    assert "học phần bắt buộc" not in course.reasons
    assert "FLS313" not in fls.program_curriculum_for("T1")["courses"]


def test_no_lower_level_after_a_higher_one_is_passed(fls):
    assert english(fls, ["FLS314"]).keys() == {"FLS315"}
    assert english(fls, ["FLS315"]) == {}   # đạt B1.2 thì được miễn cả B1.1


def test_student_starting_at_b11_only_continues_upward(fls):
    assert english(fls, failed=["FLS314"]).keys() == {"FLS314"}   # rớt B1.1: học lại B1.1, không quay về A1-A2.2
    assert english(fls, failed=["FLS315"]).keys() == {"FLS315"}
    assert english(fls, failed=["FLS312"]).keys() == {"FLS312"}


def test_several_failed_levels_restart_from_the_lowest(fls):
    assert english(fls, FLS[:3], failed=["FLS314", "FLS315"]).keys() == {"FLS314"}
    assert english(fls, failed=["FLS312", "FLS313"]).keys() == {"FLS312"}


@pytest.mark.parametrize("passed, expected", [
    (["FLS315"], 8),                       # B1.2 + B1.1 được công nhận; A1-A2.2 không tính tích lũy
    (["FLS314", "FLS315"], 8),
    (["FLS314"], 4),
    (["FLS313"], 0),
    (["ENL6013"], 6),
])
def test_waived_level_credits_are_accumulated(passed, expected):
    from backend.app.services.student_data_service import StudentDataService
    catalog = {**{c: {"name": c, "credit": 4} for c in FLS},
               **{c: {"name": c, "credit": 3, "excluded_from_accumulation": c in ENL[:2]} for c in ENL}}
    service = StudentDataService.__new__(StudentDataService)
    result = service._process_course_entries([{"code": c, "grade": 8, "status": "Đạt"} for c in passed], catalog)
    assert result[0] == passed and result[5] == expected   # không thêm B1.1 vào danh sách đã đạt/điểm


def test_failed_higher_level_gives_no_credit():
    from backend.app.services.recommendation.constants import english_credited_levels, english_waived_levels
    assert "FLS314" in english_waived_levels(set(), {"FLS315"})
    assert english_credited_levels(set()) == frozenset()


def test_lower_failure_is_waived_by_a_higher_pass(fls):
    assert english(fls, ["FLS314"], failed=["FLS313"]).keys() == {"FLS315"}


def test_prerequisite_rule_records_the_waiver():
    from datetime import datetime, timezone
    from backend.app.schemas.evidence import OntologyFactEvidence
    from backend.app.validation.prerequisite_rule import RULE_VERSION, evaluate_prerequisites
    versions = KnowledgeVersion(student_version="s", curriculum_version="c", ontology_version="o",
                                rule_version=RULE_VERSION, offering_version="f")
    fact = OntologyFactEvidence.model_construct(evidence_id="E", course_code="FLS315", ontology_version="o",
        prerequisite_codes=("FLS314",), triples=(), query_id="Q", query_text="q", captured_at=datetime.now(timezone.utc))
    student = SimpleNamespace(student_id="T1", student_version="s", completed_courses=frozenset())
    assert evaluate_prerequisites(fact, student, versions).result == "fail"
    waived = evaluate_prerequisites(fact, student, versions, waived=frozenset({"FLS314"}))
    assert waived.result == "pass" and "FLS314" in waived.rule_result


def test_failed_level_is_suggested_as_retake(fls):
    assert english(fls, FLS[:2], failed=["FLS313"])["FLS313"].is_retake


def test_no_bridge_when_program_does_not_require_the_prerequisite(fls):
    program = fls.program_curriculum_for("T1")
    relaxed = {**program, "courses": {**program["courses"], "FLS314": {**program["courses"]["FLS314"], "prereqs": []}}}
    assert fls.english_bridge_courses(relaxed, set()) == {}


def membership(code, completed, bridges, curriculum=("FLS314", "FLS315")):
    versions = KnowledgeVersion(student_version="s", curriculum_version="c", ontology_version="o",
                                rule_version="r", offering_version="f")
    plan = CandidatePlan(plan_id="p", plan_version="v", request_id="r", student_id="T1", target_term_id="t",
                         knowledge_versions=versions, plan_type="safe", courses=(CandidateCourse(course_code=code, credits=4),))
    knowledge = SimpleNamespace(program_id="P1", curriculum_courses=frozenset(curriculum), elective_groups=(), snapshot_id="k",
        bridge_courses=tuple(SimpleNamespace(course_code=c, target_course=t) for c, t in bridges),
        prior_study_requirements=tuple(SimpleNamespace(course_code=b, required_courses=frozenset({a})) for a, b in zip(FLS, FLS[1:])))
    student = SimpleNamespace(curriculum_id="P1", major_id="m", specialization_id=None, completed_courses=frozenset(completed))
    fact = SimpleNamespace(exists=True, majors=(), specializations=(), evidence_id="E", triples=(), query_id="Q", query_text="q")
    return curriculum_membership.evaluate(plan, code, student, fact, knowledge)


def test_validator_accepts_only_a_verified_bridge():
    ok = membership("FLS313", FLS[:2], [("FLS313", "FLS314")])
    assert ok.result == "pass" and "FLS314" in ok.rule_result
    assert any(b.variable == "bridge_target" for b in ok.rule_inputs)
    assert membership("FLS313", FLS[:2], []).result == "fail"                              # không khai báo
    assert membership("OUT", FLS[:2], [("OUT", "FLS314")]).result == "fail"               # không phải tiên quyết của đích
    assert membership("FLS313", FLS[:2], [("FLS313", "FLS314")], ["X"]).result == "fail"  # đích ngoài CTĐT
    assert membership("FLS313", (*FLS[:2], "FLS314"), [("FLS313", "FLS314")]).result == "fail"  # đích đã đạt


def test_browser_chains_match_server_chains():
    import re
    from pathlib import Path
    source = (Path(__file__).resolve().parents[1] / "app/static/js/english-levels.js").read_text(encoding="utf-8")
    block = source[source.index("const CHAINS"):source.index("];", source.index("const CHAINS"))]
    assert tuple(tuple(re.findall(r'"([A-Z0-9]+)"', row)) for row in re.findall(r"\[[^\[\]]+\]", block)) == ENGLISH_LEVEL_CHAINS
