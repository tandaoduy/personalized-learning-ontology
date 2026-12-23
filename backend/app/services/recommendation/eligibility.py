"""Extracted existing behavior; operates on RecommendationEngine shared context."""

from typing import Dict, Any, List, Set, Optional, Tuple
from backend.app.models.student import StudentProfile
from backend.app.models.recommendation import RecommendedCourse, ExcludedCourse
from .constants import (
    ELECTIVE_QUOTA_KEYS,
    NATIONAL_DEFENSE_COURSES,
    EQUIVALENT_COURSES,
    NOISE_COURSES,
    english_waived_levels,
)
from .plain_reasons import default_course_fmt, exclusion_sentence

# Cờ phân loại học phần trong khung chung (ontology): có ít nhất một cờ thì học phần thuộc khung chung.
CURRICULUM_CATEGORY_FLAGS = (
    "is_required_major", "is_elective_major", "is_required_specialization", "is_elective_specialization",
    "is_general_education_course", "is_physical_education_course", "is_foundation_course",
)


class EligibilityMixin:
    """Internal extraction boundary, not an independent Agent capability."""

    def get_eligible_courses(
        self,
        student: StudentProfile,
        priority_mode: str = "standard",
    ) -> Tuple[List[RecommendedCourse], Set[str], Dict[str, int], str]:
        """Trả về các ứng viên hợp lệ qua giao diện công khai của engine.

        Benchmark và kiểm thử tích hợp dùng phương thức này thay vì gọi trực
        tiếp các bước lọc nội bộ.
        """
        eligible_courses, _, passed_courses, completed_elective_counts, study_goal, _ = \
            self.get_eligibility_report(student, priority_mode)
        return eligible_courses, passed_courses, completed_elective_counts, study_goal

    def get_eligibility_report(
        self,
        student: StudentProfile,
        priority_mode: str = "standard",
        study_goal: Optional[str] = None,
    ) -> Tuple[List[RecommendedCourse], List[ExcludedCourse], Set[str], Dict[str, int], str, int]:
        """Như get_eligible_courses nhưng trả thêm danh sách học phần bị loại kèm lý do từng quy tắc.

        `study_goal` ("đúng hạn" | "học vượt") ghi đè mục tiêu trong hồ sơ để so sánh hai chế độ mà không sửa
        hồ sơ sinh viên. Trả về (ứng viên, bị loại, đã đạt, số tự chọn đã xong, mục tiêu, học kỳ kế tiếp).
        """
        current_sem = max(1, student.current_semester)
        next_sem = current_sem + 1
        sem_type = 1 if next_sem % 2 != 0 else 2
        study_goal = (study_goal or student.study_goal or "đúng hạn").strip().lower()
        if study_goal not in {"đúng hạn", "học vượt"}:
            study_goal = "đúng hạn"

        passed_courses, failed_courses = self._normalize_student_data(student)
        for code, info in self.course_data.items():
            info["elective_category"] = self._categorize_elective(code, info)
        completed_elective_counts = self._count_completed_electives(passed_courses)
        remaining_elective_counts = {
            key: max(0, self.elective_quotas.get(key, 0) - completed_elective_counts.get(key, 0))
            for key in ELECTIVE_QUOTA_KEYS
        }
        valid_courses, excluded_courses = self._get_valid_courses(
            student,
            passed_courses,
            failed_courses,
            current_sem,
            next_sem,
            sem_type,
            study_goal,
            remaining_elective_counts,
            priority_mode,
        )
        eligible_courses, quota_excluded = self._filter_by_elective_quota(
            valid_courses,
            remaining_elective_counts,
        )
        return (eligible_courses, list(excluded_courses) + list(quota_excluded), passed_courses,
                completed_elective_counts, study_goal, next_sem)

    def _normalize_student_data(self, student: StudentProfile) -> Tuple[Set[str], Set[str]]:
        """Chuẩn hóa dữ liệu sinh viên"""
        passed_courses = set(self._normalize_course_code(c) for c in student.passed_courses)
        failed_courses = set(self._normalize_course_code(c) for c in student.failed_courses)

        # Chuyển mã phụ sang mã chính (học phần tương đương)
        passed_courses = {EQUIVALENT_COURSES.get(c, c) for c in passed_courses}
        failed_courses = {EQUIVALENT_COURSES.get(c, c) for c in failed_courses}

        # Lọc không tồn tại
        passed_courses = {c for c in passed_courses if c in self.course_data}
        failed_courses = {c for c in failed_courses if c in self.course_data}

        # Tránh trùng lặp
        passed_courses -= failed_courses

        return passed_courses, failed_courses

    def _get_valid_courses(self,
                          student: StudentProfile,
                          passed_courses: Set[str],
                          failed_courses: Set[str],
                          current_sem: int,
                          next_sem: int,
                          sem_type: int,
                          study_goal: str,
                          remaining_elective_counts: Optional[Dict[str, int]] = None,
                          priority_mode: str = "standard") -> Tuple[List[RecommendedCourse], List[ExcludedCourse]]:
        """Lọc học phần hợp lệ theo 8 điều kiện"""
        valid_courses = []
        excluded_courses = []
        internship_codes = {'INT6900', 'SOT348'}
        semester_8_only_codes = {'INT6901', 'INT6902'}
        student_spec = student.specialization.strip() if student.specialization else ""
        normalized_student_spec = self._normalize_text(student_spec) if student_spec else ""
        has_selected_specialization = bool(student_spec) and normalized_student_spec != "chua chon chuyen nganh"
        student_major = student.major.strip() if getattr(student, 'major', None) else ""
        normalized_student_major = self._normalize_text(student_major) if student_major else ""

        # Khởi tạo lại từ bản cấu hình hiện hành trước khi lọc học phần.
        valid_courses = []
        excluded_courses = []
        internship_codes = {'INT6900', 'SOT348'}
        semester_8_only_codes = {'INT6901', 'INT6902'}
        student_spec = student.specialization.strip() if student.specialization else ""
        normalized_student_spec = self._normalize_text(student_spec) if student_spec else ""
        has_selected_specialization = bool(student_spec) and normalized_student_spec != "chua chon chuyen nganh"
        student_major = student.major.strip() if getattr(student, 'major', None) else ""
        normalized_student_major = self._normalize_text(student_major) if student_major else ""

        # Khung CTĐT riêng của sinh viên (nếu có): quyết định học phần nào thuộc chương trình,
        # bắt buộc/tự chọn, học kỳ khuyến nghị và nhóm tự chọn theo tín chỉ.
        program = self._program_for_profile(student) if hasattr(self, "_program_for_profile") else None
        # Bậc tiếng Anh đứng trước bậc đã học được miễn: không gợi ý, không chặn bậc sau, không tính là nợ.
        waived = english_waived_levels(passed_courses, failed_courses)
        # Bậc tiếng Anh ngoài CTĐT đang chặn học phần tiếng Anh của CTĐT: xét như học phần học bổ sung.
        bridges = {}
        if program:
            program, bridges = self.with_english_bridge(program, passed_courses, failed_courses)
        failed_courses = failed_courses - waived
        program_courses = program["courses"] if program else {}
        group_remaining = self._program_group_remaining(program, passed_courses) if program else {}

        course_fmt = default_course_fmt(self.course_data)

        def exclude_course(code_: str, info_: Dict[str, Any], failed_rules: List[str], _legacy_reasons: List[str] = (),
                           detail: Optional[Dict[str, Any]] = None):
            # Lý do hiển thị được dựng từ luật + dữ kiện bằng lời dễ hiểu (plain_reasons), không dùng chuỗi kỹ thuật.
            is_specialization_course = bool(info_.get('specializations'))
            detail = dict(detail or {})
            excluded_courses.append(ExcludedCourse(
                code=code_,
                name=info_.get('name', code_),
                credits=info_.get('credit', 0),
                recommended_semester=info_.get('recommended_sem', 0),
                reasons=[exclusion_sentence(failed_rules[0], detail, course=course_fmt)],
                failed_rules=failed_rules,
                stage="eligibility",
                is_specialization_course=is_specialization_course,
                detail=detail,
            ))

        for code, info in self.course_data.items():
            # 0. Bỏ qua học phần gây nhiễu (cơ khí/ô tô/hàng hải gắn nhầm vào CNTT trong RDF)
            #    Các học phần này vẫn hợp lệ khi sinh viên nhập hồ sơ, chỉ không gợi ý.
            if code in NOISE_COURSES:
                exclude_course(
                    code,
                    info,
                    ["noise_course"],
                    ["học phần nhiễu/không thuộc phạm vi gợi ý của chương trình CNTT"],
                )
                continue

            if info.get("archived"):
                exclude_course(
                    code,
                    info,
                    ["archived_course"],
                    ["học phần đã được Phòng Đào tạo lưu trữ, không còn mở đăng ký"],
                )
                continue

            # 1. Chưa đạt
            if code in passed_courses:
                exclude_course(
                    code,
                    info,
                    ["already_passed"],
                    ["sinh viên đã hoàn thành học phần này"],
                )
                continue

            if code in waived:
                exclude_course(
                    code,
                    info,
                    ["english_level_waived"],
                    ["Sinh viên đã học bậc tiếng Anh cao hơn nên không cần học bậc này."],
                )
                continue

            if code in NATIONAL_DEFENSE_COURSES:
                exclude_course(
                    code,
                    info,
                    ["national_defense"],
                    ["Đây là học phần giáo dục quốc phòng. Sinh viên liên hệ Trung tâm Giáo dục quốc phòng và an ninh để đăng ký."],
                )
                continue

            entry = program_courses.get(code)
            if program and entry is None:
                exclude_course(
                    code,
                    info,
                    ["not_in_program"],
                    [f"học phần không thuộc CTĐT {program['program_id']} của sinh viên"],
                    {"program_id": program["program_id"]},
                )
                continue
            if not program and not any(info.get(flag) for flag in CURRICULUM_CATEGORY_FLAGS):
                # Học phần chưa được phân loại trong khung chung (chỉ thuộc CTĐT riêng) không dành cho sinh viên theo khung chung.
                exclude_course(
                    code,
                    info,
                    ["not_in_curriculum"],
                    ["học phần chưa thuộc khung chương trình đào tạo chung của sinh viên"],
                )
                continue

            # 2. Chuyên ngành: nếu chưa chọn chuyên ngành thì gom toàn bộ học phần chuyên ngành,
            # không để các học phần này rơi sang nhóm sai kỳ mở/chưa đến kỳ khuyến nghị.
            spec_ok = True
            specs = info.get('specializations', [])

            if has_selected_specialization:
                normalized_specs = [self._normalize_text(s) for s in specs if isinstance(s, str)]
                if specs and normalized_student_spec not in normalized_specs:
                    spec_ok = False
            else:
                if specs:
                    spec_ok = False

            if entry is not None:
                # Phần chung của CTĐT luôn áp dụng; phần chuyên ngành chỉ cho đúng chuyên ngành đã chọn.
                spec_ok = self._program_spec_matches(entry, student)
            if not spec_ok:
                if has_selected_specialization:
                    reason = f"không khớp chuyên ngành đã chọn: {student_spec}"
                else:
                    reason = "Sinh viên chưa chọn chuyên ngành."
                exclude_course(code, info, ["specialization"], [reason],
                               {"specialization": student_spec if has_selected_specialization else None})
                continue

            # Ưu tiên hạn ngạch tự chọn hơn lý do tiên quyết: khi nhóm đã đủ,
            # học phần không còn là lựa chọn của sinh viên ở bất kỳ trường hợp nào.
            cat = info.get('elective_category')
            if entry is not None and entry["group"] and group_remaining.get(entry["group"], 0) <= 0:
                group = program["groups"][entry["group"]]
                unit = "học phần" if group["unit"] == "courses" else "tín chỉ"
                exclude_course(
                    code,
                    info,
                    ["elective_quota"],
                    [f"Nhóm tự chọn {group['name']} đã đủ {group['required']:g} {unit}."],
                    {"group": group["name"], "required": group["required"], "unit": unit},
                )
                continue
            if entry is None and cat in ELECTIVE_QUOTA_KEYS and (remaining_elective_counts or {}).get(cat, 0) <= 0:
                exclude_course(
                    code,
                    info,
                    ["elective_quota"],
                    ["Nhóm học phần tự chọn đã hoàn thành."],
                )
                continue

            # 2. Chuyên ngành: nếu chưa chọn chuyên ngành thì gom toàn bộ học phần chuyên ngành,
            # không để các học phần này rơi sang nhóm sai kỳ mở/chưa đến kỳ khuyến nghị.
            spec_ok = True
            specs = info.get('specializations', [])

            if has_selected_specialization:
                normalized_specs = [self._normalize_text(s) for s in specs if isinstance(s, str)]
                if specs and normalized_student_spec not in normalized_specs:
                    spec_ok = False
            else:
                if specs:
                    spec_ok = False

            if entry is not None:
                # Phần chung của CTĐT luôn áp dụng; phần chuyên ngành chỉ cho đúng chuyên ngành đã chọn.
                spec_ok = self._program_spec_matches(entry, student)
            if not spec_ok:
                if has_selected_specialization:
                    reason = f"không khớp chuyên ngành đã chọn: {student_spec}"
                else:
                    reason = "Sinh viên chưa chọn chuyên ngành."
                exclude_course(code, info, ["specialization"], [reason],
                               {"specialization": student_spec if has_selected_specialization else None})
                continue

            # 3. Ngành học: loại học phần không thuộc chương trình đào tạo của ngành trước khi xét các luật học kỳ.
            major_ok = True
            majors = info.get('majors', [])

            if student_major:
                normalized_majors = [self._normalize_text(m) for m in majors if isinstance(m, str)]
                if majors and normalized_student_major not in normalized_majors:
                    major_ok = False
            else:
                if majors and not info.get('is_required_major', False):
                    major_ok = False

            if entry is not None:
                major_ok = True  # CTĐT đã liệt kê học phần này
            if not major_ok:
                exclude_course(
                    code,
                    info,
                    ["major"],
                    [f"không khớp ngành học của sinh viên: {student_major or 'chưa xác định'}"],
                )
                continue

            # Nếu học phần bị chặn bởi một học phần tự chọn thuộc nhóm đã hoàn thành,
            # hiển thị theo lý do hạn ngạch tự chọn thay vì "thiếu tiên quyết".
            # Nhờ vậy CVHT/SV không hiểu nhầm rằng cần học lại một nhóm tự chọn đã đủ.
            completed_elective_prereqs = []
            course_prereqs = self._effective_prereqs(code, program) if program else info.get('prereqs', [])
            course_prereqs = [p for p in course_prereqs if p not in waived]
            for prereq_code in course_prereqs:
                prereq_info = self.course_data.get(prereq_code, {})
                prereq_category = prereq_info.get('elective_category')
                if (
                    entry is None
                    and prereq_category in ELECTIVE_QUOTA_KEYS
                    and (remaining_elective_counts or {}).get(prereq_category, 0) <= 0
                ):
                    completed_elective_prereqs.append(prereq_code)

            if completed_elective_prereqs:
                names = ', '.join(
                    f"{self.course_data.get(prereq_code, {}).get('name', prereq_code)} ({prereq_code})"
                    for prereq_code in completed_elective_prereqs
                )
                exclude_course(
                    code,
                    info,
                    ["elective_quota"],
                    [f"Nhóm học phần tự chọn đã hoàn thành (liên quan tiên quyết: {names})."],
                    {"prerequisites": completed_elective_prereqs},
                )
                continue

            # 4. Tiên quyết
            missing_prereqs = []
            failed_prereqs = []
            for p in course_prereqs:
                if p in failed_courses:
                    failed_prereqs.append(p)
                elif p not in passed_courses:
                    missing_prereqs.append(p)
            prereqs_met = not missing_prereqs and not failed_prereqs

            if not prereqs_met:
                reasons = []
                if missing_prereqs:
                    missing_str = ', '.join([f"{self.course_data.get(p, {}).get('name', p)} ({p})" for p in missing_prereqs])
                    reasons.append(f"thiếu học phần tiên quyết: {missing_str}")
                if failed_prereqs:
                    failed_str = ', '.join([f"{self.course_data.get(p, {}).get('name', p)} ({p})" for p in failed_prereqs])
                    reasons.append(f"tiên quyết chưa đạt: {failed_str}")
                exclude_course(code, info, ["prerequisite"], reasons,
                               {"failed": failed_prereqs, "missing": missing_prereqs})
                continue

            # 5. Ràng buộc học kỳ bắt buộc (Thực tập ngành kỳ 7, Đồ án/Chuyên đề kỳ 8)
            rec_sem_info = info.get('recommended_sem', 99)
            if entry is not None:
                rec_sem_info = self._program_entry_semester(program, entry)
            course_name_norm = self._normalize_text(str(info.get('name', '')))
            is_internship = (code in internship_codes) or ('thuc tap nganh' in course_name_norm)

            forced_ok = True
            if rec_sem_info == 8:
                forced_ok = (next_sem == 8)
            if code in semester_8_only_codes:
                forced_ok = (next_sem == 8)
            if is_internship:
                forced_ok = (next_sem == 7)

            if not forced_ok:
                reason = "ràng buộc học kỳ bắt buộc không thỏa"
                if rec_sem_info == 8:
                    reason = "học phần khuyến nghị kỳ 8 chỉ được xét khi đăng ký kỳ 8"
                if code in semester_8_only_codes:
                    reason = "Học phần chỉ được gợi ý trong học kì 8."
                if is_internship:
                    reason = "học phần thực tập ngành chỉ được xét khi đăng ký kỳ 7"
                exclude_course(code, info, ["forced_semester"], [reason], {
                    "only_semester": 7 if is_internship else 8, "internship": is_internship, "next_semester": next_sem})
                continue

            # 5b. Học phần tốt nghiệp chỉ được gợi ý khi không còn học phần rớt
            # (quyết định của chủ dự án, 2026-12-09).
            if code in semester_8_only_codes and failed_courses:
                debt = ', '.join(
                    f"{self.course_data.get(c, {}).get('name', c)} ({c})" for c in sorted(failed_courses)
                )
                exclude_course(
                    code,
                    info,
                    ["graduation_debt"],
                    [f"Cần học lại đạt các học phần còn nợ trước khi đăng ký học phần tốt nghiệp: {debt}."],
                    {"debts": sorted(failed_courses)},
                )
                continue

            # 6. Kỳ mở
            open_sem_info = self._effective_open_semester_type(code, program, code in failed_courses)
            is_general_or_foundation = info.get('is_foundation_course') or info.get('is_general_education_course')

            # Chỉ học phần giáo dục đại cương/thể chất được xem là mở mọi kỳ.
            # Học phần cơ sở (Foundation) vẫn phải tuân thủ học kỳ mở trong CTĐT,
            # kể cả ở kịch bản "Trả nợ & Mở chuỗi".
            is_open_every_semester = (
                info.get('is_general_education_course')
                or info.get('is_physical_education_course')
            )
            if is_open_every_semester and not program and open_sem_info not in (1, 2):
                # Ontology khai báo rõ kỳ mở (1/2) thì theo ontology, như StandardValidator.semester_offering
                # (vd. BUA319, MKT372 chỉ mở kỳ lẻ); còn lại học phần đại cương/thể chất mở mọi kỳ.
                sem_ok = True
            else:
                sem_ok = (open_sem_info in (3, 12) or open_sem_info == sem_type)

            if not sem_ok:
                exclude_course(
                    code,
                    info,
                    ["open_semester"],
                    ["Học phần chưa mở trong học kì hiện tại."],
                    {"open_semester_type": open_sem_info, "next_semester": next_sem},
                )
                continue

            # 7. Kỳ khuyến nghị
            recommended_ok = True if study_goal == 'học vượt' else (rec_sem_info <= next_sem)
            is_retake = code in failed_courses
            # Học phần rớt (kể cả học phần không là tiên quyết của học phần nào, vd. POL307) luôn được xét học lại; mức ưu tiên
            # "retake" ở bước chấm điểm cân bằng học phần nợ với học phần đúng tiến độ.
            if not recommended_ok and not is_retake:
                exclude_course(
                    code,
                    info,
                    ["recommended_semester"],
                    ["Chưa đến học kỳ khuyến nghị, Sinh viên có thể học vượt."],
                    {"recommended_semester": rec_sem_info, "next_semester": next_sem},
                )
                continue

            # 8. Tín chỉ
            if info.get('credit', 0) > self.max_credits:
                exclude_course(
                    code,
                    info,
                    ["course_credit_limit"],
                    [f"số tín chỉ của học phần ({info.get('credit', 0)}) vượt giới hạn đăng ký {self.max_credits}"],
                    {"credits": info.get('credit', 0), "max_credits": self.max_credits},
                )
                continue

            # Tính điểm
            debt_score = 1 if is_retake else 0
            link_score = self.dependency_count.get(code, 0)

            is_mandatory = info.get('is_required_major') or info.get('is_required_specialization')
            is_elective = bool(info.get('elective_category')) or info.get('is_elective_major') or info.get('is_elective_specialization')
            if entry is not None:
                is_mandatory = entry["kind"] == "required"
                is_elective = not is_mandatory
            delay_score = max(0, current_sem - rec_sem_info) if is_mandatory else 0

            debt_weight = self.heuristic_weights['debt']
            link_weight = self.heuristic_weights['link']
            delay_weight = self.heuristic_weights['delay']
            if priority_mode == "priority_retake":
                # Kịch bản 2: ưu tiên học phần nợ và học phần mở khóa chuỗi phía sau.
                debt_weight *= 3
                link_weight *= 2
                delay_weight *= 2
            H = (debt_score * debt_weight +
                 link_score * link_weight +
                 delay_score * delay_weight)

            open_sem_info = self._effective_open_semester_type(code, program, code in failed_courses)
            is_strict_sem = (open_sem_info == sem_type)
            is_any_sem = (open_sem_info in (3, 12))

            # XÁC ĐỊNH TIER ĐIỂM (Tuân thủ ưu tiên: Rớt -> Trễ bắt buộc -> Bắt buộc đúng kỳ -> Tự chọn)
            # Nhóm tự chọn của khung CTĐT đã đến kỳ (vd. Thể chất I.4 từ HK2) là phần của học kỳ đó: xếp như bắt buộc
            # đúng kỳ/trễ kỳ; số tín chỉ chọn vẫn bị giới hạn bởi phần còn thiếu của nhóm.
            is_due_group_elective = bool(entry is not None and entry.get("group") and rec_sem_info <= next_sem)
            tier_score = 0
            if is_retake:
                # Học phần rớt luôn ưu tiên cao nhất: khi tổng tín chỉ vượt trần, giữ học phần lại trước.
                tier_score = 60000
                tier_name = "retake"
            elif priority_mode == "priority_retake" and is_mandatory and link_score > 0:
                tier_score = 35000
                tier_name = "unlock_chain"
            elif is_mandatory and rec_sem_info < next_sem:
                tier_score = 30000
                tier_name = "mandatory_overdue"
            elif is_mandatory and rec_sem_info == next_sem:
                tier_score = 20000
                tier_name = "mandatory_on_time"
            elif is_mandatory and rec_sem_info > next_sem:
                tier_score = 10000
                tier_name = "mandatory_ahead"
            elif is_due_group_elective:
                tier_score = 30000 if rec_sem_info < next_sem else 20000
                tier_name = "program_elective_due"
            else:
                tier_score = 0
                tier_name = "elective" if is_elective else "other"

            sem_score = 500 if is_strict_sem else (100 if is_any_sem else 0)

            priority_score = tier_score + H + sem_score

            # Lý do
            reasons = []
            rec_gap = abs(next_sem - rec_sem_info) if rec_sem_info < 999 else 999
            if is_retake:
                reasons.append('học lại')
            if code in bridges:
                target_name = self.course_data.get(bridges[code], {}).get('name', bridges[code])
                reasons.append(f"học phần điều kiện (ngoài CTĐT) để học {target_name} ({bridges[code]})")
            elif is_mandatory:
                reasons.append('học phần bắt buộc')
            elif is_elective:
                reasons.append('học phần tự chọn')
            if is_strict_sem:
                reasons.append('mở đúng học kỳ hiện tại')
            if rec_gap == 0:
                reasons.append('đúng học kỳ khuyến nghị')
            if has_selected_specialization and normalized_student_spec in [self._normalize_text(s) for s in specs if isinstance(s, str)]:
                reasons.append('phù hợp chuyên ngành')

            valid_courses.append(RecommendedCourse(
                code=code,
                name=info.get('name', ''),
                credits=info.get('credit', 0),
                is_retake=is_retake,
                recommended_semester=rec_sem_info,
                heuristic_score=H,
                total_priority_score=priority_score,
                reasons=reasons,
                corequisites=self._effective_coreqs(code, program) if program else info.get('corequisites', []),
                priority_tier=tier_name,
                priority_components={
                    "tier": float(tier_score),
                    "debt": float(debt_score * debt_weight),
                    "link": float(link_score * link_weight),
                    "delay": float(delay_score * delay_weight),
                    "semester": float(sem_score),
                },
            ))

        # Sắp xếp theo mức ưu tiên
        valid_courses.sort(key=lambda x: (
            -x.total_priority_score,
            not x.is_retake,
            -x.heuristic_score,
        ))

        return valid_courses, excluded_courses

    def _count_completed_electives(self, passed_courses: Set[str]) -> Dict[str, int]:
        """Đếm học phần tự chọn đã hoàn thành"""
        counts = {k: 0 for k in ELECTIVE_QUOTA_KEYS}
        for code in passed_courses:
            info = self.course_data.get(code, {})
            cat = info.get('elective_category')
            if cat in ELECTIVE_QUOTA_KEYS:
                counts[cat] += 1
        return counts

    def _filter_by_elective_quota(self,
                                  courses: List[RecommendedCourse],
                                  remaining_quotas: Dict[str, int]) -> Tuple[List[RecommendedCourse], List[ExcludedCourse]]:
        """Lọc học phần theo hạn ngạch còn thiếu"""
        filtered = []
        excluded = []
        for course in courses:
            info = self.course_data.get(course.code, {})
            cat = info.get('elective_category')
            if cat is None or remaining_quotas.get(cat, 0) > 0:
                filtered.append(course)
            else:
                excluded.append(ExcludedCourse(
                    code=course.code,
                    name=course.name,
                    credits=course.credits,
                    recommended_semester=course.recommended_semester,
                    reasons=[exclusion_sentence("elective_quota")],
                    failed_rules=["elective_quota"],
                    stage="quota",
                    is_specialization_course=bool(info.get('specializations')),
                ))
        return filtered, excluded
