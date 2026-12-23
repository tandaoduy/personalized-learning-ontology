"""QA tool GRAD_GAP: "Em còn thiếu những học phần nào để tốt nghiệp?" theo CTĐT của chính sinh viên.

Không tự tính quy tắc: gọi ProgressRiskAnalyzer.progress_by_group (cùng nguồn với trang /student/progress) với
danh sách đầy đủ, rồi gắn bằng chứng ontology (yêu cầu của CTĐT và việc từng môn còn thiếu thuộc khung).
Phạm vi: khung học phần và tín chỉ. Các điều kiện xét tốt nghiệp khác (điểm trung bình, chuẩn đầu ra ngoại ngữ...)
không có trong ontology nên được liệt kê ở `not_covered`, không được trả lời như đã kiểm tra.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256

from rdflib import URIRef

from backend.app.qa.program_context import (check_snapshot, membership_triples, resolve_student_program, triples_key)
from backend.app.schemas import OntologyFactEvidence, RDFTriple
from backend.app.services.ontology_evidence_service import EvidenceSourceError, OntologyEvidenceService, QUERY_PATH
from backend.app.services.progress_risk_analyzer import ProgressRiskAnalyzer

QUERY_ID = "Q_QA_GRADGAP_01+03"
REQUIREMENTS_QUERY = QUERY_PATH.parent / "qa" / "program_requirements.rq"
RULE_SOURCES = ("ProgressRiskAnalyzer.progress_by_group", "constants.ENGLISH_LEVEL_CHAINS")
NOT_COVERED = ("điểm trung bình tích lũy tối thiểu", "chuẩn đầu ra ngoại ngữ/tin học", "các điều kiện xét tốt nghiệp khác của nhà trường")


@dataclass(frozen=True)
class PendingCourse:
    code: str
    name: str
    credits: int
    failed: bool          # đã rớt, phải học lại


@dataclass(frozen=True)
class OverdueCourse:
    code: str
    name: str
    credits: int
    semester: int         # học kỳ khung CTĐT xếp môn này (đã qua mà chưa học)


@dataclass(frozen=True)
class GroupGap:
    key: str
    label: str
    earned_credits: int
    total_credits: int
    pending: tuple[PendingCourse, ...]   # đầy đủ, không cắt


@dataclass(frozen=True)
class ElectiveGap:
    key: str
    label: str
    required: float
    passed: float
    missing: float
    unit_label: str       # "tín chỉ" | "học phần"


@dataclass(frozen=True)
class GraduationGap:
    program_id: str
    source: str                                 # "program" | "catalog"
    groups: tuple[GroupGap, ...]
    electives: tuple[ElectiveGap, ...]
    debts: tuple[PendingCourse, ...]            # môn đã rớt cần học lại
    blocking: dict                              # mã môn nợ -> các môn bị chặn
    overdue_count: int                          # môn bắt buộc của kỳ trước chưa học
    required_credits_total: int
    earned_required_credits: int
    program_total_credits: float | None         # tổng tín chỉ CTĐT (theo engine.program_credit_summary)
    credits_accumulated: float                  # từ hồ sơ sinh viên
    credits_remaining: float | None
    curriculum_complete: bool                   # không còn môn bắt buộc, nhóm tự chọn nào thiếu, hay môn nợ
    not_covered: tuple[str, ...]
    rule_sources: tuple[str, ...]
    student_inputs_hash: str
    evidence: OntologyFactEvidence
    overdue: tuple[OverdueCourse, ...] = ()     # môn bắt buộc của các kỳ trước chưa học (không tính môn đã rớt)
    # Góc hỏi (từ bộ hiểu câu hỏi), chỉ đổi cách trình bày: None = còn thiếu gì để tốt nghiệp;
    # "progress" = có bị trễ tiến độ không; "priority" = cần ưu tiên/học gấp môn nào.
    focus: str | None = None

    @property
    def missing_required_codes(self) -> tuple[str, ...]:
        return tuple(c.code for g in self.groups for c in g.pending)


def _fingerprint(student) -> str:
    payload = "|".join([str(student.student_id), str(getattr(student, "academic_class", "")),
                        str(getattr(student, "specialization", "")),
                        ",".join(sorted(getattr(student, "passed_courses", []))),
                        ",".join(sorted(getattr(student, "failed_courses", [])))])
    return "sha256:" + sha256(payload.encode()).hexdigest()


def find_graduation_gap(engine, service: OntologyEvidenceService, student, expected_ontology_version: str) -> GraduationGap:
    check_snapshot(engine, service, expected_ontology_version)
    resolved = resolve_student_program(engine, student)
    progress = ProgressRiskAnalyzer(engine).progress_by_group(student.__dict__, engine, pending_limit=None)
    if not progress.get("available"):
        raise EvidenceSourceError("PROGRESS_UNAVAILABLE")

    groups = tuple(GroupGap(
        key=g["key"], label=g["label"], earned_credits=g["earned_credits"], total_credits=g["total_credits"],
        pending=tuple(PendingCourse(c["code"], c["name"], c["credits"], bool(c["failed"])) for c in g["pending_courses"]))
        for g in progress["groups"])
    electives = tuple(ElectiveGap(e["key"], e["label"], float(e["required"]), float(e["passed"]),
                                  float(e["missing"]), e["unit_label"]) for e in progress["electives"])
    debts = tuple(PendingCourse(d["code"], d["name"], d["credits"], True) for d in progress["debts"])
    blocking = {b["code"]: tuple(x["code"] for x in b["blocks"]) for b in progress["blocking"]}

    summary = engine.program_credit_summary(student)
    total = float(summary["total"]) if summary else None
    accumulated = float(getattr(student, "total_credits_accumulated", 0) or 0)
    remaining = max(0.0, total - accumulated) if total is not None else None
    complete = (not any(g.pending for g in groups) and not any(e.missing for e in electives) and not debts)

    # Bằng chứng ontology: yêu cầu của CTĐT + việc từng môn còn thiếu nằm trong khung CTĐT.
    query = REQUIREMENTS_QUERY.read_text(encoding="utf-8")
    triples = [RDFTriple(subject=str(s), predicate=str(p), object=str(o), object_kind="literal" if not isinstance(o, URIRef) else "iri")
               for s, p, o in service.graph.query(query, initBindings={"program": resolved.node})]
    overdue_codes = {c["code"] for c in progress.get("overdue_courses", ())}
    for code in sorted({c.code for g in groups for c in g.pending} | {d.code for d in debts} | overdue_codes):
        triples += membership_triples(service, resolved.node, code)
    fingerprint = _fingerprint(student)
    query_version = "sha256:" + sha256(query.encode()).hexdigest()
    evidence = OntologyFactEvidence(
        evidence_id="ONTO_" + sha256((service.ontology_version + query_version + str(resolved.node) + fingerprint).encode()).hexdigest(),
        course_code=(groups[0].pending[0].code if groups and groups[0].pending else "PROGRAM"),
        source_ref=service.source_ref, ontology_version=service.ontology_version, query_id=QUERY_ID,
        query_version=query_version, query_text=query, subject_uri=str(resolved.node),
        triples=triples_key(triples), captured_at=datetime.now(timezone.utc))
    return GraduationGap(
        program_id=resolved.program_id, source=progress.get("source", "program"), groups=groups, electives=electives,
        debts=debts, blocking=blocking, overdue_count=int(progress.get("overdue_count", 0)),
        required_credits_total=int(progress["total"]["required_credits"]),
        earned_required_credits=int(progress["total"]["earned_credits"]), program_total_credits=total,
        credits_accumulated=accumulated, credits_remaining=remaining, curriculum_complete=complete,
        not_covered=NOT_COVERED, rule_sources=RULE_SOURCES, student_inputs_hash=fingerprint, evidence=evidence,
        overdue=tuple(OverdueCourse(c["code"], c["name"], c["credits"], c["semester"]) for c in progress.get("overdue_courses", ())))
