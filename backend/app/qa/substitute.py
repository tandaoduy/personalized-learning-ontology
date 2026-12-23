"""QA tool SUBSTITUTE: "Tôi không thích môn A, có thể thay bằng môn nào?" theo CTĐT của sinh viên.

Quy trình (mọi quy tắc do RecommendationEngine quyết định, tool chỉ ghép và gắn bằng chứng):
1. Môn A thuộc loại nào trong khung CTĐT của sinh viên (program["courses"][A]["kind"]).
   - bắt buộc  -> không thay được (chỉ nêu môn tương đương nếu EQUIVALENT_COURSES khai báo);
   - tự chọn   -> tiếp bước 2.
2. Nhóm tự chọn của A (program["groups"]) còn thiếu bao nhiêu (engine._program_group_remaining). Nhóm đã đủ -> A vốn không cần.
3. Ứng viên = các môn tự chọn CÙNG section/nhóm với A. Mỗi ứng viên phải nằm trong danh sách đủ điều kiện ĐÚNG TIẾN ĐỘ của
   engine.get_eligibility_report (tiên quyết, kỳ mở, kỳ khuyến nghị, hạn mức nhóm). Môn của kỳ sau (cần học vượt) bị loại với
   luật recommended_semester: muốn học vượt thì hỏi ACCELERATE.
4. Thay thử vào kế hoạch đúng tiến độ của sinh viên (bỏ A nếu A đang trong kế hoạch, thêm ứng viên và môn song hành bắt buộc
   của nó) rồi kiểm lại bằng constraints.check_selection: tiên quyết, song hành, kỳ mở, kỳ khuyến nghị và tổng tín chỉ <= 27.
   Ứng viên làm kế hoạch vi phạm bị chuyển sang `rejected` kèm luật vi phạm (ví dụ credit_limit).
Môn không đủ điều kiện được liệt kê ở `rejected` kèm quy tắc và lý do.
Kết quả chỉ là gợi ý. Áp dụng vào kế hoạch phải đi qua replan_from_feedback (thao tác "replace") để StandardValidator kiểm lại.
"""
from __future__ import annotations

from dataclasses import dataclass, replace as dc_replace

from backend.app.qa.accelerate import _plan as baseline_plan
from backend.app.qa.constraints import check_selection
from backend.app.qa.program_context import (check_snapshot, course_evidence, membership_triples, resolve_student_program,
                                            section_requirement_triples, triples_key)
from backend.app.schemas import OntologyFactEvidence, RDFTriple
from backend.app.services.ontology_evidence_service import EvidenceSourceError, OntologyEvidenceService
from backend.app.services.recommendation.constants import EQUIVALENT_COURSES

STATUSES = ("substitutable", "no_alternatives", "required_not_substitutable", "group_already_satisfied",
            "already_passed", "not_in_program")
RULE_SOURCES = ("RecommendationEngine.get_eligibility_report", "RecommendationEngine._program_group_remaining",
                "constants.EQUIVALENT_COURSES")


@dataclass(frozen=True)
class SubstituteCandidate:
    code: str
    name: str
    credits: float
    recommended_semester: int
    timing: str                      # "on_schedule" | "ahead_of_schedule"
    is_retake: bool
    corequisites: tuple[str, ...]    # phải đăng ký cùng
    group_weight: float              # đóng góp vào nhóm tự chọn (tín chỉ hoặc số học phần)
    shortfall_vs_original: float     # phần yêu cầu nhóm mà môn này đóng góp ít hơn môn A (0 = bù đủ)
    plan_credits_after: float        # tổng tín chỉ kỳ tới nếu thay vào kế hoạch đúng tiến độ (đã gồm môn song hành), luôn <= trần
    reasons: tuple[str, ...]         # lý do của engine
    evidence: dict                   # membership / prerequisites / offering


@dataclass(frozen=True)
class RejectedAlternative:
    code: str
    name: str
    rules: tuple[str, ...]           # failed_rules của engine, vd. prerequisite, semester_offering, elective_quota
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class SubstituteResult:
    course_code: str
    course_name: str | None
    status: str
    program_id: str
    kind: str | None                 # required | elective | None
    group: dict | None               # {key, label, required, unit, remaining}
    equivalents: tuple[str, ...]
    candidates: tuple[SubstituteCandidate, ...]
    rejected: tuple[RejectedAlternative, ...]
    next_semester: int
    rule_sources: tuple[str, ...]
    evidence: OntologyFactEvidence | None

    def replace_operation(self, replacement_code: str) -> dict:
        """Thao tác "replace" cho FeedbackRequest.operations; chỉ nhận mã nằm trong `candidates`."""
        if replacement_code.strip().upper() not in {c.code for c in self.candidates}:
            raise EvidenceSourceError("Replacement is not a verified candidate: " + replacement_code)
        return {"kind": "replace", "course_code": self.course_code, "replacement_course_code": replacement_code.strip().upper()}


def _equivalents(code: str) -> tuple[str, ...]:
    return tuple(sorted({b for a, b in EQUIVALENT_COURSES.items() if a == code} | {a for a, b in EQUIVALENT_COURSES.items() if b == code}))


