"""Kiểm thử SUBSTITUTE, ACCELERATE, GRAD_GAP trên ontology thật; sinh viên tổng hợp theo CTĐT thật (không phụ thuộc dữ liệu sinh viên)."""
import pytest

from backend.app.config import Config
from backend.app.models.student import StudentProfile
from backend.app.qa import find_acceleration, find_graduation_gap, find_substitutes
from backend.app.schemas import FeedbackOperation
from backend.app.services.ontology_evidence_service import EvidenceSourceError, OntologyEvidenceService
from backend.app.services.progress_risk_analyzer import ProgressRiskAnalyzer
from backend.app.services.recommendation_engine import RecommendationEngine

CLASSES = {"CNTT_2023": "65_TTMMT", "CNTT_CLC_2023": "65_CNTT_CLC", "KHMT_2026": "68_KHMT", "HTTTQL_2021": "65_TTQL"}


@pytest.fixture(scope="module")
def engine():
    return RecommendationEngine(Config.ONTOLOGY_PATH)


@pytest.fixture(scope="module")
def service(engine):
    return OntologyEvidenceService(Config.ONTOLOGY_PATH, graph=engine.graph)


def student(cls, semester, passed=(), failed=(), spec="Công nghệ phần mềm", sid="QA_T"):
    return StudentProfile(student_id=sid, name="t", year_admitted=2023, major="Công nghệ thông tin", specialization=spec,
                          current_semester=semester, academic_class=cls, passed_courses=list(passed), failed_courses=list(failed))


def on_track(engine, cls, semester):
    """Sinh viên đã học xong mọi học phần bắt buộc xếp trước `semester`."""
    program = engine._program_for_profile(student(cls, semester))
    return [c for c, e in program["courses"].items()
            if e["kind"] == "required" and engine._program_entry_semester(program, e) < semester]


# ------------------------------------------------------------------ GRAD_GAP
@pytest.mark.parametrize("program_id,cls", CLASSES.items())
def test_graduation_gap_matches_progress_page_and_is_not_truncated(engine, service, program_id, cls):
    st = student(cls, 2)
    gap = find_graduation_gap(engine, service, st, service.ontology_version)
    default = ProgressRiskAnalyzer(engine).progress_by_group(st.__dict__, engine)   # giao diện: cắt 12 môn mỗi nhóm
    assert gap.program_id == program_id and gap.source == "program"
    for ours, theirs in zip(gap.groups, default["groups"]):
        assert ours.key == theirs["key"] and (ours.earned_credits, ours.total_credits) == (theirs["earned_credits"], theirs["total_credits"])
        assert [c.code for c in ours.pending][:12] == [c["code"] for c in theirs["pending_courses"]]
        # không cắt: số môn liệt kê = số môn của nhóm chưa đạt
        assert len(ours.pending) == theirs["total_courses"] - theirs["completed_courses"]
    assert gap.missing_required_codes and not gap.curriculum_complete


def test_graduation_gap_shrinks_when_courses_are_passed(engine, service):
    none = find_graduation_gap(engine, service, student("65_TTMMT", 2), service.ontology_version)
    done = on_track(engine, "65_TTMMT", 5)
    some = find_graduation_gap(engine, service, student("65_TTMMT", 5, done), service.ontology_version)
    assert set(some.missing_required_codes) == set(none.missing_required_codes) - set(done)
    assert some.earned_required_credits > none.earned_required_credits


def test_failed_course_is_a_debt_and_reports_what_it_blocks(engine, service):
    done = on_track(engine, "65_TTMMT", 4)
    failed = next(c for c in done if any(c in engine._effective_prereqs(r, engine._program_for_profile(student("65_TTMMT", 4)))
                                         for r in engine._program_for_profile(student("65_TTMMT", 4))["courses"]))
    gap = find_graduation_gap(engine, service, student("65_TTMMT", 4, [c for c in done if c != failed], [failed]),
                              service.ontology_version)
    assert failed in [d.code for d in gap.debts] and failed in gap.blocking and gap.blocking[failed]
    assert not gap.curriculum_complete


def test_graduation_gap_evidence_and_limits(engine, service):
    st = student("65_TTMMT", 2)
    gap = find_graduation_gap(engine, service, st, service.ontology_version)
    predicates = {t.predicate.split("#")[-1] for t in gap.evidence.triples}
    assert {"programCode", "totalCredits", "hasCurriculumSection", "hasRequiredCourse", "knowledgeBlock"} <= predicates
    members = {t.object for t in gap.evidence.triples if t.predicate.endswith("hasRequiredCourse")}
    for code in gap.missing_required_codes:                     # mỗi môn còn thiếu có bằng chứng thuộc khung
        assert any(m.endswith("#" + code) for m in members), code
    assert gap.not_covered and gap.rule_sources and gap.student_inputs_hash.startswith("sha256:")
    again = find_graduation_gap(engine, service, st, service.ontology_version)
    assert again.evidence.evidence_id == gap.evidence.evidence_id
    other = find_graduation_gap(engine, service, student("65_TTMMT", 2, on_track(engine, "65_TTMMT", 3)), service.ontology_version)
    assert other.student_inputs_hash != gap.student_inputs_hash and other.evidence.evidence_id != gap.evidence.evidence_id


