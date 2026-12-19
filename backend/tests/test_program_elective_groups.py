"""Gợi ý theo khung CTĐT riêng: nhóm tự chọn X tín chỉ rải qua nhiều kỳ, vẫn tôn trọng
tiên quyết và kỳ mở (lẻ/chẵn); bắt buộc/tự chọn là của CTĐT, không phải của môn."""
import random
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from rdflib import Graph, Literal, Namespace, RDF

from backend.app.models.student import StudentProfile
from backend.app.schemas import CandidateCourse, CandidatePlan, ElectiveGroupPolicy, KnowledgeVersion
from backend.app.services.recommendation_engine import RecommendationEngine
from backend.app.services.training_office_service import TrainingOfficeService
from backend.app.validation.rules import elective_quota

BASE = Namespace("http://www.semanticweb.org/henrydao/ontologies/2025/7/TrainingProgramOntology#")

# code: (credits, openSemesterType, prerequisites, global ElectiveCourse?)
CATALOG = {
    "REQ1": (3, 3, [], False),
    "REQ2": (3, 3, [], False),
    "GLOBALELEC": (3, 3, [], True),   # tự chọn trong danh mục chung nhưng BẮT BUỘC trong CTĐT này
    "E1": (3, 1, [], False),          # chỉ mở kỳ lẻ
    "E2": (3, 2, [], False),          # chỉ mở kỳ chẵn
    "E3": (3, 3, ["REQ2"], False),    # cần REQ2
    "E4": (3, 3, ["PRE9"], False),    # tiên quyết chưa học
    "E5": (3, 3, [], False),
    "OUT": (3, 3, [], False),         # không thuộc CTĐT
    "PRE9": (3, 3, [], False),
    "SP1": (3, 3, [], False),         # bắt buộc riêng của CN Công nghệ phần mềm
    "SPE1": (3, 3, [], False),        # tự chọn riêng của CN Công nghệ phần mềm
    "SPE2": (3, 3, [], False),
    "HT1": (3, 3, [], False),         # bắt buộc riêng của CN Hệ thống thông tin
    "G1": (0, 3, [], False),          # GDTC: 0 tín chỉ, tự chọn theo số học phần
    "G2": (0, 3, [], False),
    "G3": (0, 3, [], False),
}
PROGRAM_COURSES = [
    {"course_code": "REQ1", "semester": 1, "block": "II.1"}, {"course_code": "REQ2", "semester": 3, "block": "II.1"},
    {"course_code": "GLOBALELEC", "semester": 5, "block": "II.2", "kind": "required"},
    {"course_code": "PRE9", "semester": 8, "block": "II.3"},
    *({"course_code": c, "semester": s, "block": "II.2", "kind": "elective"}
      for c, s in (("E1", 5), ("E2", 6), ("E3", 6), ("E4", 7), ("E5", 7))),
    {"course_code": "SP1", "semester": 5, "block": "II.2", "specialization": "CNPM", "kind": "required"},
    {"course_code": "SPE1", "semester": 5, "block": "II.2", "specialization": "CNPM", "kind": "elective"},
    {"course_code": "SPE2", "semester": 6, "block": "II.2", "specialization": "CNPM", "kind": "elective"},
    {"course_code": "HT1", "semester": 5, "block": "II.2", "specialization": "HTTT", "kind": "required"},
    *({"course_code": c, "semester": 1, "block": "I.4", "kind": "elective"} for c in ("G1", "G2", "G3")),
]
SECTIONS = [
    {"block": "II.2", "elective_required": 6},                          # tự chọn chung của ngành: 6 TC
    {"block": "II.2", "specialization": "CNPM", "elective_required": 3},  # tự chọn của CN: 3 TC
    {"block": "I.4", "elective_required": 2},                           # GDTC: chọn 2 học phần
]


