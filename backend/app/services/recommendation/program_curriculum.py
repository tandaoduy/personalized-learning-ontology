"""Khung CTĐT riêng (do Phòng Đào tạo nhập) mà sinh viên đang theo học.

Khung gồm các phần của khối kiến thức (I.1…II.3; II.2 có phần chung của ngành và phần riêng
từng chuyên ngành). Mỗi phần có học phần bắt buộc và có thể có nhóm tự chọn "tích lũy đủ X"
(X theo tín chỉ, hoặc theo số học phần như GDTC), học rải qua nhiều học kỳ.
Bắt buộc/tự chọn và học kỳ khuyến nghị là thuộc tính của cặp (CTĐT, học phần), đọc từ ontology.
Tiên quyết/song hành cũng có thể được ghi đè cho riêng CTĐT (nút ProgramCourse): học phần X có thể cần
tiên quyết ở CTĐT A nhưng không cần ở CTĐT B. Học phần không có ghi đè dùng quan hệ chung trong danh mục.
Sinh viên thuộc CTĐT chưa có khung riêng giữ nguyên hành vi cũ (trả về None).
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set

from rdflib import RDF, URIRef

from .constants import BASE_URI, ENGLISH_LEVEL_CHAINS, EQUIVALENT_COURSES, english_start_index, is_excluded_from_accumulation


def _p(local: str) -> URIRef:
    return URIRef(BASE_URI + local)


class ProgramCurriculumMixin:
    """Internal extraction boundary, not an independent Agent capability."""

    def program_node_for(self, student_id: Optional[str], academic_class: Optional[str] = None):
        """CTĐT (URI) mà sinh viên đang theo: theo lớp hành chính hiện tại, sau đó theo hồ sơ trong ontology."""
        graph = getattr(self, "graph", None)
        if graph is None:
            return None
        follows = _p("followsTrainingProgram")
        program = None
        # CTĐT của lớp hành chính hiện tại là nguồn chính: sinh viên chuyển lớp không giữ CTĐT cũ.
        if academic_class and str(academic_class).strip():
            cls = _p("Class_" + re.sub(r"[^A-Za-z0-9]", "_", str(academic_class).strip()))
            program = graph.value(cls, follows)
        sid = str(student_id or "").strip()
        if sid and program is None:
            node = _p("SV_" + sid)
            program = graph.value(node, follows)
            if program is None:
                cls = graph.value(node, _p("belongsToAcademicClass"))
                if cls is not None:
                    program = graph.value(cls, follows)
        if program is None and academic_class and str(academic_class).strip():
            cls = _p("Class_" + re.sub(r"[^A-Za-z0-9]", "_", str(academic_class).strip()))
            program = graph.value(cls, follows)
        return program

    def program_curriculum_for(self, student_id: Optional[str], academic_class: Optional[str] = None) -> Optional[Dict[str, Any]]:
        graph = getattr(self, "graph", None)
        program = self.program_node_for(student_id, academic_class)
        if program is None:
            return None
        cache = self.__dict__.setdefault("_program_curriculum_cache", {})
        if program not in cache:
            cache[program] = self._load_program_curriculum(graph, program)
        return cache[program]

    def curriculum_framework_kind(self, student_id: Optional[str], academic_class: Optional[str] = None) -> Optional[str]:
        """Loại khung CTĐT của chính CTĐT sinh viên theo học:
        "program" – khung nhập theo phần kiến thức (Phòng Đào tạo); "legacy" – khung lưu kiểu cũ của chính CTĐT đó
        (Curriculum có Semester1..n, nhãn ngành/chuyên ngành trên học phần, vd. IT_TrainingProgram);
        None – sinh viên không có CTĐT hoặc CTĐT chưa có học phần nào. Không dùng khung của CTĐT khác thay thế."""
        if self.program_curriculum_for(student_id, academic_class):
            return "program"
        graph = getattr(self, "graph", None)
        program = self.program_node_for(student_id, academic_class)
        if graph is None or program is None:
            return None
        for curriculum in graph.objects(program, _p("hasCurriculum")):
            for semester in graph.objects(curriculum, _p("hasSemester")):
                if (semester, RDF.type, _p("ProgramSemester")) not in graph and \
                        next(graph.objects(semester, _p("hasCourse")), None) is not None:
                    return "legacy"
        return None

    def _program_for_profile(self, student) -> Optional[Dict[str, Any]]:
        if student is None:
            return None
        return self.resolve_program_for_student(
            self.program_curriculum_for(getattr(student, "student_id", None), getattr(student, "academic_class", None)), student)

    def resolve_program_for_student(self, program: Optional[Dict[str, Any]], student) -> Optional[Dict[str, Any]]:
        """Khung CTĐT áp dụng cho một sinh viên: học phần có nhiều mục theo chuyên ngành chỉ giữ mục ứng với
        chuyên ngành sinh viên đã chọn (ưu tiên mục đúng chuyên ngành, sau đó mục chung)."""
        if not program or not any(e.get("variants") for e in program["courses"].values()):
            return program
        chosen = str(getattr(student, "specialization", "") or "").strip()
        cache = program.setdefault("_resolved", {})
        if chosen not in cache:
            courses = {}
            for code, entry in program["courses"].items():
                variants = entry.get("variants")
                if not variants:
                    courses[code] = entry
                    continue
                pick = (next((v for v in variants if v.get("specialization") and self._program_spec_matches(v, student)), None)
                        or next((v for v in variants if not v.get("specialization")), None) or variants[0])
                courses[code] = pick
            cache[chosen] = {**program, "courses": courses}
        return cache[chosen]

    @staticmethod
    def _load_program_curriculum(graph, program) -> Optional[Dict[str, Any]]:
        code = str(graph.value(program, _p("programCode")) or program).split("#")[-1]
        curriculum = _p("Curriculum_" + code)
        if (program, _p("hasCurriculum"), curriculum) not in graph:
            return None  # CTĐT cũ dùng khung chung

        def course_code(node) -> str:
            return str(graph.value(node, _p("courseCode")) or "").strip().upper()

        semester_of: Dict[str, int] = {}
        for sem in graph.objects(curriculum, _p("hasSemester")):
            if (sem, RDF.type, _p("ProgramSemester")) not in graph:
                continue
            number = int(graph.value(sem, _p("semesterNumber")) or 0)
            for node in graph.objects(sem, _p("hasCourse")):
                semester_of[course_code(node)] = number

        groups: Dict[str, Dict[str, Any]] = {}
        # Một học phần có thể có nhiều mục (khối II.2: mỗi chuyên ngành một mục, bắt buộc ở CN này, tự chọn ở CN khác).
        entries: Dict[str, List[Dict[str, Any]]] = {}
        for snode in sorted(graph.objects(program, _p("hasCurriculumSection")), key=str):
            block = str(graph.value(snode, _p("knowledgeBlock")) or "")
            spec_node = graph.value(snode, _p("forSpecialization"))
            spec_id = str(spec_node).split("#")[-1] if spec_node is not None else None
            spec_name = str(graph.value(spec_node, _p("specializationName")) or spec_id) if spec_node is not None else None
            section_id = block.replace(".", "_") + (f"_{spec_id}" if spec_id else "")
            x = graph.value(snode, _p("electiveRequirement"))
            electives = {course_code(c) for c in graph.objects(snode, _p("hasElectiveCourse"))} - {""}
            if x is not None and electives:
                label = f"{block} {graph.value(snode, _p('knowledgeBlockName')) or ''}".strip()
                groups[section_id] = {
                    "group_id": section_id,
                    "block": block,
                    "name": label + (f" – CN {spec_name}" if spec_name else ""),
                    "required": float(x),
                    "unit": str(graph.value(snode, _p("electiveRequirementUnit")) or "credits"),
                    "start_semester": int(graph.value(snode, _p("startSemester")) or 1),
                    "courses": electives,
                    "specialization": spec_id,
                    "specialization_name": spec_name,
                }
            for predicate, kind in (("hasRequiredCourse", "required"), ("hasElectiveCourse", "elective")):
                for node in graph.objects(snode, _p(predicate)):
                    c = course_code(node)
                    if not c:
                        continue
                    entries.setdefault(c, []).append({
                        "kind": kind, "semester": semester_of.get(c, 1), "placed": c in semester_of, "block": block,
                        "section": section_id, "specialization": spec_id, "specialization_name": spec_name,
                        "group": section_id if kind == "elective" and section_id in groups else None})
        if not entries:
            return None  # khung chưa nhập môn nào: không loại mọi học phần, giữ hành vi cũ
        for rule in graph.objects(program, _p("hasProgramCourse")):
            course = graph.value(rule, _p("ofCourse"))
            variants = entries.get(course_code(course)) if course is not None else None
            if not variants:
                continue
            for relation, predicate, key in (("prerequisiteMode", "programPrerequisite", "prereqs"),
                                             ("corequisiteMode", "programCorequisite", "coreqs")):
                if graph.value(rule, _p(relation)) is not None:  # none -> [], custom -> danh sách riêng
                    value = sorted({EQUIVALENT_COURSES.get(c, c) for c in
                                    (course_code(n) for n in graph.objects(rule, _p(predicate))) if c})
                    for entry in variants:  # luật của học phần dùng chung cho mọi chuyên ngành
                        entry[key] = value
        courses: Dict[str, Dict[str, Any]] = {}
        for c, variants in entries.items():
            courses[c] = variants[0] if len(variants) == 1 else {**variants[0], "variants": variants}
        return {"program_id": code, "courses": courses, "groups": groups}

    def _effective_prereqs(self, code: str, program: Optional[Dict[str, Any]] = None) -> list:
        """Tiên quyết áp dụng cho sinh viên của `program`: ghi đè của CTĐT nếu có, ngược lại theo danh mục nhưng
        bỏ những học phần không thuộc CTĐT (xem out_of_program_prereqs)."""
        entry = program["courses"].get(code) if program else None
        if entry is not None and entry.get("prereqs") is not None:
            return entry["prereqs"]
        outside = self.out_of_program_prereqs(code, program)
        return [p for p in self.course_data.get(code, {}).get("prereqs", []) if p not in outside]

    def out_of_program_prereqs(self, code: str, program: Optional[Dict[str, Any]] = None) -> frozenset:
        """Tiên quyết khai báo chung trong danh mục nhưng không thuộc CTĐT: không áp dụng cho sinh viên CTĐT đó
        (quyết định của chủ dự án, 2026-12-19). Ngoại lệ là chuỗi bậc tiếng Anh: bậc thấp vẫn là học phần điều kiện.
        Tiên quyết do chính CTĐT khai báo riêng luôn được giữ."""
        if not program or (program["courses"].get(code) or {}).get("prereqs") is not None:
            return frozenset()
        english = next((set(chain) for chain in ENGLISH_LEVEL_CHAINS if code in chain), set())
        return frozenset(p for p in self.course_data.get(code, {}).get("prereqs", [])
                         if p not in program["courses"] and p not in english)

    def program_credit_summary(self, student) -> Optional[Dict[str, Any]]:
        """Tổng tín chỉ CTĐT của sinh viên, cùng cách tính với totalCredits trong ontology: phần chung + phần chuyên
        ngành đã chọn (chưa chọn: chuyên ngành có tổng lớn nhất); khối I.4 (chứng chỉ riêng) không cộng vào tổng.

        `non_accumulated` là các học phần bắt buộc nằm trong tổng nhưng không tính tích lũy (vd. Nhập môn ngành).
        Trả về None khi sinh viên chưa có khung CTĐT."""
        program = self.program_curriculum_for(getattr(student, "student_id", None), getattr(student, "academic_class", None))
        if not program:
            return None
        from backend.app.services.training_office_service import TrainingOfficeService
        skipped = TrainingOfficeService.NON_CREDIT_BLOCKS
        info = lambda code: self.course_data.get(code) or self.course_data.get(EQUIVALENT_COURSES.get(code, "")) or {}
        totals: Dict[Any, float] = {None: 0.0}
        matches: Dict[Any, bool] = {}
        non_accumulated: Dict[Any, Dict[str, float]] = {}

        def add(part, credits):
            spec = part.get("specialization")
            totals[spec] = totals.get(spec, 0.0) + credits
            if spec is not None:
                matches[spec] = self._program_spec_matches(part, student)

        for code, entry in program["courses"].items():
            for variant in entry.get("variants") or [entry]:
                if variant["kind"] != "required" or variant["block"] in skipped:
                    continue
                course = info(code)
                credits = float(course.get("credit") or 0)
                add(variant, credits)
                if is_excluded_from_accumulation(code, course.get("is_physical_education_course"),
                                                 course.get("excluded_from_accumulation")):
                    non_accumulated.setdefault(variant.get("specialization"), {})[code] = credits
        for group in program["groups"].values():
            if group["unit"] == "credits" and group["block"] not in skipped:
                add(group, group["required"])
        specs = [s for s in totals if s is not None]
        chosen = next((s for s in specs if matches[s]), None) or max(specs, key=lambda s: totals[s], default=None)
        return {"program_id": program["program_id"],
                "total": totals[None] + (totals[chosen] if chosen is not None else 0.0),
                "non_accumulated": {**non_accumulated.get(None, {}), **(non_accumulated.get(chosen, {}) if chosen else {})}}

    def english_bridge_courses(self, program: Optional[Dict[str, Any]], passed, failed=()) -> Dict[str, str]:
        """Bậc tiếng Anh ngoài CTĐT cần học bổ sung kế tiếp: {mã bậc cần học: mã học phần CTĐT đang bị chặn}.

        Với mỗi chuỗi, đi ngược tiên quyết từ bậc thấp nhất chưa đạt của CTĐT xuống bậc thấp nhất còn thiếu.
        Các bậc trước bậc cần học tiếp được miễn, xem english_waived_levels."""
        bridges: Dict[str, str] = {}
        if not program:
            return bridges
        for chain in ENGLISH_LEVEL_CHAINS:
            start = english_start_index(chain, passed, failed)
            target = next((i for i, c in enumerate(chain) if i >= start and c in program["courses"]), None)
            if target is None:
                continue
            need = target
            while need > start and chain[need - 1] in self._effective_prereqs(chain[need], program):
                need -= 1
            if need != target and chain[need] in self.course_data:
                bridges[chain[need]] = chain[target]
        return bridges

    def with_english_bridge(self, program: Optional[Dict[str, Any]], passed, failed=()):
        """(khung CTĐT kèm bậc tiếng Anh học bổ sung, bridges). Không sửa khung gốc, nên tổng tín chỉ CTĐT,
        tiến độ và trang xem CTĐT không tính học phần bổ sung. Học kỳ khuyến nghị lấy theo học phần bị chặn."""
        bridges = self.english_bridge_courses(program, passed, failed)
        if not bridges:
            return program, bridges
        extra = {code: {"kind": "required", "semester": self._program_entry_semester(program, program["courses"][target]),
                        "placed": False, "block": None, "section": None, "specialization": None,
                        "specialization_name": None, "group": None, "bridge_for": target}
                 for code, target in bridges.items()}
        return {**program, "courses": {**program["courses"], **extra}}, bridges

    def _effective_coreqs(self, code: str, program: Optional[Dict[str, Any]] = None) -> list:
        entry = program["courses"].get(code) if program else None
        if entry is not None and entry.get("coreqs") is not None:
            return entry["coreqs"]
        return self.course_data.get(code, {}).get("corequisites", [])

    def _program_spec_matches(self, entry: Dict[str, Any], student) -> bool:
        """Phần chung (không gắn chuyên ngành) luôn áp dụng; phần chuyên ngành chỉ áp dụng cho
        sinh viên đã chọn đúng chuyên ngành đó."""
        if not entry.get("specialization"):
            return True
        chosen = str(getattr(student, "specialization", "") or "").strip()
        if not chosen:
            return False
        normalize = getattr(self, "_normalize_text", lambda v: str(v).casefold())
        return normalize(chosen) in {normalize(entry["specialization"]), normalize(entry.get("specialization_name") or "")}

    def _group_weight(self, group: Dict[str, Any], code: str) -> float:
        return 1.0 if group["unit"] == "courses" else float(self.course_data.get(code, {}).get("credit", 0) or 0)

    def _program_group_remaining(self, program: Optional[Dict[str, Any]], passed_courses: Set[str]) -> Dict[str, float]:
        """Phần X còn phải tích lũy của từng nhóm tự chọn (tín chỉ hoặc số học phần)."""
        if not program:
            return {}
        remaining = {}
        for gid, group in program["groups"].items():
            done = sum(self._group_weight(group, c) for c in group["courses"] & set(passed_courses))
            remaining[gid] = max(0.0, group["required"] - done)
        return remaining

    def _all_program_curricula(self):
        """Mọi khung CTĐT nhập theo phần kiến thức trong ontology (dùng khi xét học lại)."""
        graph = getattr(self, "graph", None)
        if graph is None:
            return []
        cache = self.__dict__.setdefault("_program_curriculum_cache", {})
        result = []
        for program in sorted(set(graph.subjects(_p("hasCurriculumSection"), None))):
            if program not in cache:
                cache[program] = self._load_program_curriculum(graph, program)
            if cache[program]:
                result.append(cache[program])
        return result

    def course_offering_types(self, code: str, program: Optional[Dict[str, Any]], is_retake: bool = False):
        """Loại học kỳ (1 = lẻ, 2 = chẵn) học phần được mở cho sinh viên, kèm nguồn căn cứ.

        Học phần bình thường: chỉ theo khung CTĐT của chính sinh viên (khung nhập theo phần kiến thức: vị trí học
        kỳ trong khung; học phần nhóm tự chọn/chưa xếp kỳ: kỳ mở của chính học phần, không khai báo thì mọi kỳ;
        khung kiểu cũ của CTĐT: openSemesterType).
        Học phần đang rớt (học lại): xét thêm kỳ mở của học phần trong ontology (openSemesterType), học kỳ
        khuyến nghị kiểu cũ (recommendedInSemester) và vị trí học kỳ trong khung các CTĐT khác."""
        info = self.course_data.get(code, {})
        types, sources = set(), []
        parity = lambda n: 1 if int(n) % 2 else 2

        def add(new_types, source):
            types.update(new_types)
            sources.append(source)

        def add_program_entry(prog, entry):
            if entry.get("group") or not entry.get("placed", True):
                # Khung không xếp học phần tự chọn vào một kỳ: theo kỳ mở của chính học phần nếu ontology khai báo.
                declared = info.get("openSemesterType", 3) if info.get("open_semester_declared", True) else 3
                add({1, 2} if declared in (3, 12) else {int(declared)},
                    f"program:{prog['program_id']}:elective_or_unplaced;course_openSemesterType:{declared}")
            elif entry.get("semester"):
                add({parity(entry["semester"])}, f"program:{prog['program_id']}:semester:{int(entry['semester'])}")

        def add_declared():
            if info.get("open_semester_declared", True):
                declared = info.get("openSemesterType", 3)
                add({1, 2} if declared in (3, 12) else {int(declared)}, f"ontology:openSemesterType:{declared}")

        if program:
            entry = program["courses"].get(code)
            if entry is not None:
                add_program_entry(program, entry)
        else:
            add_declared()
        if is_retake:
            add_declared()
            try:
                recommended = int(info.get("recommended_sem"))
            except (TypeError, ValueError):
                recommended = 0
            if 1 <= recommended <= 12:
                add({parity(recommended)}, f"ontology:recommendedInSemester:{recommended}")
            own = (program or {}).get("program_id")
            for other in self._all_program_curricula():
                entry = other["courses"].get(code)
                if entry is not None and other["program_id"] != own:
                    add_program_entry(other, entry)
        return frozenset(types), tuple(dict.fromkeys(sources))

    def _effective_open_semester_type(self, code: str, program: Optional[Dict[str, Any]], is_retake: bool = False) -> Optional[int]:
        """Dạng openSemesterType (1, 2, 3 = mọi kỳ, None = không mở) của course_offering_types."""
        types, _ = self.course_offering_types(code, program, is_retake)
        if types >= {1, 2}:
            return 3
        return next(iter(types)) if types else None

    @staticmethod
    def _program_entry_semester(program: Dict[str, Any], entry: Dict[str, Any]) -> int:
        """Học kỳ khuyến nghị của học phần theo CTĐT. Học phần tự chọn cũng theo học kỳ ghi cho chính nó (vd. ACC352
        ở HK4 dù nhóm bắt đầu từ HK3); chỉ khi chưa được xếp học kỳ mới lấy học kỳ sớm nhất của nhóm."""
        if not entry.get("placed", True) and entry.get("group") in program["groups"]:
            return program["groups"][entry["group"]]["start_semester"]
        return entry["semester"]
