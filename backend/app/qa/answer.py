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
from dataclasses import dataclass, field
from hashlib import sha256
from typing import Iterable, Mapping

from backend.app.schemas import OntologyFactEvidence, RDFTriple

from .accelerate import AccelerationResult
from .course_info import CourseInfo
from .graduation_gap import GraduationGap
from .impact import ImpactResult
from .router import QAOutcome, QAResponse
from .substitute import SubstituteResult
from .understanding import ACCELERATE, COURSE_INFO, GRAD_GAP, IMPACT, INFO_FIELDS, PLAN_REQUEST, SUBSTITUTE, WHY_PLAN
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
REJECT_RULE_VI = {"prerequisite": "chưa đủ tiên quyết", "semester_offering": "không mở lớp kỳ tới", "open_semester": "không mở lớp kỳ tới",
                  "elective_quota": "nhóm tự chọn đã đủ", "recommended_semester": "thuộc học kỳ sau", "credit_limit": "vượt trần tín chỉ",
                  "corequisite": "vướng học phần song hành", "not_eligible": "chưa đủ điều kiện"}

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

    def __init__(self, names: Mapping[str, str]):
        self.names = names
        self.facts: dict[tuple[str, str], set[str]] = {}
        self.evidence: dict[str, EvidenceItem] = {}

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
        return f"Học phần {failed} không thuộc chương trình đào tạo {r.program_id} của bạn."
    if not r.direct and not r.indirect:
        return f"Nếu rớt {failed}, theo CTĐT {r.program_id} không có học phần nào khác của bạn bị chặn."
    lines = [f"Nếu rớt {failed}, theo CTĐT {r.program_id}, các học phần sau sẽ chưa học được cho đến khi bạn đạt lại môn này:"]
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
        lines.append("- Không bị ảnh hưởng vì bạn đã đạt: " + w.course_list(r.already_passed, lambda c: w.onto(r.evidence, "")) + ".")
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
        lines.append("- Bạn đã hoàn thành mọi học phần bắt buộc.")
    for e in g.electives:
        if e.missing > 0:
            amount = w.credits(e.missing, ev) if e.unit_label == "tín chỉ" else f"{_num(e.missing)} {e.unit_label}"
            lines.append(f"- Nhóm tự chọn \u201c{w.text(e.label, ev)}\u201d: còn thiếu {amount}.")
    if g.debts:
        lines.append("- Học phần đã rớt cần học lại: " + w.course_list((d.code for d in g.debts), lambda c: ev) + ".")
    if g.curriculum_complete:
        lines.append("- Về khung chương trình, bạn không còn học phần bắt buộc, nhóm tự chọn hay môn nợ nào.")
    if g.not_covered:
        lines.append("Lưu ý: mình chưa kiểm tra " + ", ".join(g.not_covered) + "; bạn cần xác nhận với phòng đào tạo.")
    return "\n".join(lines)


def _substitute(w: _Writer, r: SubstituteResult) -> str:
    ev = w.onto(r.evidence, f"Học phần {r.course_code} trong CTĐT {r.program_id}")
    course = w.course(r.course_code, ev, r.course_name)
    if r.status == "not_in_program":
        return f"Học phần {course} không thuộc CTĐT {r.program_id} của bạn."
    if r.status == "already_passed":
        return f"Bạn đã đạt học phần {course}, không cần thay."
    if r.status == "required_not_substitutable":
        text = f"Học phần {course} là học phần bắt buộc của CTĐT {r.program_id}, không thể thay bằng môn khác."
        if r.equivalents:
            eq = w.rule("EQUIVALENT_COURSES", "bảng học phần tương đương của hệ thống")
            text += " Học phần tương đương được công nhận: " + w.course_list(r.equivalents, lambda c: eq) + "."
        return text
    group = w.text((r.group or {}).get("label") or "tự chọn", ev)
    if r.status == "group_already_satisfied":
        return f"Nhóm \u201c{group}\u201d của bạn đã đủ yêu cầu, nên bạn không cần học {course}."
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
            why = ", ".join(dict.fromkeys(REJECT_RULE_VI.get(x, x) for x in rej.rules)) or "chưa đủ điều kiện"
            reasons.append(f"{w.course(rej.code, ev, rej.name)} ({why})")
        more = f" và {len(r.rejected) - 5} học phần khác" if len(r.rejected) > 5 else ""
        lines.append("- Không chọn được: " + "; ".join(reasons) + more + ".")
    return "\n".join(lines)


