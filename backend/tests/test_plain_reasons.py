"""Lý do "vì sao học phần chưa được đề xuất" bằng lời dễ hiểu: trang Kế hoạch học tập và chatbot dùng chung một bộ câu.

Câu lý do chỉ diễn đạt lại luật + dữ kiện của bộ xét điều kiện; không được in mã luật (prerequisite, ENGINE_FILTERED, ...)
hay thuật ngữ kỹ thuật cho sinh viên.
"""
import re

import pytest

from backend.app.capabilities.eligibility import build_course_space
from backend.app.config import Config
from backend.app.models.student import CourseAttempt, StudentProfile
from backend.app.qa import QAToolRouter
from backend.app.qa.answer import compose
from backend.app.qa.course_status import PlanRef, explain_course_status
from backend.app.services.grounded_explanation_service import RISK_VI, STRATEGY_VI
from backend.app.services.ontology_evidence_service import OntologyEvidenceService
from backend.app.services.recommendation.plain_reasons import (RULE_LABELS, blocking_courses, default_course_fmt,
                                                               exclusion_clause, exclusion_sentence)
from backend.app.services.recommendation_engine import RecommendationEngine

TECHNICAL = re.compile(r"[a-z]+_[a-z_]+|ENGINE_|ELIGIB|\bnull\b|\bNone\b")


@pytest.fixture(scope="module")
def engine():
    return RecommendationEngine(Config.ONTOLOGY_PATH)


@pytest.fixture(scope="module")
def service(engine):
    return OntologyEvidenceService(Config.ONTOLOGY_PATH, graph=engine.graph)


def student(**kw):
    base = dict(student_id="004", name="Sinh viên 04", year_admitted=2023, major="Công nghệ thông tin",
                specialization="Công nghệ phần mềm", current_semester=5, academic_class="65.CNTT-1")
    return StudentProfile(**{**base, **kw})


@pytest.fixture
def failed_prereq_student():
    """Rớt INS326 (Cấu trúc dữ liệu và giải thuật): các môn cần INS326 phải được giải thích "vì chưa đạt INS326"."""
    attempt = CourseAttempt(course_code="INS326", course_name="CTDL", grade=3.0, status="Chưa đạt", semester_taken=3,
                            attempt_number=1, academic_year="2024-2025")
    return student(passed_courses=["SOT315", "MAT327"], failed_courses=["INS326"], course_attempts=[attempt])


# ----------------------------------------------------------------------------- bộ câu
def test_prerequisite_sentence_names_the_course_to_pass_first():
    fmt = default_course_fmt({"MAT201": "Toán rời rạc", "SOT301": {"name": "Nhập môn lập trình"}})
    detail = {"failed": ["MAT201"], "missing": ["SOT301"]}
    text = exclusion_sentence("prerequisite", detail, course=fmt)
    assert text == ("Chưa đạt học phần tiên quyết Toán rời rạc (MAT201), cần học lại cho đạt trước; "
                    "chưa học học phần tiên quyết Nhập môn lập trình (SOT301), cần học và đạt trước.")
    assert exclusion_clause("prerequisite", {"failed": ["MAT201"]}, who="em", course=fmt).startswith(
        "em chưa đạt học phần tiên quyết Toán rời rạc (MAT201)")
    assert blocking_courses("prerequisite", detail) == ("MAT201", "SOT301")


@pytest.mark.parametrize("rule", sorted(RULE_LABELS) + ["something_new"])
def test_every_rule_reads_as_plain_vietnamese(rule):
    for who in (None, "bạn", "sinh viên"):
        text = exclusion_sentence(rule, {}, who=who)
        assert text[0].isupper() and text.endswith(".") and not TECHNICAL.search(text), text
    assert not TECHNICAL.search(RULE_LABELS.get(rule, "Lý do khác"))


