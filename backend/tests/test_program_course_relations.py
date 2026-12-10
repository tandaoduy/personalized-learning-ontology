"""Tiên quyết/song hành theo CTĐT: môn X bắt buộc ở CTĐT A (cần tiên quyết Y theo danh mục)
nhưng là tự chọn ở CTĐT B và KHÔNG cần tiên quyết; engine gợi ý và evidence của validator
đều phải dùng quan hệ của CTĐT sinh viên đang theo học."""
import pytest
from rdflib import Graph, Literal, Namespace, RDF

from backend.app.models.student import StudentProfile
from backend.app.services.ontology_evidence_service import OntologyEvidenceService
from backend.app.services.recommendation_engine import RecommendationEngine
from backend.app.services.training_office_service import TrainingOfficeService

BASE = Namespace("http://www.semanticweb.org/henrydao/ontologies/2025/7/TrainingProgramOntology#")


@pytest.fixture
def ontology(tmp_path):
    graph = Graph()
    for code in ("X", "Y", "Z", "W"):
        node = BASE[code]
        graph.add((node, RDF.type, BASE.Course))
        graph.add((node, BASE.courseCode, Literal(code))); graph.add((node, BASE.courseName, Literal(code)))
        graph.add((node, BASE.credit, Literal(3))); graph.add((node, BASE.openSemesterType, Literal(3)))
    graph.add((BASE.X, BASE.hasPrerequisiteCourse, BASE.Y))   # danh mục chung: X cần Y
    graph.add((BASE.X, BASE.corequisiteWith, BASE.W))         # danh mục chung: X song hành W
    path = tmp_path / "ontology.rdf"
    graph.serialize(path, format="xml")
    office = TrainingOfficeService(path, tmp_path / "data", tmp_path / "artifacts")
    for program in ("A", "B"):
        office.create_program("office", program, f"CTĐT {program}")
    office.set_program_courses("office", "A", [
        {"course_code": "Y", "semester": 1, "block": "II.1"}, {"course_code": "W", "semester": 1, "block": "II.1"},
        {"course_code": "X", "semester": 1, "block": "II.2", "kind": "required"}])
    office.set_program_courses("office", "B", [
        {"course_code": "Y", "semester": 1, "block": "II.1"}, {"course_code": "Z", "semester": 1, "block": "II.1"},
        {"course_code": "X", "semester": 1, "block": "II.2", "kind": "elective",
         "prerequisite_mode": "none", "corequisite_mode": "custom", "corequisites": ["Z"]}],
        [{"block": "II.2", "elective_required": 3}])
    graph = office._graph()
    for student_id, program in (("SA", "A"), ("SB", "B")):
        graph.add((BASE["SV_" + student_id], BASE.followsTrainingProgram, BASE["TrainingProgram_" + program]))
    graph.serialize(path, format="xml")
    (tmp_path / "ontology.rdf.graph.pkl").unlink(missing_ok=True)
    return path


def student(student_id, passed=()):
    return StudentProfile(student_id=student_id, name="SV", year_admitted=2024, major="Công Nghệ Thông Tin",
                          current_semester=0, passed_courses=list(passed), study_goal="đúng hạn",
                          specialization="Chưa chọn chuyên ngành")


def valid_and_excluded(engine, profile):
    passed, failed = engine._normalize_student_data(profile)
    return engine._get_valid_courses(profile, passed, failed, 0, 1, 1, "đúng hạn", {}, "standard")


def test_engine_uses_prerequisites_of_the_students_program(ontology):
    engine = RecommendationEngine(str(ontology), max_credits=27, min_credits=1)
    valid_a, excluded_a = valid_and_excluded(engine, student("SA"))
    assert {c.code: c.failed_rules[0] for c in excluded_a}["X"] == "prerequisite"   # A: vẫn cần Y
    valid_b, _ = valid_and_excluded(engine, student("SB"))
    x_in_b = next(c for c in valid_b if c.code == "X")                              # B: không cần tiên quyết
    assert x_in_b.corequisites == ["Z"]                                             # song hành riêng của B
    assert engine.course_data["X"]["prereqs"] == ["Y"]                              # danh mục chung không đổi

    path_b = engine.analyze_prerequisite_path("X", student("SB"))
    assert [p["course_code"] for p in path_b["path"]] == ["X"] and path_b["path"][0]["status"] == "available"
    path_a = engine.analyze_prerequisite_path("X", student("SA"))
    assert [p["course_code"] for p in path_a["path"]] == ["Y", "X"]


def test_validator_evidence_is_program_specific(ontology):
    evidence = OntologyEvidenceService(ontology)
    version = evidence.ontology_version
    in_b = evidence.get_prerequisite_evidence("X", version, program_id="B")
    assert (in_b.query_id, in_b.prerequisite_codes) == ("Q_PREREQ_02", ())
    assert any(t.predicate.endswith("#prerequisiteMode") and t.object == "none" for t in in_b.triples)
    in_a = evidence.get_prerequisite_evidence("X", version, program_id="A")
    catalog = evidence.get_prerequisite_evidence("X", version)
    assert (in_a.query_id, in_a.prerequisite_codes) == ("Q_PREREQ_01", ("Y",))
    assert in_a.evidence_id == catalog.evidence_id                                  # không ghi đè = evidence cũ

    coreq_b = evidence.get_corequisite_evidence("X", version, program_id="B")
    assert (coreq_b.query_id, coreq_b.corequisite_codes) == ("Q_COREQ_02", ("Z",))
    assert evidence.get_corequisite_evidence("X", version, program_id="A").corequisite_codes == ("W",)
