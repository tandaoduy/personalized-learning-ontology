"""Restricted Training Office API."""
from flask import Blueprint, current_app, jsonify, request, session
from backend.app.routes.auth_routes import ACCOUNTS_PATH
from backend.app.services.training_office_service import UNSET
import json
from pathlib import Path

ALLOWED_ROLES = ("training_office", "admin")  # admin quản lý chương trình đào tạo thay Phòng Đào tạo
bp = Blueprint("training_office", __name__, url_prefix="/api/training-office")

def _service(): return current_app.training_office_service
def _deny(): return jsonify(success=False, error="TRAINING_OFFICE_ROLE_REQUIRED"), 403
def _admin_only(): return jsonify(success=False, error="ADMIN_ROLE_REQUIRED"), 403
def _reload(): current_app.reload_ontology_services(background=True)

def _recalculate_students(course_code) -> dict:
    """Học phần đổi cờ tính tích lũy: cập nhật tín chỉ/GPA đang lưu. Ontology đã ghi xong nên lỗi ở đây
    được báo riêng, không coi là lưu học phần thất bại."""
    try:
        return {"students_recalculated": current_app.student_data_service.recalculate_accumulation(
            course_code, _service().accumulation_catalog())}
    except Exception:
        current_app.logger.exception("Không thể tính lại tín chỉ tích lũy/GPA sau khi sửa học phần")
        return {"students_recalculated": None}

@bp.get("/relations")
def relations(): return jsonify(success=True, data=_service().list_relations()) if session.get("role") in ALLOWED_ROLES else _deny()

@bp.get("/courses")
def courses(): return jsonify(success=True, data=_service().list_courses()) if session.get("role") in ALLOWED_ROLES else _deny()

@bp.get("/course-form-options")
def course_form_options(): return jsonify(success=True, data=_service().course_form_options()) if session.get("role") in ALLOWED_ROLES else _deny()

@bp.get("/courses/<course_code>")
def course_detail(course_code):
    if session.get("role") not in ALLOWED_ROLES: return _deny()
    try: return jsonify(success=True, data=_service().course_detail(course_code))
    except ValueError as exc: return jsonify(success=False, error=str(exc)), 404

@bp.post("/courses")
def create_course():
    if session.get("role") not in ALLOWED_ROLES: return _deny()
    try:
        body = request.get_json(silent=True) or {}
        if not str(body.get("level") or "").strip(): raise ValueError("LEVEL_REQUIRED")
        if not str(body.get("unit_id") or "").strip(): raise ValueError("UNIT_REQUIRED")
        record = _service().create_course(session["username"], body.get("course_code"), body.get("name"), body.get("credits"),
                                          name_en=body.get("name_en"), level=body.get("level"), unit_id=body.get("unit_id"),
                                          prerequisites=body.get("prerequisites"), corequisites=body.get("corequisites"),
                                          excluded_from_accumulation=body.get("excluded_from_accumulation", UNSET),
                                          description=body.get("description", UNSET), outcomes=body.get("outcomes", UNSET))
        _reload(); return jsonify(success=True, data=record), 201
    except ValueError as exc: return jsonify(success=False, error=str(exc)), 400

@bp.put("/courses/<course_code>")
def update_course(course_code):
    if session.get("role") not in ALLOWED_ROLES: return _deny()
    try:
        body = request.get_json(silent=True) or {}
        was_excluded = _service().excluded_from_accumulation(course_code)
        record = _service().update_course(session["username"], course_code, body.get("name"), body.get("credits"),
                                          body.get("prerequisites"), body.get("corequisites"),
                                          name_en=body["name_en"] if "name_en" in body else UNSET,
                                          level=body["level"] if "level" in body else UNSET,
                                          unit_id=body["unit_id"] if "unit_id" in body else UNSET,
                                          excluded_from_accumulation=body.get("excluded_from_accumulation", UNSET),
                                          description=body["description"] if "description" in body else UNSET,
                                          outcomes=body["outcomes"] if "outcomes" in body else UNSET)
        _reload()
        if record["excluded_from_accumulation"] != was_excluded:
            record = {**record, **_recalculate_students(record["code"])}
        return jsonify(success=True, data=record)
    except ValueError as exc: return jsonify(success=False, error=str(exc)), 400

