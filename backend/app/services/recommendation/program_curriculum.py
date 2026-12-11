"""Khung CTĐT riêng (do Phòng Đào tạo nhập) mà sinh viên đang theo học.

Khung gồm các phần của khối kiến thức (I.1…II.3; II.2 có phần chung của ngành và phần riêng
từng chuyên ngành). Mỗi phần có học phần bắt buộc và có thể có nhóm tự chọn "tích lũy đủ X"
(X theo tín chỉ, hoặc theo số học phần như GDTC), học rải qua nhiều học kỳ.
Bắt buộc/tự chọn và học kỳ khuyến nghị là thuộc tính của cặp (CTĐT, học phần), đọc từ ontology.
Tiên quyết/song hành cũng có thể được ghi đè cho riêng CTĐT (nút ProgramCourse): môn X có thể cần
tiên quyết ở CTĐT A nhưng không cần ở CTĐT B. Môn không có ghi đè dùng quan hệ chung trong danh mục.
Sinh viên thuộc CTĐT chưa có khung riêng giữ nguyên hành vi cũ (trả về None).
"""
from __future__ import annotations

import re
from typing import Any, Dict, Optional, Set

from rdflib import RDF, URIRef

from .constants import BASE_URI, EQUIVALENT_COURSES


def _p(local: str) -> URIRef:
    return URIRef(BASE_URI + local)


class ProgramCurriculumMixin:
    """Internal extraction boundary, not an independent Agent capability."""

    def program_curriculum_for(self, student_id: Optional[str], academic_class: Optional[str] = None) -> Optional[Dict[str, Any]]:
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
        if program is None:
            return None
        cache = self.__dict__.setdefault("_program_curriculum_cache", {})
        if program not in cache:
            cache[program] = self._load_program_curriculum(graph, program)
        return cache[program]

    def _program_for_profile(self, student) -> Optional[Dict[str, Any]]:
        if student is None:
            return None
        return self.program_curriculum_for(getattr(student, "student_id", None), getattr(student, "academic_class", None))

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
        courses: Dict[str, Dict[str, Any]] = {}
        for snode in graph.objects(program, _p("hasCurriculumSection")):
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
                    courses[c] = {"kind": kind, "semester": semester_of.get(c, 1), "block": block,
                                  "section": section_id, "specialization": spec_id,
                                  "specialization_name": spec_name,
                                  "group": section_id if kind == "elective" and section_id in groups else None}
        if not courses:
            return None  # khung chưa nhập môn nào: không loại mọi học phần, giữ hành vi cũ
        for rule in graph.objects(program, _p("hasProgramCourse")):
            course = graph.value(rule, _p("ofCourse"))
            entry = courses.get(course_code(course)) if course is not None else None
            if entry is None:
                continue
            for relation, predicate, key in (("prerequisiteMode", "programPrerequisite", "prereqs"),
                                             ("corequisiteMode", "programCorequisite", "coreqs")):
                if graph.value(rule, _p(relation)) is not None:  # none -> [], custom -> danh sách riêng
                    entry[key] = sorted({EQUIVALENT_COURSES.get(c, c) for c in
                                         (course_code(n) for n in graph.objects(rule, _p(predicate))) if c})
        return {"program_id": code, "courses": courses, "groups": groups}

    def _effective_prereqs(self, code: str, program: Optional[Dict[str, Any]] = None) -> list:
        """Tiên quyết áp dụng cho sinh viên của `program`: ghi đè của CTĐT nếu có, ngược lại theo danh mục."""
        entry = program["courses"].get(code) if program else None
        if entry is not None and entry.get("prereqs") is not None:
            return entry["prereqs"]
        return self.course_data.get(code, {}).get("prereqs", [])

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

    @staticmethod
    def _program_entry_semester(program: Dict[str, Any], entry: Dict[str, Any]) -> int:
        """Môn trong nhóm tự chọn được xét từ học kỳ sớm nhất của nhóm, không bị khóa vào một kỳ."""
        if entry.get("group") and entry["group"] in program["groups"]:
            return program["groups"][entry["group"]]["start_semester"]
        return entry["semester"]
