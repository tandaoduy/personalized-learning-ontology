"""
Advisor-facing page routes and API endpoints for consultations and evaluations.
"""

import csv
import io
import json
from datetime import datetime
from pathlib import Path

from flask import Blueprint, Response, current_app, jsonify, redirect, render_template, request, session, url_for

from backend.app.services.advisor_scope import advisor_classes, class_in_scope, filter_students

bp = Blueprint("advisor_role", __name__, url_prefix="/advisor")
api_bp = Blueprint("advisor_api", __name__, url_prefix="/api/advisor")

DATA_DIR = Path(__file__).resolve().parents[3] / "data"
CONSULTATIONS_PATH = DATA_DIR / "consultations.json"
EVALUATIONS_PATH = DATA_DIR / "evaluations.json"
ADVISOR_AUDIT_PATH = DATA_DIR / "advisor_activity_log.json"


def _load_json_file(path: Path, default_data):
    if not path.exists():
        return default_data
    try:
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default_data


def _save_json_file(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _append_advisor_audit(event_type: str, record: dict):
    """Lưu nhật ký chung phục vụ kiểm tra và làm tài liệu nghiệp vụ."""
    audit = _load_json_file(ADVISOR_AUDIT_PATH, {
        "schema_version": 1,
        "records": [],
    })
    audit.setdefault("schema_version", 1)
    audit.setdefault("records", []).append({
        "event_id": f"AUDIT_{int(datetime.now().timestamp() * 1000)}",
        "event_type": event_type,
        "created_at": record.get("created_at") or datetime.now().isoformat(timespec="seconds"),
        "advisor_username": record.get("advisor_username", "system"),
        "advisor_name": record.get("advisor_name", "Cố vấn học tập"),
        "student_id": record.get("student_id"),
        "student_name": record.get("student_name"),
        "record": record,
    })
    _save_json_file(ADVISOR_AUDIT_PATH, audit)


def _validate_advisor_plan(student_id: str, courses: list[dict]) -> tuple[list[dict], list[str], int]:
    """Validate advisor-selected courses against the same rules as recommendation."""
    service = current_app.student_data_service
    student = service.get_student(student_id)
    if not student:
        return [], ["Không tìm thấy sinh viên."], 0

    engine = current_app.recommendation_engine
    if engine is None:
        return [], ["Bộ máy kiểm tra điều kiện học vụ chưa sẵn sàng."], 0

    result = engine.get_recommendation(student, priority_mode="standard")
    eligible_codes = {str(course.code).upper() for course in result.eligible_courses}
    excluded_by_code = {
        str(course.code).upper(): list(getattr(course, "failed_rules", []) or [])
        for course in result.excluded_courses
    }
    rule_labels = {
        "prerequisite": "chưa thỏa điều kiện tiên quyết",
        "open_semester": "không mở trong học kỳ kế tiếp",
        "recommended_semester": "chưa đến học kỳ khuyến nghị",
        "forced_semester": "không đúng ràng buộc học kỳ",
        "english_level_waived": "được miễn vì đã học bậc tiếng Anh cao hơn",
        "graduation_debt": "còn học phần chưa đạt, chưa xét học phần tốt nghiệp",
        "not_in_program": "không thuộc chương trình đào tạo của sinh viên",
        "specialization": "không thuộc chuyên ngành của sinh viên",
        "already_completed": "đã hoàn thành",
        "elective_quota": "đã đủ hạn ngạch học phần tự chọn",
    }

    validated_courses = []
    errors = []
    seen_codes = set()
    for raw_course in courses:
        code = str(raw_course.get("course_code") or raw_course.get("code") or "").strip().upper()
        if not code or code in seen_codes:
            continue
        seen_codes.add(code)
        course_info = engine.course_data.get(code)
        if not course_info:
            errors.append(f"Không tìm thấy học phần {code} trong danh mục.")
            continue
        if code not in eligible_codes:
            reasons = [rule_labels.get(rule, rule) for rule in excluded_by_code.get(code, [])]
            detail = ", ".join(reasons) if reasons else "không đủ điều kiện học vụ ở thời điểm hiện tại"
            errors.append(f"{code} - {course_info.get('name', code)}: {detail}.")
            continue

        normalized = dict(raw_course)
        normalized["course_code"] = code
        normalized["course_name"] = course_info.get("name", code)
        normalized["credits"] = float(course_info.get("credits", 0) or 0)
        validated_courses.append(normalized)

    total_credits = sum(course["credits"] for course in validated_courses)
    max_credits = int(current_app.config.get("REGISTER_MAX_CREDITS", 27))
    if total_credits > max_credits:
        errors.append(f"Tổng số tín chỉ {total_credits:g} vượt quá mức tối đa {max_credits} tín chỉ.")

    return validated_courses, errors, total_credits


# --- UI Page Routes (Các trang chức năng riêng biệt, không dùng chung) ---

@bp.route("/dashboard")
def legacy_dashboard():
    """Đường dẫn trang chủ cũ, giữ lại cho bookmark."""
    return redirect(url_for("advisor_role.dashboard"))


@bp.route("")
def dashboard():
    """Trang chủ CVHT hiển thị lưới thẻ SVG chuyển đến từng chức năng riêng biệt."""
    if session.get("role") != "advisor":
        return redirect(url_for("index"))
    return render_template("advisor/dashboard.html")


@bp.route("/students")
def students():
    """Trang riêng: Tìm kiếm và lọc sinh viên đa chiều."""
    if session.get("role") != "advisor":
        return redirect(url_for("index"))
    return render_template("advisor/students.html")


@bp.route("/at-risk")
def at_risk():
    """Trang riêng: Nhận diện sinh viên nguy cơ chậm tiến độ."""
    if session.get("role") != "advisor":
        return redirect(url_for("index"))
    return render_template("advisor/at-risk.html")


@bp.route("/profile")
def profile():
    """Trang riêng: Xem hồ sơ và lịch sử học phần sinh viên."""
    if session.get("role") != "advisor":
        return redirect(url_for("index"))
    return render_template("advisor/profile.html")


@bp.route("/student-editor")
def student_editor():
    """Trang riêng: Thêm mới hồ sơ học tập sinh viên (giao diện như sinh viên tự cập nhật)."""
    if session.get("role") != "advisor":
        return redirect(url_for("index"))
    # Cố vấn không được cập nhật hồ sơ đã có: link sửa cũ chuyển về trang xem hồ sơ.
    if request.args.get("id"):
        return redirect(url_for("advisor_role.profile", id=request.args["id"]))
    from flask import current_app
    engine = current_app.recommendation_engine
    cohorts_data = []
    if engine:
        cohorts_data = getattr(engine, "cohorts", [])
    return render_template("advisor/student_editor.html", cohorts=cohorts_data)


@bp.route("/scenarios")
def scenarios():
    """Sinh kế hoạch cho một sinh viên phụ trách (?id=), dùng chung giao diện với trang của sinh viên."""
    if session.get("role") != "advisor":
        return redirect(url_for("index"))
    from backend.app.routes.student_role_routes import plan_context
    student_id = (request.args.get("id") or "").strip()
    student = current_app.student_data_service.get_student(student_id) if student_id else None
    if student and not class_in_scope(student.academic_class):
        return redirect(url_for("advisor_role.students"))
    return render_template(
        "advisor/scenarios.html",
        viewer="advisor",
        student=student,
        username=student.student_id if student else "",
        display_name=student.name if student else "",
        **plan_context(student),
    )


@bp.route("/programs")
def programs():
    """Xem mọi CTĐT (chỉ đọc, ?id= chọn CTĐT); CTĐT của các lớp được phân công xếp trước và mở sẵn."""
    if session.get("role") != "advisor":
        return redirect(url_for("index"))
    from backend.app.routes.student_role_routes import render_program_view
    service = current_app.training_office_service
    own, missing = {}, []
    for academic_class in sorted(c for c in advisor_classes() if c):
        item = service.class_program(academic_class)
        if item is None:
            missing.append(academic_class)
        else:
            own.setdefault(item["program_id"], []).append(academic_class)
    rows = [{"program_id": p["program_id"], "name": p["name"], "archived": p["archived"],
             "classes": own.get(p["program_id"], [])} for p in service.list_programs()]
    rows.sort(key=lambda p: (not p["classes"], p["archived"], p["name"].casefold()))
    wanted = (request.args.get("id") or "").strip()
    chosen = next((p for p in rows if p["program_id"] == wanted), None) if wanted else next(iter(rows), None)
    if wanted and chosen is None:
        return redirect(url_for("advisor_role.programs"))
    if not rows:
        notice = "Hệ thống chưa có chương trình đào tạo nào."
    else:
        notice = f"Lớp phụ trách chưa được gán chương trình đào tạo: {', '.join(missing)}." if missing else ""
    return render_program_view(chosen["program_id"] if chosen else None, chosen["classes"] if chosen else [], notice, rows)


@bp.route("/consultation")
def consultation():
    """Chốt kế hoạch và ghi nhận xét; chỉ mở cho một sinh viên, đi từ trang Sinh kế hoạch."""
    if session.get("role") != "advisor":
        return redirect(url_for("index"))
    student_id = (request.args.get("id") or "").strip()
    student = current_app.student_data_service.get_student(student_id) if student_id else None
    if not student:
        return redirect(url_for("advisor_role.scenarios"))
    if not class_in_scope(student.academic_class):
        return redirect(url_for("advisor_role.students"))
    return render_template("advisor/consultation.html", student=student)


@bp.route("/class-summary")
def class_summary_page():
    """Bảng tổng hợp sinh viên theo lớp, ưu tiên các trường hợp cần tư vấn."""
    if session.get("role") != "advisor":
        return redirect(url_for("index"))
    return render_template("advisor/class_summary.html", classes=sorted(advisor_classes()))


@bp.route("/student-report/<student_id>")
def student_report_page(student_id):
    """Báo cáo tư vấn của một sinh viên (xem và in/lưu PDF)."""
    if session.get("role") != "advisor":
        return redirect(url_for("index"))
    student = current_app.student_data_service.get_student(student_id)
    if not student or not class_in_scope(student.academic_class):
        return redirect(url_for("advisor_role.class_summary_page"))
    return render_template("advisor/student_report.html", student=student, generated_at=datetime.now().strftime("%d/%m/%Y %H:%M"),
                           advisor_name=session.get("display_name", ""))


@bp.route("/reports")
def reports():
    """Trang riêng: Xuất báo cáo tư vấn và ghi nhận đánh giá 5 sao về hệ thống."""
    if session.get("role") != "advisor":
        return redirect(url_for("index"))
    return render_template("advisor/reports.html")


# --- REST API Routes ---

@api_bp.route("/stats", methods=["GET"])
def get_stats():
    """Trả về số liệu thống kê tổng quan cho màn hình Dashboard CVHT."""
    try:
        service = current_app.student_data_service
        students_list = filter_students(service.get_all_students())
        total_students = len(students_list)
        
        analyzer = getattr(current_app, "progress_risk_analyzer", None)
        at_risk_count = 0
        for s in students_list:
            is_risk = False
            if analyzer:
                try:
                    res = analyzer.assess_student(s.__dict__, current_app.recommendation_engine)
                    if res.get("progress_status") == "BEHIND_SCHEDULE":
                        is_risk = True
                except Exception:
                    pass
            if not is_risk and not analyzer:
                gpa = getattr(s, "gpa_accumulated", 0.0)
                failed = getattr(s, "failed_courses", []) or []
                if gpa < 2.0 or len(failed) > 0:
                    is_risk = True
            if is_risk:
                at_risk_count += 1
                
        consultations_data = _load_json_file(CONSULTATIONS_PATH, {"consultations": []})
        total_consultations = len(consultations_data.get("consultations", []))
        
        evaluations_data = _load_json_file(EVALUATIONS_PATH, {"evaluations": []})
        evals = evaluations_data.get("evaluations", [])
        avg_rating = 5.0
        if evals:
            total_score = sum(
                (float(e.get("accuracy_rating", 5)) + float(e.get("usefulness_rating", 5))) / 2.0
                for e in evals
            )
            avg_rating = round(total_score / len(evals), 1)
            
        return jsonify({
            "success": True,
            "data": {
                "total_students": total_students,
                "at_risk_students": at_risk_count,
                "total_consultations": total_consultations,
                "average_rating": avg_rating,
            }
        })
    except Exception as exc:
        current_app.logger.exception("Lỗi lấy thống kê CVHT: %s", exc)
        return jsonify({"success": False, "error": "Không thể xử lý yêu cầu lúc này."}), 500
@api_bp.route("/validate-plan", methods=["POST"])
def validate_plan():
    """Check an advisor-edited plan before it is added or confirmed."""
    if session.get("role") != "advisor":
        return jsonify({"success": False, "error": "Advisor role required."}), 403

    payload = request.get_json(silent=True) or {}
    student_id = str(payload.get("student_id") or "").strip()
    courses = payload.get("recommended_courses")
    if not student_id or not isinstance(courses, list):
        return jsonify({"success": False, "error": "student_id and recommended_courses are required."}), 400

    validated_courses, errors, total_credits = _validate_advisor_plan(student_id, courses)
    return jsonify({
        "success": not errors,
        "data": {
            "courses": validated_courses,
            "total_credits": total_credits,
            "errors": errors,
        },
        "error": " ".join(errors) if errors else None,
    }), 200 if not errors else 422


@api_bp.route("/consultations", methods=["POST"])
def save_consultation():
    if session.get("role") != "advisor":
        return jsonify({"success": False, "error": "Advisor role required."}), 403

    """Lưu nhận xét tư vấn và kế hoạch học tập đã xác nhận cho sinh viên."""
    try:
        payload = request.get_json(silent=True) or {}
        student_id = str(payload.get("student_id") or "").strip()
        if not student_id:
            return jsonify({"success": False, "error": "student_id là bắt buộc"}), 400
            
        raw_courses = payload.get("recommended_courses")
        if not isinstance(raw_courses, list):
            return jsonify({"success": False, "error": "recommended_courses must be a list."}), 400
        validated_courses, validation_errors, total_credits = _validate_advisor_plan(student_id, raw_courses)
        if validation_errors:
            return jsonify({"success": False, "error": " ".join(validation_errors)}), 422

        data = _load_json_file(CONSULTATIONS_PATH, {"consultations": []})
        
        record = {
            "id": f"CONS_{int(datetime.now().timestamp() * 1000)}",
            "student_id": student_id,
            "student_name": str(payload.get("student_name") or "").strip(),
            "advisor_username": session.get("username", "system"),
            "advisor_name": session.get("display_name", "Cố vấn học tập"),
            "notes": str(payload.get("notes") or "").strip(),
            "recommended_courses": validated_courses,
            "scenario_used": str(payload.get("scenario_used") or "Tối ưu chuẩn").strip(),
            "total_credits": total_credits,
            "created_at": datetime.now().isoformat(timespec="seconds"),
        }
        
        data.setdefault("consultations", []).append(record)
        _save_json_file(CONSULTATIONS_PATH, data)
        _append_advisor_audit("plan_confirmation", record)
        
        current_app.logger.info("Đã lưu tư vấn cho sinh viên")
        return jsonify({
            "success": True,
            "message": "Đã ghi nhận nhận xét và xác nhận kế hoạch thành công.",
            "data": record,
        })
    except Exception as exc:
        current_app.logger.exception("Lỗi lưu nhận xét tư vấn: %s", exc)
        return jsonify({"success": False, "error": "Không thể xử lý yêu cầu lúc này."}), 500


@api_bp.route("/consultations/<student_id>", methods=["GET"])
def get_student_consultations(student_id: str):
    """Lấy lịch sử tư vấn của một sinh viên cụ thể."""
    try:
        data = _load_json_file(CONSULTATIONS_PATH, {"consultations": []})
        records = [
            r for r in data.get("consultations", [])
            if str(r.get("student_id") or "").strip().lower() == str(student_id).strip().lower()
        ]
        records.sort(key=lambda x: str(x.get("created_at", "")), reverse=True)
        return jsonify({
            "success": True,
            "data": records,
            "total": len(records),
        })
    except Exception as exc:
        current_app.logger.exception("Lỗi lấy lịch sử tư vấn cho sinh viên")
        return jsonify({"success": False, "error": "Không thể xử lý yêu cầu lúc này."}), 500


@api_bp.route("/evaluations", methods=["POST"])
def save_evaluation():
    if session.get("role") != "advisor":
        return jsonify({"success": False, "error": "Advisor role required."}), 403

    """Ghi nhận đánh giá của CVHT về độ chính xác và hữu ích của hệ thống."""
    try:
        payload = request.get_json(silent=True) or {}
        data = _load_json_file(EVALUATIONS_PATH, {"evaluations": []})
        
        try:
            acc_rating = int(payload.get("accuracy_rating", 5))
            use_rating = int(payload.get("usefulness_rating", 5))
        except (ValueError, TypeError):
            acc_rating, use_rating = 5, 5
            
        record = {
            "id": f"EVAL_{int(datetime.now().timestamp() * 1000)}",
            "advisor_username": session.get("username", "system"),
            "advisor_name": session.get("display_name", "Cố vấn học tập"),
            "accuracy_rating": max(1, min(5, acc_rating)),
            "usefulness_rating": max(1, min(5, use_rating)),
            "comments": str(payload.get("comments") or "").strip(),
            "created_at": datetime.now().isoformat(timespec="seconds"),
        }
        
        data.setdefault("evaluations", []).append(record)
        _save_json_file(EVALUATIONS_PATH, data)
        _append_advisor_audit("system_evaluation", record)
        
        current_app.logger.info("Đã lưu đánh giá từ CVHT")
        return jsonify({
            "success": True,
            "message": "Cảm ơn ý kiến phản hồi và đánh giá của bạn!",
            "data": record,
        })
    except Exception as exc:
        current_app.logger.exception("Lỗi lưu đánh giá hệ thống: %s", exc)
        return jsonify({"success": False, "error": "Không thể xử lý yêu cầu lúc này."}), 500


@api_bp.route("/evaluations", methods=["GET"])
def get_evaluations():
    if session.get("role") != "advisor":
        return jsonify({"success": False, "error": "Advisor role required."}), 403

    """Lấy danh sách các đánh giá từ CVHT."""
    try:
        data = _load_json_file(EVALUATIONS_PATH, {"evaluations": []})
        records = data.get("evaluations", [])
        records.sort(key=lambda x: str(x.get("created_at", "")), reverse=True)
        return jsonify({
            "success": True,
            "data": records,
            "total": len(records),
        })
    except Exception as exc:
        current_app.logger.exception("Lỗi lấy danh sách đánh giá: %s", exc)
        return jsonify({"success": False, "error": "Không thể xử lý yêu cầu lúc này."}), 500


def _analyzer():
    analyzer = getattr(current_app, "progress_risk_analyzer", None)
    if analyzer:
        return analyzer
    from backend.app.services.progress_risk_analyzer import ProgressRiskAnalyzer
    return ProgressRiskAnalyzer(current_app.recommendation_engine)


LOW_GPA = 5.0          # điểm trung bình tích lũy (thang 10) dưới mức này được xem là thấp
ADVICE_THRESHOLD = 15  # nợ 1 môn hoặc thiếu ít tín chỉ chưa đủ để xếp vào nhóm cần tư vấn
STATUS_LABELS = {"BEHIND_SCHEDULE": "Chậm tiến độ", "AT_RISK": "Có nguy cơ", "ON_TRACK": "Đúng tiến độ", "UNKNOWN": "Chưa xác định"}


def _class_summary_rows(academic_class: str):
    """Mỗi sinh viên một dòng kèm điểm ưu tiên tư vấn; sinh viên cần tư vấn nhất xếp trước."""
    students = filter_students(current_app.student_data_service.get_all_students())
    if academic_class:
        students = [s for s in students if str(s.academic_class or "").strip() == academic_class]
    engine, analyzer, rows = current_app.recommendation_engine, _analyzer(), []
    from backend.app.services.recommendation.constants import EQUIVALENT_COURSES
    course_data = getattr(engine, "course_data", {}) or {}

    def info(code):
        data = course_data.get(code) or course_data.get(EQUIVALENT_COURSES.get(code, "")) or {}
        return {"code": code, "name": str(data.get("name") or code), "credits": int(data.get("credit") or 0)}

    for s in students:
        try:
            risk = analyzer.assess_student(s.__dict__, engine)
        except Exception:
            current_app.logger.exception("Không phân tích được tiến độ của một sinh viên")
            risk = {"progress_status": "UNKNOWN"}
        status = risk.get("progress_status", "UNKNOWN")
        failed_codes = sorted({str(c).strip().upper() for c in (s.failed_courses or []) if str(c).strip()})
        blocked_codes = (risk.get("failed_courses_analysis") or {}).get("blocked_required_courses") or []
        failed, blocked = len(s.failed_courses or []), len(blocked_codes)
        failed_courses = [info(c) for c in failed_codes]
        blocked_courses = [{**info(c), "blocked_by": sorted(set((course_data.get(c) or {}).get("prereqs") or []) & set(failed_codes))}
                           for c in blocked_codes]
        gap = (risk.get("credit_progress") or {}).get("credit_gap") or 0
        gpa = float(getattr(s, "gpa_accumulated", 0) or 0)
        reasons, score = [], 0
        if status == "BEHIND_SCHEDULE": reasons.append("Chậm tiến độ"); score += 30
        elif status == "AT_RISK": reasons.append("Có nguy cơ chậm tiến độ"); score += 20
        if blocked: reasons.append(f"Thiếu tiên quyết: {blocked} học phần bị chặn"); score += 15
        if failed >= 2: reasons.append(f"Nợ {failed} học phần"); score += 5 * min(failed, 4)
        elif failed == 1: reasons.append("Nợ 1 học phần"); score += 3
        if 0 < gpa < LOW_GPA: reasons.append(f"GPA thấp ({gpa:.2f}/10)"); score += 15
        if gap >= 10: reasons.append(f"Thiếu {gap} tín chỉ so với khung"); score += 5
        rows.append({"student_id": s.student_id, "name": s.name, "academic_class": s.academic_class,
                     "current_semester": s.current_semester, "gpa": round(gpa, 2),
                     "credits": s.total_credits_accumulated, "failed_count": failed, "blocked_count": blocked,
                     "status": status, "status_label": STATUS_LABELS.get(status, status),
                     "needs_advice": score >= ADVICE_THRESHOLD, "priority": score, "reasons": reasons,
                     "failed_courses": failed_courses, "blocked_courses": blocked_courses})
    rows.sort(key=lambda r: (-r["priority"], r["student_id"]))
    return rows


@api_bp.route("/class-summary", methods=["GET"])
def class_summary():
    if session.get("role") != "advisor":
        return jsonify({"success": False, "error": "Advisor role required."}), 403
    academic_class = str(request.args.get("class") or "").strip()
    if academic_class and not class_in_scope(academic_class):
        return jsonify({"success": False, "error": "Lớp này không thuộc phạm vi bạn phụ trách."}), 403
    rows = _class_summary_rows(academic_class)
    return jsonify({"success": True, "data": rows, "total": len(rows), "needs_advice": sum(r["needs_advice"] for r in rows)})


def _csv_cell(value):
    """Chặn công thức bảng tính (=, +, -, @) khi mở file CSV bằng Excel."""
    text = str(value if value is not None else "")
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


@api_bp.route("/class-summary.csv", methods=["GET"])
def class_summary_csv():
    """Xuất báo cáo tư vấn cả lớp (CSV, mở được bằng Excel)."""
    if session.get("role") != "advisor":
        return jsonify({"success": False, "error": "Advisor role required."}), 403
    academic_class = str(request.args.get("class") or "").strip()
    if academic_class and not class_in_scope(academic_class):
        return jsonify({"success": False, "error": "Lớp này không thuộc phạm vi bạn phụ trách."}), 403
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["Mã sinh viên", "Họ tên", "Lớp", "Học kỳ", "GPA tích lũy", "Tín chỉ tích lũy", "Số học phần nợ",
                     "Tình trạng tiến độ", "Cần tư vấn", "Lý do"])
    for r in _class_summary_rows(academic_class):
        writer.writerow([_csv_cell(v) for v in (r["student_id"], r["name"], r["academic_class"], r["current_semester"], r["gpa"],
                                                 r["credits"], r["failed_count"], r["status_label"],
                                                 "Có" if r["needs_advice"] else "Không", "; ".join(r["reasons"]))])
    filename = f"bao-cao-tu-van-{academic_class or 'tat-ca-lop'}.csv".replace("/", "-")
    return Response("\ufeff" + buffer.getvalue(), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@api_bp.route("/class-summary.xlsx", methods=["GET"])
def class_summary_xlsx():
    """Xuất báo cáo tư vấn cả lớp ra file Excel (.xlsx) có định dạng sẵn."""
    if session.get("role") != "advisor":
        return jsonify({"success": False, "error": "Advisor role required."}), 403
    academic_class = str(request.args.get("class") or "").strip()
    if academic_class and not class_in_scope(academic_class):
        return jsonify({"success": False, "error": "Lớp này không thuộc phạm vi bạn phụ trách."}), 403
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    rows = _class_summary_rows(academic_class)
    wb = Workbook()
    ws = wb.active
    ws.title = (academic_class or "Tất cả lớp")[:31].replace("/", "-")
    headers = ["Mã sinh viên", "Họ tên", "Lớp", "Học kỳ", "GPA tích lũy", "Tín chỉ tích lũy", "Số học phần nợ",
               "Tình trạng tiến độ", "Cần tư vấn", "Lý do", "Học phần nợ", "Học phần bị chặn (do nợ tiên quyết)"]
    widths = [14, 26, 14, 9, 13, 15, 15, 22, 12, 48, 44, 52]
    need = sum(r["needs_advice"] for r in rows)
    course_line = lambda c: f"{c['code']} – {c['name']} ({c['credits']} TC)"

    ws.append([f"BÁO CÁO TƯ VẤN HỌC TẬP – LỚP {academic_class or 'TẤT CẢ'}"])
    ws.append([f"Ngày xuất: {datetime.now().strftime('%d/%m/%Y %H:%M')} · {need}/{len(rows)} sinh viên cần tư vấn"])
    ws.append([])
    ws.append(headers)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(headers))
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=len(headers))
    ws["A1"].font = Font(bold=True, size=14, color="1E3A8A")
    ws["A2"].font = Font(italic=True, color="64748B")

    thin = Side(style="thin", color="E2E8F0")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    head_fill, head_font = PatternFill("solid", fgColor="3B6FF5"), Font(bold=True, color="FFFFFF")
    head_row = 4

    def style_header(sheet, row, col_widths):
        for col, width in enumerate(col_widths, start=1):
            sheet.column_dimensions[get_column_letter(col)].width = width
            cell = sheet.cell(row=row, column=col)
            cell.font, cell.fill, cell.border = head_font, head_fill, border
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        sheet.row_dimensions[row].height = 30

    style_header(ws, head_row, widths)
    wrap_cols = {10, 11, 12}
    status_fill = {"BEHIND_SCHEDULE": "FEE2E2", "AT_RISK": "FEF3C7", "ON_TRACK": "DCFCE7"}
    for r in rows:
        blocked_lines = [course_line(c) + (f" ← nợ {', '.join(c['blocked_by'])}" if c["blocked_by"] else "") for c in r["blocked_courses"]]
        ws.append([r["student_id"], r["name"], r["academic_class"], r["current_semester"], r["gpa"] or None,
                   r["credits"], r["failed_count"], r["status_label"], "Có" if r["needs_advice"] else "Không",
                   "\n".join(r["reasons"]), "\n".join(course_line(c) for c in r["failed_courses"]), "\n".join(blocked_lines)])
        i = ws.max_row
        for col in range(1, len(headers) + 1):
            cell = ws.cell(row=i, column=col)
            cell.border = border
            cell.alignment = Alignment(vertical="top", wrap_text=col in wrap_cols,
                                       horizontal="center" if col in (1, 3, 4, 5, 6, 7, 9) else "left")
        ws.cell(row=i, column=1).number_format = "@"
        ws.cell(row=i, column=5).number_format = "0.00"
        if r["failed_count"]:
            ws.cell(row=i, column=7).font = Font(bold=True, color="DC2626")
            ws.cell(row=i, column=11).font = Font(color="B91C1C")
        if r["status"] in status_fill:
            ws.cell(row=i, column=8).fill = PatternFill("solid", fgColor=status_fill[r["status"]])
        if r["needs_advice"]:
            ws.cell(row=i, column=9).font = Font(bold=True, color="DC2626")
        lines = max(len(r["reasons"]), len(r["failed_courses"]), len(blocked_lines), 1)
        ws.row_dimensions[i].height = max(20, 15 * lines + 4)

    # Sheet 2: mỗi học phần một dòng để lọc/sắp xếp.
    detail = wb.create_sheet("Chi tiết học phần")
    detail_headers = ["Mã sinh viên", "Họ tên", "Loại", "Mã học phần", "Tên học phần", "Số TC", "Ghi chú"]
    detail.append(detail_headers)
    style_header(detail, 1, [14, 26, 14, 14, 44, 9, 40])
    kind_fill = {"Nợ": PatternFill("solid", fgColor="FEE2E2"), "Bị chặn": PatternFill("solid", fgColor="FFEDD5")}
    for r in rows:
        items = [("Nợ", c, "Chưa đạt, cần học lại") for c in r["failed_courses"]]
        items += [("Bị chặn", c, f"Chưa học được do nợ tiên quyết {', '.join(c['blocked_by'])}" if c["blocked_by"] else "Chưa đủ tiên quyết")
                  for c in r["blocked_courses"]]
        for kind_label, c, note in items:
            detail.append([r["student_id"], r["name"], kind_label, c["code"], c["name"], c["credits"], note])
            i = detail.max_row
            for col in range(1, len(detail_headers) + 1):
                cell = detail.cell(row=i, column=col)
                cell.border = border
                cell.alignment = Alignment(vertical="center", horizontal="center" if col in (1, 3, 4, 6) else "left")
            detail.cell(row=i, column=1).number_format = "@"
            detail.cell(row=i, column=3).fill = kind_fill[kind_label]
    detail.freeze_panes = "C2"
    detail.auto_filter.ref = f"A1:{get_column_letter(len(detail_headers))}{max(detail.max_row, 1)}"

    ws.freeze_panes = ws.cell(row=head_row + 1, column=3)
    ws.auto_filter.ref = f"A{head_row}:{get_column_letter(len(headers))}{max(ws.max_row, head_row)}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToHeight = 0

    buffer = io.BytesIO()
    wb.save(buffer)
    filename = f"bao-cao-tu-van-{academic_class or 'tat-ca-lop'}.xlsx".replace("/", "-")
    return Response(buffer.getvalue(), mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@api_bp.route("/risk-analysis/<student_id>", methods=["GET"])
def get_student_risk_analysis(student_id):
    """Trả về báo cáo phân tích rủi ro tiến độ đa chiều theo ontology CurriculumProgram."""
    try:
        service = current_app.student_data_service
        student = service.get_student(student_id)
        if not student:
            return jsonify({"success": False, "error": "Không tìm thấy sinh viên"}), 404

        analyzer = getattr(current_app, "progress_risk_analyzer", None)
        if not analyzer:
            from backend.app.services.progress_risk_analyzer import ProgressRiskAnalyzer
            analyzer = ProgressRiskAnalyzer(current_app.recommendation_engine)

        analysis = analyzer.assess_student(student.__dict__, current_app.recommendation_engine)
        return jsonify({"success": True, "data": analysis})
    except Exception as exc:
        current_app.logger.exception("Lỗi khi phân tích rủi ro tiến độ: %s", exc)
        return jsonify({"success": False, "error": "Không thể xử lý yêu cầu lúc này."}), 500