@bp.delete("/courses/<course_code>")
def archive_course(course_code):
    if session.get("role") not in ALLOWED_ROLES: return _deny()
    try:
        record = _service().archive_course(session["username"], course_code); _reload()
        return jsonify(success=True, data=record)
    except ValueError as exc:
        status = 404 if str(exc).startswith("COURSE_NOT_FOUND") else 409 if str(exc).startswith("COURSE_IN_USE") else 400
        return jsonify(success=False, error=str(exc)), status

@bp.post("/courses/<course_code>/delete")
def delete_course(course_code):
    """Xóa hẳn (khác DELETE /courses/<mã> là lưu trữ)."""
    if session.get("role") not in ALLOWED_ROLES: return _deny()
    try:
        record = _service().delete_course(session["username"], course_code); _reload()
        return jsonify(success=True, data=record)
    except ValueError as exc:
        status = 404 if str(exc).startswith("COURSE_NOT_FOUND") else 409 if str(exc).startswith("COURSE_REFERENCED") else 400
        return jsonify(success=False, error=str(exc)), status

@bp.post("/courses/<course_code>/restore")
def restore_course(course_code):
    if session.get("role") not in ALLOWED_ROLES: return _deny()
    try:
        record = _service().restore_course(session["username"], course_code); _reload()
        return jsonify(success=True, data=record)
    except ValueError as exc: return jsonify(success=False, error=str(exc)), 404

@bp.put("/relations/<relation>")
def relation(relation):
    if session.get("role") not in ALLOWED_ROLES: return _deny()
    try:
        body = request.get_json(silent=True) or {}
        record = _service().set_relation(session["username"], relation, body.get("course_code"), body.get("related_course_code"), bool(body.get("enabled")))
        _reload(); return jsonify(success=True, data=record)
    except ValueError as exc: return jsonify(success=False, error=str(exc)), 400

@bp.get("/programs")
def programs(): return jsonify(success=True, data=_service().list_programs()) if session.get("role") in ALLOWED_ROLES else _deny()

@bp.get("/program-form-options")
def program_form_options():
    if session.get("role") not in ALLOWED_ROLES: return _deny()
    return jsonify(success=True, data=_service().program_form_options())

@bp.get("/programs/<program_id>")
def program_detail(program_id):
    if session.get("role") not in ALLOWED_ROLES: return _deny()
    try: return jsonify(success=True, data=_service().program_detail(program_id))
    except ValueError as exc: return jsonify(success=False, error=str(exc)), 404

@bp.post("/programs")
def create_program():
    if session.get("role") not in ALLOWED_ROLES: return _deny()
    try:
        body = request.get_json(silent=True) or {}
        # Form tạo CTĐT luôn gửi thông tin chung (mục I của văn bản CTĐT) trong "info".
        record = _service().create_program(session["username"], body.get("program_id"), body.get("name"),
                                           body.get("info") or {}); _reload()
        return jsonify(success=True, data=record), 201
    except ValueError as exc: return jsonify(success=False, error=str(exc)), 400

@bp.put("/programs/<program_id>/courses")
def set_program_courses(program_id):
    """Nhập (thay thế) danh sách học phần + học kỳ khuyến nghị; hệ thống tự tính và lưu tổng tín chỉ."""
    if session.get("role") not in ALLOWED_ROLES: return _deny()
    try:
        body = request.get_json(silent=True) or {}
        record = _service().set_program_courses(session["username"], program_id, body.get("courses"),
                                                 body.get("sections")); _reload()
        return jsonify(success=True, data=record)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 404 if str(exc) == "PROGRAM_NOT_FOUND" else 400

@bp.post("/programs/<program_id>/courses/preview")
def preview_program_courses(program_id):
    """Xem trước thay đổi khung CTĐT (không ghi ontology): học phần thêm/bỏ/đổi và số lớp, sinh viên bị ảnh hưởng."""
    if session.get("role") not in ALLOWED_ROLES: return _deny()
    try:
        body = request.get_json(silent=True) or {}
        return jsonify(success=True, data=_service().preview_program_courses(
            program_id, body.get("courses"), body.get("sections"), current_app.student_data_service))
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 404 if str(exc) == "PROGRAM_NOT_FOUND" else 400

@bp.get("/ontology-versions")
def ontology_versions():
    if session.get("role") not in ALLOWED_ROLES: return _deny()
    return jsonify(success=True, data=_service().list_versions())

@bp.post("/ontology-versions/<version_id>/restore")
def restore_ontology_version(version_id):
    if session.get("role") not in ALLOWED_ROLES: return _deny()
    try:
        record = _service().restore_version(session["username"], version_id); _reload()
        return jsonify(success=True, data={"restored_version": version_id, "backup_of_previous": record["backup"]})
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 404 if str(exc) == "VERSION_NOT_FOUND" else 400

