"""QA tool ACCELERATE: "Tôi có thể học vượt những môn nào?" theo CTĐT của sinh viên.

"Học vượt" = môn sinh viên đã đủ điều kiện nhưng khung CTĐT xếp ở học kỳ sau. Engine đã có hai chế độ lọc
(study_goal "đúng hạn" / "học vượt"); tool so sánh hai danh sách đủ điều kiện:
    ứng viên học vượt = đủ điều kiện(học vượt) trừ đi đủ điều kiện(đúng hạn)
rồi chạy cùng Beam Search như pipeline (seed 42, mô phỏng capabilities/generation.py) để biết kế hoạch đúng tiến độ
và kế hoạch học vượt khác nhau những môn nào (môn học vượt thêm vào, môn tự chọn bị đổi, môn bị bỏ) và còn bao nhiêu
tín chỉ trong trần quy chế.
Kết quả chỉ là gợi ý: áp dụng phải đi qua pipeline (đổi mục tiêu `change_goal` + `add`) để StandardValidator và
phân tích rủi ro chạy lại.
"""
from __future__ import annotations

import random
from copy import deepcopy
from dataclasses import dataclass, replace as dc_replace

from backend.app.qa.constraints import check_selection, require_valid, with_corequisites
from backend.app.qa.program_context import check_snapshot, course_evidence, resolve_student_program
from backend.app.services.ontology_evidence_service import EvidenceSourceError, OntologyEvidenceService

SEED = 42
BEAM_INPUT_LIMIT = 24   # giống capabilities/generation.py: ranked[:24]
RULE_SOURCES = ("RecommendationEngine.get_eligibility_report", "RecommendationEngine._beam_search_optimize")


@dataclass(frozen=True)
class AheadCourse:
    code: str
    name: str
    credits: float
    recommended_semester: int
    semesters_ahead: int
    corequisites: tuple[str, ...]
    reasons: tuple[str, ...]
    in_accelerated_plan: bool
    fits_with_baseline: bool                 # thêm môn này (và môn song hành) vào kế hoạch đúng tiến độ vẫn thỏa mọi ràng buộc và <= trần tín chỉ
    plan_credits_if_added: float
    evidence: dict


@dataclass(frozen=True)
class AccelerationResult:
    program_id: str
    next_semester: int
    credit_min: float
    credit_max: float
    baseline_courses: tuple[str, ...]        # kế hoạch đúng tiến độ
    baseline_credits: float
    accelerated_courses: tuple[str, ...]     # kế hoạch học vượt dưới trần tín chỉ
    accelerated_credits: float
    credit_headroom: float                   # tín chỉ còn thêm được so với trần: credit_max - baseline_credits
    candidates: tuple[AheadCourse, ...]      # mọi môn có thể học vượt
    added_other: tuple[str, ...]             # môn không phải học vượt nhưng kế hoạch học vượt chọn thêm (đổi tự chọn)
    dropped: tuple[str, ...]                 # môn của kế hoạch đúng tiến độ bị bỏ khỏi kế hoạch học vượt
    rule_sources: tuple[str, ...]
    retakes: tuple[str, ...] = ()            # môn đang nợ (đã rớt, chưa học lại đạt): để nhắc khi kết luận có nên học vượt

    @property
    def added_in_plan(self) -> tuple[str, ...]:
        """Môn học vượt (xếp kỳ sau) có trong kế hoạch học vượt."""
        return tuple(c.code for c in self.candidates if c.in_accelerated_plan)

    def operations(self, codes=None) -> list[dict]:
        """Thao tác cho FeedbackRequest.operations: đổi mục tiêu sang học vượt rồi thêm các môn đã chọn."""
        chosen = list(codes) if codes is not None else list(self.added_in_plan)
        allowed = {c.code: c for c in self.candidates}
        if set(chosen) - set(allowed):
            raise EvidenceSourceError("Course is not a verified acceleration candidate")
        if any(not allowed[c].fits_with_baseline for c in chosen):
            raise EvidenceSourceError("QA_PLAN_CONSTRAINT_VIOLATION:candidate_does_not_fit:" + ",".join(c for c in chosen if not allowed[c].fits_with_baseline))
        # Cộng dồn tăng thêm của từng môn (đã gồm môn song hành; môn song hành dùng chung bị đếm lặp nên chỉ chặt hơn, không lỏng hơn).
        total = self.baseline_credits + sum(allowed[c].plan_credits_if_added - self.baseline_credits for c in chosen)
        if total > self.credit_max:
            raise EvidenceSourceError(f"QA_PLAN_CONSTRAINT_VIOLATION:credit_limit:{total:g}>{self.credit_max:g}")
        return [{"kind": "change_goal", "goal": "accelerated"}] + [{"kind": "add", "course_code": c} for c in chosen]


