"""Snapshots identify the exact student and domain facts used in a run."""
from typing import Literal
from pydantic import AwareDatetime, Field, model_validator
from .common import CourseCode, Identifier, KnowledgeVersion, NonNegative, PositiveInt, SchemaModel

class CourseAttemptSnapshot(SchemaModel):
    course_code: CourseCode
    term_id: Identifier
    outcome: Literal["passed", "failed", "exempt", "in_progress"]
    grade: NonNegative | None = None

class StudentSnapshot(SchemaModel):
    student_id: Identifier
    student_version: Identifier
    captured_at: AwareDatetime
    curriculum_id: Identifier
    major_id: Identifier
    specialization_id: Identifier | None = None
    # Lớp hành chính: nguồn chính để tra CTĐT (followsTrainingProgram) cho sinh viên chưa có trong ontology.
    academic_class: str | None = None
    current_semester: PositiveInt
    completed_courses: frozenset[CourseCode] = frozenset()
    failed_courses: frozenset[CourseCode] = frozenset()
    attempts: tuple[CourseAttemptSnapshot, ...] = ()
    earned_credits: NonNegative = 0
    gpa: NonNegative | None = None
    gpa_scale: float = Field(default=4, gt=0, allow_inf_nan=False)
    academic_warnings: tuple[Identifier, ...] = ()

    @model_validator(mode="after")
    def consistent_history(self):
        if self.completed_courses & self.failed_courses:
            raise ValueError("Current completed and failed course sets must be disjoint; use attempts for history")
        if self.gpa is not None and self.gpa > self.gpa_scale:
            raise ValueError("GPA exceeds its scale")
        return self

class PriorStudyRequirement(SchemaModel):
    course_code: CourseCode
    required_courses: frozenset[CourseCode] = frozenset()

class ElectiveQuota(SchemaModel):
    category: Identifier
    max_courses: int = Field(ge=0, strict=True)

class ElectiveGroupPolicy(SchemaModel):
    """Nhóm tự chọn của CTĐT: phải tích lũy đủ X (tín chỉ hoặc số học phần) từ các học phần trong nhóm."""
    group_id: Identifier
    name: str
    required_credits: float = Field(gt=0, allow_inf_nan=False)  # X; đơn vị theo `unit`
    unit: Literal["credits", "courses"] = "credits"
    course_credits: dict[CourseCode, NonNegative] = Field(min_length=1)

    @property
    def courses(self) -> frozenset[str]:
        return frozenset(self.course_credits)

class PolicySource(SchemaModel):
    """A resolved policy source used by one knowledge snapshot."""
    domain: Identifier
    source_ref: Identifier
    version: Identifier
    effective_date: str | None = None
    content_hash: Identifier | None = None
    authority_status: Identifier
    limitation: str | None = None

class SourceManifest(SchemaModel):
    """Versioned and hashed inventory of curriculum-policy sources."""
    manifest_id: Identifier
    manifest_ref: Identifier
    version: Identifier
    content_hash: Identifier
    sources: tuple[PolicySource, ...] = Field(min_length=1)

class BridgeCourse(SchemaModel):
    """Bậc tiếng Anh ngoài CTĐT, học bổ sung để đủ tiên quyết của một học phần trong CTĐT."""
    course_code: CourseCode
    target_course: CourseCode

class KnowledgeSnapshot(SchemaModel):
    snapshot_id: Identifier
    versions: KnowledgeVersion
    captured_at: AwareDatetime
    curriculum_id: Identifier
    target_term_id: Identifier
    ontology_ref: Identifier
    rules_ref: Identifier
    offerings_ref: Identifier
    target_semester_type: Literal[1, 2] | None = None
    curriculum_courses: frozenset[CourseCode] | None = None
    # Không nằm trong curriculum_courses: được phép đăng ký nhưng không thuộc CTĐT, không tính vào tổng tín chỉ CTĐT.
    bridge_courses: tuple[BridgeCourse, ...] = ()
    # Bậc tiếng Anh sinh viên được miễn vì đã học bậc cao hơn: không còn là tiên quyết bắt buộc.
    waived_courses: frozenset[CourseCode] = frozenset()
    # Tiên quyết khai báo chung trong danh mục nhưng không thuộc CTĐT của sinh viên: không áp dụng.
    out_of_program_prerequisites: dict[CourseCode, tuple[CourseCode, ...]] = Field(default_factory=dict)
    prior_study_requirements: tuple[PriorStudyRequirement, ...] = ()
    elective_quotas: tuple[ElectiveQuota, ...] = ()
    # Khi sinh viên theo CTĐT có khung riêng, nhóm tự chọn (theo tín chỉ) của CTĐT thay cho
    # hạn ngạch chung theo số học phần.
    program_id: Identifier | None = None
    elective_groups: tuple[ElectiveGroupPolicy, ...] = ()
    # Kỳ mở (1 = lẻ, 2 = chẵn) theo khung CTĐT của sinh viên và, với học phần đang học lại, theo kỳ mở/học kỳ
    # khuyến nghị ở các CTĐT khác; kèm nguồn căn cứ. Học phần không có trong map dùng openSemesterType của ontology.
    course_offering_types: dict[CourseCode, tuple[Literal[1, 2], ...]] = Field(default_factory=dict)
    course_offering_sources: dict[CourseCode, tuple[str, ...]] = Field(default_factory=dict)
    source_manifest: SourceManifest | None = None

    @model_validator(mode="after")
    def unique_policies(self):
        for values in (
            [r.course_code for r in self.prior_study_requirements],
            [q.category for q in self.elective_quotas],
            [g.group_id for g in self.elective_groups],
            [b.course_code for b in self.bridge_courses],
        ):
            if len(values) != len(set(values)):
                raise ValueError("Duplicate policy keys")
        return self
    # References must resolve to immutable/versioned artifacts, not mutable live data.