@bp.put("/programs/<program_id>")
def update_program(program_id):
    if session.get("role") not in ALLOWED_ROLES: return _deny()
    try:
        body = request.get_json(silent=True) or {}
        record = _service().update_program(session["username"], program_id, body.get("name"), body.get("info")); _reload()
        return jsonify(success=True, data=record)
    except ValueError as exc: return jsonify(success=False, error=str(exc)), 400

@bp.delete("/programs/<program_id>")
def archive_program(program_id):
    if session.get("role") not in ALLOWED_ROLES: return _deny()
    try:
        record = _service().archive_program(session["username"], program_id); _reload(); return jsonify(success=True, data=record)
    except ValueError as exc: return jsonify(success=False, error=str(exc)), 404

@bp.delete("/programs/<program_id>/permanent")
def delete_program(program_id):
    """Xóa hẳn CTĐT (khác lưu trữ); bị từ chối nếu còn lớp/sinh viên theo học."""
    if session.get("role") not in ALLOWED_ROLES: return _deny()
    try:
        record = _service().delete_program(session["username"], program_id); _reload(); return jsonify(success=True, data=record)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 404 if str(exc) == "PROGRAM_NOT_FOUND" else 409

@bp.post("/programs/<program_id>/restore")
def restore_program(program_id):
    if session.get("role") not in ALLOWED_ROLES: return _deny()
    try:
        record = _service().restore_program(session["username"], program_id); _reload(); return jsonify(success=True, data=record)
    except ValueError as exc: return jsonify(success=False, error=str(exc)), 404

@bp.get("/advisor-assignments")
def assignments(): return jsonify(success=True, data=_service().assignments()) if session.get("role") in ALLOWED_ROLES else _deny()

@bp.get("/academic-classes")
def academic_classes():
    if session.get("role") not in ALLOWED_ROLES: return _deny()
    students = current_app.student_data_service.get_all_students()
    all_assignments = _service().assignments()
    assigned = {row["academic_class"]: row for row in all_assignments}
    accounts = json.loads(ACCOUNTS_PATH.read_text(encoding="utf-8")).get("accounts", [])
    advisor_names = {acc["username"]: acc.get("display_name") or acc["username"] for acc in accounts}
    grouped = {}
    for student in students:
        code = str(student.academic_class or "Chưa xếp lớp").strip()
        if code == "Chưa xếp lớp": continue
        grouped.setdefault(code, []).append({"student_id": student.student_id, "name": student.name,
                                             "major": student.major, "semester": student.current_semester})
    rows = []
    for code, items in sorted(grouped.items()):
        asg = assigned.get(code)
        if asg:
            asg = dict(asg)
            asg["advisor_name"] = advisor_names.get(asg.get("advisor_username"), asg.get("advisor_username"))
        rows.append({"academic_class": code, "student_count": len(items), "students": items,
                     "assignment": asg})
    # Lớp quản trị viên đã tạo nhưng chưa có sinh viên cũng phải xuất hiện để gán CTĐT / cố vấn.
    seen = {row["academic_class"] for row in rows}
    meta = {row["academic_class"]: row for row in _service().list_classes(current_app.student_data_service)}
    for row in rows:
        row["unit"], row["program"] = meta.get(row["academic_class"], {}).get("unit"), meta.get(row["academic_class"], {}).get("program")
    for code, info in sorted(meta.items()):
        if code in seen: continue
        asg = assigned.get(code)
        if asg:
            asg = dict(asg); asg["advisor_name"] = advisor_names.get(asg.get("advisor_username"), asg.get("advisor_username"))
        rows.append({"academic_class": code, "student_count": 0, "students": [], "assignment": asg,
                     "unit": info["unit"], "program": info["program"]})
    return jsonify(success=True, data=sorted(rows, key=lambda row: row["academic_class"]))

@bp.get("/advisors")
def advisors():
    if session.get("role") not in ALLOWED_ROLES: return _deny()
    accounts = json.loads(ACCOUNTS_PATH.read_text(encoding="utf-8")).get("accounts", [])
    assignments = _service().assignments()
    workload = {}
    for row in assignments:
        u = row.get("advisor_username")
        if u:
            workload[u] = workload.get(u, 0) + 1
    rows = [{"username": account["username"],
             "name": account.get("display_name") or account["username"],
             "assigned_classes_count": workload.get(account["username"], 0)}
            for account in accounts if account.get("role") == "advisor" and account.get("status") == "approved"]
    return jsonify(success=True, data=rows)

