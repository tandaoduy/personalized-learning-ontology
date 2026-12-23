"""Tool FAILED_COURSES: sinh viên đã rớt những học phần nào, còn nợ môn nào, và môn nợ đang chặn học phần nào.

Nguồn dữ kiện:
- Lịch sử học tập trong hồ sơ sinh viên (`course_attempts`, `failed_courses`, `passed_courses`): đây là dữ liệu sinh
  viên, không nằm trong ontology, nên bằng chứng là bản băm của các lần học liên quan (`record_hash`).
- Học phần bị chặn lấy từ `find_impacted_courses` (quan hệ tiên quyết/song hành trong ontology, theo CTĐT của sinh viên).
Không suy diễn: môn "còn nợ" là môn có trong `failed_courses` (chưa đạt ở lần học gần nhất và chưa có lần đạt).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from hashlib import sha256

from backend.app.services.ontology_evidence_service import EvidenceSourceError

from .impact import find_impacted_courses

FAILED_STATUS = "Chưa đạt"


@dataclass(frozen=True)
class FailedAttempt:
    grade: float | None            # None khi điểm không được nhập
    attempt_number: int
    academic_year: str


@dataclass(frozen=True)
class FailedCourse:
    code: str
    name: str
    attempts: tuple[FailedAttempt, ...]        # các lần "Chưa đạt", theo thứ tự học
    status: str                                # owed (còn nợ) | recovered (đã học lại đạt)
    passed_grade: float | None = None          # điểm lần đạt (recovered)
    blocks: tuple[str, ...] = ()               # học phần bị chặn trực tiếp (chỉ với môn còn nợ)
    blocks_evidence: tuple = ()                # ImpactResult để dẫn chứng quan hệ chặn


@dataclass(frozen=True)
class FailedCoursesResult:
    student_id: str
    owed: tuple[FailedCourse, ...]
    recovered: tuple[FailedCourse, ...]
    record_hash: str                           # băm các lần học liên quan trong hồ sơ: bằng chứng phía sinh viên

    @property
    def total(self) -> int:
        return len(self.owed) + len(self.recovered)


def _grade(attempt) -> float | None:
    return float(attempt.grade) if getattr(attempt, "grade_specified", True) else None


def find_failed_courses(engine, service, student, expected_ontology_version: str, *, with_blocks: bool = True) -> FailedCoursesResult:
    attempts = sorted(student.course_attempts or (), key=lambda a: (a.course_code, a.attempt_number))
    failed_attempts: dict[str, list] = {}
    for a in attempts:
        if a.status == FAILED_STATUS:
            failed_attempts.setdefault(a.course_code, []).append(a)
    owed_codes = list(dict.fromkeys(student.failed_courses or ()))
    for code in owed_codes:                   # hồ sơ cũ có thể chỉ có failed_courses, không có lần học chi tiết
        failed_attempts.setdefault(code, [])
    passed = set(student.passed_courses or ())
    names = {a.course_code: a.course_name for a in attempts}

    def name_of(code: str) -> str:
        return (engine.course_data.get(code) or {}).get("name") or names.get(code) or code

    owed, recovered = [], []
    for code in sorted(failed_attempts):
        rows = tuple(FailedAttempt(_grade(a), a.attempt_number, a.academic_year or "") for a in failed_attempts[code])
        if code in owed_codes and code not in passed:
            blocks, impact = (), ()
            if with_blocks:
                try:
                    result = find_impacted_courses(engine, service, student, code, expected_ontology_version)
                    if result.failed_in_program:
                        blocks, impact = tuple(c.code for c in result.direct), (result,)
                except EvidenceSourceError:
                    pass                      # môn ngoài CTĐT / thiếu dữ liệu quan hệ: chỉ liệt kê, không nêu môn bị chặn
            owed.append(FailedCourse(code, name_of(code), rows, "owed", blocks=blocks, blocks_evidence=impact))
        elif code in passed:
            passed_grade = (student.course_grades or {}).get(code)
            recovered.append(FailedCourse(code, name_of(code), rows, "recovered",
                                          passed_grade=float(passed_grade) if passed_grade is not None else None))
    relevant = [[a.course_code, a.attempt_number, a.status, a.grade, a.academic_year]
                for a in attempts if a.course_code in failed_attempts]
    payload = {"student": student.student_id, "attempts": relevant, "failed_courses": sorted(owed_codes)}
    record_hash = "sha256:" + sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    return FailedCoursesResult(student.student_id, tuple(owed), tuple(recovered), record_hash)
