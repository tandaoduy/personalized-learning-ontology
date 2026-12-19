"""Existing catalog overrides and heuristic defaults; not ontology evidence."""

from rdflib import URIRef

# Định danh RDF
BASE_URI = "http://www.semanticweb.org/henrydao/ontologies/2025/7/TrainingProgramOntology#"

PROP_courseCode = URIRef(BASE_URI + "courseCode")
PROP_courseName = URIRef(BASE_URI + "courseName")
PROP_hasPrerequisiteCourse = URIRef(BASE_URI + "hasPrerequisiteCourse")
PROP_openSemesterType = URIRef(BASE_URI + "openSemesterType")
PROP_recommendedInSemester = URIRef(BASE_URI + "recommendedInSemester")
PROP_specializationName = URIRef(BASE_URI + "specializationName")
PROP_isRequiredForSpecialization = URIRef(BASE_URI + "isRequiredForSpecialization")
PROP_isElectiveForSpecialization = URIRef(BASE_URI + "isElectiveForSpecialization")
PROP_offeredInSpecialization = URIRef(BASE_URI + "offeredInSpecialization")
PROP_isRequiredForMajor = URIRef(BASE_URI + "isRequiredForMajor")
PROP_isElectiveForMajor = URIRef(BASE_URI + "isElectiveForMajor")
PROP_hasCredit = URIRef(BASE_URI + "hasCredit")
PROP_credit = URIRef(BASE_URI + "credit")
PROP_corequisiteWith = URIRef(BASE_URI + "corequisiteWith")

CLASS_Specialization = URIRef(BASE_URI + "Specialization")
CLASS_GeneralEducationCourse = URIRef(BASE_URI + "GeneralEducationCourse")
CLASS_PhysicalEducationCourse = URIRef(BASE_URI + "PhysicalEducationCourse")
CLASS_FoundationCourse = URIRef(BASE_URI + "FoundationCourse")

# Hằng số
REGISTER_MAX_CREDITS = 27
REGISTER_MIN_CREDITS = 10

WEIGHT_DEBT = 1000
WEIGHT_LINK = 20
WEIGHT_DELAY = 50

ELECTIVE_QUOTA_KEYS = ('general', 'physical', 'foundation', 'specialization')

ENGLISH_COURSE_CREDITS = 4
ENGLISH_COURSE_PREREQUISITES = {
    'FLS312': ['FLS310'],  # Tiếng Anh A2.1 cần A1
    'FLS313': ['FLS312'],  # Tiếng Anh A2.2 cần A2.1
    'FLS314': ['FLS313'],  # Tiếng Anh B1.1 cần A2.2
    'FLS315': ['FLS314'],  # Tiếng Anh B1.2 cần B1.1
}
ENGLISH_COURSES = frozenset({'FLS310', *ENGLISH_COURSE_PREREQUISITES.keys()})

# Chuỗi tiếng Anh mã ENL. Tách khỏi ENGLISH_COURSES vì tín chỉ theo ontology, không ép về 4.
ENL_COURSE_PREREQUISITES = {
    'ENL6031': ['ENL6025'],
    'ENL6010': ['ENL6031'],
    'ENL6013': ['ENL6010'],
}

# Các bậc tiếng Anh từ thấp đến cao. Bậc thấp hơn bậc CTĐT yêu cầu nằm ngoài khung CTĐT nhưng được
# gợi ý là "học bổ sung" khi sinh viên còn thiếu (xem ProgramCurriculumMixin.english_bridge_courses).
ENGLISH_LEVEL_CHAINS = (
    ('FLS310', 'FLS312', 'FLS313', 'FLS314', 'FLS315'),
    ('ENL6025', 'ENL6031', 'ENL6010', 'ENL6013'),
)


def english_start_index(chain, passed, failed=()) -> int:
    """Vị trí bậc tiếng Anh sinh viên cần học tiếp: bậc rớt thấp nhất trên bậc cao nhất đã đạt, nếu không có
    thì là bậc ngay sau bậc cao nhất đã đạt (0 nếu chưa học bậc nào)."""
    after_passed = max((i for i, c in enumerate(chain) if c in passed), default=-1) + 1
    return next((i for i in range(after_passed, len(chain)) if chain[i] in failed), after_passed)


def english_waived_levels(passed, failed=()) -> frozenset:
    """Các bậc tiếng Anh được miễn: mọi bậc chưa đạt đứng trước bậc sinh viên cần học tiếp.

    Sinh viên vào thẳng một bậc (vd. FLS314) không phải học lại các bậc trước; rớt nhiều bậc thì học lại
    từ bậc rớt thấp nhất (quyết định của chủ dự án, 2026-12-19)."""
    return frozenset(c for chain in ENGLISH_LEVEL_CHAINS
                     for c in chain[:english_start_index(chain, passed, failed)] if c not in passed)