def _plan(engine, student, goal: str, credit_cap):
    """Một lần Beam Search như generate_candidates (offset 0)."""
    profile = dc_replace(student, study_goal=goal)
    eligible, _, passed, counts, resolved_goal, _ = engine.get_eligibility_report(profile)
    eligible = sorted(eligible, key=lambda item: item.code)
    rng = random.Random(SEED)
    ranked = engine._random_select_electives(deepcopy(eligible), engine.elective_quotas, resolved_goal, rng, SEED)
    selected, _ = engine._beam_search_optimize(profile, ranked[:BEAM_INPUT_LIMIT], counts, resolved_goal, rng, passed, credit_cap)
    return selected


def find_acceleration(engine, service: OntologyEvidenceService, student, expected_ontology_version: str,
                      target_credits: float | None = None) -> AccelerationResult:
    check_snapshot(engine, service, expected_ontology_version)
    resolved = resolve_student_program(engine, student)
    standard, _, _, _, _, next_semester = engine.get_eligibility_report(dc_replace(student, study_goal="đúng hạn"))
    ahead, *_ = engine.get_eligibility_report(dc_replace(student, study_goal="học vượt"))
    standard_codes = {c.code for c in standard}
    cap = min(float(target_credits), engine.max_credits) if target_credits is not None else engine.max_credits

    baseline = _plan(engine, student, "đúng hạn", None)
    accelerated = _plan(engine, student, "học vượt", cap)
    baseline_codes = {c.code for c in baseline}
    in_plan = {c.code for c in accelerated} - baseline_codes
    # Fail-closed: kế hoạch trả ra phải qua kiểm tra ràng buộc cứng (tiên quyết, song hành, kỳ mở, tổng tín chỉ <= trần);
    # kế hoạch đúng tiến độ còn phải theo kỳ khuyến nghị. Chỉ kế hoạch học vượt mới được bỏ luật kỳ khuyến nghị.
    require_valid(engine, student, baseline_codes, allow_ahead=False)
    require_valid(engine, student, {c.code for c in accelerated}, allow_ahead=True)

    candidates = []
    for item in sorted((c for c in ahead if c.code not in standard_codes and not c.is_retake),
                       key=lambda c: (c.recommended_semester, c.code)):
        trial = check_selection(engine, student, baseline_codes | {item.code}, allow_ahead=True)
        candidates.append(AheadCourse(
            code=item.code, name=item.name, credits=float(item.credits), recommended_semester=item.recommended_semester,
            semesters_ahead=max(0, item.recommended_semester - next_semester), corequisites=tuple(item.corequisites),
            reasons=tuple(item.reasons), in_accelerated_plan=item.code in in_plan,
            fits_with_baseline=trial.ok, plan_credits_if_added=trial.total_credits,
            evidence=course_evidence(service, resolved.node, item.code, expected_ontology_version, resolved.program_id)))
    accelerated_codes = {c.code for c in accelerated}
    passed, failed = engine._normalize_student_data(student)
    ahead_codes = {c.code for c in candidates}
    base_credits = float(sum(c.credits for c in baseline))
    return AccelerationResult(
        program_id=resolved.program_id, next_semester=next_semester, credit_min=float(engine.min_credits),
        credit_max=float(engine.max_credits), baseline_courses=tuple(sorted(baseline_codes)), baseline_credits=base_credits,
        accelerated_courses=tuple(sorted(c.code for c in accelerated)), accelerated_credits=float(sum(c.credits for c in accelerated)),
        credit_headroom=max(0.0, float(engine.max_credits) - base_credits), candidates=tuple(candidates),
        added_other=tuple(sorted(in_plan - ahead_codes)), dropped=tuple(sorted(baseline_codes - accelerated_codes)),
        rule_sources=RULE_SOURCES, retakes=tuple(sorted(failed - passed)))