def find_substitutes(engine, service: OntologyEvidenceService, student, course_code: str,
                     expected_ontology_version: str) -> SubstituteResult:
    check_snapshot(engine, service, expected_ontology_version)
    code = engine._normalize_course_code(course_code)
    if code not in engine.course_data:
        raise EvidenceSourceError("Course code is unknown: " + code)
    resolved = resolve_student_program(engine, student)
    program = resolved.program
    name = engine.course_data[code].get("name")
    base = dict(course_code=code, course_name=name, program_id=resolved.program_id, next_semester=max(1, student.current_semester) + 1,
                rule_sources=RULE_SOURCES)

    def done(status, **kw):
        return SubstituteResult(status=status, kind=kw.pop("kind", None), group=kw.pop("group", None),
                                equivalents=kw.pop("equivalents", ()), candidates=kw.pop("candidates", ()),
                                rejected=kw.pop("rejected", ()), evidence=kw.pop("evidence", None), **base)

    passed = {EQUIVALENT_COURSES.get(c.strip().upper(), c.strip().upper()) for c in student.passed_courses}
    entry = program["courses"].get(code)
    if code not in resolved.scope or entry is None:
        return done("not_in_program")
    section = entry.get("section")
    evidence = _evidence_for(service, resolved.node, code)
    if code in passed:
        return done("already_passed", kind=entry["kind"], evidence=evidence)
    if entry["kind"] == "required":
        return done("required_not_substitutable", kind="required", equivalents=_equivalents(code), evidence=evidence)

    group = program["groups"].get(entry.get("group"))
    remaining = engine._program_group_remaining(program, passed)
    group_info = None
    if group is not None:
        group_info = {"key": group["group_id"], "label": group["name"], "required": group["required"],
                      "unit": group["unit"], "remaining": remaining.get(group["group_id"], 0.0)}
        if group_info["remaining"] <= 0:
            return done("group_already_satisfied", kind="elective", group=group_info, evidence=evidence)

    weight = lambda c: engine._group_weight(group, c) if group is not None else float(engine.course_data[c].get("credit", 0) or 0)
    standard, std_excluded, *_ = engine.get_eligibility_report(student, study_goal="đúng hạn")
    ahead, ahead_excluded, *_ = engine.get_eligibility_report(student, study_goal="học vượt")
    std_rank = {c.code: i for i, c in enumerate(standard)}
    standard_by_code = {c.code: c for c in standard}
    ahead_codes = {c.code for c in ahead}
    excluded_by_code = {e.code: e for e in list(ahead_excluded) + list(std_excluded)}
    base_plan = {c.code for c in baseline_plan(engine, student, "đúng hạn", None)}

    pool = sorted(c for c, e in program["courses"].items()
                  if c != code and c in resolved.scope and e["kind"] == "elective" and e.get("section") == section)
    candidates, rejected = [], []
    for other in pool:
        if other in passed:
            continue
        item = standard_by_code.get(other)
        if item is None:
            if other in ahead_codes:                       # đủ điều kiện nhưng chưa đến kỳ khuyến nghị: không đề xuất thay thế
                rejected.append(RejectedAlternative(other, engine.course_data[other].get("name", other), ("recommended_semester",),
                                                    ("Chưa đến học kỳ khuyến nghị; muốn học vượt hãy hỏi mục học vượt.",)))
                continue
            ex = excluded_by_code.get(other)
            rejected.append(RejectedAlternative(other, engine.course_data[other].get("name", other),
                                                tuple(ex.failed_rules) if ex else (), tuple(ex.reasons) if ex else ()))
            continue
        trial = check_selection(engine, student, (base_plan - {code}) | {other})
        if not trial.ok:
            rules = tuple(dict.fromkeys(v.split(":")[0] for v in trial.violations))
            rejected.append(RejectedAlternative(other, item.name, rules, tuple(trial.violations)))
            continue
        try:
            ev = course_evidence(service, resolved.node, other, expected_ontology_version, resolved.program_id)
        except EvidenceSourceError as exc:  # thiếu/mơ hồ bằng chứng: không đề xuất, nói rõ lý do
            rejected.append(RejectedAlternative(other, item.name, ("evidence_unavailable",), (str(exc),)))
            continue
        candidates.append((std_rank.get(other, 10 ** 6), SubstituteCandidate(
            code=other, name=item.name, credits=float(item.credits), recommended_semester=item.recommended_semester,
            timing="on_schedule", is_retake=item.is_retake,
            corequisites=tuple(item.corequisites), group_weight=weight(other),
            shortfall_vs_original=max(0.0, weight(code) - weight(other)), plan_credits_after=trial.total_credits,
            reasons=tuple(item.reasons), evidence=ev)))
    ordered = tuple(c for _, c in sorted(candidates, key=lambda x: (x[1].timing != "on_schedule", x[0], x[1].code)))
    return done("substitutable" if ordered else "no_alternatives", kind="elective", group=group_info,
                candidates=ordered, rejected=tuple(rejected), evidence=evidence)


def _evidence_for(service, node, code) -> OntologyFactEvidence:
    from datetime import datetime, timezone
    from hashlib import sha256
    from backend.app.qa.program_context import MEMBERSHIP_QUERY
    triples = triples_key(membership_triples(service, node, code) + section_requirement_triples(service, node, code))
    query = MEMBERSHIP_QUERY.read_text(encoding="utf-8")
    version = "sha256:" + sha256(query.encode()).hexdigest()
    root = next(iter(service.course_subjects(code)), None)
    return OntologyFactEvidence(
        evidence_id="ONTO_" + sha256((service.ontology_version + version + str(node) + code).encode()).hexdigest(),
        course_code=code, source_ref=service.source_ref, ontology_version=service.ontology_version,
        query_id="Q_QA_DEPENDENTS_03", query_version=version, query_text=query,
        subject_uri=str(root) if root is not None else "urn:unresolved-course:" + code, triples=triples,
        captured_at=datetime.now(timezone.utc))
