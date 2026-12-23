"""Ràng buộc cứng mà mọi đề xuất của chatbot phải thỏa, kiểm tra lại độc lập với bước chọn.

Một đề xuất (kế hoạch/lựa chọn môn) chỉ được trả ra khi: mỗi môn qua luật tiên quyết, kỳ mở, kỳ khuyến nghị (trừ khi người dùng
chủ động xin học vượt), hạn mức tự chọn; mọi môn song hành đã đạt hoặc đăng ký cùng; tổng tín chỉ không vượt trần của engine
(REGISTER_MAX_CREDITS = 27). Không thỏa thì hàm gọi báo lỗi chứ không trả kết quả sai (fail-closed).
Mọi luật vẫn do RecommendationEngine quyết định; module này chỉ gọi lại get_eligibility_report và _effective_coreqs.
"""
from __future__ import annotations

from dataclasses import dataclass
from dataclasses import replace as dc_replace

from backend.app.services.ontology_evidence_service import EvidenceSourceError
from backend.app.services.recommendation.constants import EQUIVALENT_COURSES


@dataclass(frozen=True)
class SelectionCheck:
    ok: bool
    violations: tuple[str, ...]      # "<luật>:<mã>[:chi tiết]"
    total_credits: float
    courses: tuple[str, ...]         # gồm cả môn song hành bắt buộc đăng ký cùng


def with_corequisites(engine, student, codes) -> tuple[str, ...]:
    """Thêm các môn song hành chưa đạt (phải đăng ký cùng); lặp đến khi ổn định."""
    program = engine._program_for_profile(student)
    passed = {EQUIVALENT_COURSES.get(c.strip().upper(), c.strip().upper()) for c in student.passed_courses}
    chosen = list(dict.fromkeys(codes))
    queue = list(chosen)
    while queue:
        for co in engine._effective_coreqs(queue.pop(), program) or []:
            if co not in passed and co not in chosen:
                chosen.append(co)
                queue.append(co)
    return tuple(chosen)


def check_selection(engine, student, codes, *, allow_ahead: bool = False) -> SelectionCheck:
    """Kiểm tra một tập môn sẽ đăng ký cùng kỳ. `allow_ahead=True` chỉ dành cho câu hỏi học vượt (bỏ luật kỳ khuyến nghị)."""
    full = with_corequisites(engine, student, codes)
    goal = "học vượt" if allow_ahead else "đúng hạn"
    eligible, excluded, *_ = engine.get_eligibility_report(dc_replace(student, study_goal=goal), study_goal=goal)
    ok_codes = {c.code for c in eligible}
    why = {e.code: ",".join(e.failed_rules) for e in excluded}
    violations = []
    for code in full:
        if code not in ok_codes:
            violations.append(f"not_eligible:{code}:{why.get(code, 'unknown')}")
    credits = float(sum(float(engine.course_data[c].get("credit", 0) or 0) for c in full))
    if credits > engine.max_credits:
        violations.append(f"credit_limit:{credits:g}>{engine.max_credits}")
    return SelectionCheck(not violations, tuple(violations), credits, full)


def require_valid(engine, student, codes, *, allow_ahead: bool = False) -> SelectionCheck:
    result = check_selection(engine, student, codes, allow_ahead=allow_ahead)
    if not result.ok:
        raise EvidenceSourceError("QA_PLAN_CONSTRAINT_VIOLATION:" + ";".join(result.violations))
    return result
