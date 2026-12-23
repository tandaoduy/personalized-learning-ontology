"""Tool GRADE: điểm học phần, bảng điểm và điểm trung bình tích lũy trong hồ sơ của một sinh viên.

Nguồn duy nhất là hồ sơ sinh viên (`course_grades`, `course_statuses`, `course_attempts`, `gpa_accumulated`), không nằm
trong ontology, nên bằng chứng là bản băm của phần hồ sơ đã dùng (`record_hash`). Không tự tính hay suy đoán điểm.
Điểm không được nhập (miễn, không tính điểm) trả `grade=None`, không trả 0.

Quyền xem: sinh viên chỉ hỏi được điểm của mình; cố vấn hỏi theo sinh viên thuộc lớp được phân công (đã lọc ở
`qa_routes`, và tên/mã sinh viên đã được thay bằng "sinh viên" trong câu hỏi trước khi tới đây).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from hashlib import sha256

from .understanding import normalize


@dataclass(frozen=True)
class GradeAttempt:
    number: int
    grade: float | None
    status: str
    academic_year: str


@dataclass(frozen=True)
class CourseGrade:
    code: str
    name: str
    taken: bool                               # False: hồ sơ chưa ghi nhận lần học nào
    grade: float | None = None                # điểm đang được ghi nhận cho học phần
    status: str = ""                          # Đạt | Chưa đạt | Miễn | Không tính điểm
    attempts: tuple[GradeAttempt, ...] = ()


@dataclass(frozen=True)
class GradeReport:
    student_id: str
    kind: str                                 # course | gpa | all
    courses: tuple[CourseGrade, ...]
    gpa: float
    credits: float
    record_hash: str
    component_asked: bool = False             # hỏi điểm giữa kỳ/cuối kỳ…: hồ sơ chỉ có điểm học phần


def find_grades(engine, student, codes: tuple[str, ...], kind: str, component_asked: bool = False) -> GradeReport:
    norm = engine._normalize_course_code
    attempts: dict[str, list] = {}
    for a in student.course_attempts or ():
        attempts.setdefault(norm(a.course_code), []).append(a)
    grades = {norm(c): g for c, g in (student.course_grades or {}).items()}
    statuses = {norm(c): s for c, s in (student.course_statuses or {}).items()}
    specified = {norm(c): v for c, v in (student.course_grade_specified or {}).items()}

    def one(code: str) -> CourseGrade:
        rows = sorted(attempts.get(code, ()), key=lambda a: a.attempt_number)
        name = (engine.course_data.get(code) or {}).get("name") or (rows[0].course_name if rows else "") or code
        if code not in grades and not rows:
            return CourseGrade(code, name, False)
        last = rows[-1] if rows else None
        has_grade = specified.get(code, last.grade_specified if last else True)
        return CourseGrade(code, name, True, float(grades[code] if code in grades else last.grade) if has_grade else None,
                           statuses.get(code) or (last.status if last else ""),
                           tuple(GradeAttempt(a.attempt_number, float(a.grade) if a.grade_specified else None, a.status,
                                              a.academic_year or "") for a in rows))

    if kind == "all":
        order = {c: (min(a.actual_term or 99 for a in rows), c) for c, rows in attempts.items()}
        codes = tuple(sorted(set(attempts) | set(grades), key=lambda c: order.get(c, (99, c))))
    courses = tuple(one(c) for c in dict.fromkeys(norm(c) for c in codes)) if kind != "gpa" else ()
    payload = {"student": student.student_id, "gpa": student.gpa_accumulated, "credits": student.total_credits_accumulated,
               "courses": [[c.code, c.grade, c.status, [[a.number, a.grade, a.status, a.academic_year] for a in c.attempts]] for c in courses]}
    return GradeReport(student.student_id, kind, courses, float(student.gpa_accumulated or 0), float(student.total_credits_accumulated or 0),
                       "sha256:" + sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest(), component_asked)


_OTHER = re.compile(r"\bsv ?\d+\b|\b(?:sinh vien|mssv|ma so) (?:\w+ ){0,2}\d{2,}\b|\b(?:ca|trong|toan|cung|cua) lop\b|"
                    r"\b(?:toan bo|tat ca|cac|nhung|moi) (?:sinh vien|ban)\b|\bban cung\b|\b(?:nguoi|ban|sinh vien) khac\b|"
                    r"\bcua ban (?!than\b)\w+")
_PROPER_NAME = re.compile(r"\bcủa\s+(?:[A-ZÀ-ỸĐ][\wÀ-ỹ]*\s+){1,4}[A-ZÀ-ỸĐ][\wÀ-ỹ]*")


def asks_about_others(question: str, own_id: str, course_names=()) -> bool:
    """Câu hỏi điểm còn nêu một sinh viên khác (mã, họ tên, "cả lớp"). Với cố vấn, sinh viên hợp lệ đã được thay bằng
    "sinh viên" nên không còn dấu vết này."""
    text = question
    for name in course_names:
        text = re.sub(re.escape(name), " ", text, flags=re.IGNORECASE)
    norm = normalize(text)
    own = re.sub(r"\D", "", own_id or "").lstrip("0")
    if own:
        norm = re.sub(rf"\b(?:sv ?|(?:sinh vien|mssv|ma so) )0*{own}\b", " ", norm)
    return bool(_OTHER.search(norm) or _PROPER_NAME.search(text))