def test_graduation_gap_credits_and_fail_closed(engine, service):
    st = student("65_TTMMT", 2)
    st.total_credits_accumulated = 30
    gap = find_graduation_gap(engine, service, st, service.ontology_version)
    assert gap.program_total_credits and gap.credits_remaining == gap.program_total_credits - 30
    with pytest.raises(EvidenceSourceError, match="STUDENT_PROGRAM_FRAMEWORK_MISSING"):
        find_graduation_gap(engine, service, student("Chưa xếp lớp", 2, sid="NO_SUCH"), service.ontology_version)
    with pytest.raises(EvidenceSourceError, match="version"):
        find_graduation_gap(engine, service, st, "sha256:stale")


# ---------------------------------------------------------------- SUBSTITUTE
def _first_with_status(engine, service, status):
    for program_id, cls in CLASSES.items():
        st = student(cls, 5, on_track(engine, cls, 5))
        program = engine._program_for_profile(st)
        for code, entry in program["courses"].items():
            if entry["kind"] == "elective" and code not in st.passed_courses and code in engine.course_data:
                result = find_substitutes(engine, service, st, code, service.ontology_version)
                if result.status == status:
                    return st, result
    pytest.fail("no scenario with status " + status)


def test_required_course_cannot_be_substituted(engine, service):
    st = student("65_TTMMT", 3)
    program = engine._program_for_profile(st)
    code = next(c for c, e in program["courses"].items() if e["kind"] == "required" and c in engine.course_data)
    result = find_substitutes(engine, service, st, code, service.ontology_version)
    assert result.status == "required_not_substitutable" and result.kind == "required" and not result.candidates
    assert any(t.predicate.endswith("hasRequiredCourse") for t in result.evidence.triples)


def test_course_outside_program_and_passed_course(engine, service):
    st = student("65_TTMMT", 3)
    program = engine._program_for_profile(st)
    outside = next(c for c in engine.course_data if c not in program["courses"])
    assert find_substitutes(engine, service, st, outside, service.ontology_version).status == "not_in_program"
    code = next(c for c, e in program["courses"].items() if e["kind"] == "required" and c in engine.course_data)
    done = student("65_TTMMT", 3, [code])
    assert find_substitutes(engine, service, done, code, service.ontology_version).status == "already_passed"


def test_substitute_candidates_are_same_group_eligible_and_evidenced(engine, service):
    st, result = _first_with_status(engine, service, "substitutable")
    program = engine._program_for_profile(st)
    section = program["courses"][result.course_code]["section"]
    eligible_codes = {c.code for c in engine.get_eligibility_report(student(st.academic_class, st.current_semester, st.passed_courses, spec=st.specialization), study_goal="học vượt")[0]}
    assert result.kind == "elective" and result.group["remaining"] > 0
    for cand in result.candidates:
        assert cand.code != result.course_code and cand.code not in st.passed_courses
        assert program["courses"][cand.code]["section"] == section and program["courses"][cand.code]["kind"] == "elective"
        assert cand.code in eligible_codes and cand.timing in {"on_schedule", "ahead_of_schedule"}
        assert cand.shortfall_vs_original >= 0
        assert {t.predicate.split("#")[-1] for t in cand.evidence["membership"]} >= {"hasCurriculumSection", "hasElectiveCourse"}
        assert cand.evidence["prerequisites"].query_id.startswith("Q_PREREQ") and cand.evidence["offering"].query_id == "Q_SEMESTER_01"
        FeedbackOperation(**result.replace_operation(cand.code))          # đúng schema của pipeline phản hồi
    timings = [c.timing for c in result.candidates]
    assert timings == sorted(timings, key=lambda t: t != "on_schedule")  # đúng tiến độ đứng trước học vượt
    with pytest.raises(EvidenceSourceError):
        result.replace_operation("NOT_A_CANDIDATE")


def test_every_pool_member_is_candidate_or_rejected_with_reason(engine, service):
    st, result = _first_with_status(engine, service, "substitutable")
    program = engine._program_for_profile(st)
    section = program["courses"][result.course_code]["section"]
    pool = {c for c, e in program["courses"].items()
            if e["kind"] == "elective" and e.get("section") == section and c != result.course_code and c not in st.passed_courses}
    seen = {c.code for c in result.candidates} | {r.code for r in result.rejected}
    assert pool <= seen
    assert all(r.rules for r in result.rejected)


def test_no_alternatives_when_none_eligible_and_rejection_reasons_come_from_engine(engine, service):
    st, result = _first_with_status(engine, service, "no_alternatives")
    assert not result.candidates and result.rejected
    # Lý do loại là của engine (quy tắc + câu giải thích), không phải do tool tự nghĩ ra.
    assert all(r.rules for r in result.rejected)
    assert any(r.reasons for r in result.rejected)