@pytest.fixture
def engine(tmp_path):
    graph = Graph()
    for code, (credits, open_type, prereqs, global_elective) in CATALOG.items():
        node = BASE[code]
        graph.add((node, RDF.type, BASE.Course))
        if global_elective:
            graph.add((node, RDF.type, BASE.ElectiveCourse))
        graph.add((node, BASE.courseCode, Literal(code))); graph.add((node, BASE.courseName, Literal(code)))
        graph.add((node, BASE.credit, Literal(credits))); graph.add((node, BASE.openSemesterType, Literal(open_type)))
        for prereq in prereqs:
            graph.add((node, BASE.hasPrerequisiteCourse, BASE[prereq]))
    for code in ("G1", "G2", "G3"):
        graph.add((BASE[code], RDF.type, BASE.PhysicalEducationCourse))
    for spec, name in (("CNPM", "Công nghệ phần mềm"), ("HTTT", "Hệ Thống Thông Tin")):
        graph.add((BASE[spec], RDF.type, BASE.Specialization)); graph.add((BASE[spec], BASE.specializationName, Literal(name)))
    ontology = tmp_path / "ontology.rdf"
    graph.serialize(ontology, format="xml")
    office = TrainingOfficeService(ontology, tmp_path / "data", tmp_path / "artifacts")
    office.create_program("office", "P1", "CTĐT thử")
    office.set_program_courses("office", "P1", PROGRAM_COURSES, SECTIONS)
    # Sinh viên theo CTĐT qua lớp hành chính (đúng cách apply_program_to_class ghi vào ontology).
    graph = office._graph()
    graph.add((BASE.SV_T1, BASE.belongsToAcademicClass, BASE.Class_70_TEST_1))
    graph.add((BASE.Class_70_TEST_1, BASE.followsTrainingProgram, BASE.TrainingProgram_P1))
    graph.serialize(ontology, format="xml")
    (tmp_path / "ontology.rdf.graph.pkl").unlink(missing_ok=True)
    return RecommendationEngine(str(ontology), max_credits=27, min_credits=1)


def student(passed, semester=4, goal="đúng hạn", specialization="Chưa chọn chuyên ngành"):
    return StudentProfile(student_id="T1", name="SV thử", year_admitted=2024, major="Công Nghệ Thông Tin",
                          current_semester=semester, passed_courses=list(passed), study_goal=goal,
                          specialization=specialization)


def eligible_and_excluded(engine, profile):
    passed, failed = engine._normalize_student_data(profile)
    next_sem = profile.current_semester + 1
    return engine._get_valid_courses(profile, passed, failed, profile.current_semester, next_sem,
                                     1 if next_sem % 2 else 2, profile.study_goal, {}, "standard")


def rules_of(excluded):
    return {c.code: c.failed_rules[0] for c in excluded}


def test_engine_reads_program_curriculum_of_student(engine):
    program = engine.program_curriculum_for("T1")
    assert program["program_id"] == "P1"
    assert program["courses"]["GLOBALELEC"]["kind"] == "required"
    assert program["groups"]["II_2"]["required"] == 6 and program["groups"]["II_2"]["unit"] == "credits"
    assert program["groups"]["II_2"]["start_semester"] == 5
    assert program["groups"]["I_4"]["unit"] == "courses"
    assert program["courses"]["SPE1"]["group"] == "II_2_CNPM"
    assert engine.program_curriculum_for("UNKNOWN") is None


def test_group_electives_respect_prerequisite_and_odd_even_offering(engine):
    # Học kỳ kế tiếp = 5 (kỳ lẻ).
    valid, excluded = eligible_and_excluded(engine, student({"REQ1", "REQ2"}))
    codes, rules = {c.code for c in valid}, rules_of(excluded)
    assert "E1" in codes                           # kỳ 5, mở kỳ lẻ
    assert rules["E2"] == "open_semester"          # chỉ mở kỳ chẵn
    assert rules["E4"] == "prerequisite"           # thiếu PRE9
    assert rules["OUT"] == "not_in_program"
    # Học phần tự chọn theo học kỳ ghi trong CTĐT của chính nó, không theo học kỳ sớm nhất của nhóm (kỳ 5).
    assert rules["E3"] == rules["E5"] == "recommended_semester"   # kỳ 6, kỳ 7
    valid, _ = eligible_and_excluded(engine, student({"REQ1", "REQ2"}, semester=6))   # kế tiếp = 7
    assert {c.code: c.recommended_semester for c in valid if c.code in {"E1", "E3", "E5"}} == {"E1": 5, "E3": 6, "E5": 7}
    ahead, _ = eligible_and_excluded(engine, student({"REQ1", "REQ2"}, goal="học vượt"))
    assert next(c for c in ahead if c.code == "E5").recommended_semester == 7   # học vượt vẫn chọn được, ghi đúng kỳ 7
    # Môn "tự chọn" trong danh mục chung nhưng bắt buộc trong CTĐT này được xếp hạng như môn bắt buộc.
    assert next(c for c in eligible_and_excluded(engine, student({"REQ1", "REQ2"}))[0]
                if c.code == "GLOBALELEC").priority_tier == "mandatory_on_time"


