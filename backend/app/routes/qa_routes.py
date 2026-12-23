"""API chatbot hỏi đáp học vụ: POST /api/qa/ask, POST /api/qa/reset.

Luồng: hiểu câu hỏi (luật, Gemini nếu bật) -> QA tool (ontology + rule engine) -> câu xin lập kế hoạch thì chạy Agent
pipeline có sẵn (StandardValidator kiểm) -> soạn câu trả lời theo mẫu -> bộ kiểm tra: mã học phần / số tín chỉ không có
bằng chứng thì từ chối. Sinh viên chỉ hỏi về hồ sơ của chính mình; cố vấn hỏi về sinh viên thuộc lớp được phân công
(kiểm ở `advisor_scope_denied` trong app.py qua `student_id` trong body).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from flask import Blueprint, current_app, jsonify, request, session
from pydantic import ValidationError

from backend.app.config import Config
from backend.app.qa import QAContext, QAToolRouter, explain_plan
from backend.app.qa.answer import compose
from backend.app.qa.llm_gemini import build_llm_call
from backend.app.qa.router import QAOutcome, QAResponse
from backend.app.qa.understanding import PLAN_REQUEST, WHY_PLAN
from backend.app.schemas import PlanningRequest
from backend.app.services.ontology_evidence_service import EvidenceSourceError

bp = Blueprint("qa", __name__, url_prefix="/api/qa")
MAX_QUESTION_LENGTH = 500
DEFAULT_TARGET_CREDITS = 15.0          # giống mặc định của trang Kế hoạch học tập (agent-client.js)
LOG_PATH = Path(Config.BASE_DIR) / "artifacts" / "qa_logs" / "qa_turns.jsonl"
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
    return QAContext(last_codes=tuple(raw.get("last_codes") or ()), last_run_id=raw.get("last_run_id"))


def _save_context(student_id: str, context: QAContext) -> None:
    store = dict(session.get("qa_context") or {})
    store[student_id] = {"last_codes": list(context.last_codes), "last_run_id": context.last_run_id}
    session["qa_context"] = store


def _goal(student, hints: dict) -> str:
    if hints.get("goal") in ("on_time", "accelerated"):
        return hints["goal"]
    return "accelerated" if "vượt" in str(getattr(student, "study_goal", "") or "").lower() else "on_time"


def _run_planning(response: QAResponse, student, context: QAContext) -> QAResponse:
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
            if outcome.intent == WHY_PLAN and outcome.status == "needs_plan":
                try:
                    focus = item.course_codes[0] if item.course_codes else None
                    outcomes[i] = QAOutcome("ok", WHY_PLAN, "explain_plan", result=explain_plan(run_result, version, course_code=focus))
                except EvidenceSourceError as exc:
                    outcomes[i] = QAOutcome("error", WHY_PLAN, "explain_plan", error_code=str(exc))
    return QAResponse(response.question, response.parsed, tuple(outcomes))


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
    response = _run_planning(router.answer(student, question, context), student, context)
    names = {code: data.get("name") for code, data in engine.course_data.items()}
    answer = compose(response, names, engine.course_data)
    _save_context(student.student_id, context)
    data = {**answer.to_dict(), "latency_ms": round((perf_counter() - started) * 1000, 1),
            "ontology_version": service.ontology_version, "run_id": context.last_run_id}
    _log_turn(student.student_id, question, data)
    return jsonify(success=True, data=data)


@bp.post("/reset")
def reset():
    """Bắt đầu cuộc trò chuyện mới: quên "môn đó" và kế hoạch vừa rồi."""
    student_id = _student_id(request.get_json(silent=True) or {})
    student = current_app.student_data_service.get_student(student_id) if student_id else None
    if student is not None:                   # ngữ cảnh lưu theo mã đã chuẩn hoá (student.student_id), như ở /ask
        store = dict(session.get("qa_context") or {})
        store.pop(student.student_id, None)
        session["qa_context"] = store
    return jsonify(success=True)
