"""Phạm vi dữ liệu của cố vấn: chỉ các lớp hành chính do Phòng Đào tạo phân công."""
from flask import current_app, session


def is_scoped_advisor() -> bool:
    return session.get("role") == "advisor"


def advisor_classes(username: str | None = None) -> set[str]:
    username = username or session.get("username")
    rows = current_app.training_office_service.assignments()
    return {str(row.get("academic_class") or "").strip() for row in rows if row.get("advisor_username") == username}


def class_in_scope(academic_class: str | None) -> bool:
    return str(academic_class or "").strip() in advisor_classes()


def filter_students(students: list, key=lambda item: item.academic_class) -> list:
    """Giữ nguyên danh sách với vai trò khác; cố vấn chỉ thấy sinh viên thuộc lớp mình phụ trách."""
    if not is_scoped_advisor():
        return students
    scope = advisor_classes()
    return [item for item in students if str(key(item) or "").strip() in scope]
