"""
Các route của luồng gợi ý kế hoạch học tập.
"""

from datetime import datetime
import json
import logging
from pathlib import Path
import time

from flask import Blueprint, current_app, jsonify, request, session

logger = logging.getLogger(__name__)

bp = Blueprint("recommendations", __name__, url_prefix="/api")

STUDENT_FEEDBACK_PATH = Path(__file__).resolve().parents[3] / "data" / "student_feedback.json"


def _load_student_feedback():
    if not STUDENT_FEEDBACK_PATH.exists():
        return {"feedback": []}
    try:
        with STUDENT_FEEDBACK_PATH.open("r", encoding="utf-8") as file:
            return json.load(file)
    except (OSError, json.JSONDecodeError):
        return {"feedback": []}


def _save_student_feedback(data):
    STUDENT_FEEDBACK_PATH.parent.mkdir(parents=True, exist_ok=True)
    with STUDENT_FEEDBACK_PATH.open("w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2)


@bp.route("/recommendations", methods=["POST"])
@bp.route("/recommend", methods=["POST"])
def get_recommendation():
    """Sinh gợi ý kế hoạch học tập cho một sinh viên."""
    started_at = time.perf_counter()
    student_id = None

    try:
        role = session.get("role")
        if role not in {"student", "advisor"}:
            return jsonify({"success": False, "error": "Bạn cần đăng nhập trước khi tạo gợi ý."}), 401
        if current_app.recommendation_engine is None:
            return jsonify({
                "success": False,
                "error": "Bộ máy gợi ý chưa sẵn sàng. Vui lòng kiểm tra đường dẫn ontology.",
            }), 500

        data = request.get_json(silent=True) or {}
        student_id = str(data.get("student_id", "")).strip()

        if not student_id:
            return jsonify({
                "success": False,
                "error": "student_id không được để trống",
            }), 400
        if role == "student" and student_id != session.get("username"):
            return jsonify({"success": False, "error": "Bạn chỉ được tạo gợi ý cho hồ sơ của mình."}), 403

        logger.info(
            "Recommendation request: endpoint=%s",
            request.path,
        )

        student_service = current_app.student_data_service
        student = student_service.get_student(student_id)

        if not student:
            return jsonify({
                "success": False,
                "error": f"Không tìm thấy sinh viên {student_id}",
            }), 404

        errors = student.validate()
        if errors:
            return jsonify({
                "success": False,
                "error": "Dữ liệu sinh viên không hợp lệ",
                "details": errors,
            }), 400

        scenario = str(data.get("scenario", "standard")).strip().lower()
        if scenario not in {"standard", "compare"}:
            scenario = "standard"
        is_compare = scenario == "compare" or bool(data.get("compare", False))
        num_plans = 3 if is_compare else 1

        import random

        plans = []
        engine = current_app.recommendation_engine
        explanation_generator = getattr(current_app, "explanation_generator", None)
        max_credits = current_app.config.get("REGISTER_MAX_CREDITS", 27)

        for i in range(num_plans):
            if i == 0:
                seed_offset = data.get("seed_offset")
                if seed_offset is None:
                    if data.get("randomize"):
                        seed_offset = random.randint(1, 1000000)
                    else:
                        seed_offset = 0
            else:
                seed_offset = random.randint(1, 1000000)

            result = engine.get_recommendation(
                student,
                seed_offset=seed_offset,
                priority_mode="standard",
            )
            result.generated_at = datetime.now().isoformat()
            result.processing_time_ms = round((time.perf_counter() - started_at) * 1000, 2)

            explanation_text = ""
            if explanation_generator is not None:
                explanation_text = explanation_generator.generate_recommendation_summary(
                    result,
                    max_credits=max_credits,
                )

            payload = result.to_dict()
            payload["explanation"] = explanation_text
            
            mandatory_count = sum(1 for c in result.recommended_courses if c.total_priority_score >= 10000)
            elective_count = sum(1 for c in result.recommended_courses if c.total_priority_score < 10000)
            total_priority_score = sum(c.total_priority_score for c in result.recommended_courses)
            
            # Use 1-indexed for names
            if i == 0:
                plan_name = "Tối ưu chuẩn" if not data.get("randomize") else "Ngẫu nhiên hóa"
            else:
                plan_name = f"Thay thế tự chọn {i}"

            payload["summary_metrics"] = {
                "plan_name": plan_name,
                "plan_index": i,
                "total_credits": result.total_recommended_credits,
                "mandatory_count": mandatory_count,
                "elective_count": elective_count,
                "total_priority_score": total_priority_score
            }
            plans.append(payload)

        logger.info(
            "Legacy engine completed: num_plans=%s duration_ms=%s",
            len(plans),
            round((time.perf_counter() - started_at) * 1000, 2)
        )

        response_data = {"plans": plans} if is_compare else plans[0]

        return jsonify({
            "success": True,
            "data": response_data,
        })

    except Exception as exc:
        logger.exception("Failed to process recommendation request for student_id=%s", student_id)
        return jsonify({"success": False, "error": "Không thể tạo gợi ý lúc này.", "details": str(exc)}), 500


@bp.route("/agent/recommendations", methods=["POST"])
def get_agent_recommendation():
    """Sinh gợi ý qua AgentOrchestrator + 5 capabilities (song song với /api/recommendations)."""
    started_at = time.perf_counter()
    student_id = None

    try:
        role = session.get("role")
        if role not in {"student", "advisor"}:
            return jsonify({"success": False, "error": "Bạn cần đăng nhập trước khi tạo gợi ý."}), 401

        if current_app.recommendation_engine is None:
            return jsonify({
                "success": False,
                "error": "Bộ máy gợi ý chưa sẵn sàng. Vui lòng kiểm tra đường dẫn ontology.",
            }), 500
        if current_app.agent_orchestrator is None or current_app.ontology_evidence_service is None:
            return jsonify({
                "success": False,
                "error": "Agent pipeline chưa sẵn sàng.",
            }), 500

        data = request.get_json(silent=True) or {}
        student_id = str(data.get("student_id", "")).strip()
        if not student_id:
            return jsonify({"success": False, "error": "student_id không được để trống"}), 400
        if role == "student" and student_id != session.get("username"):
            return jsonify({"success": False, "error": "Bạn chỉ được tạo gợi ý cho hồ sơ của mình."}), 403

        student_service = current_app.student_data_service
        student = student_service.get_student(student_id)
        if not student:
            return jsonify({"success": False, "error": f"Không tìm thấy sinh viên {student_id}"}), 404

        errors = student.validate()
        if errors:
            return jsonify({
                "success": False,
                "error": "Dữ liệu sinh viên không hợp lệ",
                "details": errors,
            }), 400

        from backend.app.agent.pipeline import run_agent_pipeline
        from backend.app.schemas import PlanningRequest

        target_credits = data.get("target_credits", 15)
        goal = str(data.get("goal", "on_time")).strip().lower()
        if goal not in {"on_time", "accelerated"}:
            goal = "on_time"

        planning_request = PlanningRequest(
            request_id=f"api-{student_id}-{int(time.time())}",
            student_id=student_id,
            target_term_id=data.get("target_term_id", "next-term"),
            goal=goal,
            target_credits=target_credits,
        )

        logger.info("Agent pipeline start: student=%s goal=%s credits=%s", student_id, goal, target_credits)
        result = run_agent_pipeline(
            planning_request,
            student_service,
            current_app.recommendation_engine,
            current_app.ontology_evidence_service,
            current_app.agent_orchestrator,
        )

        elapsed_ms = round((time.perf_counter() - started_at) * 1000, 2)
        result["processing_time_ms"] = elapsed_ms
        logger.info(
            "Agent pipeline done: success=%s status=%s iteration=%s time_ms=%.2f",
            result.get("success"),
            result.get("status"),
            result.get("iteration", 0),
            elapsed_ms,
        )
        return jsonify(result)

    except Exception as exc:
        logger.exception("Agent recommendation failed for student_id=%s", student_id)
        return jsonify({
            "success": False,
            "error": "Không thể tạo gợi ý qua agent lúc này.",
            "details": str(exc),
        }), 500


@bp.route("/student-feedback", methods=["POST"])
def save_student_feedback():
    """Persist a student's rating and optional comment for a generated plan."""
    if session.get("role") != "student":
        return jsonify({"success": False, "error": "Student role required."}), 403

    payload = request.get_json(silent=True) or {}
    try:
        rating = int(payload.get("rating", 0))
    except (TypeError, ValueError):
        rating = 0

    if not 1 <= rating <= 5:
        return jsonify({"success": False, "error": "Rating must be between 1 and 5."}), 400

    comment = str(payload.get("comment") or "").strip()
    if len(comment) > 2000:
        return jsonify({"success": False, "error": "Comment must not exceed 2,000 characters."}), 400

    data = _load_student_feedback()
    record = {
        "id": f"STUDENT_FB_{int(datetime.now().timestamp() * 1000)}",
        "student_id": session.get("username", ""),
        "student_name": session.get("display_name", ""),
        "rating": rating,
        "comment": comment,
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }
    data.setdefault("feedback", []).append(record)
    _save_student_feedback(data)

    return jsonify({
        "success": True,
        "message": "Feedback saved.",
        "data": record,
    }), 201


def _chain_guidance(path):
    """Một câu cho biết cần làm gì với học phần đang xem, chỉ dựa vào trạng thái trong chuỗi."""
    target = next((c for c in path if c["relation"] == "target"), None)
    if target is None:
        return ""
    unlocks = sum(1 for c in path if c["relation"] == "after" and c["direct"])
    if target["status"] == "completed":
        return target["message"] + "."
    names = {c["course_code"]: c["course_name"] for c in path}
    missing = [f"{names.get(code, code)} ({code})" for code in target["missing_prerequisites"]]
    if missing:
        return f"Cần đạt trước: {', '.join(missing)}."
    text = "Chưa đạt, cần học lại." if target["status"] == "failed" else "Đã đủ điều kiện tiên quyết."
    return text + (f" Đạt học phần này sẽ mở đường cho {unlocks} học phần tiếp theo." if unlocks else "")


@bp.route("/courses/<course_code>/prerequisite-chain", methods=["GET"])
def get_course_prerequisite_chain(course_code):
    """Lấy chuỗi tiên quyết và phân tích trạng thái học phần."""
    student_id = request.args.get("student_id", "").strip()

    try:
        engine = current_app.recommendation_engine
        if not engine:
            return jsonify({
                "success": False,
                "error": "Bộ máy gợi ý chưa sẵn sàng."
            }), 500

        if not student_id:
            return jsonify({
                "success": False,
                "error": "student_id là bắt buộc."
            }), 400
        if session.get("role") == "student" and student_id != session.get("username"):
            return jsonify({
                "success": False,
                "error": "Bạn chỉ được xem dữ liệu hồ sơ của mình."
            }), 403

        student_service = current_app.student_data_service
        student = student_service.get_student(student_id)
        if not student:
            return jsonify({
                "success": False,
                "error": f"Không tìm thấy sinh viên {student_id}"
            }), 404

        analysis_result = engine.analyze_prerequisite_path(course_code, student)
        
        # Build API response
        course_code = engine._normalize_course_code(course_code)
        target_info = engine.course_data.get(course_code, {})

        critical = analysis_result.get("critical_course")
        guidance = _chain_guidance(analysis_result["path"])

        response_data = {
            "target_course": {
                "course_code": course_code,
                "course_name": target_info.get("name", course_code)
            },
            "program_id": analysis_result.get("program_id"),
            "prerequisite_chain": analysis_result["path"],
            "critical_course": critical,
            "guidance": guidance
        }

        return jsonify({
            "success": True,
            "data": response_data
        })

    except Exception as exc:
        current_app.logger.exception("Lỗi khi lấy chuỗi tiên quyết")
        return jsonify({"success": False, "error": "Không thể phân tích chuỗi tiên quyết lúc này."}), 500
