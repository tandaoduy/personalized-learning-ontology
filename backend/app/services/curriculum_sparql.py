"""Chạy các truy vấn SPARQL kiểm tra khung CTĐT (knowledge/queries/curriculum/*.rq).

- view_*.rq: truy vấn xem (danh sách CTĐT, khối kiến thức, học phần, học kỳ). ?program truyền qua initBindings.
- check_*.rq: truy vấn kiểm tra; mỗi dòng kết quả là một vi phạm, 0 dòng nghĩa là ổn.
Truy vấn chỉ đọc graph, không sửa ontology.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rdflib import Graph, Literal, Namespace, RDF, URIRef

BASE = Namespace("http://www.semanticweb.org/henrydao/ontologies/2025/7/TrainingProgramOntology#")
QUERY_DIR = Path(__file__).resolve().parents[3] / "knowledge" / "queries" / "curriculum"


@dataclass(frozen=True)
class Check:
    check_id: str
    file: str
    description: str
    severity: str = "error"  # error | warning


CHECKS = (
    Check("Q_CURR_CHECK_01", "check_duplicate_course.rq", "Mỗi học phần xuất hiện đúng 1 lần trong một CTĐT"),
    Check("Q_CURR_CHECK_02", "check_section_structure.rq", "Khối kiến thức, chuyên ngành (chỉ II.2), cờ tính tổng, học phần tồn tại"),
    Check("Q_CURR_CHECK_03", "check_duplicate_section.rq", "Mỗi (khối, chuyên ngành) chỉ có một phần"),
    Check("Q_CURR_CHECK_04", "check_section_credits.rq", "Tín chỉ bắt buộc / tự chọn đưa ra của mỗi phần khớp với học phần"),
    Check("Q_CURR_CHECK_05", "check_elective_requirement.rq", "Nhóm tự chọn có X hợp lệ (đơn vị, > 0, không vượt số được đưa ra)"),
    Check("Q_CURR_CHECK_06", "check_semester_placement.rq", "Học phần được xếp đúng 1 học kỳ, cùng loại bắt buộc/tự chọn"),
    Check("Q_CURR_CHECK_07", "check_start_semester.rq", "Học kỳ bắt đầu của nhóm tự chọn = học kỳ sớm nhất của nhóm"),
    Check("Q_CURR_CHECK_08", "check_semester_totals.rq", "Tổng tín chỉ theo học kỳ khớp với học phần"),
    Check("Q_CURR_CHECK_09", "check_program_totals.rq", "Tổng tín chỉ CTĐT = phần chung + chuyên ngành lớn nhất"),
    Check("Q_CURR_CHECK_10", "check_archived_courses.rq", "CTĐT chứa học phần đã lưu trữ", "warning"),
    Check("Q_CURR_CHECK_11", "check_program_course_rules.rq", "Tiên quyết/song hành riêng của CTĐT có cấu trúc hợp lệ"),
    Check("Q_CURR_CHECK_12", "program_prerequisite_edges.rq", "Tiên quyết riêng của CTĐT không tạo vòng lặp"),
    Check("Q_CURR_CHECK_13", "check_program_info.rq", "CTĐT có đủ và đúng thông tin chung (đơn vị, ngành, mã ngành, …)", "warning"),
    Check("Q_CURR_CHECK_14", "check_program_specializations.rq", "Chuyên ngành của CTĐT thuộc ngành; khung chỉ dùng chuyên ngành của CTĐT"),
)
POST_PROCESSORS = {}  # file -> hàm biến kết quả truy vấn thành các dòng vi phạm
VIEWS = {
    "programs": "view_programs.rq",
    "sections": "view_program_sections.rq",
    "courses": "view_program_courses.rq",
    "semesters": "view_program_semesters.rq",
    "relations": "view_program_relations.rq",
    "info": "view_program_info.rq",
}


def load_query(file: str) -> str:
    return (QUERY_DIR / file).read_text(encoding="utf-8")


def _value(term: Any) -> Any:
    if term is None:
        return None
    if isinstance(term, Literal):
        value = term.toPython()
        return value if isinstance(value, (int, float, bool, str)) else str(term)
    text = str(term)
    return text.split("#")[-1] if text.startswith(str(BASE)) else text


def run_query(graph: Graph, file: str, bindings: dict | None = None) -> list[dict]:
    result = graph.query(load_query(file), initBindings=bindings or {})
    names = [str(v) for v in result.vars]
    return [{name: _value(row[i]) for i, name in enumerate(names)} for row in result]


def resolve_program(graph: Graph, program_id: str) -> URIRef:
    """Chấp nhận `TrainingProgram_<mã>`, URI cục bộ hoặc programCode."""
    key = str(program_id or "").strip()
    for node in (BASE[key], BASE["TrainingProgram_" + key]):
        if (node, RDF.type, BASE.TrainingProgram) in graph:
            return node
    matches = [n for n in graph.subjects(BASE.programCode, Literal(key)) if (n, RDF.type, BASE.TrainingProgram) in graph]
    if len(matches) != 1:
        raise ValueError(f"PROGRAM_NOT_FOUND:{key}")
    return matches[0]


def run_view(graph: Graph, view: str, program_id: str | None = None) -> list[dict]:
    if view not in VIEWS:
        raise ValueError(f"UNKNOWN_VIEW:{view}")
    bindings = {"program": resolve_program(graph, program_id)} if program_id else None
    if view != "programs" and bindings is None:
        raise ValueError("PROGRAM_REQUIRED")
    return run_query(graph, VIEWS[view], bindings)


def prerequisite_cycles(rows: list[dict]) -> list[dict]:
    """Vòng tiên quyết trong từng CTĐT, ghép tiên quyết riêng (ghi đè) với tiên quyết chung.
    Chỉ báo các vòng đi qua một học phần được ghi đè: vòng có sẵn trong danh mục không thuộc phạm vi khung CTĐT."""
    catalog: dict[str, set[str]] = {}
    overrides: dict[str, dict[str, set[str]]] = {}
    for row in rows:
        if row["source"] == "catalog":
            catalog.setdefault(row["code"], set()).add(row["prereqCode"])
        else:
            edges = overrides.setdefault(row["program"], {}).setdefault(row["code"], set())
            if row.get("prereqCode"):
                edges.add(row["prereqCode"])
    found = []
    for program, override in sorted(overrides.items()):
        def prereqs(code: str) -> set[str]:
            return override[code] if code in override else catalog.get(code, set())
        for start in sorted(override):
            stack, seen = sorted(override[start]), set()
            while stack:
                current = stack.pop()
                if current == start:
                    found.append({"program": program, "code": start,
                                  "problem": f"tiên quyết riêng của {start} tạo vòng lặp (một tiên quyết của nó lại cần {start})"})
                    break
                if current in seen:
                    continue
                seen.add(current)
                stack.extend(sorted(prereqs(current)))
    return found


POST_PROCESSORS["program_prerequisite_edges.rq"] = prerequisite_cycles


def run_checks(graph: Graph) -> list[dict]:
    """Chạy toàn bộ truy vấn kiểm tra. Trả về danh sách {check_id, description, severity, rows}."""
    results = []
    for c in CHECKS:
        rows = run_query(graph, c.file)
        if c.file in POST_PROCESSORS:
            rows = POST_PROCESSORS[c.file](rows)
        results.append({"check_id": c.check_id, "file": c.file, "description": c.description,
                        "severity": c.severity, "rows": rows})
    return results