@bp.get("/students")
def students():
    if session.get("role") not in ALLOWED_ROLES: return _deny()
    rows = [{"student_id": s.student_id, "name": s.name, "major": s.major, "year_admitted": s.year_admitted,
             "current_semester": s.current_semester, "academic_class": s.academic_class}
            for s in current_app.student_data_service.get_all_students()]
    return jsonify(success=True, data=sorted(rows, key=lambda row: row["student_id"]))

@bp.get("/students/<student_id>")
def student_detail(student_id):
    """Hồ sơ học tập và bảng điểm (chỉ đọc) để Phòng Đào tạo tra cứu."""
    if session.get("role") not in ALLOWED_ROLES: return _deny()
    service = current_app.student_data_service
    key = service._normalize_student_id(student_id)
    try:
        records = json.loads(Path(service.json_path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        records = []
    record = next((r for r in records if isinstance(r, dict) and service._normalize_student_id(r.get("student_id")) == key), None)
    if not record: return jsonify(success=False, error="STUDENT_NOT_FOUND"), 404
    grades = [{"course_code": g.get("course_code"), "course_name": g.get("course_name"), "grade": g.get("grade"),
               "status": g.get("status"), "academic_year": g.get("academic_year"), "grade_specified": g.get("grade_specified")}
              for g in (record.get("course_grades") or []) if isinstance(g, dict)]
    return jsonify(success=True, data={
        "student_id": record.get("student_id"), "name": record.get("name"), "major": record.get("major"),
        "specialization": record.get("specialization"), "academic_class": record.get("academic_class") or "Chưa xếp lớp",
        "year_admitted": record.get("year_admitted"), "current_semester": record.get("current_semester"),
        "gpa": record.get("gpa_accumulated"), "credits": record.get("total_credits_accumulated"),
        "grades": grades, "failed_courses": record.get("failed_courses") or []})

@bp.put("/students/academic-class")
def assign_students():
    # Xếp lớp sinh viên là quyền của quản trị viên; Phòng Đào tạo chỉ tra cứu.
    if session.get("role") != "admin": return _admin_only()
    try:
        body = request.get_json(silent=True) or {}
        record = _service().assign_students_to_class(session["username"], current_app.student_data_service,
                                                     body.get("academic_class"), body.get("student_ids"))
        return jsonify(success=True, data=record)
    except ValueError as exc:
        status = 404 if str(exc).startswith("STUDENT_NOT_FOUND") else 400
        return jsonify(success=False, error=str(exc)), status

@bp.post("/programs/<program_id>/apply-to-class")
def apply_program(program_id):
    if session.get("role") not in ALLOWED_ROLES: return _deny()
    body = request.get_json(silent=True) or {}
    try:
        result = _service().apply_program_to_class(session["username"], program_id, body.get("academic_class"))
        _reload()
        return jsonify(success=True, data=result)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 404 if str(exc) in {"PROGRAM_NOT_FOUND", "CLASS_NOT_FOUND"} else 400

@bp.post("/advisor-assignments")
def assign():
    if session.get("role") not in ALLOWED_ROLES: return _deny()
    try:
        body = request.get_json(silent=True) or {}
        accounts = json.loads(ACCOUNTS_PATH.read_text(encoding="utf-8")).get("accounts", [])
        username = str(body.get("advisor_username") or "").strip()
        if not any(a.get("username") == username and a.get("role") == "advisor" and a.get("status") == "approved" for a in accounts):
            raise ValueError("ADVISOR_NOT_FOUND")
        academic_class = str(body.get("academic_class") or "").strip()
        if not _service().class_exists(current_app.student_data_service, academic_class):
            raise ValueError("CLASS_NOT_FOUND")
        return jsonify(success=True, data=_service().assign_advisor(session["username"], body.get("advisor_username"), body.get("academic_class"))), 201
    except ValueError as exc: return jsonify(success=False, error=str(exc)), 400

@bp.delete("/advisor-assignments")
def revoke():
    if session.get("role") not in ALLOWED_ROLES: return _deny()
    try:
        body = request.get_json(silent=True) or {}; _service().revoke_advisor(session["username"], body.get("advisor_username"), body.get("academic_class")); return jsonify(success=True)
    except ValueError as exc: return jsonify(success=False, error=str(exc)), 404
