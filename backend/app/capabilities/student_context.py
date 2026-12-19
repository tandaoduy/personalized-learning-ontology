"""Load a versioned StudentSnapshot from the project's student-data source."""
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import unicodedata

from backend.app.models.student import StudentProfile
from backend.app.schemas import PlanningRequest, StudentContextOutput, StudentSnapshot, ToolCallContext, ToolError, ToolResult
from backend.app.services.student_data_service import StudentDataService
from ._envelope import fail, now, ok


ONTOLOGY_BASE = "http://www.semanticweb.org/henrydao/ontologies/2025/7/TrainingProgramOntology#"
NEXT_TERM_ID = "next-term"


def _normalized_key(value: str) -> str:
    """Normalize Vietnamese labels, including legacy mojibake, for exact lookup."""
    repaired = _readable(value).replace("Đ", "D").replace("đ", "d")
    ascii_value = unicodedata.normalize("NFD", repaired).encode("ascii", "ignore").decode().lower()
    return "".join(ch for ch in ascii_value if ch.isalnum())


def _student_version(service: StudentDataService) -> str:
    path = Path(service.json_path)
    if not path.is_file():
        raise FileNotFoundError("STUDENT_SOURCE_MISSING")
    return "sha256:" + sha256(path.read_bytes()).hexdigest()


def _ontology_id(label: str, names: dict[str, str] | None) -> str | None:
    """URI có tên (hoặc mã) trùng `label` trong ontology; None nếu không có hoặc trùng nhiều URI."""
    key = _normalized_key(label)
    if not key or not names:
        return None
    matches = {uri for uri, name in names.items() if key == _normalized_key(str(name))} \
        or {uri for uri in names if key == _normalized_key(uri.split("#")[-1])}
    return matches.pop() if len(matches) == 1 else None


def _major_id(major: str, names: dict[str, str] | None = None) -> str:
    """Ngành do Phòng Đào tạo thêm được tra từ ontology (`names`: URI -> tên ngành)."""
    codes = {
        "congnghethongtin": "CNTT",
        "cntt": "CNTT",
        "khoahocmaytinh": "KHMT",
        "khmt": "KHMT",
    }
    code = codes.get(_normalized_key(major))
    if code is not None:
        return ONTOLOGY_BASE + code
    uri = _ontology_id(major, names)
    if uri is None:
        raise ValueError("MAJOR_MAPPING_UNKNOWN")
    return uri


def _readable(value: str) -> str:
    """Repair legacy UTF-8-as-Latin-1 text without changing normal Unicode."""
    try:
        return value.encode("latin1").decode("utf-8") if any(token in value for token in ("Ã", "Ä")) else value
    except UnicodeError:
        return value


def _specialization_id(value: str, names: dict[str, str] | None = None) -> str | None:
    normalized = _normalized_key(value)
    codes = {
        "congnghephanmem": "CNPM", "hethongthongtin": "HTTT",
        "truyenthongvamangmaytinh": "TTMMT", "trituenhantao": "TTNT",
        "khoahocdulieu": "KHDL",
    }
    code = codes.get(normalized)
    return ONTOLOGY_BASE + code if code else _ontology_id(value, names)


def _attempt_outcome(status: str) -> str:
    """Translate canonical source statuses without matching substrings.

    In particular, ``Chưa đạt`` contains the word ``đạt`` but is a failure.
    ``Miễn`` and ``Không tính điểm`` satisfy the course without a numeric grade.
    """
    outcomes = {
        "dat": "passed",
        "mien": "exempt",
        "khongtinhdiem": "exempt",
        "chuadat": "failed",
        "danghoc": "in_progress",
    }
    outcome = outcomes.get(_normalized_key(status))
    if outcome is None:
        raise ValueError("COURSE_ATTEMPT_STATUS_UNKNOWN")
    return outcome


def snapshot_from_profile(profile: StudentProfile, version: str, captured_at: datetime,
                          majors: dict[str, str] | None = None,
                          specializations: dict[str, str] | None = None) -> StudentSnapshot:
    attempts = []
    for item in profile.course_attempts:
        attempts.append({"course_code": item.course_code, "term_id": str(item.semester_taken or "unknown"),
                         "outcome": _attempt_outcome(item.status),
                         "grade": item.grade if item.grade_specified else None})
    return StudentSnapshot(
        student_id=profile.student_id, student_version=version, captured_at=captured_at,
        curriculum_id=f"CURRICULUM-{profile.year_admitted}", major_id=_major_id(profile.major, majors),
        specialization_id=_specialization_id(profile.specialization, specializations),
        academic_class=(str(getattr(profile, "academic_class", "") or "").strip() or None),
        current_semester=profile.current_semester,
        completed_courses=frozenset(profile.passed_courses), failed_courses=frozenset(profile.failed_courses),
        attempts=tuple(attempts), earned_credits=profile.total_credits_accumulated,
        gpa=profile.gpa_accumulated if profile.gpa_accumulated >= 0 else None,
        gpa_scale=10 if profile.gpa_accumulated > 4 else 4,
    )


def load_student_context(context: ToolCallContext, request: PlanningRequest,
                         student_service: StudentDataService, engine=None) -> ToolResult[StudentContextOutput]:
    """Read the requested student record and bind it to a content hash.

    `engine` cung cấp danh mục ngành/chuyên ngành đang có trong ontology.
    """
    started = now()
    try:
        if request.target_term_id != NEXT_TERM_ID:
            return fail(context, "load_student_context", ToolError(
                code="TARGET_TERM_UNSUPPORTED",
                message="Only next-term is supported until calendar mapping is available",
            ), started_at=started)
        profile = student_service.get_student(request.student_id)
        if profile is None:
            return fail(context, "load_student_context", ToolError(code="STUDENT_NOT_FOUND", message="Student does not exist"), started_at=started)
        version = _student_version(student_service)
        snapshot = snapshot_from_profile(profile, version, started,
                                         majors=getattr(engine, "majors_map", None),
                                         specializations=getattr(engine, "specializations_map", None))
        return ok(context, "load_student_context", StudentContextOutput(
            student_snapshot=snapshot, source_manifest_ref=Path(student_service.json_path).resolve().as_uri(),
            target_term_id=request.target_term_id, history_cutoff=str(profile.current_semester),
            normalization_rule_version="student-snapshot-v2",
        ), started_at=started, source_refs=(Path(student_service.json_path).resolve().as_uri(),))
    except (ValueError, FileNotFoundError) as exc:
        return fail(context, "load_student_context", ToolError(code=str(exc), message=str(exc)), started_at=started)
    except Exception as exc:
        return fail(context, "load_student_context", ToolError(code="STUDENT_CONTEXT_ERROR", message=str(exc)), started_at=started)