def test_group_electives_wait_for_group_start_semester(engine):
    _, excluded = eligible_and_excluded(engine, student({"REQ1", "REQ2"}, semester=3))  # kế tiếp = 4
    assert rules_of(excluded)["E3"] == "recommended_semester"


def test_completed_group_is_no_longer_recommended(engine):
    _, excluded = eligible_and_excluded(engine, student({"REQ1", "REQ2", "E1", "E3"}, semester=6))
    assert rules_of(excluded)["E5"] == "elective_quota"


def test_beam_search_fills_only_the_remaining_group_credits(engine):
    profile = student({"REQ1", "REQ2", "E1"}, semester=6)  # kế tiếp = 7: E3, E5 đều đến kỳ; còn thiếu 3 TC của nhóm
    valid, _ = eligible_and_excluded(engine, profile)
    passed, _ = engine._normalize_student_data(profile)
    selected, excluded = engine._beam_search_optimize(profile, valid, {}, "đúng hạn", random.Random(1), passed)
    chosen = {c.code for c in selected}
    assert len(chosen & {"E3", "E5"}) == 1
    assert "GLOBALELEC" in chosen
    assert any(c.failed_rules == ["elective_quota"] for c in excluded)


def test_specialization_section_only_for_students_of_that_specialization(engine):
    profile = student({"REQ1", "REQ2"}, specialization="Công nghệ phần mềm")
    valid, excluded = eligible_and_excluded(engine, profile)
    codes, rules = {c.code for c in valid}, rules_of(excluded)
    assert {"SP1", "SPE1", "E1"} <= codes          # phần riêng CNPM + phần chung của ngành
    assert rules["HT1"] == "specialization"         # phần riêng của chuyên ngành khác
    _, excluded = eligible_and_excluded(engine, student({"REQ1", "REQ2"}))
    assert rules_of(excluded)["SP1"] == "specialization"  # chưa chọn chuyên ngành


def test_specialization_and_major_elective_groups_are_filled_independently(engine):
    profile = student({"REQ1", "REQ2", "E1", "E3"}, specialization="Công nghệ phần mềm")  # nhóm chung đã đủ 6 TC
    valid, excluded = eligible_and_excluded(engine, profile)
    assert rules_of(excluded)["E5"] == "elective_quota"
    passed, _ = engine._normalize_student_data(profile)
    selected, _ = engine._beam_search_optimize(profile, valid, {}, "đúng hạn", random.Random(3), passed)
    chosen = {c.code for c in selected}
    assert "SP1" in chosen
    assert len(chosen & {"SPE1", "SPE2"}) == 1      # nhóm CN còn thiếu 3 TC: đúng một môn (môn nào cũng được)


def test_physical_education_group_counts_courses_not_credits(engine):
    _, excluded = eligible_and_excluded(engine, student({"G1", "G2"}))
    assert rules_of(excluded)["G3"] == "elective_quota"   # đã đủ 2 học phần dù 0 tín chỉ
    profile = student({"G1"})
    valid, _ = eligible_and_excluded(engine, profile)
    passed, _ = engine._normalize_student_data(profile)
    selected, _ = engine._beam_search_optimize(profile, valid, {}, "đúng hạn", random.Random(1), passed)
    assert len({c.code for c in selected} & {"G2", "G3"}) == 1


