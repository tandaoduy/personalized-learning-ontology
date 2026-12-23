"""WHY_PLAN cho một học phần KHÔNG có trong kế hoạch: "Vì sao môn B chưa được đề xuất?".

Công cụ không tự xét điều kiện. Nó đọc quyết định của bộ xét điều kiện (RecommendationEngine.get_eligibility_report,
cũng là nguồn của bước build_course_space trong Agent): học phần bị loại ở luật nào và dữ kiện của luật đó (môn tiên
quyết chưa đạt, học kỳ mở lớp, nhóm tự chọn, ...). Câu trả lời được diễn đạt bằng services/recommendation/plain_reasons.py,
cùng câu với trang Kế hoạch học tập.

- Học phần đã đạt / ngoài CTĐT: nói rõ.
- Học phần không đủ điều kiện: nêu luật đã loại nó (kèm bằng chứng tiên quyết từ ontology khi luật là tiên quyết).
- Học phần đủ điều kiện nhưng không có trong kế hoạch đã lập: so mức ưu tiên của nó với các môn trong kế hoạch (mức ưu
  tiên do bước build_course_space của lần chạy Agent ghi lại).
- Chưa có kế hoạch: chỉ nói học phần đủ điều kiện, không đoán nó có được xếp hay không.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from backend.app.qa.program_context import check_snapshot, resolve_student_program
from backend.app.schemas import OntologyFactEvidence
from backend.app.services.ontology_evidence_service import EvidenceSourceError
from backend.app.services.recommendation.constants import EQUIVALENT_COURSES
from backend.app.services.recommendation.plain_reasons import blocking_courses

OUT_OF_PROGRAM_RULES = frozenset({"not_in_program", "not_in_curriculum", "major", "noise_course"})
RULE_SOURCE = "RecommendationEngine.get_eligibility_report"


@dataclass(frozen=True)
class PlanRef:
    """Kế hoạch đề xuất của lần chạy Agent gần nhất (đã qua StandardValidator)."""
    run_id: str
    plan_id: str
    plan_hash: str
    courses: tuple[tuple[str, float], ...]
    priorities: dict = field(default_factory=dict)      # mã học phần -> mức ưu tiên của build_course_space
    groups: tuple = ()                                   # (tên nhóm tự chọn, các mã học phần) trong snapshot của lần chạy

    @property
    def codes(self) -> frozenset[str]:
        return frozenset(code for code, _ in self.courses)

    @property
    def credits(self) -> float:
        return sum(c for _, c in self.courses)


@dataclass(frozen=True)
class CourseStatus:
    code: str
    name: str | None
    status: str          # already_passed | not_in_program | not_eligible | eligible_not_in_plan | eligible_no_plan
    rule: str | None     # luật đã loại học phần (khi not_eligible / not_in_program)
    detail: dict
    program_id: str
    next_semester: int
    blocking: tuple[str, ...]            # học phần mà lý do nhắc tới (môn tiên quyết chưa đạt, ...)
    names: dict                          # tên của `blocking`
    plan: PlanRef | None
    lower_priority: bool | None          # đủ điều kiện, không có trong kế hoạch: mức ưu tiên thấp hơn mọi môn trong kế hoạch?
    prerequisite_evidence: OntologyFactEvidence | None
    same_group: tuple[str, tuple[str, ...]] | None = None   # (tên nhóm tự chọn, môn cùng nhóm đã có trong kế hoạch)
    rule_source: str = RULE_SOURCE


def plan_ref(run_result: dict | None, plan) -> PlanRef | None:
    """`plan`: PlanExplanation của kế hoạch đề xuất (đã kiểm toàn vẹn bởi why_plan.explain_plan)."""
    if not run_result or plan is None:
        return None
    priorities = {d.get("course_code"): d.get("priority_score")
                  for d in (run_result.get("course_space") or {}).get("decisions") or ()
                  if isinstance(d, dict) and d.get("priority_score") is not None}
    snapshot = (run_result.get("knowledge_context") or {}).get("knowledge_snapshot") or {}
    groups = tuple((g.get("name") or g.get("group_id"), tuple(sorted(g.get("course_credits") or {})))
                   for g in snapshot.get("elective_groups") or () if isinstance(g, dict))
    return PlanRef(plan.run_id, plan.plan_id, plan.plan_hash, plan.courses, priorities, groups)


def explain_course_status(engine, service, student, course_code: str, expected_ontology_version: str,
                          plan: PlanRef | None = None) -> CourseStatus:
    check_snapshot(engine, service, expected_ontology_version)
    code = engine._normalize_course_code(course_code)
    if code not in engine.course_data:
        raise EvidenceSourceError("Course code is unknown: " + code)
    resolved = resolve_student_program(engine, student)
    name = engine.course_data[code].get("name")
    base = dict(code=code, name=name, program_id=resolved.program_id, next_semester=max(1, student.current_semester) + 1,
                plan=plan, prerequisite_evidence=None)

    def done(status, rule=None, detail=None, lower=None, evidence=None, same_group=None):
        detail = dict(detail or {})
        blocking = blocking_courses(rule, detail) if rule else ()
        mentioned = blocking + (same_group[1] if same_group else ())
        names = {c: engine.course_data.get(c, {}).get("name") for c in mentioned}
        return CourseStatus(status=status, rule=rule, detail=detail, blocking=blocking, names=names,
                            lower_priority=lower, same_group=same_group, **{**base, "prerequisite_evidence": evidence})

    passed = {EQUIVALENT_COURSES.get(c.strip().upper(), c.strip().upper()) for c in student.passed_courses}
    if code in passed:
        return done("already_passed")
    eligible, excluded, *_ = engine.get_eligibility_report(student)
    eligible_codes = {c.code for c in eligible}
    if code in eligible_codes:
        if plan is None:
            return done("eligible_no_plan")
        if code in plan.codes:                       # router dùng explain_plan cho môn có trong kế hoạch
            raise EvidenceSourceError("Course is in the plan: " + code)
        # Môn tự chọn cùng nhóm với một môn đã có trong kế hoạch: kế hoạch chỉ cần chọn đủ phần còn thiếu của nhóm.
        for group_name, members in plan.groups:
            if code in members:
                chosen = tuple(sorted(plan.codes & set(members)))
                if chosen:
                    return done("eligible_not_in_plan", same_group=(group_name, chosen))
        own = plan.priorities.get(code)
        in_plan = [plan.priorities[c] for c in plan.codes if c in plan.priorities]
        lower = (own < min(in_plan)) if own is not None and in_plan else None
        return done("eligible_not_in_plan", lower=lower)
    item = next((e for e in excluded if e.code == code), None)
    rule = (item.failed_rules or ["other"])[0] if item else "other"
    detail = item.detail if item else {}
    if rule in OUT_OF_PROGRAM_RULES:
        return done("not_in_program", rule, detail)
    if rule == "already_passed":
        return done("already_passed")
    evidence = None
    if rule == "prerequisite":
        try:
            evidence = service.get_prerequisite_evidence(code, expected_ontology_version, resolved.program_id)
        except EvidenceSourceError:
            evidence = None          # vẫn nêu lý do; bằng chứng là kết quả của bộ xét điều kiện
    return done("not_eligible", rule, detail, evidence=evidence)