def test_engine_reasons_are_plain_and_carry_detail(engine, failed_prereq_student):
    _, excluded, *_ = engine.get_eligibility_report(failed_prereq_student)
    assert excluded
    for item in excluded:
        assert len(item.reasons) == 1 and not TECHNICAL.search(item.reasons[0]), (item.code, item.reasons)
    blocked = [e for e in excluded if e.failed_rules == ["prerequisite"] and "INS326" in e.detail.get("failed", ())]
    assert blocked, "học phần cần INS326 phải bị loại vì tiên quyết chưa đạt"
    assert "Chưa đạt học phần tiên quyết" in blocked[0].reasons[0] and "(INS326)" in blocked[0].reasons[0]


def test_agent_course_space_explains_ineligible_courses(engine, failed_prereq_student, monkeypatch):
    from types import SimpleNamespace
    from backend.app.capabilities import eligibility as cap
    monkeypatch.setattr(cap, "ok", lambda context, name, output, **kw: output)      # lấy thẳng CourseSpace
    snapshot = SimpleNamespace(completed_courses=frozenset(failed_prereq_student.passed_courses), student_id="004")
    knowledge = SimpleNamespace(bridge_courses=(), curriculum_courses=frozenset(engine.course_data), snapshot_id="k",
                                versions=None, ontology_ref="onto")
    space = build_course_space(None, snapshot, knowledge, failed_prereq_student, engine)
    ineligible = [d for d in space.decisions if d.status == "ineligible"]
    assert ineligible and all(d.reason_text and not TECHNICAL.search(d.reason_text) for d in ineligible)
    assert not any(d.reason_code == "ENGINE_FILTERED" for d in ineligible)     # mọi học phần bị loại đều có luật cụ thể
    blocked = [d for d in ineligible if d.reason_code == "PREREQUISITE" and "INS326" in d.blocking_courses]
    assert blocked and blocked[0].reason_text.startswith("Chưa đạt học phần tiên quyết")


# ----------------------------------------------------------------------------- chatbot
def test_chatbot_says_why_a_course_is_not_proposed(engine, service, failed_prereq_student):
    _, excluded, *_ = engine.get_eligibility_report(failed_prereq_student)
    target = next(e.code for e in excluded if e.failed_rules == ["prerequisite"] and "INS326" in e.detail.get("failed", ()))
    names = {c: d.get("name") for c, d in engine.course_data.items()}
    router = QAToolRouter(engine, service)
    answer = compose(router.answer(failed_prereq_student, f"Vì sao môn {target} không được đề xuất?"), names, engine.course_data)
    assert answer.verified and not answer.refused, answer.violations
    assert answer.text.startswith(f"{target} – ") and "chưa được đề xuất cho học kỳ 6 vì bạn chưa đạt học phần tiên quyết INS326" in answer.text
    assert not TECHNICAL.search(answer.text)
    assert any(e.source == "ontology" for e in answer.evidence)          # tiên quyết có bằng chứng từ ontology
    # câu viết tắt "sao không có môn X" cũng được hiểu là hỏi lý do
    short = compose(router.answer(failed_prereq_student, f"sao không có môn {target} trong kế hoạch"), names, engine.course_data)
    assert short.parts[0].intent == "WHY_PLAN" and "vì bạn chưa đạt" in short.text


def test_chatbot_passed_and_eligible_courses(engine, service, failed_prereq_student):
    v = service.ontology_version
    passed = explain_course_status(engine, service, failed_prereq_student, "SOT315", v)
    assert passed.status == "already_passed"
    eligible, *_ = engine.get_eligibility_report(failed_prereq_student)
    code = eligible[0].code
    assert explain_course_status(engine, service, failed_prereq_student, code, v).status == "eligible_no_plan"
    other = next(c.code for c in eligible[1:])
    plan = PlanRef("run", "plan", "sha256:" + "0" * 64, ((other, 3.0),), {code: 1.0, other: 50.0})
    status = explain_course_status(engine, service, failed_prereq_student, code, v, plan)
    assert status.status == "eligible_not_in_plan" and status.lower_priority is True