def test_validator_counts_courses_for_course_unit_groups():
    knowledge = SimpleNamespace(program_id="P1", snapshot_id="k", rules_ref="standard-academic-v3",
        elective_groups=(ElectiveGroupPolicy(group_id="I_4", name="GDTC", required_credits=2, unit="courses",
                                             course_credits={"G1": 0, "G2": 0, "G3": 0}),))
    fact = SimpleNamespace(evidence_id="F", triples=(), query_id=None, query_text=None, elective_category=None)
    one_done = SimpleNamespace(completed_courses=frozenset({"G1"}))
    assert elective_quota.evaluate(_plan(["G2"]), "G2", fact, one_done, knowledge, {}).result == "pass"
    assert elective_quota.evaluate(_plan(["G2", "G3"]), "G2", fact, one_done, knowledge, {}).result == "fail"


def _plan(codes):
    versions = KnowledgeVersion(student_version="s", curriculum_version="c", ontology_version="o",
                                rule_version="r", offering_version="f")
    return CandidatePlan(plan_id="p", plan_version="v", request_id="q", student_id="T1", target_term_id="next-term",
                         knowledge_versions=versions, plan_type="balanced",
                         courses=tuple(CandidateCourse(course_code=c, credits=3) for c in codes))


@pytest.mark.parametrize("completed, plan, expected", [
    (set(), ["E1", "E3"], "pass"),             # 0 + 6 - 3 < 6
    (set(), ["E1", "E3", "E5"], "fail"),       # thừa một môn
    ({"E1"}, ["E3"], "pass"),
    ({"E1"}, ["E3", "E5"], "fail"),
    ({"E1", "E3"}, ["E5"], "fail"),            # nhóm đã đủ
    ({"E1", "E3"}, ["REQ1"], "pass"),          # môn bắt buộc của CTĐT: không có hạn ngạch
])
def test_validator_checks_program_group_credits(completed, plan, expected):
    knowledge = SimpleNamespace(program_id="P1", snapshot_id="k", rules_ref="standard-academic-v3",
        elective_groups=(ElectiveGroupPolicy(group_id="TC_CN", name="TC", required_credits=6,
                                             course_credits={c: 3 for c in ("E1", "E2", "E3", "E4", "E5")}),))
    fact = SimpleNamespace(evidence_id="F", triples=(), query_id=None, query_text=None, elective_category="specialization")
    candidate = _plan(plan)
    results = {elective_quota.evaluate(candidate, code, fact, SimpleNamespace(completed_courses=frozenset(completed)),
                                       knowledge, {}).result for code in plan}
    assert results == {expected} if expected == "pass" else "fail" in results


def test_current_class_program_overrides_stale_student_program(engine):
    """Sinh viên chuyển sang lớp khác: theo CTĐT của lớp hiện tại, không giữ CTĐT cũ của nút sinh viên."""
    other = BASE.TrainingProgram_OTHER
    engine.graph.add((BASE.SV_T1, BASE.followsTrainingProgram, other))
    assert engine.program_curriculum_for("T1") is None or engine.program_curriculum_for("T1")["program_id"] != "P1"
    assert engine.program_curriculum_for("T1", "70.TEST-1")["program_id"] == "P1"


def test_program_credit_summary_follows_program_and_specialization(engine):
    # Chung: REQ1, REQ2, GLOBALELEC, PRE9 (12 TC) + tự chọn chung 6 TC; GDTC (I.4) không cộng.
    cnpm = engine.program_credit_summary(student(set(), specialization="Công nghệ phần mềm"))
    assert cnpm == {"program_id": "P1", "total": 18 + 3 + 3, "non_accumulated": {}}      # + SP1 + nhóm tự chọn CN 3 TC
    assert engine.program_credit_summary(student(set(), specialization="Hệ Thống Thông Tin"))["total"] == 18 + 3
    assert engine.program_credit_summary(student(set()))["total"] == 24                  # chưa chọn: chuyên ngành lớn nhất
    engine.course_data["REQ1"]["excluded_from_accumulation"] = True
    assert engine.program_credit_summary(student(set()))["non_accumulated"] == {"REQ1": 3.0}
    outsider = student(set()); outsider.student_id = "UNKNOWN"
    assert engine.program_credit_summary(outsider) is None


