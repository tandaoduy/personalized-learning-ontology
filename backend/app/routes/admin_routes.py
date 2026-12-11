"""API quản trị tài khoản (chỉ vai trò admin)."""
import json
from pathlib import Path

from datetime import datetime

from flask import Blueprint, current_app, jsonify, request, session

bp = Blueprint("admin", __name__, url_prefix="/api/admin")


MAJORS = ("Công Nghệ Thông Tin", "Hệ thống thông tin quản lý", "Khoa học máy tính")
COHORT_OFFSET = 1958  # năm nhập học 2023 ↔ khóa 65, 2024 ↔ 66, ...
MIN_YEAR = 2000


def cohort_for_year(year) -> int | None:
    try:
        return int(year) - COHORT_OFFSET
    except (TypeError, ValueError):
        return None


def _service(): return current_app.admin_account_service
def _deny(): return jsonify(success=False, error="ADMIN_ROLE_REQUIRED"), 403


def _students() -> list[dict]:
    """Dùng mã gốc trong file dữ liệu (ví dụ SV001): hồ sơ đã bỏ tiền tố nên không khớp mã đăng nhập hiện có."""
    try:
        records = json.loads(Path(current_app.student_data_service.json_path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        records = []
    return [{"student_id": str(r["student_id"]).strip(), "name": str(r.get("name") or r["student_id"]).strip(),
             "academic_class": str(r.get("academic_class") or "Chưa xếp lớp").strip()}
            for r in records if isinstance(r, dict) and r.get("student_id")]


@bp.get("/student-accounts")
def overview():
    if session.get("role") != "admin": return _deny()
    return jsonify(success=True, data=_service().overview(sorted(_students(), key=lambda s: s["student_id"])))


@bp.post("/student-accounts")
def create_accounts():
    """student_ids rỗng/thiếu và all_missing=true: tạo cho mọi sinh viên chưa có tài khoản."""
    if session.get("role") != "admin": return _deny()
    body = request.get_json(silent=True) or {}
    students = _students()
    if body.get("all_missing"):
        have = {r["student_id"] for r in _service().overview(students)["students"] if r["has_account"]}
        students = [s for s in students if s["student_id"] not in have]
    else:
        wanted = {str(i).strip() for i in (body.get("student_ids") or [])}
        students = [s for s in students if s["student_id"] in wanted]
    try:
        result = _service().create_student_accounts(session["username"], students, body.get("password_mode", "random"), body.get("password"))
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    return jsonify(success=True, data=result), 201


@bp.put("/student-accounts/<student_id>/status")
def set_status(student_id):
    if session.get("role") != "admin": return _deny()
    body = request.get_json(silent=True) or {}
    try:
        return jsonify(success=True, data=_service().set_status(session["username"], student_id, body.get("status")))
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 404 if str(exc) == "ACCOUNT_NOT_FOUND" else 400


def _units() -> list[dict]:
    """Khoa/trường cấp 1, kèm số màu badge cố định theo thứ tự."""
    return [{**u, "color": i} for i, u in enumerate(current_app.training_office_service.class_unit_options())]


@bp.get("/staff-accounts/<role>")
def list_staff(role):
    if session.get("role") != "admin": return _deny()
    try:
        data = _service().list_staff(role)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    units = {u["id"]: u for u in _units()}
    for row in data["accounts"]: row["unit"] = units.get(row.get("unit_id"))
    return jsonify(success=True, data={**data, "units": list(units.values())})


@bp.post("/staff-accounts/<role>")
def create_staff(role):
    """Tạo tài khoản cố vấn / phòng đào tạo; mật khẩu luôn là mật khẩu mặc định."""
    from backend.app.services.admin_account_service import DEFAULT_PASSWORD
    if session.get("role") != "admin": return _deny()
    body = request.get_json(silent=True) or {}
    unit_id = None
    if role == "advisor":  # cố vấn thuộc một khoa/trường quản lý
        unit_id = str(body.get("unit_id") or "").strip()
        if not unit_id: return jsonify(success=False, error="UNIT_REQUIRED"), 400
        if unit_id not in {u["id"] for u in _units()}: return jsonify(success=False, error="UNIT_NOT_FOUND"), 400
    try:
        result = _service().create_staff_account(session["username"], role, body.get("username"), body.get("name"),
                                                 "fixed", DEFAULT_PASSWORD, unit_id)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 409 if str(exc) == "ACCOUNT_EXISTS" else 400
    return jsonify(success=True, data=result), 201


@bp.get("/accounts/<username>")
def account_info(username):
    """Xem thông tin tài khoản (chỉ đọc). Không có API đổi mật khẩu."""
    if session.get("role") != "admin": return _deny()
    try:
        info = _service().account_info(username)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 404
    if info["role"] == "student":
        key = str(username).strip().lower()
        try:
            records = json.loads(Path(current_app.student_data_service.json_path).read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            records = []
        record = next((r for r in records if isinstance(r, dict) and str(r.get("student_id", "")).strip().lower() == key), {})
        info["profile"] = {"academic_class": record.get("academic_class") or "Chưa xếp lớp", "major": record.get("major"),
                           "specialization": record.get("specialization"), "year_admitted": record.get("year_admitted"),
                           "cohort": cohort_for_year(record.get("year_admitted")),
                           "current_semester": record.get("current_semester"),
                           "gpa": record.get("gpa_accumulated"), "credits": record.get("total_credits_accumulated")}
    elif info["role"] == "advisor":
        info["unit"] = next((u for u in _units() if u["id"] == info.get("unit_id")), None)
        classes = sorted(r.get("academic_class") for r in current_app.training_office_service.assignments()
                         if str(r.get("advisor_username", "")).lower() == str(username).lower())
        info["profile"] = {"classes": classes}
    return jsonify(success=True, data=info)


@bp.get("/classes")
def list_classes():
    if session.get("role") != "admin": return _deny()
    service = current_app.training_office_service
    return jsonify(success=True, data={"classes": service.list_classes(current_app.student_data_service),
                                       "units": service.class_unit_options(),
                                       "cohorts": list(range(service.max_cohort(), 59, -1))})


@bp.post("/classes")
def create_class():
    """Quản lý lớp hành chính: tạo lớp mới và chọn khoa/trường quản lý."""
    if session.get("role") != "admin": return _deny()
    body = request.get_json(silent=True) or {}
    try:
        record = current_app.training_office_service.create_class(session["username"], body.get("academic_class"), body.get("unit_id"),
                                                                  body.get("cohort") if body.get("cohort") not in (None, "") else "")
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 409 if str(exc) == "CLASS_EXISTS" else 400
    return jsonify(success=True, data=record), 201


@bp.put("/classes/<path:academic_class>/status")
def set_class_status(academic_class):
    if session.get("role") != "admin": return _deny()
    body = request.get_json(silent=True) or {}
    try:
        record = current_app.training_office_service.set_class_locked(session["username"], academic_class, bool(body.get("locked")))
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 404 if str(exc) == "CLASS_NOT_FOUND" else 400
    return jsonify(success=True, data=record)


@bp.put("/classes/<path:academic_class>")
def update_class(academic_class):
    if session.get("role") != "admin": return _deny()
    body = request.get_json(silent=True) or {}
    try:
        record = current_app.training_office_service.update_class(session["username"], current_app.student_data_service, academic_class, body.get("unit_id"), body.get("cohort"))
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 404 if str(exc) == "CLASS_NOT_FOUND" else 400
    return jsonify(success=True, data=record)


@bp.delete("/classes/<path:academic_class>")
def delete_class(academic_class):
    if session.get("role") != "admin": return _deny()
    try:
        current_app.training_office_service.delete_class(session["username"], current_app.student_data_service, academic_class)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 404 if str(exc) == "CLASS_NOT_FOUND" else 409
    return jsonify(success=True)


@bp.post("/students")
def create_student():
    """Admin thêm sinh viên mới (mã, tên, lớp) và tạo luôn tài khoản với mật khẩu mặc định."""
    from backend.app.services.admin_account_service import CODE_PATTERN, DEFAULT_PASSWORD, clean_person_name
    from backend.app.services.training_office_service import TrainingOfficeService
    if session.get("role") != "admin": return _deny()
    body = request.get_json(silent=True) or {}
    student_id = str(body.get("student_id") or "").strip().upper()
    name = clean_person_name(body.get("name"))
    academic_class = str(body.get("academic_class") or "").strip()
    if not CODE_PATTERN.fullmatch(student_id): return jsonify(success=False, error="INVALID_USERNAME"), 400
    if not name: return jsonify(success=False, error="INVALID_NAME"), 400
    if not TrainingOfficeService.CLASS_PATTERN.fullmatch(academic_class): return jsonify(success=False, error="INVALID_CLASS_CODE"), 400
    if not current_app.training_office_service.class_exists(current_app.student_data_service, academic_class):
        return jsonify(success=False, error="CLASS_NOT_FOUND"), 400
    if current_app.training_office_service.is_class_locked(academic_class):
        return jsonify(success=False, error="CLASS_LOCKED"), 400
    major = str(body.get("major") or "").strip()
    if major not in MAJORS: return jsonify(success=False, error="INVALID_MAJOR"), 400
    try:
        year = int(body.get("year_admitted"))
    except (TypeError, ValueError):
        return jsonify(success=False, error="INVALID_YEAR"), 400
    if not MIN_YEAR <= year <= datetime.now().year: return jsonify(success=False, error="INVALID_YEAR"), 400

    service, students = _service(), current_app.student_data_service
    if any(r["student_id"].lower() == student_id.lower() and r["has_account"] for r in service.overview(_students())["students"]):
        return jsonify(success=False, error="ACCOUNT_EXISTS"), 409
    if students.get_student(student_id):
        return jsonify(success=False, error="STUDENT_EXISTS"), 409
    try:
        students.create_student({"student_id": student_id, "name": name, "academic_class": academic_class,
                                 "major": major, "year_admitted": year, "current_semester": 1, "courses": []}, {}, [])
        result = service.create_student_accounts(session["username"], [{"student_id": student_id, "name": name}], "fixed", DEFAULT_PASSWORD)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    if not result["created"]:
        return jsonify(success=False, error=result["skipped"][0]["reason"] if result["skipped"] else "ACCOUNT_EXISTS"), 409
    return jsonify(success=True, data={"username": student_id, "name": name, "academic_class": academic_class,
                                       "major": major, "year_admitted": year, "cohort": cohort_for_year(year),
                                       "password": DEFAULT_PASSWORD}), 201
