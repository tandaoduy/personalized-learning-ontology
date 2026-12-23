"""Phân tích nguy cơ chậm tiến độ dựa trên CTĐT đang nạp từ ontology."""

from __future__ import annotations

from collections import defaultdict
from types import SimpleNamespace
from typing import Any, Dict, Iterable, List, Mapping, Optional, Set
import unicodedata

_ROMAN = {"I": 1, "V": 5, "X": 10}


def block_order(block: str) -> tuple[int, int]:
    """Thứ tự khối kiến thức theo đánh số của CTĐT: "I.1" < "I.3" < "II.1" < "II.10" < "III.1".
    Khối không đúng dạng <số La Mã>.<số> xếp cuối."""
    head, _, tail = str(block or "").partition(".")
    if not head or not tail.isdigit() or any(ch not in _ROMAN for ch in head):
        return (99, 99)
    values = [_ROMAN[ch] for ch in head]
    roman = sum(-v if i + 1 < len(values) and v < values[i + 1] else v for i, v in enumerate(values))
    return (roman, int(tail))


class ProgressRiskAnalyzer:
    """Đánh giá tiến độ mà không dùng mốc tín chỉ hay số kỳ học cố định."""

    def __init__(self, recommendation_engine=None):
        self.recommendation_engine = recommendation_engine

    @staticmethod
    def _value(item: Any, key: str, default=None):
        if isinstance(item, Mapping):
            return item.get(key, default)
        return getattr(item, key, default)

    @staticmethod
    def _text(value: Any) -> str:
        # "đ" không tách dấu được bằng NFD (là chữ riêng): phải đổi sang "d" trước, nếu không "Chưa đạt" thành "chua at"
        # và lần học "Chưa đạt" có điểm >= 4 bị coi là đạt.
        text = str(value or "").replace("đ", "d").replace("Đ", "D")
        return unicodedata.normalize("NFD", text).encode("ascii", "ignore").decode("ascii").lower()

    def _is_passed(self, attempt: Any) -> bool:
        status = self._text(self._value(attempt, "status", ""))
        grade = self._value(attempt, "grade", None)
        if "chua dat" in status or "rot" in status or "fail" in status:
            return False
        if "dat" in status or "mien" in status or "pass" in status:
            return True
        try:
            return float(grade) >= 4.0
        except (TypeError, ValueError):
            return False

    def _is_failed(self, attempt: Any) -> bool:
        status = self._text(self._value(attempt, "status", ""))
        if "chua dat" in status or "rot" in status or "fail" in status:
            return True
        # "Không tính điểm"/"Miễn" có thể mang điểm mặc định 0 nhưng không phải rớt.
        if "khong tinh diem" in status or "mien" in status or "dat" in status or "pass" in status:
            return False
        grade = self._value(attempt, "grade", None)
        try:
            return not status and float(grade) < 4.0 and bool(self._value(attempt, "grade_specified", True))
        except (TypeError, ValueError):
            return False

    def _course_applies(self, info: Mapping[str, Any], specialization: str) -> bool:
        """Học phần thuộc CTĐT nếu là học phần chung/nền tảng/bắt buộc ngành hoặc đúng CN."""
        if info.get("is_physical_education_course"):
            return False
        if not info.get("is_it_program", True):
            return False
        if info.get("is_required_major") or info.get("is_general_education_course") or info.get("is_foundation_course"):
            return True
        if not info.get("is_required_specialization"):
            return False
        selected = self._text(specialization)
        course_specs = {self._text(x) for x in (info.get("specializations") or [])}
        return bool(selected and selected not in {"", "chua chon chuyen nganh"} and selected in course_specs)

    def _elective_group(self, info: Mapping[str, Any], specialization: str) -> str:
        """Trả về nhóm tự chọn phù hợp với sinh viên, rỗng nếu không phải tự chọn."""
        category = str(info.get("elective_category") or "").strip()
        if category:
            return category
        if info.get("is_elective_specialization"):
            selected = self._text(specialization)
            course_specs = {self._text(x) for x in (info.get("specializations") or [])}
            if selected and selected in course_specs:
                return "specialization"
        if info.get("is_elective_major"):
            return "major"
        return ""

    def _resolved_elective_failures(self, failed_codes: Set[str], passed_codes: Set[str], engine, specialization: str) -> Set[str]:
        """Bỏ qua học phần tự chọn đã được thay thế bằng học phần đạt trong cùng nhóm quota."""
        course_data = getattr(engine, "course_data", {}) or {}
        quotas = getattr(engine, "elective_quotas", {}) or {}
        passed_by_group: Dict[str, Set[str]] = defaultdict(set)
        for code in passed_codes:
            info = course_data.get(code, {})
            group = self._elective_group(info, specialization) if isinstance(info, Mapping) else ""
            if group:
                passed_by_group[group].add(code)

        unresolved = set()
        for code in failed_codes:
            info = course_data.get(code, {})
            group = self._elective_group(info, specialization) if isinstance(info, Mapping) else ""
            if not group:
                continue
            required_count = int(quotas.get(group, 1) or 1)
            # Học lại đạt đã nằm trong passed_codes; hoặc một học phần khác đủ quota
            # trong cùng nhóm đều làm học phần rớt này không còn ảnh hưởng tiến độ.
            if len(passed_by_group.get(group, set())) < required_count:
                unresolved.add(code)
        return unresolved

    def _curriculum(self, engine, student: Any) -> Dict[str, Any]:
        course_data = getattr(engine, "course_data", {}) or {}
        specialization = self._value(student, "specialization", "")
        courses = {
            str(code).strip().upper(): info
            for code, info in course_data.items()
            if isinstance(info, Mapping) and self._course_applies(info, specialization)
        }
        by_semester: Dict[int, int] = defaultdict(int)
        unknown_semester_credits = 0
        for info in courses.values():
            credits = int(info.get("credit") or 0)
            sem = info.get("recommended_sem")
            try:
                sem = int(sem)
            except (TypeError, ValueError):
                sem = 0
            if sem > 0 and sem < 99999:
                by_semester[sem] += credits
            else:
                unknown_semester_credits += credits

        planned_terms = sorted(by_semester)
        max_semester = max(planned_terms, default=0)
        per_term_capacity = max(by_semester.values(), default=0)
        return {
            "courses": courses,
            "required_credits": sum(int(info.get("credit") or 0) for info in courses.values()),
            "credits_by_semester": dict(by_semester),
            "max_planned_semester": max_semester,
            "typical_term_load": per_term_capacity,
            "unknown_semester_credits": unknown_semester_credits,
        }

    def _attempts(self, student: Any) -> List[Any]:
        return list(self._value(student, "course_attempts", []) or [])

    def _passed_codes(self, student: Any, attempts: Iterable[Any]) -> Set[str]:
        passed = {str(code).strip().upper() for code in (self._value(student, "passed_courses", []) or [])}
        for attempt in attempts:
            if self._is_passed(attempt):
                code = str(self._value(attempt, "course_code", "")).strip().upper()
                if code:
                    passed.add(code)
        return passed

    def _term_records(self, attempts: Iterable[Any], courses: Mapping[str, Mapping[str, Any]]) -> List[Dict[str, Any]]:
        # Chỉ dùng dữ liệu lần học thật; không dựng lịch sử từ điểm trung bình.
        term_credits: Dict[int, Set[str]] = defaultdict(set)
        for attempt in attempts:
            if not self._is_passed(attempt):
                continue
            code = str(self._value(attempt, "course_code", "")).strip().upper()
            if code not in courses:
                continue
            term = self._value(attempt, "semester_taken", 0) or 0
            try:
                term = int(term)
            except (TypeError, ValueError):
                term = 0
            if term > 0:
                term_credits[term].add(code)
        return [
            {"semester": term, "earned_credits": sum(int(courses[c].get("credit") or 0) for c in codes)}
            for term, codes in sorted(term_credits.items())
        ]

    def _prerequisite_depth(self, code: str, courses: Mapping[str, Mapping[str, Any]], passed: Set[str], visiting=None) -> int:
        if code in passed or code not in courses:
            return 0
        visiting = visiting or set()
        if code in visiting:
            return 0
        visiting.add(code)
        unmet = [p for p in courses[code].get("prereqs", []) if p in courses and p not in passed]
        depth = 1 + max((self._prerequisite_depth(p, courses, passed, visiting.copy()) for p in unmet), default=0)
        return depth

    def assess_student(self, student: Any, recommendation_engine=None) -> Dict[str, Any]:
        engine = recommendation_engine or self.recommendation_engine
        if engine is None:
            return {"progress_status": "UNKNOWN", "risk_level": "UNKNOWN", "message": "Chưa nạp được chương trình đào tạo để phân tích."}

        curriculum = self._curriculum(engine, student)
        courses = curriculum["courses"]
        if not courses:
            return {"progress_status": "UNKNOWN", "risk_level": "UNKNOWN", "message": "Chưa xác định được các học phần bắt buộc của chương trình này."}

        attempts = self._attempts(student)
        passed = self._passed_codes(student, attempts)
        completed = passed & set(courses)
        all_failed = {
            str(self._value(a, "course_code", "")).strip().upper()
            for a in attempts if self._is_failed(a)
        } | {str(c).strip().upper() for c in (self._value(student, "failed_courses", []) or [])}
        # Nếu đã có lần học đạt sau đó thì học phần không còn là học phần nợ.
        all_failed -= passed
        failed = all_failed & set(courses)
        unresolved_electives = self._resolved_elective_failures(
            all_failed, passed, engine, self._value(student, "specialization", "")
        )
        risk_failures = failed | unresolved_electives
        earned_credits = sum(int(courses[c].get("credit") or 0) for c in completed)
        required_credits = curriculum["required_credits"]
        remaining_codes = set(courses) - completed
        remaining_credits = max(0, required_credits - earned_credits)

        current_semester = int(self._value(student, "current_semester", 1) or 1)
        expected_by_term = curriculum["credits_by_semester"]
        expected_to_date = sum(v for sem, v in expected_by_term.items() if sem <= current_semester)
        credit_gap = max(0, expected_to_date - earned_credits)
        records = self._term_records(attempts, courses)
        recent = records[-2:]
        if recent:
            completion_rates = [r["earned_credits"] / max(1, expected_by_term.get(r["semester"], curriculum["typical_term_load"] or 1)) for r in recent]
            trend_score = round(sum(completion_rates) / len(completion_rates), 2)
        else:
            trend_score = None

        max_plan_sem = curriculum["max_planned_semester"]
        terms_left = max(0, max_plan_sem - current_semester + 1)
        normal_term_load = curriculum["typical_term_load"]
        max_chain = max((self._prerequisite_depth(code, courses, completed) for code in remaining_codes), default=0)
        blocked = sorted(code for code in remaining_codes if any(p in failed for p in courses[code].get("prereqs", [])))
        capacity_ok = normal_term_load > 0 and remaining_credits <= terms_left * normal_term_load
        prerequisites_ok = max_chain <= terms_left
        can_complete = bool(terms_left and capacity_ok and prerequisites_ok)
        early_stage = current_semester <= 2

        if not can_complete:
            status, level = "BEHIND_SCHEDULE", "HIGH"
            message = "Khối lượng học phần còn lại hoặc chuỗi học phần tiên quyết không còn phù hợp với tiến độ CTĐT."
        # Chênh tín chỉ chỉ là tín hiệu phụ: không gắn cờ sinh viên chưa rớt học phần
        # nếu họ vẫn còn khả năng hoàn thành đúng hạn.
        # Giai đoạn HK1-HK2 còn đủ thời gian học lại/thay thế tự chọn. Chỉ
        # cảnh báo sớm khi học phần nợ đã chặn học phần bắt buộc phía sau.
        elif blocked or (not early_stage and len(risk_failures) >= 2):
            status, level = "AT_RISK", "MEDIUM"
            message = "Có dấu hiệu thiếu tiến độ; cần ưu tiên học phần bắt buộc và gỡ các học phần tiên quyết bị vướng."
        elif len(risk_failures) > 0:
            status, level = "ON_TRACK", "LOW"
            message = "Có học phần cần học lại nhưng hiện chưa ảnh hưởng đến tiến độ tốt nghiệp."
        else:
            status, level = "ON_TRACK", "LOW"
            message = "Tiến độ hiện tại vẫn phù hợp với kế hoạch chương trình đào tạo."

        return {
            "progress_status": status,
            "risk_level": level,
            "message": message,
            "curriculum_reference": {
                "required_credits": required_credits,
                "planned_semesters": max_plan_sem,
                "unknown_semester_credits": curriculum["unknown_semester_credits"],
            },
            "credit_progress": {
                "earned_required_credits": earned_credits,
                "remaining_required_credits": remaining_credits,
                "expected_credits_to_current_semester": expected_to_date,
                "credit_gap": credit_gap,
                "expected_credits_by_semester": expected_by_term,
            },
            "trend_analysis": {"term_records": records, "recent_completion_rate": trend_score},
            "failed_courses_analysis": {
                "failed_required_courses": sorted(failed),
                "unresolved_elective_failures": sorted(unresolved_electives),
                "blocked_required_courses": blocked,
            },
            "can_complete_on_time": {
                "value": can_complete,
                "remaining_terms": terms_left,
                "normal_term_load": normal_term_load,
                "longest_remaining_prerequisite_chain": max_chain,
            },
        }

    # ---- Tiến độ theo nhóm học phần (hiển thị cho sinh viên và cố vấn) ----
    GROUP_LABELS = (
        ("general", "Giáo dục đại cương"),
        ("foundation", "Cơ sở ngành"),
        ("major", "Bắt buộc của ngành"),
        ("specialization", "Chuyên ngành"),
    )
    ELECTIVE_LABELS = {
        "general": "Đại cương tự chọn", "physical": "Thể chất tự chọn", "foundation": "Cơ sở ngành tự chọn",
        "specialization": "Chuyên ngành tự chọn", "major": "Ngành tự chọn",
    }

    @staticmethod
    def _group_of(info: Mapping[str, Any]) -> str:
        if info.get("is_general_education_course"): return "general"
        if info.get("is_foundation_course"): return "foundation"
        if info.get("is_required_major"): return "major"
        return "specialization"

    def progress_by_group(self, student: Any, recommendation_engine=None, pending_limit: Optional[int] = 12) -> Dict[str, Any]:
        """Tín chỉ đã đạt / cần có theo từng nhóm trong CTĐT, học phần nợ, học phần bị chặn và việc cần làm tiếp.

        Mọi con số lấy từ chương trình đào tạo trong ontology (khung của lớp sinh viên) và lịch sử học.
        `pending_limit`: số học phần chờ học tối đa liệt kê mỗi nhóm (mặc định 12 cho giao diện); None = liệt kê đầy đủ."""
        engine = recommendation_engine or self.recommendation_engine
        if engine is None:
            return {"available": False, "message": "Chưa nạp được chương trình đào tạo."}
        attempts = self._attempts(student)
        passed = self._passed_codes(student, attempts)
        failed_all = ({str(self._value(a, "course_code", "")).strip().upper() for a in attempts if self._is_failed(a)}
                      | {str(c).strip().upper() for c in (self._value(student, "failed_courses", []) or [])}) - passed
        course_data = getattr(engine, "course_data", {}) or {}
        # Mã phụ (vd. SOT348) bị gộp vào mã chính (INT6900) khi nạp ontology nhưng CTĐT vẫn có thể ghi mã phụ:
        # tra tên/tín chỉ theo mã chính và coi đạt một trong hai mã là đạt cả hai.
        from backend.app.services.recommendation.constants import EQUIVALENT_COURSES
        info = lambda code: course_data.get(code) or course_data.get(EQUIVALENT_COURSES.get(code, "")) or {}
        name = lambda code: str(info(code).get("name") or code)
        credit = lambda code: int(info(code).get("credit") or 0)
        for alias, canonical in EQUIVALENT_COURSES.items():
            if alias in passed or canonical in passed:
                passed |= {alias, canonical}
        failed_all -= passed
        current_semester = int(self._value(student, "current_semester", 1) or 1)

        program = None
        finder = getattr(engine, "program_curriculum_for", None)
        if finder:
            program = finder(self._value(student, "student_id", None), self._value(student, "academic_class", None))
        if program:
            student_obj = SimpleNamespace(**student) if isinstance(student, dict) else student
            program = engine.resolve_program_for_student(program, student_obj)
            return self._progress_from_program(student_obj, engine, program, passed, failed_all, name, credit, current_semester, pending_limit)
        return self._progress_from_catalog(student, engine, passed, failed_all, name, credit, current_semester, pending_limit)

    def _finish_progress(self, groups, electives, debts, blocking, overdue, name, required_codes_remaining=None, overdue_courses=()):
        steps = []
        for debt in debts:
            hit = next((b for b in blocking if b["code"] == debt["code"]), None)
            tail = f"; môn này đang chặn {len(hit['blocks'])} học phần phía sau" if hit else ""
            steps.append(f"Học lại {debt['code']} - {debt['name']} ({debt['credits']} tín chỉ){tail}.")
        if overdue:
            shown = ", ".join(f"{c} - {name(c)}" for c in overdue[:3]) + (f" và {len(overdue) - 3} môn khác" if len(overdue) > 3 else "")
            steps.append(f"Còn {len(overdue)} học phần bắt buộc của các kỳ trước chưa học: {shown}.")
        steps += [f"Cần thêm {e['missing']:g} {e['unit_label']} nhóm \"{e['label']}\"." for e in electives if e["missing"]]
        steps.append("Vào mục Lập kế hoạch học tập để hệ thống đề xuất học phần cho kỳ tới.")
        total_all = sum(g["total_credits"] for g in groups)
        earned_all = sum(g["earned_credits"] for g in groups)
        return {"available": True, "groups": groups, "electives": electives,
                "total": {"earned_credits": earned_all, "required_credits": total_all,
                          "percent": round(100 * earned_all / total_all) if total_all else 0},
                "debts": debts, "blocking": blocking, "overdue_count": len(overdue),
                # môn bắt buộc của các kỳ trước chưa học (không tính môn đã rớt): mã, tên, tín chỉ, kỳ xếp trong khung
                "overdue_courses": list(overdue_courses), "next_steps": steps}

    def _progress_from_program(self, student, engine, program, passed, failed_all, name, credit, current_semester, pending_limit=12):
        from backend.app.services.recommendation.constants import english_credited_levels, english_waived_levels
        from backend.app.services.training_office_service import TrainingOfficeService as TOS
        # Bậc tiếng Anh được miễn không còn là học phần chờ học/nợ/trễ; đã đạt bậc cao hơn thì được công nhận tín chỉ.
        waived = english_waived_levels(passed, failed_all)
        failed_all = failed_all - waived
        passed = passed | english_credited_levels(passed)
        entries = {c: e for c, e in program["courses"].items()
                   if e["block"] not in TOS.NON_CREDIT_BLOCKS and engine._program_spec_matches(e, student)}
        sections: Dict[str, Dict[str, Any]] = {}
        for code, e in entries.items():
            if e["kind"] == "required":
                sec = sections.setdefault(e["section"], {"block": e["block"], "spec": e.get("specialization_name"), "codes": []})
                sec["codes"].append(code)
        groups = []
        # Theo đánh số CTĐT (I.1 → I.3 → II.1 …), mục chung trước mục của chuyên ngành; sắp chuỗi sẽ để "II_1" lên trước "I_1".
        for sid, sec in sorted(sections.items(), key=lambda kv: (block_order(kv[1]["block"]), kv[1]["spec"] or "", kv[0])):
            codes = sec["codes"]
            total = sum(credit(c) for c in codes); earned = sum(credit(c) for c in codes if c in passed)
            pending = sorted((c for c in codes if c not in passed and c not in waived), key=lambda c: (entries[c]["semester"], c))
            label = f"{sec['block']} {TOS.BLOCK_NAMES.get(sec['block'], '')}".strip() + (f" – {sec['spec']}" if sec["spec"] else "")
            groups.append({"key": sid, "label": label, "earned_credits": earned, "total_credits": total,
                           "percent": round(100 * earned / total) if total else 0,
                           "completed_courses": sum(1 for c in codes if c in passed), "total_courses": len(codes),
                           "pending_courses": [{"code": c, "name": name(c), "credits": credit(c), "failed": c in failed_all} for c in pending[:pending_limit]]})
        electives = []
        satisfied_groups = set()
        for gid, group in program["groups"].items():
            spec_entry = {"specialization": group.get("specialization"), "specialization_name": group.get("specialization_name")}
            if not engine._program_spec_matches(spec_entry, student): continue
            done = sum(engine._group_weight(group, c) for c in group["courses"] & passed)
            required = float(group["required"])
            if done >= required: satisfied_groups.add(gid)
            electives.append({"key": gid, "label": group["name"], "required": required, "passed": min(done, required),
                              "missing": max(0.0, required - done),
                              "unit_label": "học phần" if group["unit"] == "courses" else "tín chỉ"})
        debts = []
        for code in sorted(failed_all):
            e = entries.get(code)
            if e is None: continue
            if e["kind"] == "elective" and e.get("group") in satisfied_groups: continue  # đã có môn khác thay thế
            debts.append({"code": code, "name": name(code), "credits": credit(code), "elective": e["kind"] == "elective"})
        remaining = {c for c, e in entries.items() if e["kind"] == "required" and c not in passed and c not in waived}
        blocking = []
        for debt in debts:
            blocked = sorted(r for r in remaining if debt["code"] in (engine._effective_prereqs(r, program) or []))
            if blocked:
                blocking.append({"code": debt["code"], "name": debt["name"], "blocks": [{"code": b, "name": name(b)} for b in blocked]})
        overdue = sorted((c for c in remaining if c not in failed_all and entries[c]["semester"] < current_semester),
                         key=lambda c: (entries[c]["semester"], c))
        overdue_courses = [{"code": c, "name": name(c), "credits": credit(c), "semester": int(entries[c]["semester"])} for c in overdue]
        return {**self._finish_progress(groups, electives, debts, blocking, overdue, name, overdue_courses=overdue_courses),
                "source": "program"}

    def _progress_from_catalog(self, student, engine, passed, failed_all, name, credit, current_semester, pending_limit=12):
        """CTĐT cũ chưa có khung riêng: suy từ cờ loại học phần trong danh mục chung."""
        curriculum = self._curriculum(engine, student)
        courses = curriculum["courses"]
        if not courses:
            return {"available": False, "message": "Chưa xác định được học phần bắt buộc của chương trình này."}
        specialization = self._value(student, "specialization", "")
        course_data = getattr(engine, "course_data", {}) or {}
        groups = []
        for key, label in self.GROUP_LABELS:
            codes = [c for c, info in courses.items() if self._group_of(info) == key]
            if not codes: continue
            total = sum(credit(c) for c in codes); earned = sum(credit(c) for c in codes if c in passed)
            pending = sorted((c for c in codes if c not in passed), key=lambda c: (courses[c].get("recommended_sem") or 99, c))
            groups.append({"key": key, "label": label, "earned_credits": earned, "total_credits": total,
                           "percent": round(100 * earned / total) if total else 0,
                           "completed_courses": len(codes) - len(pending), "total_courses": len(codes),
                           "pending_courses": [{"code": c, "name": name(c), "credits": credit(c), "failed": c in failed_all} for c in pending[:pending_limit]]})
        quotas = getattr(engine, "elective_quotas", {}) or {}
        passed_by_group: Dict[str, Set[str]] = defaultdict(set)
        for code in passed:
            info = course_data.get(code) or {}
            group = self._elective_group(info, specialization) if isinstance(info, Mapping) else ""
            if group: passed_by_group[group].add(code)
        electives = [{"key": g, "label": self.ELECTIVE_LABELS.get(g, g), "required": int(n),
                      "passed": min(len(passed_by_group.get(g, ())), int(n)),
                      "missing": max(0, int(n) - len(passed_by_group.get(g, ()))), "unit_label": "học phần"}
                     for g, n in quotas.items() if int(n or 0) > 0]
        unresolved = self._resolved_elective_failures(failed_all, passed, engine, specialization)
        debts = [{"code": c, "name": name(c), "credits": credit(c), "elective": c not in courses}
                 for c in sorted((failed_all & set(courses)) | unresolved)]
        remaining = set(courses) - passed
        blocking = []
        for debt in debts:
            blocked = sorted(r for r in remaining if debt["code"] in (courses[r].get("prereqs") or []))
            if blocked:
                blocking.append({"code": debt["code"], "name": debt["name"], "blocks": [{"code": b, "name": name(b)} for b in blocked]})
        overdue = sorted((c for c in remaining if c not in failed_all and 0 < int(courses[c].get("recommended_sem") or 0) < current_semester),
                         key=lambda c: (courses[c].get("recommended_sem"), c))
        overdue_courses = [{"code": c, "name": name(c), "credits": credit(c), "semester": int(courses[c].get("recommended_sem"))}
                           for c in overdue]
        return {**self._finish_progress(groups, electives, debts, blocking, overdue, name, overdue_courses=overdue_courses),
                "source": "catalog"}