def english_credited_levels(passed) -> frozenset:
    """Các bậc được miễn và được công nhận tín chỉ: chưa học nhưng đã ĐẠT một bậc cao hơn trong chuỗi.

    Chỉ bậc tính tích lũy (FLS314, FLS315, ENL6010, ENL6013) mới làm tăng tín chỉ tích lũy; nơi gọi lọc theo
    is_excluded_from_accumulation. Không có điểm nên không tính vào điểm trung bình."""
    return english_waived_levels(passed)
NATIONAL_DEFENSE_COURSES = frozenset({'QPAD011', 'QPAD02', 'QPAD033', 'QPAD044'})
NON_GPA_ONE_CREDIT_COURSES = frozenset({'SOT301'})

# Học phần mặc định không tính vào tín chỉ tích lũy và điểm trung bình (cùng với mọi học phần GDTC).
# Phòng Đào tạo ghi đè từng học phần bằng thuộc tính ontology `excludedFromAccumulation`.
DEFAULT_NON_ACCUMULATED_COURSES = frozenset({'FLS310', 'FLS312', 'FLS313', 'SOT301'})


def is_excluded_from_accumulation(code, is_physical_education=False, declared=None) -> bool:
    """Học phần có bị loại khỏi tín chỉ tích lũy và điểm trung bình không.

    `declared` là giá trị `excludedFromAccumulation` trong ontology (None = chưa khai báo, dùng mặc định).
    """
    if declared is not None:
        return str(declared).strip().lower() in ("true", "1")
    return bool(is_physical_education) or str(code or "").strip().upper() in DEFAULT_NON_ACCUMULATED_COURSES

# Registration credit (tín chỉ đăng ký) cho các học phần giáo dục thể chất.
# Lưu ý: ontology gốc ghi credit=0 vì các học phần này không tính vào tích lũy GPA,
# nhưng sinh viên vẫn phải đăng ký và chúng chiếm 1 tín chỉ tải đăng ký (không tính tổng TC tích lũy).
# Generator và validator/evidence PHẢI dùng cùng giá trị này; không được tự override.
PHYSICAL_EDUCATION_REGISTRATION_CREDIT = 1
NON_GPA_ONE_CREDIT_REGISTRATION_CREDIT = 1

# Tín chỉ của học phần trong khung CTĐT (bảng học phần, tổng khối, tổng CTĐT).
# Ontology vẫn ghi credit=0 cho các học phần này vì không tính GPA/tích lũy; giá trị dưới đây
# chỉ dùng để hiển thị và cộng trong khung CTĐT, KHÔNG dùng cho validator/đăng ký.
# Học phần Giáo dục thể chất (PhysicalEducationCourse) dùng PHYSICAL_EDUCATION_REGISTRATION_CREDIT.
PROGRAM_DISPLAY_CREDITS = {
    'SOT301': 1,   # Nhập môn ngành
    'QPAD011': 3,
    'QPAD02': 2,
    'QPAD033': 1,
    'QPAD044': 2,
}

# Học phần tương đương: key = mã phụ (sẽ bị loại), value = mã chính (sẽ giữ lại)
# INT6900 và SOT348 thực chất là cùng một học phần thực tập ngành
EQUIVALENT_COURSES = {
    'SOT348': 'INT6900',
}

# Học phần gây nhiễu: có isElectiveForMajor=CNTT trong RDF nhưng thực chất là học phần
# của ngành Cơ khí / Ô tô / Hàng hải → không bao giờ gợi ý cho sinh viên CNTT.
# (SSH, BUA, MKT, EPM vẫn được giữ vì là tự chọn hợp lệ của CNTT)
NOISE_COURSES: frozenset = frozenset({
    'AUE319',   # Nhập môn ngành Kỹ thuật ô tô
    'MAE3098',  # Nhập môn ngành KT Cơ khí động lực
    'MAE3099',  # Nhập môn ngành Khoa học hàng hải
    'MAE3207',  # Khoa học quản lý (Cơ khí)
    'MAE331',   # Kỹ thuật thủy khí
    'MEM340',   # Cơ học ứng dụng
    'MEM341',   # Đồ họa kỹ thuật (1LT, 1TH)
    'MEM342',   # Vật liệu học
    'MEM347',   # Vẽ kỹ thuật (2LT+1TH)
    'EPM320',   # Con người và môi trường
    'SH1',      # Sinh hoạt Cuối tuần - nhà trường tự thêm, không cần gợi ý
    'SSH380',   # Văn hóa Việt Nam - Học phần nhiễu
})


