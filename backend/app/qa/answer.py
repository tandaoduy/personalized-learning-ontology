"""Soạn câu trả lời tiếng Việt từ kết quả QA tool và kiểm tra câu trả lời (answer verifier).

Nguyên tắc:
- Bộ soạn (`compose`) chỉ dùng mẫu câu cố định và dữ liệu do tool trả về; không thêm dữ kiện học vụ nào khác.
  Mỗi mã học phần / số tín chỉ được đưa vào câu đều được ghi thành một `Fact` kèm mã bằng chứng.
- Bộ kiểm tra (`verify_text`) đọc lại văn bản cuối cùng (kể cả khi sau này có LLM diễn đạt lại): mọi mã học phần và
  mọi "N tín chỉ" xuất hiện trong văn bản phải khớp một `Fact` có bằng chứng. Sai một chỗ là thay cả câu trả lời bằng
  câu từ chối chuẩn (fail-closed). Hàm này dùng được cho cả câu trả lời của baseline (LLM thuần, RAG) khi chấm điểm.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace as dc_replace
from hashlib import sha256
from typing import Iterable, Mapping

from backend.app.schemas import OntologyFactEvidence, RDFTriple
from backend.app.services.recommendation.plain_reasons import RULE_LABELS, exclusion_clause

from .accelerate import AccelerationResult
from .course_info import CourseInfo
from .course_status import CourseStatus
from .failed_courses import FailedCoursesResult
from .graduation_gap import GraduationGap
from .impact import ImpactResult
from .router import QAOutcome, QAResponse
from .substitute import SubstituteResult
from .understanding import (ACCELERATE, COURSE_INFO, FAILED_COURSES, GRAD_GAP, IMPACT, INFO_FIELDS, NEEDS_STUDENT, PLAN_REQUEST,
                            SUBSTITUTE, WHY_PLAN)
from .why_plan import PlanExplanation

COMPOSER_VERSION = "qa-composer-v1"
REFUSAL_TEXT = ("Xin lỗi, mình không thể đưa ra câu trả lời có căn cứ cho câu hỏi này. "
                "Bạn có thể hỏi lại cụ thể hơn hoặc liên hệ cố vấn học tập.")
SCOPE_TEXT = ("Câu hỏi này nằm ngoài phạm vi mình hỗ trợ, nên mình không trả lời để tránh đưa thông tin không có căn cứ. "
              "Mình có thể giúp: thông tin học phần (tín chỉ, tiên quyết, song hành, mô tả, chuẩn đầu ra), rớt môn thì ảnh hưởng gì, "
              "còn thiếu gì để tốt nghiệp, thay môn tự chọn, học vượt, gợi ý kế hoạch học kỳ sau và lý do đề xuất.")
ERROR_TEXT = {
    "STUDENT_PROGRAM_FRAMEWORK_MISSING": "Hệ thống chưa có khung chương trình đào tạo cho lớp/ngành của bạn, nên chưa trả lời được câu hỏi này.",
    "PROGRESS_UNAVAILABLE": "Chưa đọc được tiến độ học tập của bạn, nên chưa trả lời được câu hỏi này.",
    "AGENT_PLANNING_FAILED": "Chưa lập được kế hoạch cho học kỳ tới từ dữ liệu hiện có.",
    "WHY_PLAN_COURSE_NOT_IN_PLAN": "Học phần bạn hỏi không có trong kế hoạch đề xuất, nên hệ thống không có lý do nào để giải thích cho môn này.",
    "WHY_PLAN_STALE_ONTOLOGY_VERSION": "Chương trình đào tạo đã được cập nhật sau khi lập kế hoạch này. Hãy lập lại kế hoạch rồi hỏi lại.",
    "WHY_PLAN_RANKING_HASH_MISMATCH": "Kết quả kế hoạch đã lưu không còn khớp với bản đã xếp hạng, nên mình không giải thích dựa trên nó. Hãy lập lại kế hoạch.",
}
STRATEGY_VI = {"safe": "an toàn", "balanced": "cân bằng", "accelerated": "học vượt"}
FIELD_VI = {"name": "Tên", "credits": "Số tín chỉ", "prerequisites": "Học phần tiên quyết", "corequisites": "Học phần song hành",
            "description": "Mô tả", "outcomes": "Chuẩn đầu ra"}
RULE_VI = {
    "PROGRAM_DISPLAY_CREDITS": "theo số tín chỉ của học phần trong khung CTĐT; không tính vào điểm trung bình",
    "NON_GPA_ONE_CREDIT_COURSES": "tính khi đăng ký, không tính tích lũy và điểm trung bình",
    "ENGLISH_COURSE_CREDITS": "số tín chỉ đăng ký của học phần tiếng Anh",
    "PHYSICAL_EDUCATION_REGISTRATION_CREDIT": "số tín chỉ đăng ký của học phần Giáo dục thể chất",
}
REJECT_RULE_VI = {"prerequisite": "chưa đạt môn tiên quyết", "semester_offering": "học kỳ tới không mở lớp",
                  "open_semester": "học kỳ tới không mở lớp", "elective_quota": "nhóm tự chọn đã đủ",
                  "recommended_semester": "chưa đến học kỳ của môn", "credit_limit": "vượt số tín chỉ tối đa của học kỳ",
                  "corequisite": "phải học cùng một môn chưa đủ điều kiện", "not_eligible": "chưa đủ điều kiện",
                  "evidence_unavailable": "chưa đủ dữ liệu để kiểm tra"}


def _reject_label(rule: str) -> str:
    """Nhãn dễ hiểu của một luật; luật lạ thì nói chung chung, không in mã luật cho sinh viên."""
    label = REJECT_RULE_VI.get(rule) or RULE_LABELS.get(rule)
    return label[:1].lower() + label[1:] if label else "chưa đủ điều kiện"

CODE_TOKEN = re.compile(r"(?<![\w])(?:[A-Z]{2,4}\d{3,4}|\d{5,6})(?![\w])")
CREDIT_TOKEN = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:tín chỉ|TC|tc)(?![\w])")


@dataclass(frozen=True)
class EvidenceItem:
    evidence_id: str
    label: str                                   # mô tả ngắn cho người đọc
    source: str                                  # ontology | rule | student_record | agent_run
    query_id: str | None = None
    triples: tuple[tuple[str, str, str], ...] = ()
    detail: str | None = None


@dataclass(frozen=True)
class Fact:
    kind: str                                    # course | credits
    value: str
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class AnswerPart:
    intent: str
    status: str
    text: str


@dataclass(frozen=True)
class QAAnswer:
    question: str
    text: str
    parts: tuple[AnswerPart, ...]
    facts: tuple[Fact, ...]
    evidence: tuple[EvidenceItem, ...]
    verified: bool
    refused: bool
    violations: tuple[str, ...]
    parser: str
    composer_version: str = COMPOSER_VERSION

    def to_dict(self) -> dict:
        return {
            "question": self.question, "answer": self.text, "verified": self.verified, "refused": self.refused,
            "violations": list(self.violations), "parser": self.parser, "composer_version": self.composer_version,
            "parts": [{"intent": p.intent, "status": p.status, "text": p.text} for p in self.parts],
            "facts": [{"kind": f.kind, "value": f.value, "evidence_ids": list(f.evidence_ids)} for f in self.facts],
            "evidence": [{"evidence_id": e.evidence_id, "label": e.label, "source": e.source, "query_id": e.query_id,
                          "triples": [list(t) for t in e.triples], "detail": e.detail} for e in self.evidence],
        }


def _short(uri: str) -> str:
    return uri.rsplit("#", 1)[-1].rsplit("/", 1)[-1]


def _triples(triples: Iterable[RDFTriple]) -> tuple[tuple[str, str, str], ...]:
    return tuple((_short(t.subject), _short(t.predicate), t.object if t.object_kind == "literal" else _short(t.object))
                 for t in triples)


def _num(value: float) -> str:
    return f"{float(value):g}"


class _Writer:
    """Gom văn bản + Fact + bằng chứng của một câu trả lời."""

    def __init__(self, names: Mapping[str, str], who: str = "bạn"):
        self.names = names
        self.who = who                                 # cách gọi sinh viên: "bạn" (sinh viên hỏi) | "sinh viên" (cố vấn hỏi)
        self.facts: dict[tuple[str, str], set[str]] = {}
        self.evidence: dict[str, EvidenceItem] = {}
        self.shown_claims: set[tuple[str, str]] = set()     # (plan_hash, claim_id) đã nêu trong câu trả lời này

    @property
    def Who(self) -> str:
        return self.who[:1].upper() + self.who[1:]

    # ----- bằng chứng -----
    def onto(self, ev: OntologyFactEvidence | None, label: str) -> tuple[str, ...]:
        if ev is None:
            return ()
        self.evidence.setdefault(ev.evidence_id, EvidenceItem(ev.evidence_id, label, "ontology", ev.query_id, _triples(ev.triples)))
        return (ev.evidence_id,)

    def triples(self, triples: Iterable[RDFTriple], label: str) -> tuple[str, ...]:
        rows = _triples(triples)
        if not rows:
            return ()
        eid = "TRIPLES_" + sha256(repr(rows).encode()).hexdigest()[:24]
        self.evidence.setdefault(eid, EvidenceItem(eid, label, "ontology", None, rows))
        return (eid,)

    def rule(self, name: str, detail: str) -> tuple[str, ...]:
        eid = "RULE_" + name
        self.evidence.setdefault(eid, EvidenceItem(eid, "Quy tắc của hệ thống: " + name, "rule", None, (), detail))
        return (eid,)

    def record(self, key: str, label: str, detail: str) -> tuple[str, ...]:
        eid = "STUDENT_" + key
        self.evidence.setdefault(eid, EvidenceItem(eid, label, "student_record", None, (), detail))
        return (eid,)

    def catalog(self, code: str) -> tuple[str, ...]:
        eid = "CATALOG_" + code
        self.evidence.setdefault(eid, EvidenceItem(eid, f"Học phần {code} có trong ontology", "ontology", None, (),
                                                   self.names.get(code)))
        return (eid,)

    def agent(self, eid: str, label: str, detail: str | None = None) -> tuple[str, ...]:
        self.evidence.setdefault(eid, EvidenceItem(eid, label, "agent_run", None, (), detail))
        return (eid,)

    # ----- dữ kiện -----
    def course(self, code: str, eids: tuple[str, ...], name: str | None = None) -> str:
        eids = eids or self.catalog(code)
        self.facts.setdefault(("course", code), set()).update(eids)
        name = self.text(name or self.names.get(code), eids)
        return f"{code} – {name}" if name else code

    def student(self, ref) -> str:
        """Sinh viên được nêu trong câu trả lời (cố vấn hỏi): ghi Fact `student` để bộ kiểm tra không nhầm mã sinh viên
        (vd. SV0001) với mã học phần."""
        eids = self.record("REF_" + ref.student_id, f"Hồ sơ sinh viên {ref.student_id}",
                           f"lớp {ref.academic_class}; thuộc lớp cố vấn được phân công")
        self.facts.setdefault(("student", ref.student_id), set()).update(eids)
        return f"{ref.student_id} – {ref.name}" if ref.name else ref.student_id

    def credits(self, value: float, eids: tuple[str, ...]) -> str:
        text = _num(value)
        self.facts.setdefault(("credits", text), set()).update(eids)
        return f"{text} tín chỉ"

    def text(self, value: str | None, eids: tuple[str, ...]) -> str:
        """Văn bản nguyên văn từ nguồn có bằng chứng (mô tả, CLO, tên nhóm, lý do của Agent): mã học phần và số tín chỉ
        nằm trong đó được coi là có bằng chứng (chính là nguồn đó)."""
        value = value or ""
        for code in CODE_TOKEN.findall(value):
            self.facts.setdefault(("course", code), set()).update(eids)
        for raw in CREDIT_TOKEN.findall(value):
            self.facts.setdefault(("credits", _num(float(raw.replace(",", ".")))), set()).update(eids)
        return value

    def course_list(self, codes: Iterable[str], eids_of, names: Mapping[str, str] | None = None) -> str:
        return "; ".join(self.course(c, eids_of(c), (names or {}).get(c)) for c in codes)

    def fact_list(self) -> tuple[Fact, ...]:
        return tuple(Fact(kind, value, tuple(sorted(eids))) for (kind, value), eids in sorted(self.facts.items()))


# ----------------------------------------------------------------------------- từng loại câu hỏi
def _course_info(w: _Writer, info: CourseInfo, fields: tuple[str, ...]) -> str:
    name_triples = [t for t in info.evidence["name"].triples if t.predicate.endswith(("#courseName", "#courseCode"))]
    head = w.course(info.code, w.triples(name_triples, f"Tên học phần {info.code}") or w.catalog(info.code), info.name)
    lines = [f"Học phần {head}" + (f" (theo CTĐT {info.program_id})" if info.program_id else "") + ":"]
    for f in [f for f in INFO_FIELDS if f in (fields or INFO_FIELDS) and f != "name"]:
        if f == "credits":
            if info.credits is None:
                lines.append("- Số tín chỉ: chưa có dữ liệu.")
                continue
            eids = w.onto(info.evidence["credits"], f"Số tín chỉ của {info.code}")
            note = ""
            if info.credit_rule:
                eids += w.rule(info.credit_rule, RULE_VI.get(info.credit_rule, info.credit_rule)
                               + f"; ontology ghi {_num(info.ontology_credit or 0)}")
                note = f" ({RULE_VI.get(info.credit_rule, 'theo quy tắc của hệ thống')})"
            lines.append(f"- Số tín chỉ: {w.credits(info.credits, eids)}{note}.")
        elif f in ("prerequisites", "corequisites"):
            codes = info.prerequisites if f == "prerequisites" else info.corequisites
            eids = w.onto(info.evidence[f], f"{FIELD_VI[f]} của {info.code}")
            if codes:
                rule = " (phải đạt tất cả)" if f == "prerequisites" else " (phải học cùng kỳ hoặc đã đạt)"
                lines.append(f"- {FIELD_VI[f]}{rule}: " + w.course_list(codes, lambda c: eids) + ".")
            else:
                lines.append(f"- Không có học phần {'tiên quyết' if f == 'prerequisites' else 'song hành'}.")
        elif f == "description":
            eids = w.onto(info.evidence["description"], f"Mô tả của {info.code}")
            lines.append(f"- Mô tả: {w.text(info.description, eids)}" if info.description else "- Mô tả: đề cương chưa có dữ liệu mục này.")
        elif f == "outcomes":
            if info.outcomes:
                lines.append("- Chuẩn đầu ra:")
                eids = w.onto(info.evidence["outcomes"], f"Chuẩn đầu ra của {info.code}")
                lines += [f"  - {w.text(o.text, eids)}" + (f" ({o.level})" if o.level else "") for o in info.outcomes]
            else:
                lines.append("- Chuẩn đầu ra: đề cương chưa có dữ liệu mục này.")
    return "\n".join(lines)


def _impact(w: _Writer, r: ImpactResult) -> str:
    failed = w.course(r.failed_course, w.onto(r.evidence, f"Học phần {r.failed_course}"))
    if not r.failed_in_program:
        return f"Học phần {failed} không thuộc chương trình đào tạo {r.program_id} của {w.who}."
    if not r.direct and not r.indirect:
        return f"Nếu rớt {failed}, theo CTĐT {r.program_id} không có học phần nào khác của {w.who} bị chặn."
    lines = [f"Nếu rớt {failed}, theo CTĐT {r.program_id}, các học phần sau sẽ chưa học được cho đến khi {w.who} đạt lại môn này:"]
    if r.direct:
        lines.append(f"- Bị chặn trực tiếp ({len(r.direct)}):")
        for c in r.direct:
            eids = w.triples(c.triples, f"Quan hệ {r.failed_course} → {c.code}")
            kind = "tiên quyết" if c.relation == "prerequisite" else "song hành"
            lines.append(f"  - {w.course(c.code, eids, c.name)} ({r.failed_course} là học phần {kind})")
    if r.indirect:
        lines.append(f"- Bị chặn gián tiếp ({len(r.indirect)}):")
        for c in r.indirect:
            eids = w.triples(c.triples, f"Chuỗi tiên quyết {' → '.join(c.path)}")
            via = " → ".join(w.course(p, eids).split(" – ")[0] for p in c.path)
            lines.append(f"  - {w.course(c.code, eids, c.name)} (qua {via})")
    if r.already_passed:
        lines.append(f"- Không bị ảnh hưởng vì {w.who} đã đạt: " + w.course_list(r.already_passed, lambda c: w.onto(r.evidence, "")) + ".")
    return "\n".join(lines)


def _grad_gap(w: _Writer, g: GraduationGap) -> str:
    ev = w.onto(g.evidence, f"Yêu cầu của CTĐT {g.program_id}")
    acc = w.record("credits_accumulated", "Tín chỉ tích lũy trong hồ sơ sinh viên", f"{_num(g.credits_accumulated)}")
    lines = [f"Theo CTĐT {g.program_id}:"]
    if g.program_total_credits is not None:
        rem = w.rule("CREDITS_REMAINING", "còn lại = tổng tín chỉ CTĐT − tín chỉ tích lũy")
        lines.append(f"- Đã tích lũy {w.credits(g.credits_accumulated, acc)} trên tổng {w.credits(g.program_total_credits, ev)}"
                     + (f", còn {w.credits(g.credits_remaining, ev + acc + rem)}." if g.credits_remaining is not None else "."))
    pending = [(grp, c) for grp in g.groups for c in grp.pending]
    if pending:
        lines.append(f"- Học phần bắt buộc chưa hoàn thành ({len(pending)}):")
        for grp in g.groups:
            if grp.pending:
                lines.append(f"  - {w.text(grp.label, ev)}: " + "; ".join(
                    f"{w.course(c.code, ev, c.name)} ({w.credits(c.credits, ev)}{', đã rớt' if c.failed else ''})" for c in grp.pending))
    else:
        lines.append(f"- {w.Who} đã hoàn thành mọi học phần bắt buộc.")
    for e in g.electives:
        if e.missing > 0:
            amount = w.credits(e.missing, ev) if e.unit_label == "tín chỉ" else f"{_num(e.missing)} {e.unit_label}"
            lines.append(f"- Nhóm tự chọn \u201c{w.text(e.label, ev)}\u201d: còn thiếu {amount}.")
    if g.debts:
        lines.append("- Học phần đã rớt cần học lại: " + w.course_list((d.code for d in g.debts), lambda c: ev) + ".")
    if g.curriculum_complete:
        lines.append(f"- Về khung chương trình, {w.who} không còn học phần bắt buộc, nhóm tự chọn hay môn nợ nào.")
    if g.not_covered:
        lines.append("Lưu ý: mình chưa kiểm tra " + ", ".join(g.not_covered) + "; bạn cần xác nhận với phòng đào tạo.")
    return "\n".join(lines)


def _substitute(w: _Writer, r: SubstituteResult) -> str:
    ev = w.onto(r.evidence, f"Học phần {r.course_code} trong CTĐT {r.program_id}")
    course = w.course(r.course_code, ev, r.course_name)
    if r.status == "not_in_program":
        return f"Học phần {course} không thuộc CTĐT {r.program_id} của {w.who}."
    if r.status == "already_passed":
        return f"{w.Who} đã đạt học phần {course}, không cần thay."
    if r.status == "required_not_substitutable":
        text = f"Học phần {course} là học phần bắt buộc của CTĐT {r.program_id}, không thể thay bằng môn khác."
        if r.equivalents:
            eq = w.rule("EQUIVALENT_COURSES", "bảng học phần tương đương của hệ thống")
            text += " Học phần tương đương được công nhận: " + w.course_list(r.equivalents, lambda c: eq) + "."
        return text
    group = w.text((r.group or {}).get("label") or "tự chọn", ev)
    if r.status == "group_already_satisfied":
        return f"Nhóm \u201c{group}\u201d của {w.who} đã đủ yêu cầu, nên {w.who} không cần học {course}."
    if r.status == "no_alternatives" or not r.candidates:
        lines = [f"Hiện chưa có học phần nào thay được {course} trong học kỳ tới."]
    else:
        lines = [f"Có thể thay {course} bằng một học phần cùng nhóm \u201c{group}\u201d trong học kỳ {r.next_semester}:"]
        for c in r.candidates:
            eids = tuple(e for k in ("prerequisites", "offering") for e in w.onto(c.evidence.get(k), f"Điều kiện của {c.code}"))
            eids += w.triples(c.evidence.get("membership") or (), f"{c.code} thuộc khung CTĐT")
            extra = []
            if c.corequisites:
                extra.append("phải đăng ký cùng " + w.course_list(c.corequisites, lambda x: eids))
            if c.shortfall_vs_original > 0:
                extra.append(f"đóng góp vào nhóm ít hơn {_num(c.shortfall_vs_original)}")
            lines.append(f"- {w.course(c.code, eids, c.name)}, {w.credits(c.credits, eids)}" + (f" ({'; '.join(extra)})" if extra else ""))
    if r.rejected:
        reasons = []
        for rej in r.rejected[:5]:
            why = ", ".join(dict.fromkeys(_reject_label(x) for x in rej.rules)) or "chưa đủ điều kiện"
            reasons.append(f"{w.course(rej.code, ev, rej.name)} ({why})")
        more = f" và {len(r.rejected) - 5} học phần khác" if len(r.rejected) > 5 else ""
        lines.append("- Không chọn được: " + "; ".join(reasons) + more + ".")
    return "\n".join(lines)


def _accelerate(w: _Writer, r: AccelerationResult) -> str:
    """Trả lời "có nên/có thể học vượt không": kết luận trước, rồi dữ kiện, phương án học vượt hợp lệ và lưu ý.

    Kết luận chỉ dựa trên kết quả của tool (có môn đủ điều kiện học vượt, còn tín chỉ dưới trần, phương án học vượt đã
    qua kiểm tra ràng buộc, môn đang nợ); không tự đặt ngưỡng học lực. Quyết định cuối cùng là của sinh viên."""
    limit = w.rule("REGISTER_MAX_CREDITS", "trần tín chỉ đăng ký mỗi học kỳ")
    base = w.rule("ON_TIME_PLAN", "kế hoạch đúng tiến độ do bộ máy gợi ý tính (Beam Search, đã kiểm ràng buộc)")
    def owed_note(can_add: bool) -> str | None:
        if not r.retakes:
            return None
        rec = w.record("RETAKES", "Học phần đang nợ trong hồ sơ sinh viên", ", ".join(r.retakes))
        owed = ", ".join(w.course(c, rec).split(" – ")[0] for c in r.retakes)
        these = "các môn này" if len(r.retakes) > 1 else "môn này"
        return (f"Lưu ý: {w.who} đang nợ {len(r.retakes)} học phần ({owed}). Nên ưu tiên học lại cho đạt {these} trước"
                + ("; chỉ thêm môn học vượt nếu chắc chắn theo kịp khối lượng." if can_add else "."))

    if not r.candidates:
        return "\n".join(filter(None, [
            f"Kết luận: học kỳ {r.next_semester} {w.who} chưa học vượt được, vì chưa có học phần nào của các kỳ sau "
            f"đủ điều kiện. {w.Who} nên học theo kế hoạch đúng tiến độ.", owed_note(False)]))
    fitting = [c for c in r.candidates if c.fits_with_baseline]
    can_add = bool(fitting) and r.credit_headroom > 0
    if can_add:
        lines = [f"Kết luận: có, {w.who} có thể đăng ký thêm môn để học vượt trong học kỳ {r.next_semester}. Kế hoạch đúng "
                 f"tiến độ có {w.credits(r.baseline_credits, base)}, trần là {w.credits(r.credit_max, limit)}, nên còn "
                 f"thêm được {w.credits(r.credit_headroom, base + limit)}; có {len(fitting)} môn của kỳ sau thêm vừa."]
    else:
        lines = [f"Kết luận: học kỳ {r.next_semester} {w.who} chưa thêm được môn học vượt, vì kế hoạch đúng tiến độ "
                 f"({w.credits(r.baseline_credits, base)}) không còn chỗ cho môn nào của kỳ sau dưới trần "
                 f"{w.credits(r.credit_max, limit)}."]
    lines.append(f"Các học phần của kỳ sau {w.who} đã đủ điều kiện học vượt:")
    for c in r.candidates:
        eids = tuple(e for k in ("prerequisites", "offering") for e in w.onto(c.evidence.get(k), f"Điều kiện của {c.code}"))
        eids += w.triples(c.evidence.get("membership") or (), f"{c.code} thuộc khung CTĐT")
        fit = "thêm được vào kế hoạch" if c.fits_with_baseline else "không vừa trần tín chỉ nếu thêm"
        coreq = ("; phải học cùng " + w.course_list(c.corequisites, lambda x: eids)) if c.corequisites else ""
        lines.append(f"- {w.course(c.code, eids, c.name)}, {w.credits(c.credits, eids)}, xếp ở kỳ {c.recommended_semester} "
                     f"(sớm {c.semesters_ahead} kỳ), {fit}{coreq}")
    if r.added_in_plan:
        accel = w.rule("ACCELERATED_PLAN", "kế hoạch học vượt do bộ máy gợi ý tính, đã kiểm ràng buộc cứng (tiên quyết, "
                       "song hành, kỳ mở, trần tín chỉ)")
        added = ", ".join(w.course(c, accel).split(" – ")[0] for c in r.added_in_plan)
        text = (f"Gợi ý: phương án học vượt hợp lệ gồm {len(r.accelerated_courses)} học phần, tổng "
                f"{w.credits(r.accelerated_credits, accel)}, trong đó học vượt {added}.")
        if r.dropped:
            text += " Phương án này đổi bớt " + ", ".join(w.course(c, accel).split(" – ")[0] for c in r.dropped) + \
                    " của kế hoạch đúng tiến độ."
        lines.append(text)
    if r.retakes:
        lines.append(owed_note(can_add))
    if can_add:
        lines.append(f"Học vượt hay không còn tùy sức học và thời gian của {w.who}; nếu chưa chắc, hãy trao đổi với cố vấn "
                     "học tập. Để áp dụng, vào trang Kế hoạch học tập và chọn mục tiêu \u201cTăng tốc\u201d.")
    return "\n".join(lines)


def _plan(w: _Writer, p: PlanExplanation, proposal: bool) -> str:
    plan_ev = w.agent("PLAN_" + p.plan_hash[:24], "Kế hoạch đã qua bộ kiểm định StandardValidator",
                      f"run {p.run_id}, plan {p.plan_id}, validation {p.validation_hash[:16]}")
    lines = []
    shown = {cid for h, cid in w.shown_claims if h == p.plan_hash}
    if not proposal and not p.focus_course and shown:
        # "Kỳ sau học gì? Vì sao?": kế hoạch và một phần lý do đã nêu ngay ở trên, chỉ bổ sung lý do còn lại
        rest = [c for c in p.claims if c.claim_id not in shown]
        if not rest:
            return "Các lý do của kế hoạch này đã nêu ở trên."
        lines.append("Các lý do khác của kế hoạch trên:")
        for claim in rest:
            eids = tuple(e for e in claim.evidence_ids for e in w.agent(e, f"Bằng chứng cho lý do {claim.claim_id}", claim.text))
            lines.append(f"- {w.text(claim.text, eids)}")
            w.shown_claims.add((p.plan_hash, claim.claim_id))
        return "\n".join(lines)
    if proposal or not p.focus_course:
        strategy = STRATEGY_VI.get(p.strategy or "", p.strategy or "")
        total = sum(c for _, c in p.courses)
        lines.append(("Kế hoạch đề xuất cho học kỳ tới" if proposal else "Kế hoạch đang xét")
                     + (f" (phương án {strategy})" if strategy else "") + f", tổng {w.credits(total, plan_ev)}:")
        lines += [f"- {w.course(code, plan_ev)} ({w.credits(credits, plan_ev)})" for code, credits in p.courses]
    claims = p.claims if not proposal else p.claims[:6]
    if claims:
        lines.append("Lý do (mỗi ý có bằng chứng từ lần chạy Agent):" if not proposal else "Một số lý do chính:")
        for claim in claims:
            eids = tuple(e for e in claim.evidence_ids for e in w.agent(e, f"Bằng chứng cho lý do {claim.claim_id}", claim.text))
            lines.append(f"- {w.text(claim.text, eids)}")
            w.shown_claims.add((p.plan_hash, claim.claim_id))
    if proposal:
        lines.append("Bạn có thể hỏi tiếp \u201cVì sao?\u201d hoặc \u201cVì sao có môn X?\u201d.")
    return "\n".join(lines)


def _course_status(w: _Writer, r: CourseStatus) -> str:
    """"Vì sao môn B chưa được đề xuất?" — nói bằng lời dễ hiểu, vd. "… chưa được đề xuất vì bạn chưa đạt môn A"."""
    engine_ev = w.rule("ELIGIBILITY_REPORT", "kết quả xét điều kiện đăng ký học kỳ tới của bộ máy gợi ý "
                       f"({r.rule_source}) theo CTĐT {r.program_id} và hồ sơ học tập")
    head = w.course(r.code, engine_ev, r.name)
    if r.status == "already_passed":
        return f"{w.Who} đã học đạt {head}, nên môn này không cần đề xuất nữa."
    if r.status == "not_in_program":
        return f"{head} không thuộc chương trình đào tạo {r.program_id} của {w.who}, nên hệ thống không đề xuất môn này."
    if r.status == "not_eligible":
        eids = engine_ev
        if r.rule == "prerequisite":
            eids = w.onto(r.prerequisite_evidence, f"Học phần tiên quyết của {r.code}") + engine_ev
            eids += w.record("PASSED_FAILED", "Kết quả các học phần trong hồ sơ sinh viên", "đã đạt / chưa đạt")
        limit = w.rule("REGISTER_MAX_CREDITS", "số tín chỉ tối đa được đăng ký mỗi học kỳ") if r.rule in (
            "course_credit_limit", "max_credits") else ()
        clause = exclusion_clause(r.rule or "other", r.detail, who=w.who,
                                  course=lambda c: w.course(c, eids, r.names.get(c)),
                                  credits=lambda v: w.credits(v, engine_ev + limit))
        return f"{head} chưa được đề xuất cho học kỳ {r.next_semester} vì {clause}."
    if r.status == "eligible_no_plan":
        ask = ("hãy hỏi “Kỳ sau tôi nên học những môn nào?”" if w.who == "bạn"
               else "hãy yêu cầu “Lập kế hoạch kỳ sau cho sinh viên …”")
        return (f"{head} đủ điều kiện đăng ký trong học kỳ {r.next_semester}. Hiện chưa có kế hoạch nào để đối chiếu; "
                f"{ask} để xem môn này có được xếp vào kế hoạch không.")
    plan_ev = w.agent("PLAN_" + r.plan.plan_hash[:24], "Kế hoạch đã qua bộ kiểm định StandardValidator",
                      f"run {r.plan.run_id}, plan {r.plan.plan_id}")
    total = w.credits(r.plan.credits, plan_ev)
    if r.same_group:
        group, chosen = r.same_group
        group_ev = w.agent("GROUPS_" + r.plan.plan_hash[:24], "Nhóm tự chọn của CTĐT trong lần chạy Agent", group)
        others = w.course_list(chosen, lambda c: plan_ev + group_ev, r.names)
        why = (f"đây là môn tự chọn cùng nhóm “{w.text(group, group_ev)}” với {others}, môn mà kế hoạch đã chọn "
               "cho nhóm này; các môn trong cùng nhóm tự chọn có thể thay cho nhau")
    elif r.lower_priority:
        why = (f"kế hoạch ({total}) đã chọn các môn được ưu tiên hơn, như môn học lại, môn bắt buộc "
               "và môn đúng học kỳ của chương trình")
    else:
        why = f"phương án hợp lệ được xếp hạng cao nhất ({total}) được ghép từ tổ hợp môn khác"
    return (f"{head} đủ điều kiện đăng ký trong học kỳ {r.next_semester} nhưng chưa được xếp vào kế hoạch đề xuất vì {why}. "
            f"Nếu muốn học môn này, {w.who} có thể đổi môn ở trang Kế hoạch học tập.")


def _failed(w: _Writer, r: FailedCoursesResult) -> str:
    rec = w.record("FAILED_" + r.record_hash[7:23], "Lịch sử học tập trong hồ sơ sinh viên (các lần chưa đạt)",
                   f"bản băm {r.record_hash[:23]}…")
    if not r.owed and not r.recovered:
        return f"Theo hồ sơ, {w.who} chưa rớt học phần nào."
    lines = []
    if r.owed:
        lines.append(f"Học phần {w.who} đang nợ (chưa đạt, chưa học lại đạt) – {len(r.owed)}:")
        for c in r.owed:
            grades = ", ".join(_grade_text(a.grade) for a in c.attempts) or "chưa có điểm chi tiết"
            line = f"- {w.course(c.code, rec, c.name)}: điểm {grades}" + (f" ({len(c.attempts)} lần chưa đạt)" if len(c.attempts) > 1 else "")
            if c.blocks:
                impact = c.blocks_evidence[0]
                eids = tuple(e for d in impact.direct for e in w.triples(d.triples, f"Quan hệ {c.code} → {d.code}"))
                line += "; đang chặn " + w.course_list(c.blocks, lambda x: eids)
            lines.append(line)
    if r.recovered:
        lines.append(f"Đã từng rớt nhưng đã học lại đạt – {len(r.recovered)}: " + "; ".join(
            f"{w.course(c.code, rec, c.name)} (lần đạt: {_grade_text(c.passed_grade)})" for c in r.recovered) + ".")
    if r.owed:
        lines.append("Có thể hỏi tiếp \u201cRớt <tên môn> thì ảnh hưởng gì?\u201d để xem cả các học phần bị chặn gián tiếp.")
    return "\n".join(lines)


def _grade_text(grade: float | None) -> str:
    return "không ghi điểm" if grade is None else f"{grade:g}"


# ----- dạng ngắn: một dòng cho mỗi sinh viên khi cố vấn hỏi nhiều sinh viên cùng lúc
def _failed_brief(w: _Writer, r: FailedCoursesResult) -> str | None:
    if not r.owed:
        return None
    rec = w.record("FAILED_" + r.record_hash[7:23], "Lịch sử học tập trong hồ sơ sinh viên (các lần chưa đạt)",
                   f"bản băm {r.record_hash[:23]}…")
    items = "; ".join(f"{w.course(c.code, rec).split(' – ')[0]} ({', '.join(_grade_text(a.grade) for a in c.attempts) or '?'})"
                      for c in r.owed)
    return f"nợ {len(r.owed)} học phần: {items}"


def _grad_gap_brief(w: _Writer, g: GraduationGap) -> str:
    ev = w.onto(g.evidence, f"Yêu cầu của CTĐT {g.program_id}")
    acc = w.record("credits_accumulated", "Tín chỉ tích lũy trong hồ sơ sinh viên", "")
    parts = []
    if g.credits_remaining is not None:
        rem = w.rule("CREDITS_REMAINING", "còn lại = tổng tín chỉ CTĐT − tín chỉ tích lũy")
        parts.append(f"còn {w.credits(g.credits_remaining, ev + acc + rem)}")
    pending = [c for grp in g.groups for c in grp.pending]
    parts.append(f"{len(pending)} học phần bắt buộc chưa hoàn thành" if pending else "đã xong học phần bắt buộc")
    missing = [e for e in g.electives if e.missing > 0]
    if missing:
        parts.append(f"{len(missing)} nhóm tự chọn còn thiếu")
    if g.debts:
        parts.append("nợ " + ", ".join(w.course(d.code, ev).split(" – ")[0] for d in g.debts))
    return f"CTĐT {g.program_id}: " + "; ".join(parts)


def _plan_brief(w: _Writer, p: PlanExplanation) -> str:
    plan_ev = w.agent("PLAN_" + p.plan_hash[:24], "Kế hoạch đã qua bộ kiểm định StandardValidator",
                      f"run {p.run_id}, plan {p.plan_id}, validation {p.validation_hash[:16]}")
    strategy = STRATEGY_VI.get(p.strategy or "", p.strategy or "")
    total = sum(c for _, c in p.courses)
    codes = ", ".join(w.course(code, plan_ev).split(" – ")[0] for code, _ in p.courses)
    return f"{w.credits(total, plan_ev)}" + (f" (phương án {strategy})" if strategy else "") + f": {codes}"


BRIEF = {FAILED_COURSES: _failed_brief, GRAD_GAP: _grad_gap_brief, PLAN_REQUEST: _plan_brief}
BRIEF_TITLE = {FAILED_COURSES: "Học phần đang nợ", GRAD_GAP: "Tiến độ tốt nghiệp", PLAN_REQUEST: "Kế hoạch đề xuất cho học kỳ tới"}
BRIEF_TYPES = {FAILED_COURSES: FailedCoursesResult, GRAD_GAP: GraduationGap, PLAN_REQUEST: PlanExplanation}


def _clarify(w: _Writer, o: QAOutcome) -> str:
    c = o.clarification or {}
    if c.get("reason") == "course_missing":
        return "Bạn đang hỏi về học phần nào? Hãy ghi tên hoặc mã học phần (ví dụ: Cấu trúc dữ liệu và giải thuật)."
    if c.get("reason") == "student_missing":
        return ("Bạn đang hỏi về sinh viên nào? Hãy nêu mã sinh viên, họ tên, tên lớp, "
                "hoặc \u201ccả lớp\u201d.")
    names = w.course_list(c.get("candidates") or (), w.catalog)
    if c.get("reason") == "course_uncertain":
        return f"Có phải bạn muốn hỏi học phần {names} không? Nếu đúng, hãy gõ lại tên hoặc mã học phần."
    return f"Tên bạn nhắc tới ứng với nhiều học phần: {names}. Bạn muốn hỏi học phần nào? Hãy gõ mã học phần."


def _part(w: _Writer, o: QAOutcome, fields: tuple[str, ...]) -> str:
    if o.status == "unsupported":
        return SCOPE_TEXT
    if o.status == "needs_clarification":
        return _clarify(w, o)
    if o.status == "needs_plan":
        if w.who != "bạn":
            return "Sinh viên này chưa có kế hoạch nào trong cuộc trò chuyện. Hãy yêu cầu \u201cLập kế hoạch kỳ sau cho sinh viên …\u201d trước."
        return "Bạn chưa có kế hoạch nào trong cuộc trò chuyện này. Hãy hỏi \u201cKỳ sau tôi nên học những môn nào?\u201d trước."
    if o.status == "route_to_pipeline":
        return "Mình cần chạy Agent lập kế hoạch để trả lời câu này; hãy mở trang Kế hoạch học tập."
    if o.status == "error":
        code = (o.error_code or "").split(":")[0]
        return ERROR_TEXT.get(code, REFUSAL_TEXT).replace("của bạn", f"của {w.who}")
    results = o.result if isinstance(o.result, tuple) else (o.result,)
    out = []
    for r in results:
        if isinstance(r, CourseInfo):
            out.append(_course_info(w, r, fields))
        elif isinstance(r, ImpactResult):
            out.append(_impact(w, r))
        elif isinstance(r, GraduationGap):
            out.append(_grad_gap(w, r))
        elif isinstance(r, SubstituteResult):
            out.append(_substitute(w, r))
        elif isinstance(r, AccelerationResult):
            out.append(_accelerate(w, r))
        elif isinstance(r, PlanExplanation):
            out.append(_plan(w, r, proposal=o.intent == PLAN_REQUEST))
        elif isinstance(r, CourseStatus):
            out.append(_course_status(w, r))
        elif isinstance(r, FailedCoursesResult):
            out.append(_failed(w, r))
        else:
            out.append(REFUSAL_TEXT)
    return "\n\n".join(out)


# ----------------------------------------------------------------------------- kiểm tra
def verify_text(text: str, facts: Iterable[Fact], known_codes: Iterable[str] = ()) -> tuple[str, ...]:
    """Mọi mã học phần và mọi "N tín chỉ" trong `text` phải khớp một Fact có bằng chứng. Trả danh sách vi phạm.

    Mã dạng chữ+số (INS326) luôn bị kiểm; mã chỉ gồm số (85097) bị kiểm khi nó là mã có thật trong `known_codes`
    (để không nhầm với số thường). Mã sinh viên đã ghi thành Fact `student` không bị coi là mã học phần."""
    courses = {f.value for f in facts if f.kind == "course" and f.evidence_ids}
    credits = {f.value for f in facts if f.kind == "credits" and f.evidence_ids}
    courses |= {f.value for f in facts if f.kind == "student" and f.evidence_ids}
    known = {c.upper() for c in known_codes}
    violations = []
    for code in dict.fromkeys(CODE_TOKEN.findall(text)):
        if code not in courses and (not code.isdigit() or code in known):
            violations.append(f"course_without_evidence:{code}")
    for raw in dict.fromkeys(CREDIT_TOKEN.findall(text)):
        if _num(float(raw.replace(",", "."))) not in credits:
            violations.append(f"credits_without_evidence:{raw}")
    return tuple(violations)


@dataclass(frozen=True)
class Section:
    """Câu trả lời cho một sinh viên. `student` = None khi sinh viên tự hỏi (không cần tiêu đề)."""
    student: object | None
    response: QAResponse


def _finish(w: _Writer, question: str, parts: list[AnswerPart], parser: str, known_codes) -> QAAnswer:
    text = "\n\n".join(p.text for p in parts) or REFUSAL_TEXT
    facts = w.fact_list()
    violations = verify_text(text, facts, known_codes)
    refused = bool(violations) or all(p.status in ("unsupported", "error") for p in parts)
    if violations:
        text, parts = REFUSAL_TEXT, [AnswerPart(p.intent, "refused", REFUSAL_TEXT) for p in parts[:1]]
    return QAAnswer(question=question, text=text, parts=tuple(parts), facts=facts, evidence=tuple(w.evidence.values()),
                    verified=not violations, refused=refused, violations=violations, parser=parser)


def compose(response: QAResponse, names: Mapping[str, str], known_codes: Iterable[str] = ()) -> QAAnswer:
    """Soạn câu trả lời theo mẫu từ `QAResponse` rồi kiểm tra. Vi phạm -> câu từ chối chuẩn (refused=True)."""
    return compose_sections(response.question, [Section(None, response)], names, known_codes)


def compose_sections(question: str, sections: list[Section], names: Mapping[str, str], known_codes: Iterable[str] = ()) -> QAAnswer:
    """Câu trả lời cho một hoặc nhiều sinh viên (cố vấn hỏi). Mọi phần dùng chung một bộ Fact/bằng chứng và qua cùng
    bộ kiểm tra. Nhiều sinh viên: ý định có dạng ngắn (môn nợ, tiến độ tốt nghiệp, kế hoạch) thành một dòng mỗi sinh
    viên; thông tin học phần chỉ trả một lần; ý định khác trả đầy đủ dưới tên từng sinh viên."""
    advisor = any(s.student is not None for s in sections)
    w = _Writer(names, "sinh viên" if advisor else "bạn")
    first = sections[0].response
    parts: list[AnswerPart] = []
    if len(sections) == 1:
        head = f"Sinh viên {w.student(sections[0].student)} (lớp {sections[0].student.academic_class}):\n" if advisor else ""
        for i, (item, outcome) in enumerate(zip(first.parsed.intents, first.outcomes)):
            parts.append(AnswerPart(outcome.intent, outcome.status, (head if i == 0 else "") + _part(w, outcome, item.fields)))
        return _finish(w, question, parts, first.parsed.parser, known_codes)
    for i, item in enumerate(first.parsed.intents):
        outcomes = [(s.student, s.response.outcomes[i]) for s in sections]
        intent = outcomes[0][1].intent
        if intent not in NEEDS_STUDENT:
            parts.append(AnswerPart(intent, outcomes[0][1].status, _part(w, outcomes[0][1], item.fields)))
            continue
        if intent in BRIEF:
            lines, quiet = [], 0
            for ref, o in outcomes:
                if o.status == "ok" and isinstance(o.result, BRIEF_TYPES[intent]):
                    text = BRIEF[intent](w, o.result)
                    if text is None:
                        quiet += 1
                        continue
                else:
                    text = _part(w, o, item.fields).replace("\n", " ")
                lines.append(f"- {w.student(ref)}: {text}")
            title = f"{BRIEF_TITLE[intent]} ({len(sections)} sinh viên):"
            if intent == FAILED_COURSES:
                title = f"{BRIEF_TITLE[intent]} – {len(lines)}/{len(sections)} sinh viên có học phần chưa đạt:"
                if quiet:
                    lines.append(f"- {quiet} sinh viên còn lại không nợ học phần nào.")
            if intent == PLAN_REQUEST:
                lines.append("Mỗi kế hoạch đã qua bộ kiểm định; hỏi \u201cVì sao kế hoạch của sinh viên … ?\u201d để xem lý do.")
            status = "ok" if any(o.status == "ok" for _, o in outcomes) else outcomes[0][1].status
            parts.append(AnswerPart(intent, status, "\n".join([title] + lines)))
            continue
        blocks = [f"Sinh viên {w.student(ref)}:\n{_part(w, o, item.fields)}" for ref, o in outcomes]
        status = "ok" if any(o.status == "ok" for _, o in outcomes) else outcomes[0][1].status
        parts.append(AnswerPart(intent, status, "\n\n".join(blocks)))
    return _finish(w, question, parts, first.parsed.parser, known_codes)


def compose_student_problem(question: str, problem: dict, names: Mapping[str, str]) -> QAAnswer:
    """Hỏi lại khi không xác định được sinh viên (cố vấn hỏi). Không nhắc lại mã sinh viên ngoài phạm vi."""
    w = _Writer(names, "sinh viên")
    reason = problem.get("reason")
    if reason == "student_ambiguous":
        from types import SimpleNamespace
        cands = [SimpleNamespace(**c) for c in problem.get("candidates") or ()]
        text = ("Tên bạn nêu ứng với nhiều sinh viên trong lớp bạn phụ trách: "
                + "; ".join(f"{w.student(c)} (lớp {c.academic_class})" for c in cands)
                + ". Bạn muốn hỏi về sinh viên nào? Hãy gõ mã sinh viên.")
    elif reason == "class_ambiguous":
        text = ("Bạn đang phụ trách nhiều lớp: " + ", ".join(problem.get("classes") or ())
                + ". Hãy nêu tên lớp cụ thể (ví dụ: \u201clớp " + (problem.get("classes") or ["…"])[0] + "\u201d).")
    elif reason == "too_many_students":
        text = (f"Câu hỏi này gồm {problem.get('count')} sinh viên, vượt giới hạn {problem.get('limit')} sinh viên mỗi lần "
                "cho loại câu hỏi này. Hãy nêu cụ thể mã các sinh viên cần xem.")
    else:
        text = ("Sinh viên bạn nêu không thuộc các lớp bạn được phân công phụ trách (hoặc không tồn tại), nên mình không "
                "trả lời về sinh viên này.")
    part = AnswerPart("STUDENT", "needs_clarification" if reason != "student_not_in_scope" else "refused", text)
    answer = _finish(w, question, [part], "rules", ())
    return dc_replace(answer, refused=reason == "student_not_in_scope")