def test_group_already_satisfied_when_group_is_full(engine, service):
    cls = "65_TTMMT"
    st0 = student(cls, 5, on_track(engine, cls, 5))
    program = engine._program_for_profile(st0)
    group = next(g for g in program["groups"].values() if g["unit"] == "credits" and g["block"] == "II.1")
    members = sorted(group["courses"] & set(engine.course_data))
    filled, total = [], 0.0
    for c in members:
        if total >= group["required"]: break
        filled.append(c); total += engine._group_weight(group, c)
    spare = next(c for c in members if c not in filled)
    st = student(cls, 5, on_track(engine, cls, 5) + filled)
    result = find_substitutes(engine, service, st, spare, service.ontology_version)
    assert result.status == "group_already_satisfied" and result.group["remaining"] <= 0


def test_substitute_is_deterministic_and_fails_closed(engine, service):
    st, result = _first_with_status(engine, service, "substitutable")
    again = find_substitutes(engine, service, st, result.course_code, service.ontology_version)
    assert [c.code for c in again.candidates] == [c.code for c in result.candidates]
    with pytest.raises(EvidenceSourceError, match="unknown"):
        find_substitutes(engine, service, st, "ZZZ999", service.ontology_version)
    with pytest.raises(EvidenceSourceError, match="STUDENT_PROGRAM_FRAMEWORK_MISSING"):
        find_substitutes(engine, service, student("Chưa xếp lớp", 3, sid="NO_SUCH"), result.course_code, service.ontology_version)


# ---------------------------------------------------------------- ACCELERATE
def _accel(engine, service, cls="65_TTMMT", semester=2, **kw):
    return find_acceleration(engine, service, student(cls, semester, on_track(engine, cls, semester)), service.ontology_version, **kw)


def test_acceleration_candidates_are_ahead_of_schedule_only(engine, service):
    cls, semester = "65_TTMMT", 2
    st = student(cls, semester, on_track(engine, cls, semester))
    result = find_acceleration(engine, service, st, service.ontology_version)
    on_schedule = {c.code for c in engine.get_eligibility_report(student(cls, semester, st.passed_courses, spec=st.specialization), study_goal="đúng hạn")[0]}
    assert result.candidates and result.next_semester == semester + 1
    for c in result.candidates:
        assert c.code not in on_schedule and c.recommended_semester > result.next_semester
        assert c.semesters_ahead == c.recommended_semester - result.next_semester
        assert c.evidence["prerequisites"].triples is not None and c.evidence["offering"].query_id == "Q_SEMESTER_01"
        assert {t.predicate.split("#")[-1] for t in c.evidence["membership"]} >= {"hasCurriculumSection"}


def test_acceleration_plans_respect_credit_ceiling_and_are_consistent(engine, service):
    result = _accel(engine, service)
    assert result.baseline_credits <= result.credit_max and result.accelerated_credits <= result.credit_max
    assert result.credit_headroom == result.credit_max - result.baseline_credits
    gained = set(result.accelerated_courses) - set(result.baseline_courses)
    assert gained == set(result.added_in_plan) | set(result.added_other) and not set(result.added_in_plan) & set(result.added_other)
    assert set(result.dropped) == set(result.baseline_courses) - set(result.accelerated_courses)
    assert not set(result.added_other) & {c.code for c in result.candidates}   # chỉ là môn đúng tiến độ bị đổi
    assert set(result.added_in_plan) <= {c.code for c in result.candidates}
    low = _accel(engine, service, target_credits=12)
    assert low.accelerated_credits <= 12


def test_acceleration_operations_match_feedback_schema(engine, service):
    result = _accel(engine, service)
    ops = result.operations()
    assert ops[0] == {"kind": "change_goal", "goal": "accelerated"} and len(ops) == 1 + len(result.added_in_plan)
    for op in ops: FeedbackOperation(**op)
    pick = result.candidates[0].code
    assert result.operations([pick])[1] == {"kind": "add", "course_code": pick}
    with pytest.raises(EvidenceSourceError):
        result.operations(["NOT_A_CANDIDATE"])


def test_acceleration_is_deterministic_and_does_not_change_student(engine, service):
    st = student("65_TTMMT", 2, on_track(engine, "65_TTMMT", 2))
    a = find_acceleration(engine, service, st, service.ontology_version)
    b = find_acceleration(engine, service, st, service.ontology_version)
    assert (a.baseline_courses, a.accelerated_courses, [c.code for c in a.candidates]) == \
           (b.baseline_courses, b.accelerated_courses, [c.code for c in b.candidates])
    assert st.study_goal == "đúng hạn"
    with pytest.raises(EvidenceSourceError, match="version"):
        find_acceleration(engine, service, st, "sha256:stale")
    with pytest.raises(EvidenceSourceError, match="STUDENT_PROGRAM_FRAMEWORK_MISSING"):
        find_acceleration(engine, service, student("Chưa xếp lớp", 2, sid="NO_SUCH"), service.ontology_version)
