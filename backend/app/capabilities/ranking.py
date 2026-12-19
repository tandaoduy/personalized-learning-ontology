"""M4 ranking and diversity capability."""
from backend.app.models.student import StudentProfile
from backend.app.schemas import PlanningRequest, RankingContext, RankingResult, RiskBatch, ToolCallContext, ToolError, ToolResult, ValidatedPlan
from backend.app.services.plan_ranking_service import build_plan_features, rank_valid_plans
from ._envelope import fail, now, ok


def rank_plans(context: ToolCallContext, plans: tuple[ValidatedPlan, ...], risks: RiskBatch,
               ranking_context: RankingContext, request: PlanningRequest,
               profile: StudentProfile, engine) -> ToolResult[RankingResult]:
    started = now()
    try:
        if risks.context_hash != ranking_context.content_hash:
            raise ValueError("STALE_RISK_CONTEXT")
        by_hash = {item.plan_hash: item for item in risks.results}
        if set(by_hash) != {item.candidate_hash for item in plans}:
            raise ValueError("RISK_POOL_MISMATCH")
        course_metadata = _schedule_metadata(engine, profile)
        rows = []
        for plan in plans:
            risk = by_hash[plan.candidate_hash]
            raw = build_plan_features(plan, risk, ranking_context, request,
                current_semester=profile.current_semester, completed_courses=profile.passed_courses,
                course_metadata=course_metadata)
            rows.append((plan, raw, ranking_context.source_refs, risk))
        output = rank_valid_plans(rows, request_id=request.request_id,
            knowledge_versions=ranking_context.knowledge_versions,
            context_hash=ranking_context.content_hash)
        return ok(context, "rank_valid_plans", output, started_at=started,
            knowledge_versions=ranking_context.knowledge_versions,
            source_refs=ranking_context.source_refs)
    except Exception as exc:
        return fail(context, "rank_valid_plans", ToolError(code="RANKING_ERROR", message=str(exc)),
            started_at=started)


def _schedule_metadata(engine, profile):
    """Học kỳ khuyến nghị dùng cho goal_fit: sinh viên có khung CTĐT riêng dùng vị trí học kỳ trong khung,
    giống bộ sinh phương án (học phần mới của Phòng Đào tạo không có recommendedInSemester kiểu cũ)."""
    program = engine._program_for_profile(profile) if hasattr(engine, "_program_for_profile") else None
    if not program:
        return engine.course_data
    program, _ = engine.with_english_bridge(program, *engine._normalize_student_data(profile))
    data = dict(engine.course_data)
    for code, entry in program["courses"].items():
        if code in data:
            data[code] = {**data[code], "recommended_sem": engine._program_entry_semester(program, entry)}
    return data