def _accelerate(w: _Writer, r: AccelerationResult) -> str:
    limit = w.rule("REGISTER_MAX_CREDITS", "trần tín chỉ đăng ký mỗi học kỳ")
    base = w.rule("ON_TIME_PLAN", "kế hoạch đúng tiến độ do bộ máy gợi ý tính (Beam Search, đã kiểm ràng buộc)")
    if not r.candidates:
        return f"Hiện bạn chưa có học phần nào của các kỳ sau đủ điều kiện học vượt trong học kỳ {r.next_semester}."
    lines = [f"Học kỳ {r.next_semester}: kế hoạch đúng tiến độ có {w.credits(r.baseline_credits, base)}, trần là "
             f"{w.credits(r.credit_max, limit)}, nên bạn còn có thể thêm {w.credits(r.credit_headroom, base + limit)}.",
             "Các học phần của kỳ sau bạn đã đủ điều kiện học vượt:"]
    for c in r.candidates:
        eids = tuple(e for k in ("prerequisites", "offering") for e in w.onto(c.evidence.get(k), f"Điều kiện của {c.code}"))
        eids += w.triples(c.evidence.get("membership") or (), f"{c.code} thuộc khung CTĐT")
        fit = "thêm được vào kế hoạch" if c.fits_with_baseline else "không vừa trần tín chỉ nếu thêm"
        coreq = ("; phải học cùng " + w.course_list(c.corequisites, lambda x: eids)) if c.corequisites else ""
        lines.append(f"- {w.course(c.code, eids, c.name)}, {w.credits(c.credits, eids)}, xếp ở kỳ {c.recommended_semester} "
                     f"(sớm {c.semesters_ahead} kỳ), {fit}{coreq}")
    return "\n".join(lines)


def _plan(w: _Writer, p: PlanExplanation, proposal: bool) -> str:
    plan_ev = w.agent("PLAN_" + p.plan_hash[:24], "Kế hoạch đã qua bộ kiểm định StandardValidator",
                      f"run {p.run_id}, plan {p.plan_id}, validation {p.validation_hash[:16]}")
    lines = []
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
    if proposal:
        lines.append("Bạn có thể hỏi tiếp \u201cVì sao?\u201d hoặc \u201cVì sao có môn X?\u201d.")
    return "\n".join(lines)


def _clarify(w: _Writer, o: QAOutcome) -> str:
    c = o.clarification or {}
    if c.get("reason") == "course_missing":
        return "Bạn đang hỏi về học phần nào? Hãy ghi tên hoặc mã học phần (ví dụ: Cấu trúc dữ liệu và giải thuật)."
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
        return "Bạn chưa có kế hoạch nào trong cuộc trò chuyện này. Hãy hỏi \u201cKỳ sau tôi nên học những môn nào?\u201d trước."
    if o.status == "route_to_pipeline":
        return "Mình cần chạy Agent lập kế hoạch để trả lời câu này; hãy mở trang Kế hoạch học tập."
    if o.status == "error":
        code = (o.error_code or "").split(":")[0]
        return ERROR_TEXT.get(code, REFUSAL_TEXT)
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
        else:
            out.append(REFUSAL_TEXT)
    return "\n\n".join(out)


# ----------------------------------------------------------------------------- kiểm tra
def verify_text(text: str, facts: Iterable[Fact], known_codes: Iterable[str] = ()) -> tuple[str, ...]:
    """Mọi mã học phần và mọi "N tín chỉ" trong `text` phải khớp một Fact có bằng chứng. Trả danh sách vi phạm.

    Mã dạng chữ+số (INS326) luôn bị kiểm; mã chỉ gồm số (85097) bị kiểm khi nó là mã có thật trong `known_codes`
    (để không nhầm với số thường)."""
    courses = {f.value for f in facts if f.kind == "course" and f.evidence_ids}
    credits = {f.value for f in facts if f.kind == "credits" and f.evidence_ids}
    known = {c.upper() for c in known_codes}
    violations = []
    for code in dict.fromkeys(CODE_TOKEN.findall(text)):
        if code not in courses and (not code.isdigit() or code in known):
            violations.append(f"course_without_evidence:{code}")
    for raw in dict.fromkeys(CREDIT_TOKEN.findall(text)):
        if _num(float(raw.replace(",", "."))) not in credits:
            violations.append(f"credits_without_evidence:{raw}")
    return tuple(violations)


def compose(response: QAResponse, names: Mapping[str, str], known_codes: Iterable[str] = ()) -> QAAnswer:
    """Soạn câu trả lời theo mẫu từ `QAResponse` rồi kiểm tra. Vi phạm -> câu từ chối chuẩn (refused=True)."""
    w = _Writer(names)
    parts = []
    for intent, outcome in zip(response.parsed.intents, response.outcomes):
        parts.append(AnswerPart(outcome.intent, outcome.status, _part(w, outcome, intent.fields)))
    text = "\n\n".join(p.text for p in parts) or REFUSAL_TEXT
    facts = w.fact_list()
    violations = verify_text(text, facts, known_codes)
    refused = bool(violations) or all(p.status in ("unsupported", "error") for p in parts)
    if violations:
        text, parts = REFUSAL_TEXT, [AnswerPart(p.intent, "refused", REFUSAL_TEXT) for p in parts[:1]]
    return QAAnswer(question=response.question, text=text, parts=tuple(parts), facts=facts,
                    evidence=tuple(w.evidence.values()), verified=not violations, refused=refused,
                    violations=violations, parser=response.parsed.parser)
