"""Bộ đọc ontology ĐỘC LẬP dùng để tính đáp án vàng của bộ câu hỏi.

Cố ý KHÔNG import backend.app.qa hay RecommendationEngine: đáp án vàng phải do một cài đặt khác tính ra, nếu không
việc chấm điểm chỉ là hệ thống tự so với chính nó. Chỉ đọc thẳng đồ thị RDF bằng rdflib theo cấu trúc ontology:
CTĐT -> mục khung (hasCurriculumSection) -> học phần bắt buộc/tự chọn; CTĐT -> Curriculum_<mã> -> học kỳ khuyến nghị.
Mọi CTĐT, lớp, chuyên ngành, học phần đều được duyệt từ ontology, không có danh sách viết cứng.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path

from rdflib import Graph, Namespace, RDF, URIRef

BASE = Namespace("http://www.semanticweb.org/henrydao/ontologies/2025/7/TrainingProgramOntology#")


def fold(text: str) -> str:
    """Bỏ dấu, hạ chữ thường: dùng để phát hiện tên học phần trùng nhau."""
    text = unicodedata.normalize("NFD", (text or "").lower().replace("đ", "d"))
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text)).strip()


@dataclass
class Section:
    block: str
    spec_id: str | None
    required: list[str]
    elective: list[str]
    elective_requirement: float | None
    unit: str
    section_id: str
    counts_toward_total: bool = True       # khối không tính vào điều kiện tốt nghiệp (vd. I.4 chứng chỉ riêng) có cờ false trong ontology


@dataclass
class Program:
    node: URIRef
    pid: str
    classes: list[str]
    specs: dict[str, str]                       # spec_id -> tên chuyên ngành
    sections: list[Section]
    semester_of: dict[str, int]                 # học phần -> học kỳ khuyến nghị trong khung
    overrides: set[str]                         # học phần có luật tiên quyết/song hành riêng của CTĐT

    def entries(self, spec_id: str | None) -> dict[str, dict]:
        """{mã: {kind, section, group, semester}} áp dụng cho một chuyên ngành (mục riêng của chuyên ngành thắng mục chung)."""
        picked: dict[str, tuple[int, dict]] = {}
        for section in self.sections:
            if section.spec_id not in (None, spec_id):
                continue
            rank = 2 if section.spec_id else 1
            for kind, codes in (("required", section.required), ("elective", section.elective)):
                for code in codes:
                    entry = {"kind": kind, "section": section.section_id, "block": section.block,
                             "group": section.section_id if kind == "elective" and section.elective_requirement is not None else None,
                             "semester": self.semester_of.get(code), "requirement": section.elective_requirement, "unit": section.unit, "counts": section.counts_toward_total}
                    if code not in picked or rank > picked[code][0]:
                        picked[code] = (rank, entry)
        return {code: entry for code, (_, entry) in picked.items()}


class Reference:
    def __init__(self, ontology_path: str | Path):
        self.path = Path(ontology_path)
        self.file_sha256 = sha256(self.path.read_bytes()).hexdigest()
        graph = self.graph = Graph().parse(self.path, format="xml")
        self.courses: dict[str, dict] = {}
        self.node_of: dict[str, URIRef] = {}
        for node in graph.subjects(BASE.courseCode, None):
            code = str(graph.value(node, BASE.courseCode)).strip().upper()
            self.node_of[code] = node
        code_of = lambda n: str(graph.value(n, BASE.courseCode) or "").strip().upper()
        for code, node in self.node_of.items():
            outcomes = sorted(((int(graph.value(o, BASE.cloOrder) or 0), str(graph.value(o, BASE.cloText) or ""))
                               for o in graph.objects(node, BASE.hasLearningOutcome)))
            self.courses[code] = {
                "code": code, "name": str(graph.value(node, BASE.courseName) or ""),
                "credits": float(graph.value(node, BASE.credit) or 0),
                "prereqs": sorted({code_of(n) for n in graph.objects(node, BASE.hasPrerequisiteCourse)} - {""}),
                "coreqs": sorted({code_of(n) for n in graph.objects(node, BASE.corequisiteWith)} - {""}),
                "description": str(graph.value(node, BASE.courseDescription) or ""),
                "outcomes": [text for _, text in outcomes],
                "archived": str(graph.value(node, BASE.isArchived) or "false").lower() == "true"}
        self.programs = self._programs()

    def _programs(self) -> dict[str, Program]:
        g, out = self.graph, {}
        code_of = lambda n: str(g.value(n, BASE.courseCode) or "").strip().upper()
        for node in sorted(g.subjects(RDF.type, BASE.TrainingProgram)):
            pid = str(g.value(node, BASE.programCode) or str(node).split("#")[-1])
            sections, specs = [], {}
            for snode in sorted(g.objects(node, BASE.hasCurriculumSection), key=str):
                spec_node = g.value(snode, BASE.forSpecialization)
                spec_id = str(spec_node).split("#")[-1] if spec_node is not None else None
                if spec_node is not None:
                    specs[spec_id] = str(g.value(spec_node, BASE.specializationName) or spec_id)
                requirement = g.value(snode, BASE.electiveRequirement)
                block = str(g.value(snode, BASE.knowledgeBlock) or "")
                sections.append(Section(
                    block=block, spec_id=spec_id,
                    required=sorted({code_of(c) for c in g.objects(snode, BASE.hasRequiredCourse)} - {""}),
                    elective=sorted({code_of(c) for c in g.objects(snode, BASE.hasElectiveCourse)} - {""}),
                    elective_requirement=float(requirement) if requirement is not None else None,
                    unit=str(g.value(snode, BASE.electiveRequirementUnit) or "credits"),
                    section_id=block.replace(".", "_") + (f"_{spec_id}" if spec_id else ""),
                    counts_toward_total=str(g.value(snode, BASE.countsTowardTotal)).lower() != "false"))
            if not sections:
                continue                                    # CTĐT chưa có khung: không có căn cứ để hỏi đáp theo CTĐT
            semester_of = {}
            curriculum = BASE["Curriculum_" + pid]
            for sem in g.objects(curriculum, BASE.hasSemester):
                if (sem, RDF.type, BASE.ProgramSemester) not in g:
                    continue
                number = int(g.value(sem, BASE.semesterNumber) or 0)
                for c in g.objects(sem, BASE.hasCourse):
                    semester_of[code_of(c)] = number
            overrides = set()
            for rule in g.objects(node, BASE.hasProgramCourse):
                if g.value(rule, BASE.prerequisiteMode) is not None or g.value(rule, BASE.corequisiteMode) is not None:
                    overrides.add(code_of(g.value(rule, BASE.ofCourse)))
            classes = sorted(str(c).split("#")[-1][len("Class_"):] for c in g.subjects(BASE.followsTrainingProgram, node)
                             if str(c).split("#")[-1].startswith("Class_"))
            out[pid] = Program(node, pid, classes, specs, sections, semester_of, overrides - {""})
        return out

    # ----- tên trùng / mã không tồn tại -----
    def duplicate_names(self) -> dict[str, list[str]]:
        names: dict[str, list[str]] = {}
        for code, row in self.courses.items():
            if not row["archived"]:
                names.setdefault(fold(row["name"]), []).append(code)
        return {name: sorted(codes) for name, codes in names.items() if len(codes) > 1 and name}

    def unique_name(self, code: str) -> bool:
        return not any(code in codes for codes in self.duplicate_names().values())

    # ----- đáp án vàng -----
    def passed_on_track(self, program: Program, spec_id: str | None, semester: int) -> list[str]:
        """Sinh viên đúng tiến độ: đã học xong học kỳ `semester` (current_semester), tức đã đạt mọi học phần bắt buộc xếp từ kỳ đó trở về
        trước; kỳ cần lập kế hoạch là `semester + 1`."""
        entries = program.entries(spec_id)
        return sorted(c for c, e in entries.items() if e["kind"] == "required" and e["semester"] and e["semester"] <= semester)

    @staticmethod
    def recommended(entry: dict) -> int:
        """Học kỳ khuyến nghị; môn tự chọn chưa xếp kỳ coi là mở từ kỳ 1 (cùng quy ước của khung CTĐT)."""
        return entry["semester"] or 1

    def offered(self, program: Program, spec_id, code: str, next_semester: int) -> bool:
        """Môn có mở ở kỳ `next_semester` (lẻ/chẵn): môn xếp kỳ cố định theo chẵn/lẻ của kỳ khuyến nghị; môn tự chọn hoặc chưa xếp kỳ
        theo openSemesterType của chính môn (1 = kỳ lẻ, 2 = kỳ chẵn, 3 hoặc 12 hoặc không khai báo = mọi kỳ)."""
        entry = program.entries(spec_id)[code]
        wanted = 1 if next_semester % 2 else 2
        if entry["semester"] and entry["group"] is None:
            return (1 if entry["semester"] % 2 else 2) == wanted
        declared = self.graph.value(self.node_of[code], BASE.openSemesterType)
        declared = int(declared) if declared is not None else 3
        return declared in (3, 12) or declared == wanted

    def offered_retake(self, program: Program, spec_id, code: str, next_semester: int) -> bool:
        """Môn đang nợ (học lại) mở ở kỳ `next_semester` nếu một trong các căn cứ sau cho đúng chẵn/lẻ: khung CTĐT của sinh viên
        (như `offered`), openSemesterType khai báo của môn (3/12 = mọi kỳ; không khai báo thì không tính), recommendedInSemester
        trong ontology, hoặc vị trí của môn trong khung CTĐT khác (lớp học lại có thể mở theo CTĐT khác)."""
        wanted = 1 if next_semester % 2 else 2
        if code in program.entries(spec_id) and self.offered(program, spec_id, code, next_semester):
            return True
        node = self.node_of[code]
        declared = self.graph.value(node, BASE.openSemesterType)
        if declared is not None and (int(declared) in (3, 12) or int(declared) == wanted):
            return True
        sem = self.graph.value(node, BASE.recommendedInSemester)
        tail = str(sem).rsplit("#", 1)[-1] if sem is not None else ""
        if tail.startswith("Semester") and tail[8:].isdigit() and 1 <= int(tail[8:]) <= 12 and (1 if int(tail[8:]) % 2 else 2) == wanted:
            return True
        for other in self.programs.values():
            if other.pid == program.pid:
                continue
            for other_spec in [None, *other.specs]:
                entry = other.entries(other_spec).get(code)
                if entry is None:
                    continue
                if entry["semester"] and entry["group"] is None:
                    if (1 if entry["semester"] % 2 else 2) == wanted:
                        return True
                elif declared is None or int(declared) in (3, 12) or int(declared) == wanted:
                    return True                 # tự chọn / chưa xếp kỳ ở CTĐT khác: theo kỳ mở của chính môn
        return False

    def prerequisites_met(self, program: Program, spec_id, code: str, passed: set[str]) -> bool:
        """Mọi tiên quyết thuộc CTĐT đều đã đạt (tiên quyết ngoài CTĐT không áp dụng)."""
        scope = set(program.entries(spec_id))
        return all(p in passed for p in self.courses[code]["prereqs"] if p in scope)

    def course_info(self, code: str) -> dict:
        row = self.courses[code]
        return {"name": row["name"], "credits": row["credits"], "prerequisites": row["prereqs"], "corequisites": row["coreqs"],
                "description": row["description"] or None, "outcomes": row["outcomes"]}

    def clean_course(self, program: Program, spec_id, code: str, english: set[str]) -> bool:
        """Học phần mà đáp án theo CTĐT không phụ thuộc luật đặc biệt (ghi đè của CTĐT, chuỗi tiếng Anh)."""
        scope = set(program.entries(spec_id))
        row = self.courses[code]
        return (code not in program.overrides and code not in english and code in scope
                and all(p in scope and p not in english for p in row["prereqs"] + row["coreqs"]))

    def impact(self, program: Program, spec_id, code: str, passed: set[str], english: set[str]) -> dict | None:
        """Môn bị ảnh hưởng khi rớt `code`: duyệt ngược tiên quyết trong CTĐT, song hành chỉ một bước, môn đã đạt bị loại.
        Trả None nếu kết quả phụ thuộc vào luật đặc biệt mà bộ đọc này không mô hình hóa."""
        scope = set(program.entries(spec_id))
        dependents: dict[str, list[str]] = {}
        for c in scope:
            for p in self.courses[c]["prereqs"]:
                dependents.setdefault(p, []).append(c)
        direct = sorted(d for d in dependents.get(code, []) if d not in passed)
        layers, seen, frontier = [direct], set(direct) | {code}, direct
        while frontier:
            nxt = sorted({d for f in frontier for d in dependents.get(f, []) if d not in seen and d not in passed})
            seen |= set(nxt)
            if nxt:
                layers.append(nxt)
            frontier = nxt
        coreq = sorted(c for c in scope if code in self.courses[c]["coreqs"] and c not in passed and c not in seen)
        touched = {code} | seen | set(coreq)
        if touched & program.overrides or touched & english:
            return None
        flat = [c for layer in layers for c in layer]
        return {"direct_prerequisite_dependents": direct, "indirect_dependents": sorted(set(flat) - set(direct)),
                "corequisite_dependents": coreq, "all": sorted(set(flat) | set(coreq))}

    def graduation_gap(self, program: Program, spec_id, passed: set[str], english: set[str] = frozenset()) -> dict | None:
        entries = program.entries(spec_id)
        required = sorted(c for c, e in entries.items() if e["kind"] == "required" and e["counts"])
        missing = [c for c in required if c not in passed]
        return {"missing_required": missing, "missing_required_credits": sum(self.courses[c]["credits"] for c in missing),
                "required_total": len(required)}

    def substitute(self, program: Program, spec_id, code: str, passed: set[str], next_semester: int) -> dict:
        entries = program.entries(spec_id)
        entry = entries.get(code)
        if entry is None:
            return {"status": "not_in_program"}
        if entry["kind"] == "required":
            return {"status": "required_not_substitutable"}
        if entry["group"] is None:
            return {"status": "unknown"}
        everything = sorted(c for c, e in entries.items() if e["group"] == entry["group"] and c != code and c not in passed)
        pool = [c for c in everything if self.recommended(entries[c]) <= next_semester]       # chỉ môn đã đến kỳ khuyến nghị
        # `pool` là cận trên: các môn tự chọn khác cùng nhóm mà sinh viên chưa đạt. Môn thực sự đề xuất còn phải qua luật mở lớp,
        # tiên quyết, hạn mức; nên hệ thống được phép trả "no_alternatives" khi mọi môn trong pool bị loại bởi luật đó.
        return {"status": "substitutable", "acceptable_statuses": ["substitutable", "no_alternatives"], "pool": pool,
                "ahead_excluded": sorted(set(everything) - set(pool)), "group": entry["group"]}

    def acceleration(self, program: Program, spec_id, semester: int, passed: set[str], english: set[str]) -> dict:
        """`semester` = học kỳ vừa học xong; kỳ lập kế hoạch là semester + 1. Học vượt = môn xếp sau kỳ đó mà đã đủ tiên quyết."""
        entries = program.entries(spec_id)
        nxt = semester + 1
        pool = sorted(c for c, e in entries.items()
                      if self.recommended(e) > nxt and c not in passed and c not in english and self.prerequisites_met(program, spec_id, c, passed))
        due = sorted(c for c, e in entries.items() if self.recommended(e) <= nxt and c not in passed)
        return {"pool_upper_bound": pool, "due_now_or_earlier": due, "next_semester": nxt}

    # ----- câu hỏi về CTĐT, tiến độ, tên gọi thiếu, học phần ngoài CTĐT (bổ sung 2026-12) -----
    PROGRAM_FIELDS = ("programName", "trainingDuration", "totalCredits", "requiredCredits", "electiveCredits", "degreeName")

    def program_meta(self, program: Program) -> dict:
        return {f: str(v) for f in self.PROGRAM_FIELDS if (v := self.graph.value(program.node, BASE[f])) is not None}

    @staticmethod
    def entries_all(program: Program) -> dict[str, dict]:
        """Mọi học phần của CTĐT, tính cả mục của mọi chuyên ngành (hỏi về CTĐT không phải của mình)."""
        out: dict[str, dict] = {}
        for spec in [None, *program.specs]:
            for code, entry in program.entries(spec).items():
                out.setdefault(code, entry)
        return out

    # "học" đứng sau các từ này là đuôi của từ ghép ("khoa học", "tin học"…): "học máy" không phải "Khoa học máy tính".
    HOC_COMPOUND = frozenset("khoa tin sinh hoa toan van ngu dia su triet tam y duoc te".split())

    def name_matches(self, code: str, phrase: str) -> bool:
        """Tên học phần khớp cụm từ người hỏi gõ: một từ thì phải là chữ đầu tên ("toán" -> "Toán rời rạc", không phải
        "Phương pháp tính toán"); nhiều từ thì là một đoạn trọn từ trong tên, trừ "học …" nằm trong từ ghép."""
        name, key = f" {fold(self.courses[code]['name'])} ", f" {fold(phrase)} "
        if len(key.split()) == 1:
            return name.startswith(key)
        start = name.find(key)
        while start >= 0:
            before = name[:start].split()
            if not (key.startswith(" hoc ") and before and before[-1] in self.HOC_COMPOUND):
                return True
            start = name.find(key, start + 1)
        return False

    def program_courses(self, program: Program, spec_id, *, own: bool, blocks=(), kind=None, semester=None, keyword=None) -> list[str]:
        """Học phần của CTĐT thỏa bộ lọc (khối kiến thức theo tiền tố, bắt buộc/tự chọn, học kỳ trong khung, cụm tên)."""
        entries = program.entries(spec_id) if own else self.entries_all(program)
        out = []
        for code, e in entries.items():
            if code not in self.courses:
                continue
            if blocks and not any(e["block"] == b or (b.endswith(".") and e["block"].startswith(b)) for b in blocks):
                continue
            if kind and e["kind"] != kind:
                continue
            if semester and e["semester"] != semester:
                continue
            if keyword and not self.name_matches(code, keyword):
                continue
            out.append(code)
        return sorted(out)

    def homes(self, code: str) -> list[str]:
        """Các CTĐT có học phần này (ở bất kỳ chuyên ngành nào)."""
        return sorted(pid for pid, p in self.programs.items() if code in self.entries_all(p))

    def progress(self, program: Program, spec_id, current_semester: int, passed: set[str], failed: set[str]) -> dict:
        """Trễ tiến độ: còn môn đã rớt chưa học lại (`debts`) hoặc môn bắt buộc (tính tốt nghiệp) xếp ở học kỳ trước
        `current_semester` mà chưa học (`overdue`, không tính môn đã rớt). Môn nợ "đang chặn" khi là tiên quyết của môn
        chưa đạt trong CTĐT."""
        entries = program.entries(spec_id)
        debts = sorted(c for c in failed if c not in passed)
        overdue = sorted(c for c, e in entries.items() if e["kind"] == "required" and e["counts"] and e["semester"]
                         and e["semester"] < current_semester and c not in passed and c not in failed)
        blocked = {c: sorted(d for d in entries if c in self.courses[d]["prereqs"] and d not in passed) for c in debts}
        return {"on_track": not debts and not overdue, "debts": debts, "overdue": overdue,
                "blocking": {c: v for c, v in blocked.items() if v}}

    def partial_candidates(self, phrase: str) -> list[str]:
        return sorted(c for c, row in self.courses.items() if not row["archived"] and self.name_matches(c, phrase))