def test_advisor_wording_refers_to_the_student(engine, service, failed_prereq_student):
    from backend.app.qa.answer import Section, compose_sections
    from backend.app.qa.students import StudentRef
    _, excluded, *_ = engine.get_eligibility_report(failed_prereq_student)
    target = next(e.code for e in excluded if e.failed_rules == ["prerequisite"])
    router = QAToolRouter(engine, service)
    response = router.answer(failed_prereq_student, f"Vì sao môn {target} không được đề xuất?")
    names = {c: d.get("name") for c, d in engine.course_data.items()}
    ref = StudentRef("004", "Sinh viên 04", "65.CNTT-1")
    answer = compose_sections(response.question, [Section(ref, response)], names, engine.course_data)
    assert answer.verified and "vì sinh viên chưa" in answer.text and "bạn" not in answer.text.split("vì", 1)[1]


# ----------------------------------------------------------------------------- lời giải thích kế hoạch
def test_plan_claims_have_no_raw_scores_or_codes():
    from backend.app.services import grounded_explanation_service as g
    assert g.TEMPLATE_VERSION == "grounded-explanation-vi-v2"
    assert set(RISK_VI) == {"low", "medium", "high"} and set(STRATEGY_VI) == {"safe", "balanced", "accelerated"}
    source = open(g.__file__, encoding="utf-8").read()
    assert ":.4f" not in source and "chiến lược {strategy}" not in source


# ----------------------------------------------------------------------------- học vượt: phải có kết luận
def _accel(**kw):
    from backend.app.qa.accelerate import AccelerationResult, AheadCourse
    course = AheadCourse(code="SOT389", name="Xử lý ảnh", credits=3.0, recommended_semester=7, semesters_ahead=1,
                         corequisites=(), reasons=(), in_accelerated_plan=True, fits_with_baseline=True,
                         plan_credits_if_added=16.0, evidence={})
    base = dict(program_id="P", next_semester=6, credit_min=10.0, credit_max=27.0, baseline_courses=("A",),
                baseline_credits=13.0, accelerated_courses=("A", "SOT389"), accelerated_credits=16.0, credit_headroom=14.0,
                candidates=(course,), added_other=(), dropped=(), rule_sources=())
    return AccelerationResult(**{**base, **kw})


def test_acceleration_answer_starts_with_a_conclusion():
    from backend.app.qa.answer import _Writer, _accelerate
    w = _Writer({"SOT389": "Xử lý ảnh"})
    text = _accelerate(w, _accel())
    assert text.startswith("Kết luận: có, bạn có thể đăng ký thêm môn để học vượt trong học kỳ 6")
    assert "học vượt SOT389" in text and "Tăng tốc" in text
    owed = _accelerate(_Writer({}), _accel(retakes=("MAT327",)))
    assert "Lưu ý: bạn đang nợ 1 học phần (MAT327). Nên ưu tiên học lại cho đạt môn này trước" in owed
    none = _accelerate(_Writer({}), _accel(candidates=()))
    assert none.startswith("Kết luận: học kỳ 6 bạn chưa học vượt được")
    full = _accelerate(_Writer({}), _accel(credit_headroom=0.0))
    assert full.startswith("Kết luận: học kỳ 6 bạn chưa thêm được môn học vượt") and "Tăng tốc" not in full


def test_real_acceleration_answer_is_verified_and_concludes(engine, service, failed_prereq_student):
    names = {c: d.get("name") for c, d in engine.course_data.items()}
    question = "học kỳ tới mình có nên đăng ký thêm môn để ra trường sớm không"
    answer = compose(QAToolRouter(engine, service).answer(failed_prereq_student, question), names, engine.course_data)
    assert answer.parts[0].intent == "ACCELERATE" and answer.verified, answer.violations
    assert answer.text.startswith("Kết luận: ") and "INS326" in answer.text          # nhắc môn đang nợ
