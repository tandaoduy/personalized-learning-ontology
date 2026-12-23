"""API chatbot hỏi đáp học vụ: POST /api/qa/ask, POST /api/qa/reset.

Luồng: hiểu câu hỏi (luật, Gemini nếu bật) -> QA tool (ontology + rule engine) -> câu xin lập kế hoạch thì chạy Agent
pipeline có sẵn (StandardValidator kiểm) -> soạn câu trả lời theo mẫu -> bộ kiểm tra: mã học phần / số tín chỉ không có
bằng chứng thì từ chối. Sinh viên chỉ hỏi về hồ sơ của chính mình.

Cố vấn: sinh viên được nhận diện ngay trong câu hỏi (mã, họ tên, lớp, "cả lớp"; xem `qa/students.py`), chỉ trong các
lớp được phân công; không nêu thì dùng `student_id` trong body hoặc sinh viên của câu hỏi trước. Hỏi nhiều sinh viên:
hiểu câu hỏi một lần, chạy tool / Agent cho từng sinh viên, soạn một câu trả lời chung (một dòng mỗi sinh viên với
môn nợ, tiến độ tốt nghiệp, kế hoạch). Tên/mã sinh viên được thay bằng "sinh viên" trước khi đưa cho bộ hiểu câu hỏi
(và LLM nếu bật).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from random import randrange
from time import perf_counter
from uuid import uuid4

from flask import Blueprint, current_app, jsonify, request, session
from pydantic import ValidationError

from backend.app.config import Config
from backend.app.qa import QAContext, QAToolRouter, explain_plan
from backend.app.qa.answer import BRIEF as BRIEF_COMPOSERS, Section, compose, compose_sections, compose_student_problem
from backend.app.qa import politeness
from backend.app.qa.students import StudentLinker, StudentRef
from backend.app.qa.llm_gemini import build_llm_call
from backend.app.qa.router import QAOutcome, QAResponse
from backend.app.qa.understanding import NEEDS_STUDENT, PLAN_REQUEST, WHY_PLAN
from backend.app.schemas import PlanningRequest
from backend.app.services.ontology_evidence_service import EvidenceSourceError

bp = Blueprint("qa", __name__, url_prefix="/api/qa")
MAX_QUESTION_LENGTH = 500
DEFAULT_TARGET_CREDITS = 15.0          # giống mặc định của trang Kế hoạch học tập (agent-client.js)
LOG_PATH = Path(Config.BASE_DIR) / "artifacts" / "qa_logs" / "qa_turns.jsonl"
MAX_STUDENTS_PLAN = 30                 # lập kế hoạch ~0,5 s/sinh viên: tối đa ~15 s mỗi câu hỏi
MAX_STUDENTS = 100                     # tra cứu dạng ngắn (môn nợ, tiến độ tốt nghiệp) ~0,1 s/sinh viên
MAX_STUDENTS_DETAIL = 10               # ý định trả lời đầy đủ cho từng sinh viên (ảnh hưởng khi rớt, thay môn, học vượt, lý do)
BRIEF_INTENTS = frozenset(BRIEF_COMPOSERS)
ADVISOR_CONTEXT_KEY = "__advisor__"    # ngữ cảnh học phần khi cố vấn hỏi mà không nêu sinh viên
_UNSET = object()


def _llm_call():
    app = current_app._get_current_object()
    cached = getattr(app, "qa_llm_call", _UNSET)
    if cached is _UNSET:
        cached = build_llm_call(Config)
        app.qa_llm_call = cached
    return cached


def _student_id(payload: dict) -> str | None:
    role = session.get("role")
    if role == "student":
        return session.get("username")
    if role == "advisor":
        return str(payload.get("student_id") or "").strip() or None
    return None


def _context(student_id: str) -> QAContext:
    raw = (session.get("qa_context") or {}).get(student_id) or {}
    return QAContext(last_codes=tuple(raw.get("last_codes") or ()), last_run_id=raw.get("last_run_id"),
                     last_intent=raw.get("last_intent"), last_fields=tuple(raw.get("last_fields") or ()))


def _save_context(student_id: str, context: QAContext) -> None:
    store = dict(session.get("qa_context") or {})
    store[student_id] = {"last_codes": list(context.last_codes), "last_run_id": context.last_run_id,
                         "last_intent": context.last_intent, "last_fields": list(context.last_fields)}
    session["qa_context"] = store


def _goal(student, hints: dict) -> str:
    if hints.get("goal") in ("on_time", "accelerated"):
        return hints["goal"]
    return "accelerated" if "vượt" in str(getattr(student, "study_goal", "") or "").lower() else "on_time"


def _run_planning(response: QAResponse, student, context: QAContext, router: QAToolRouter) -> QAResponse:
    """PLAN_REQUEST: chạy Agent pipeline (kế hoạch qua StandardValidator), lưu run, trả kế hoạch đề xuất kèm lý do.
    WHY_PLAN trong cùng câu ("Kỳ sau học gì? Vì sao?") được trả lời bằng chính run vừa chạy."""
    if not any(o.status == "route_to_pipeline" for o in response.outcomes):
        return response
    from backend.app.routes.agent_routes import _pipeline
    app, version = current_app, current_app.ontology_evidence_service.ontology_version
    outcomes, run_result = list(response.outcomes), None
    for i, outcome in enumerate(outcomes):
        if outcome.status != "route_to_pipeline":
            continue
        hints = outcome.planning_hints
        try:
            planning_request = PlanningRequest(
                request_id="qa-" + uuid4().hex, student_id=student.student_id, target_term_id="next-term",
                goal=_goal(student, hints), target_credits=float(hints.get("target_credits") or DEFAULT_TARGET_CREDITS),
                preferred_courses=frozenset(hints.get("preferred_courses") or ()), avoided_courses=frozenset(hints.get("avoided_courses") or ()))
            result = _pipeline().run_planning_flow(planning_request)
            if "state" not in result:
                outcomes[i] = QAOutcome("error", PLAN_REQUEST, "agent_pipeline", error_code="AGENT_PLANNING_FAILED")
                continue
            app.agent_run_store.save_result(result)
            run_result = result
            context.last_run_id = result["run_id"]
            outcomes[i] = QAOutcome("ok", PLAN_REQUEST, "agent_pipeline", result=explain_plan(result, version))
        except (ValidationError, EvidenceSourceError, RuntimeError, ValueError) as exc:
            app.logger.warning("QA planning failed: %s", exc)
            outcomes[i] = QAOutcome("error", PLAN_REQUEST, "agent_pipeline", error_code="AGENT_PLANNING_FAILED")
    if run_result is not None:
        for i, (item, outcome) in enumerate(zip(response.parsed.intents, outcomes)):
            if router.waits_for_plan(outcome):
                outcomes[i] = router.answer_why(student, item, run_result)
    return QAResponse(response.question, response.parsed, tuple(outcomes))


def _ref(student) -> StudentRef:
    return StudentRef(student.student_id, student.name or "", student.academic_class or "")


def _respond(answer, started: float, students=(), run_id=None):
    service = current_app.ontology_evidence_service
    return {**answer.to_dict(), "latency_ms": round((perf_counter() - started) * 1000, 1),
            "ontology_version": service.ontology_version, "run_id": run_id,
            "students": [_ref(s).to_dict() for s in students]}


def _ask_advisor(question: str, payload: dict):
    from backend.app.services.advisor_scope import filter_students
    engine = current_app.recommendation_engine
    started = perf_counter()
    roster = current_app.student_data_service.get_all_students()
    scope = filter_students(roster)
    by_id = {s.student_id: s for s in scope}
    names = {code: data.get("name") for code, data in engine.course_data.items()}
    link = StudentLinker(scope, [s.student_id for s in roster]).link(question)
    if link.problem:
        data = _respond(compose_student_problem(question, link.problem, names), started)
        _log_turn("advisor:" + str(session.get("username")), "(không xác định được sinh viên)", data)
        return jsonify(success=True, data=data)
    targets = [by_id[r.student_id] for r in link.students if r.student_id in by_id]
    if not link.mentioned:
        chosen = str(payload.get("student_id") or "").strip()
        student = current_app.student_data_service.get_student(chosen) if chosen else None
        if student is not None and student.student_id in by_id:          # ngoài phạm vi đã bị chặn 403 trong app.py
            targets = [student]
        else:
            targets = [by_id[i] for i in session.get("qa_advisor_students") or () if i in by_id]

    router = QAToolRouter(engine, current_app.ontology_evidence_service, current_app.agent_run_store, llm_call=_llm_call())
    first = targets[0] if targets else None
    parse_ctx = _context(first.student_id if first else ADVISOR_CONTEXT_KEY)
    parsed = router.parse(first, link.masked_question, parse_ctx)
    intents = {i.intent for i in parsed.intents}
    student_intents = intents & NEEDS_STUDENT
    limit = (MAX_STUDENTS_PLAN if PLAN_REQUEST in intents else
             MAX_STUDENTS if student_intents <= BRIEF_INTENTS else MAX_STUDENTS_DETAIL)
    if len(targets) > limit and intents & NEEDS_STUDENT:
        data = _respond(compose_student_problem(question, {"reason": "too_many_students", "count": len(targets), "limit": limit}, names), started)
        _log_turn("advisor:" + str(session.get("username")), link.masked_question, data)
        return jsonify(success=True, data=data)
    if not (intents & NEEDS_STUDENT):
        targets = targets[:1]            # chỉ hỏi thông tin học phần: không cần lặp theo sinh viên

    sections, run_id = [], None
    for student in targets or [None]:
        key = student.student_id if student else ADVISOR_CONTEXT_KEY
        context = parse_ctx if student is first else _context(key)
        response = router.run(student, parsed, context, detail=len(targets) <= 1)
        if student is not None:
            response = _run_planning(response, student, context, router)
        _save_context(key, context)
        run_id = context.last_run_id if len(targets) == 1 else None
        sections.append(Section(_ref(student) if student else None, QAResponse(question, response.parsed, response.outcomes)))
    if len(targets) == 1:                # chỉ "sinh viên đang hỏi" (một em) được nhớ cho câu sau; nhóm/lớp phải nêu lại
        session["qa_advisor_students"] = [targets[0].student_id]
    elif targets:
        session.pop("qa_advisor_students", None)
    answer = compose_sections(question, sections, names, engine.course_data)
    data = _respond(answer, started, targets, run_id)
    # nhật ký chỉ giữ câu hỏi đã che tên/mã sinh viên và mã sinh viên đã băm
    _log_turn(",".join(s.student_id for s in targets) or "advisor:" + str(session.get("username")), link.masked_question, data)
    return jsonify(success=True, data=data)


def _log_turn(student_id: str, question: str, data: dict) -> None:
    """Ghi mỗi lượt để đánh giá; mã sinh viên được băm (ẩn danh)."""
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        row = {"at": datetime.now(timezone.utc).isoformat(), "student": sha256(student_id.encode()).hexdigest()[:16],
               "role": session.get("role"), "question": question, "parser": data["parser"],
               "parts": [{"intent": p["intent"], "status": p["status"]} for p in data["parts"]],
               "verified": data["verified"], "refused": data["refused"], "violations": data["violations"],
               "evidence_ids": [e["evidence_id"] for e in data["evidence"]], "latency_ms": data["latency_ms"],
               "ontology_version": data["ontology_version"]}
        with LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        current_app.logger.warning("Không ghi được nhật ký hỏi đáp")


@bp.post("/ask")
def ask():
    payload = request.get_json(silent=True) or {}
    question = str(payload.get("question") or "").strip()
    if not question:
        return jsonify(success=False, error="QA_QUESTION_EMPTY"), 400
    if len(question) > MAX_QUESTION_LENGTH:
        return jsonify(success=False, error="QA_QUESTION_TOO_LONG"), 400
    manners = politeness.check(question)
    if not manners.rude:
        return _ask(question, payload)
    # Có từ khiếm nhã: nhắc nhẹ; trong câu vẫn có câu hỏi thì vẫn trả lời. Từ khiếm nhã không vào nhật ký, không gửi LLM.
    if not manners.has_question:
        return _remind_only()
    result = _ask(manners.clean, payload)
    if isinstance(result, tuple):                # lỗi (403, 404, 503…): giữ nguyên
        return result
    body = result.get_json()
    data = body["data"]
    unsupported = all(part["status"] == "unsupported" for part in data["parts"])
    data["answer"] = _reminder(politeness.REMINDERS_ONLY) if unsupported else f"{_reminder(politeness.REMINDERS)}\n\n{data['answer']}"
    data["reminder"] = True
    return jsonify(body)


def _reminder(templates: tuple[str, ...]) -> str:
    turn = session.get("qa_reminders")
    if turn is None:
        turn = randrange(len(templates))         # mỗi phiên bắt đầu ở một mẫu khác nhau
    session["qa_reminders"] = turn + 1
    return politeness.pick(templates, turn)


def _remind_only():
    if session.get("role") not in ("student", "advisor"):
        return jsonify(success=False, error="QA_STUDENT_REQUIRED"), 403
    service, text = current_app.ontology_evidence_service, _reminder(politeness.REMINDERS_ONLY)
    data = {"question": "", "answer": text, "verified": True, "refused": False, "violations": [], "parser": "rules",
            "parts": [{"intent": "POLITENESS", "status": "reminder", "text": text}], "facts": [], "evidence": [],
            "latency_ms": 0, "ontology_version": service.ontology_version if service else None, "run_id": None, "reminder": True}
    _log_turn(str(session.get("username")), "(chỉ có từ ngữ khiếm nhã)", data)
    return jsonify(success=True, data=data)


def _ask(question: str, payload: dict):
    if session.get("role") == "advisor":
        if current_app.recommendation_engine is None or current_app.ontology_evidence_service is None:
            return jsonify(success=False, error="QA_UNAVAILABLE"), 503
        return _ask_advisor(question, payload)
    student_id = _student_id(payload)
    if not student_id:
        return jsonify(success=False, error="QA_STUDENT_REQUIRED"), 403 if session.get("role") != "advisor" else 400
    student = current_app.student_data_service.get_student(student_id)
    if student is None:
        return jsonify(success=False, error="STUDENT_NOT_FOUND"), 404
    engine, service = current_app.recommendation_engine, current_app.ontology_evidence_service
    if engine is None or service is None:
        return jsonify(success=False, error="QA_UNAVAILABLE"), 503

    started = perf_counter()
    context = _context(student.student_id)
    router = QAToolRouter(engine, service, current_app.agent_run_store, llm_call=_llm_call())
    response = _run_planning(router.answer(student, question, context), student, context, router)
    names = {code: data.get("name") for code, data in engine.course_data.items()}
    answer = compose(response, names, engine.course_data)
    _save_context(student.student_id, context)
    data = {**answer.to_dict(), "latency_ms": round((perf_counter() - started) * 1000, 1),
            "ontology_version": service.ontology_version, "run_id": context.last_run_id}
    _log_turn(student.student_id, question, data)
    return jsonify(success=True, data=data)


@bp.post("/reset")
def reset():
    """Bắt đầu cuộc trò chuyện mới: quên "môn đó", kế hoạch vừa rồi và (cố vấn) sinh viên đang hỏi."""
    if session.get("role") == "advisor":
        session.pop("qa_context", None)
        session.pop("qa_advisor_students", None)
        return jsonify(success=True)
    student_id = _student_id(request.get_json(silent=True) or {})
    student = current_app.student_data_service.get_student(student_id) if student_id else None
    if student is not None:                   # ngữ cảnh lưu theo mã đã chuẩn hoá (student.student_id), như ở /ask
        store = dict(session.get("qa_context") or {})
        store.pop(student.student_id, None)
        session["qa_context"] = store
    return jsonify(success=True)
