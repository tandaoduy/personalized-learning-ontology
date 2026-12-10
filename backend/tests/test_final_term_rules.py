"""Final-term rules: remaining-pool credit-minimum exemption and graduation-debt gate."""
import json

from backend.app.schemas import CandidatePlan, KnowledgeVersion
from backend.app.validation.rules import credit_limit

VERSIONS = KnowledgeVersion(student_version="s1", curriculum_version="c1", ontology_version="o1",
                            rule_version="r1", offering_version="f1")


def plan(*codes, credits=3):
    return CandidatePlan(plan_id="p1", plan_version="1", request_id="r1", student_id="S", target_term_id="t1",
                         knowledge_versions=VERSIONS, plan_type="safe",
                         courses=[dict(course_code=c, credits=credits) for c in codes])


def bindings(record):
    return {b.variable: b.value for b in record.rule_inputs}


def test_plan_registering_whole_small_pool_is_exempt():
    record = credit_limit.evaluate(plan("A", "B", "C"), "A", min_credits=10, max_credits=27,
                                   available_course_codes=frozenset({"A", "B", "C"}))
    assert record.result == "pass"
    inputs = bindings(record)
    assert float(inputs["effective_min_credits"]) == 9
    assert float(inputs["min_credits"]) == 10  # the policy minimum itself is unchanged
    assert json.loads(inputs["min_credit_exemption"]) == credit_limit.MIN_CREDIT_EXEMPTION_ID
    assert json.loads(inputs["available_course_codes"]) == ["A", "B", "C"]


def test_plan_leaving_an_eligible_course_out_is_not_exempt():
    record = credit_limit.evaluate(plan("A", "B"), "A", min_credits=10, max_credits=27,
                                   available_course_codes=frozenset({"A", "B", "C"}))
    assert record.result == "fail"
    assert record.rule_result == "CREDIT_BELOW_MINIMUM"
    assert "effective_min_credits" not in bindings(record)


def test_no_pool_means_no_exemption():
    record = credit_limit.evaluate(plan("A", "B", "C"), "A", min_credits=10, max_credits=27)
    assert record.result == "fail"
    assert record.rule_result == "CREDIT_BELOW_MINIMUM"


def test_plan_meeting_minimum_records_no_exemption():
    record = credit_limit.evaluate(plan("A", "B", "C", "D"), "A", min_credits=10, max_credits=27,
                                   available_course_codes=frozenset({"A", "B", "C", "D"}))
    assert record.result == "pass"
    assert "min_credit_exemption" not in bindings(record)


def _graduation_course():
    return {
        "name": "Đồ án tốt nghiệp(CNTT)", "credit": 10, "prereqs": [],
        "openSemesterType": 3, "recommended_sem": 8,
        "specializations": [], "majors": [],
        "is_required_major": True, "is_required_specialization": False,
        "is_elective_major": False, "is_elective_specialization": False,
    }


def test_graduation_course_blocked_while_failed_course_outstanding(recommendation_engine, student):
    recommendation_engine.course_data = {"INT6901": _graduation_course(), "OLD": dict(_graduation_course(), name="Môn nợ")}
    valid, excluded = recommendation_engine._get_valid_courses(
        student, set(), {"OLD"}, current_sem=7, next_sem=8, sem_type=2, study_goal="đúng hạn"
    )
    assert "INT6901" not in [course.code for course in valid]
    assert any(item.code == "INT6901" and item.failed_rules == ["graduation_debt"] for item in excluded)


def test_graduation_course_allowed_without_failed_courses(recommendation_engine, student):
    recommendation_engine.course_data = {"INT6901": _graduation_course()}
    valid, _ = recommendation_engine._get_valid_courses(
        student, set(), set(), current_sem=7, next_sem=8, sem_type=2, study_goal="đúng hạn"
    )
    assert [course.code for course in valid] == ["INT6901"]