def test_prerequisite_chain_follows_the_program(engine):
    engine.course_data["OUT"]["prereqs"] = ["REQ2"]      # học phần ngoài CTĐT cần REQ2
    engine.course_data["HT1"]["prereqs"] = ["REQ2"]      # thuộc chuyên ngành khác
    engine.course_data["REQ2"]["prereqs"] = ["REQ1", "OUT2"]   # OUT2 ngoài CTĐT: không áp dụng
    engine.course_data["OUT2"] = {"name": "OUT2", "credit": 3, "prereqs": [], "recommended_sem": 1}
    result = engine.analyze_prerequisite_path("req2", student(set(), specialization="Công nghệ phần mềm"))
    path = {c["course_code"]: c for c in result["path"]}
    assert result["program_id"] == "P1"
    assert [c["course_code"] for c in result["path"]] == ["REQ1", "REQ2", "E3"]   # không có OUT2, OUT, HT1
    assert [path[c]["relation"] for c in ("REQ1", "REQ2", "E3")] == ["before", "target", "after"]
    assert path["E3"]["recommended_semester"] == 6 and path["E3"]["direct"]       # học kỳ theo CTĐT
    assert path["REQ2"]["missing_prerequisites"] == ["REQ1"]


def test_prerequisite_chain_hides_waived_english_levels(engine):
    for low, high in (("FLS312", "FLS313"), ("FLS313", "FLS314")):
        engine.course_data.setdefault(low, {"name": low, "credit": 4, "prereqs": []})
        engine.course_data[high] = {"name": high, "credit": 4, "prereqs": [low]}
    path = engine.analyze_prerequisite_path("FLS314", student({"FLS313"}))["path"]
    assert [c["course_code"] for c in path] == ["FLS313", "FLS314"]       # chuỗi tiếng Anh là ngoại lệ: bậc ngoài CTĐT vẫn hiện
    path = engine.analyze_prerequisite_path("FLS314", student({"FLS312"}))["path"]
    assert [c["course_code"] for c in path] == ["FLS312", "FLS313", "FLS314"]   # bậc còn thiếu là học phần điều kiện


def test_prerequisite_outside_the_program_does_not_block(engine):
    engine.course_data["REQ1"]["prereqs"] = ["OUT"]
    valid, _ = eligible_and_excluded(engine, student(set()))
    assert "REQ1" in {c.code for c in valid}
    program = engine.program_curriculum_for("T1")
    assert engine.out_of_program_prereqs("REQ1", program) == {"OUT"}
    own = {**program, "courses": {**program["courses"], "REQ1": {**program["courses"]["REQ1"], "prereqs": ["OUT"]}}}
    assert engine._effective_prereqs("REQ1", own) == ["OUT"]               # CTĐT tự khai báo thì giữ
    assert engine._effective_prereqs("REQ1") == ["OUT"]                    # không có CTĐT: theo danh mục


def test_validator_skips_only_prerequisites_truly_outside_the_program():
    from backend.app.schemas.evidence import OntologyFactEvidence
    from backend.app.validation.prerequisite_rule import RULE_VERSION, evaluate_prerequisites
    from backend.app.validation.validator import StandardValidator
    knowledge = SimpleNamespace(program_id="P1", curriculum_courses=frozenset({"X", "IN"}),
                                out_of_program_prerequisites={"X": ("IN", "OUT")})
    skipped = StandardValidator._out_of_program("X", knowledge)
    assert skipped == {"OUT"}
    versions = KnowledgeVersion(student_version="s", curriculum_version="c", ontology_version="o",
                                rule_version=RULE_VERSION, offering_version="f")
    fact = OntologyFactEvidence.model_construct(evidence_id="E", course_code="X", ontology_version="o",
        prerequisite_codes=("IN", "OUT"), triples=(), query_id="Q", query_text="q", captured_at=datetime.now(timezone.utc))
    learner = lambda *done: SimpleNamespace(student_id="T1", student_version="s", completed_courses=frozenset(done))
    assert evaluate_prerequisites(fact, learner(), versions, out_of_program=skipped).rule_result == "Missing: IN"
    passed = evaluate_prerequisites(fact, learner("IN"), versions, out_of_program=skipped)
    assert passed.result == "pass" and "OUT" in passed.rule_result
    assert any(b.variable == "out_of_program_prerequisites" for b in passed.rule_inputs)
