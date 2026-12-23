"""Wrap legacy eligibility decisions without letting it mutate Agent State."""
from backend.app.models.student import StudentProfile
from backend.app.schemas import CourseSpace, EligibilityDecision, KnowledgeSnapshot, StudentSnapshot, ToolCallContext, ToolError, ToolResult
from backend.app.services.recommendation_engine import RecommendationEngine
from backend.app.services.recommendation.plain_reasons import blocking_courses, exclusion_sentence
from ._envelope import fail, now, ok


def build_course_space(context: ToolCallContext, student_snapshot: StudentSnapshot,
                       knowledge_snapshot: KnowledgeSnapshot, profile: StudentProfile,
                       engine: RecommendationEngine) -> ToolResult[CourseSpace]:
    started = now()
    try:
        if hasattr(engine, "get_eligibility_report"):        # kèm học phần bị loại và luật đã loại (để giải thích)
            eligible, excluded, *_ = engine.get_eligibility_report(profile)
        else:                                                  # engine rút gọn (test double) chỉ có danh sách đủ điều kiện
            eligible, excluded = engine.get_eligible_courses(profile)[0], ()
        eligible_by_code = {item.code: item for item in eligible}
        excluded_by_code = {}
        for item in excluded:                       # luật đầu tiên đã loại học phần (bộ xét điều kiện dừng ở luật đó)
            excluded_by_code.setdefault(item.code, item)
        eligible_codes = set(eligible_by_code)
        decisions = []
        bridges = {item.course_code for item in knowledge_snapshot.bridge_courses}
        for code in sorted((knowledge_snapshot.curriculum_courses or frozenset(engine.course_data)) | bridges):
            if code in eligible_codes:
                item = eligible_by_code[code]
                decisions.append(EligibilityDecision(
                    course_code=code, status="eligible", reason_code="BRIDGE_PREREQUISITE" if code in bridges else "ENGINE_ELIGIBLE",
                    priority_score=float(item.total_priority_score),
                    priority_tier=item.priority_tier or None,
                    priority_components=dict(item.priority_components or {}),
                ))
            elif code in student_snapshot.completed_courses:
                decisions.append(EligibilityDecision(
                    course_code=code, status="ineligible", reason_code="ALREADY_COMPLETED",
                    reason_text=exclusion_sentence("already_passed")))
            elif code in excluded_by_code:
                item = excluded_by_code[code]
                rule = (item.failed_rules or ["other"])[0]
                decisions.append(EligibilityDecision(
                    course_code=code, status="ineligible", reason_code=rule.upper(),
                    reason_text=item.reasons[0] if item.reasons else exclusion_sentence(rule, item.detail),
                    blocking_courses=blocking_courses(rule, item.detail)))
            else:
                decisions.append(EligibilityDecision(
                    course_code=code, status="ineligible", reason_code="ENGINE_FILTERED",
                    reason_text=exclusion_sentence("other")))
        output = CourseSpace(snapshot_id=f"space-{student_snapshot.student_id}-{knowledge_snapshot.snapshot_id}", decisions=tuple(decisions))
        return ok(context, "build_course_space", output, started_at=started,
                  knowledge_versions=knowledge_snapshot.versions,
                  source_refs=(knowledge_snapshot.ontology_ref,))
    except Exception as exc:
        return fail(context, "build_course_space", ToolError(code="ELIGIBILITY_ERROR", message=str(exc)), started_at=started)
