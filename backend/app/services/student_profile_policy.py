"""Quy tắc hồ sơ sinh viên: trường nào sinh viên được tự sửa, khi nào được chọn chuyên ngành."""
import re
import unicodedata
from typing import Any, Dict, List

from rdflib import URIRef
from backend.app.services.recommendation.constants import BASE_URI

NO_SPECIALIZATION = "Chưa chọn chuyên ngành"
# Quy tắc đã có sẵn trong hệ thống: từ học kỳ 4 sinh viên chọn chuyên ngành (xem StudentDataService.update_student).
SPECIALIZATION_FROM_SEMESTER = 4
# Sinh viên chỉ tự sửa hai trường này; các trường còn lại do quản trị viên / Phòng đào tạo quản lý.
STUDENT_EDITABLE_FIELDS = ("current_semester", "study_goal")


def _class_has_program(engine, student) -> bool:
    """Lớp hành chính (hoặc chính sinh viên) có được gán CTĐT trong ontology không."""
    graph = getattr(engine, "graph", None)
    if graph is None:
        return False
    follows = URIRef(BASE_URI + "followsTrainingProgram")
    code = str(getattr(student, "academic_class", "") or "").strip()
    if code and graph.value(URIRef(BASE_URI + "Class_" + re.sub(r"[^A-Za-z0-9]", "_", code)), follows) is not None:
        return True
    return graph.value(URIRef(BASE_URI + "SV_" + str(getattr(student, "student_id", "") or "")), follows) is not None


def program_specializations(engine, student) -> List[str]:
    """Chuyên ngành của CTĐT được gán cho lớp của sinh viên; rỗng nếu lớp chưa có CTĐT hoặc CTĐT không chia chuyên ngành.

    - CTĐT có khung riêng (do Phòng Đào tạo nhập): lấy các chuyên ngành xuất hiện trong khung.
    - CTĐT cũ dùng khung chung: lấy chuyên ngành của ngành (Major hasSpecialization) trong ontology.
    """
    if student is None:
        return []
    getter = getattr(engine, "program_curriculum_for", None)
    program = getter(getattr(student, "student_id", None), getattr(student, "academic_class", None)) if getter else None
    if program:
        names = {}
        course_entries = [v for e in program.get("courses", {}).values() for v in e.get("variants", [e])]
        for entry in course_entries + list(program.get("groups", {}).values()):
            spec = entry.get("specialization")
            if spec:
                names[spec] = entry.get("specialization_name") or spec
        return sorted(names.values())
    if not _class_has_program(engine, student):
        return []
    key = unicodedata.normalize("NFC", str(getattr(student, "major", "") or "")).strip().lower()
    for major, specs in (getattr(engine, "major_specializations_map", None) or {}).items():
        if unicodedata.normalize("NFC", major).strip().lower() == key:
            return sorted(specs)
    return []


def specialization_choice_open(options: List[str], semester: Any) -> bool:
    try:
        return bool(options) and int(semester) >= SPECIALIZATION_FROM_SEMESTER
    except (TypeError, ValueError):
        return False


def lock_student_payload(payload: Dict[str, Any], existing, options: List[str]) -> Dict[str, Any]:
    """Bản payload mà sinh viên được phép gửi: giữ nguyên mọi trường họ không được sửa."""
    locked = dict(payload)
    locked.update({
        "student_id": existing.student_id,
        "name": existing.name,
        "year_admitted": existing.year_admitted,
        "major": existing.major,
        "academic_class": existing.academic_class,
    })
    semester = payload.get("current_semester")
    if not specialization_choice_open(options, semester):
        try:
            early = int(semester) < SPECIALIZATION_FROM_SEMESTER
        except (TypeError, ValueError):
            early = True
        locked["specialization"] = NO_SPECIALIZATION if early else existing.specialization
    return locked
