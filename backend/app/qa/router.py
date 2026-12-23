"""Điều phối: ý định đã hiểu -> gọi đúng QA tool. Không sinh nội dung học vụ, chỉ trả kết quả có bằng chứng của tool.

PLAN_REQUEST không chạy ở đây: router trả `route_to_pipeline` kèm tham số đã hiểu để Agent pipeline lập kế hoạch
(và Validator kiểm tra); sau đó gọi lại router với `run_id` để trả lời WHY_PLAN.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from rdflib import URIRef

from backend.app.services.ontology_evidence_service import BASE as NS, EvidenceSourceError
from backend.app.services.recommendation.constants import EQUIVALENT_COURSES

from .accelerate import find_acceleration
from .course_grades import asks_about_others, find_grades
from .course_info import get_course_info
from .course_status import CourseStatus, explain_course_status, plan_ref
from .failed_courses import find_failed_courses
from .graduation_gap import find_graduation_gap
from .impact import find_impacted_courses
from .program_info import course_homes, get_program_info
from .program_context import resolve_student_program
from .substitute import find_substitutes
from .understanding import (ACCELERATE, COURSE_INFO, FAILED_COURSES, GRAD_GAP, GRADE, IMPACT, NEEDS_COURSE, NEEDS_STUDENT, PROGRAM_INFO,
                            PLAN_REQUEST, SUBSTITUTE, UNKNOWN, WHY_PLAN, EntityLinker, HybridParser, ParsedIntent, ParsedQuestion, QAContext,
                            mentions_unlinked_course, missing_course, normalize, original_text, unknown_course_phrase)
from .why_plan import explain_plan

_COURSE_CODE, _COURSE_NAME = URIRef(NS + "courseCode"), URIRef(NS + "courseName")

TOOL_NAMES = {COURSE_INFO: "get_course_info", IMPACT: "find_impacted_courses", GRAD_GAP: "find_graduation_gap",
              SUBSTITUTE: "find_substitutes", ACCELERATE: "find_acceleration", WHY_PLAN: "explain_plan",
              PLAN_REQUEST: "agent_pipeline", FAILED_COURSES: "find_failed_courses", PROGRAM_INFO: "get_program_info",
              GRADE: "find_grades"}


@dataclass(frozen=True)
class QAOutcome:
    status: str                  # ok | needs_clarification | needs_plan | route_to_pipeline | unsupported | error
    intent: str
    tool: str | None = None
    result: Any = None
    clarification: dict | None = None
    error_code: str | None = None
    planning_hints: dict = field(default_factory=dict)


@dataclass(frozen=True)
class QAResponse:
    question: str
    parsed: ParsedQuestion
    outcomes: tuple[QAOutcome, ...]


class QAToolRouter:
    def __init__(self, engine, service, run_store=None, llm_call=None):
        self.engine, self.service, self.run_store, self.llm_call = engine, service, run_store, llm_call
        self.version = service.ontology_version

    def _parser(self, student) -> HybridParser:
        scope = frozenset()
        if student is not None:
            try:
                scope = resolve_student_program(self.engine, student).scope      # ưu tiên học phần thuộc CTĐT của sinh viên
            except EvidenceSourceError:
                pass
        self._scope = scope                  # để câu hỏi lại tách môn trong/ngoài CTĐT của sinh viên
        return HybridParser(EntityLinker(self.engine.course_data, scope), self.llm_call)

    def parse(self, student, question: str, context: QAContext | None = None) -> ParsedQuestion:
        """Chỉ hiểu câu hỏi (gọi LLM nếu cần). `student` có thể là None (cố vấn hỏi thông tin học phần)."""
        return self._parser(student).parse(question, context if context is not None else QAContext())

    def answer(self, student, question: str, context: QAContext | None = None, run_id: str | None = None,
               run_result: dict | None = None) -> QAResponse:
        context = context if context is not None else QAContext()
        return self.run(student, self.parse(student, question, context), context, run_id, run_result)

    def run(self, student, parsed: ParsedQuestion, context: QAContext | None = None, run_id: str | None = None,
            run_result: dict | None = None, *, detail: bool = True) -> QAResponse:
        """Gọi tool cho câu hỏi đã hiểu. Cố vấn hỏi nhiều sinh viên: hiểu một lần, gọi `run` cho từng sinh viên."""
        context = context if context is not None else QAContext()
        question = parsed.question
        run_result = run_result or self._load_run(run_id or context.last_run_id)
        self._question = question            # câu gốc (có dấu) để PROGRAM_INFO trích đúng cụm tên người hỏi gõ
        outcomes = tuple(self._dispatch(student, item, run_result, detail) for item in parsed.intents)
        codes = tuple(dict.fromkeys(c for item in parsed.intents for c in item.course_codes))
        if codes:
            context.last_codes = codes
        elif self._lost_course(parsed, outcomes):
            context.last_codes = ()              # vừa nhắc một môn chưa xác định được: câu sau không được hiểu là môn cũ
        known = [item for item in parsed.intents if item.intent != UNKNOWN]
        if known:
            last = known[-1] if known[-1].intent in NEEDS_COURSE else None
            context.last_intent, context.last_fields = (last.intent, last.fields) if last else (None, ())
        if run_result and run_result.get("run_id"):
            context.last_run_id = run_result["run_id"]
        return QAResponse(question, parsed, outcomes)

    @staticmethod
    def _lost_course(parsed: ParsedQuestion, outcomes) -> bool:
        if any(str((o.clarification or {}).get("reason", "")).startswith("course_") for o in outcomes):
            return True
        return any(i.intent == UNKNOWN and mentions_unlinked_course(normalize(i.clause)) for i in parsed.intents)

    def _load_run(self, run_id):
        if not run_id or self.run_store is None:
            return None
        try:
            return self.run_store.load_result(run_id)
        except (OSError, ValueError, KeyError):
            return None

    def _dispatch(self, student, item: ParsedIntent, run_result, detail: bool = True) -> QAOutcome:
        intent = item.intent
        if intent == UNKNOWN:
            missing = None if item.mentions else self._not_found(item)
            if missing:                      # "mã học phần ipzz á": có nêu một học phần nhưng ontology không có
                return QAOutcome("needs_clarification", intent, clarification=missing)
            return QAOutcome("unsupported", intent, error_code="QA_INTENT_UNSUPPORTED")
        tool = TOOL_NAMES[intent]
        if student is None and intent in NEEDS_STUDENT:
            return QAOutcome("needs_clarification", intent, tool, clarification={"reason": "student_missing"})
        if intent == GRADE and asks_about_others(self._question, student.student_id, [m.text for m in item.mentions] + [
                str(self.engine.course_data[c].get("name") or "") for c in item.course_codes if c in self.engine.course_data]):
            return QAOutcome("unsupported", intent, tool, error_code="QA_OTHER_STUDENT_GRADES")
        if intent in NEEDS_COURSE:
            if missing_course(item):
                return QAOutcome("needs_clarification", intent, tool, clarification=self._not_found(item) or {"reason": "course_missing"})
            ambiguous = [m for m in item.mentions if m.ambiguous]
            if ambiguous:
                return QAOutcome("needs_clarification", intent, tool, clarification={
                    "reason": "course_ambiguous", "mention": ambiguous[0].text, "candidates": list(ambiguous[0].candidates),
                    "method": ambiguous[0].method, "in_program": self._in_program(ambiguous[0].candidates)})
            uncertain = [m for m in item.mentions if m.uncertain]
            if uncertain:                    # khớp gần đúng, độ tin cậy thấp: hỏi "có phải môn X không?"
                return QAOutcome("needs_clarification", intent, tool, clarification={
                    "reason": "course_uncertain", "mention": uncertain[0].text, "candidates": list(uncertain[0].candidates),
                    "score": uncertain[0].score, "method": uncertain[0].method,
                    "in_program": self._in_program(uncertain[0].candidates)})
        if intent == PLAN_REQUEST:
            return QAOutcome("route_to_pipeline", intent, tool, planning_hints=dict(item.params))
        try:
            return QAOutcome("ok", intent, tool, result=self._run_tool(student, item, run_result, detail))
        except EvidenceSourceError as exc:
            code = str(exc)
            if code == "WHY_PLAN_NO_EXPLANATIONS" and run_result is None:
                return QAOutcome("needs_plan", intent, tool, error_code=code)
            return QAOutcome("error", intent, tool, error_code=code)

    def _not_found(self, item: ParsedIntent) -> dict | None:
        """Người hỏi có nêu mã/tên mà bộ nhận diện không khớp: tìm lại trên MỌI học phần của ontology (không chỉ CTĐT của
        sinh viên). Có tên chứa cụm đó thì gợi ý để chọn; không có thì báo không có. None: câu không nêu học phần nào."""
        phrase = unknown_course_phrase(item.clause, item.intent)
        if not phrase:
            return None
        graph, hits, total = self.service.graph, set(), 0
        for subject, code in graph.subject_objects(_COURSE_CODE):
            total += 1
            code = str(code).strip().upper()
            code = EQUIVALENT_COURSES.get(code, code)
            if code in self.engine.course_data and len(phrase) >= 4 and any(
                    f" {phrase} " in f" {normalize(str(name))} " for name in graph.objects(subject, _COURSE_NAME)):
                hits.add(code)
        mention = original_text(self._question, phrase)
        # "AI" chỉ được nhận khi viết hoa, mà mệnh đề đã chuẩn hoá mất chữ hoa: thử lại với đúng chữ người hỏi gõ
        hits.update(c for m in EntityLinker(self.engine.course_data).link(mention) for c in m.candidates)
        if hits:
            return {"reason": "course_ambiguous" if len(hits) > 1 else "course_uncertain", "mention": mention,
                    "candidates": sorted(hits), "method": "ontology"}
        return {"reason": "course_not_found", "mention": mention, "searched": total, "ontology_version": self.version}

    def _in_program(self, codes) -> list[str] | None:
        """Ứng viên thuộc CTĐT của sinh viên; None khi chưa biết CTĐT (không chia trong/ngoài CTĐT)."""
        scope = getattr(self, "_scope", frozenset())
        return [c for c in codes if c in scope] if scope else None

    def _run_tool(self, student, item: ParsedIntent, run_result, detail: bool = True):
        v = self.version
        if item.intent == FAILED_COURSES:
            # `detail=False` (cố vấn hỏi nhiều sinh viên, trả dạng ngắn): bỏ phần "đang chặn học phần nào" cho nhanh
            return find_failed_courses(self.engine, self.service, student, v, with_blocks=detail)
        if item.intent == GRADE:
            return find_grades(self.engine, student, item.course_codes, item.params.get("kind", "course"), bool(item.params.get("component")))
        if item.intent == PROGRAM_INFO:
            return get_program_info(self.engine, self.service, student, item.clause, v,
                                    original=getattr(self, "_question", None) or item.clause)
        if item.intent == GRAD_GAP:
            gap = find_graduation_gap(self.engine, self.service, student, v)
            focus = item.params.get("focus")
            return replace(gap, focus=focus) if focus in ("progress", "priority") else gap
        if item.intent == ACCELERATE:
            return find_acceleration(self.engine, self.service, student, v, item.params.get("target_credits"))
        if item.intent == WHY_PLAN:
            if item.course_codes:            # "Vì sao có/không có môn X?": trả lời cho từng môn được hỏi
                results = tuple(self.explain_course(student, code, run_result) for code in item.course_codes)
                return results[0] if len(results) == 1 else results
            if run_result is None:
                raise EvidenceSourceError("WHY_PLAN_NO_EXPLANATIONS")
            return explain_plan(run_result, v)
        # Các tool dưới đây nhận một học phần; hỏi nhiều học phần thì trả kết quả cho từng học phần.
        runners = {
            COURSE_INFO: lambda c: self._course_info(student, c),
            IMPACT: lambda c: find_impacted_courses(self.engine, self.service, student, c, v),
            SUBSTITUTE: lambda c: find_substitutes(self.engine, self.service, student, c, v),
        }
        results = tuple(runners[item.intent](code) for code in item.course_codes)
        return results[0] if len(results) == 1 else results

    def explain_course(self, student, course_code: str, run_result):
        """Môn có trong kế hoạch đề xuất: lý do của Agent (explain_plan). Môn không có trong kế hoạch (hoặc chưa có kế
        hoạch): vì sao môn đó chưa được đề xuất, theo quyết định của bộ xét điều kiện (course_status)."""
        v = self.version
        code = self.engine._normalize_course_code(course_code)
        plan = None
        if run_result is not None:
            try:
                plan = explain_plan(run_result, v)
            except EvidenceSourceError:
                plan = None          # kế hoạch cũ/không toàn vẹn: không đối chiếu với nó, chỉ nêu điều kiện hiện tại
        if plan is not None and code in {c for c, _ in plan.courses}:
            return explain_plan(run_result, v, course_code=code)
        return explain_course_status(self.engine, self.service, student, code, v, plan_ref(run_result, plan))

    @staticmethod
    def waits_for_plan(outcome: QAOutcome) -> bool:
        """WHY_PLAN chưa trả lời trọn vì chưa có kế hoạch: trả lời lại sau khi Agent vừa lập kế hoạch trong cùng câu hỏi."""
        if outcome.intent != WHY_PLAN:
            return False
        if outcome.status == "needs_plan":
            return True
        results = outcome.result if isinstance(outcome.result, tuple) else (outcome.result,)
        return outcome.status == "ok" and any(isinstance(r, CourseStatus) and r.status == "eligible_no_plan" for r in results)

    def answer_why(self, student, item: ParsedIntent, run_result) -> QAOutcome:
        return self._dispatch(student, item, run_result)

    def _course_info(self, student, code: str):
        """Thông tin học phần; học phần ngoài CTĐT của sinh viên vẫn trả lời (sinh viên được tìm hiểu mọi học phần của
        trường) nhưng ghi rõ là ngoài CTĐT và các CTĐT có học phần đó, thay vì ghi "theo CTĐT" của sinh viên."""
        program_id = self._program_id(student)
        info = get_course_info(self.service, code, self.version, program_id=program_id)
        if program_id is None:
            return info
        curricula = {p["program_id"]: p for p in self.engine._all_program_curricula()}
        own = curricula.get(program_id)
        if own is None or info.code in own.get("courses", {}):
            return info
        homes, triples = course_homes(self.engine, self.service, info.code)
        return replace(info, in_program=False, homes=homes, home_triples=triples)

    def _program_id(self, student) -> str | None:
        if student is None:
            return None
        try:
            return resolve_student_program(self.engine, student).program_id
        except EvidenceSourceError:
            return None
