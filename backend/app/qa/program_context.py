"""Ngữ cảnh CTĐT của sinh viên dùng chung cho các QA tool.

Mọi quy tắc theo CTĐT (khung theo lớp/hồ sơ, mục theo chuyên ngành, nhóm tự chọn...) do RecommendationEngine
quyết định; module này chỉ gọi lại các hàm đó và gom bằng chứng ontology, không tự suy lại quy tắc.
"""
from __future__ import annotations

from dataclasses import dataclass

from rdflib import URIRef

from backend.app.schemas import RDFTriple
from backend.app.services.ontology_evidence_service import BASE, EvidenceSourceError, OntologyEvidenceService, QUERY_PATH

MEMBERSHIP_QUERY = QUERY_PATH.parent / "qa" / "program_membership.rq"


@dataclass(frozen=True)
class StudentProgram:
    node: URIRef
    program: dict            # khung CTĐT đã chọn mục theo chuyên ngành của sinh viên (engine._program_for_profile)
    program_id: str
    scope: frozenset         # học phần thuộc CTĐT, đúng chuyên ngành, có trong danh mục


def check_snapshot(engine, service: OntologyEvidenceService, expected_ontology_version: str) -> None:
    if expected_ontology_version != service.ontology_version:
        raise EvidenceSourceError("Ontology snapshot version mismatch")
    if engine.graph is not service.graph and len(engine.graph) != len(service.graph):
        raise EvidenceSourceError("Engine and evidence service use different ontology graphs")


def resolve_student_program(engine, student) -> StudentProgram:
    """CTĐT của chính sinh viên; không có khung riêng thì không có căn cứ để nói môn nào thuộc CTĐT."""
    node = engine.program_node_for(student.student_id, getattr(student, "academic_class", None))
    program = engine._program_for_profile(student)
    if node is None or program is None:
        raise EvidenceSourceError("STUDENT_PROGRAM_FRAMEWORK_MISSING")
    scope = frozenset(c for c, entry in program["courses"].items()
                      if c in engine.course_data and engine._program_spec_matches(entry, student))
    return StudentProgram(node=node, program=program, program_id=program["program_id"], scope=scope)


def membership_triples(service: OntologyEvidenceService, program_node, course_code: str,
                       iris=None) -> tuple[RDFTriple, ...]:
    """Triple chứng minh học phần nằm trong khung CTĐT (program -> section -> course). Q_QA_DEPENDENTS_03."""
    query = MEMBERSHIP_QUERY.read_text(encoding="utf-8")
    found: list[RDFTriple] = []
    for course in (iris if iris is not None else service.course_subjects(course_code)):
        for section, predicate, obj in service.graph.query(query, initBindings={"program": program_node, "course": course}):
            found.append(RDFTriple(subject=str(program_node), predicate=BASE + "hasCurriculumSection", object=str(section)))
            found.append(RDFTriple(subject=str(section), predicate=str(predicate), object=str(obj)))
    return tuple(sorted(set(found), key=lambda t: t.model_dump_json()))


def triples_key(triples) -> tuple[RDFTriple, ...]:
    return tuple(sorted(set(triples), key=lambda t: t.model_dump_json()))


def section_requirement_triples(service: OntologyEvidenceService, program_node, course_code: str) -> tuple[RDFTriple, ...]:
    """Thuộc tính (khối kiến thức, yêu cầu tự chọn...) của các section chứa học phần. Dùng chứng minh nhóm tự chọn."""
    from backend.app.qa.graduation_gap import REQUIREMENTS_QUERY  # tránh vòng import ở mức module
    sections = {t.subject for t in membership_triples(service, program_node, course_code) if t.subject != str(program_node)}
    query = REQUIREMENTS_QUERY.read_text(encoding="utf-8")
    return triples_key(RDFTriple(subject=str(s), predicate=str(p), object=str(o), object_kind="iri" if isinstance(o, URIRef) else "literal")
                       for s, p, o in service.graph.query(query, initBindings={"program": program_node}) if str(s) in sections)


def course_evidence(service: OntologyEvidenceService, program_node, course_code: str, expected_ontology_version: str,
                    program_id: str | None) -> dict:
    """Bằng chứng cho một học phần ứng viên: thuộc khung CTĐT, tiên quyết (theo CTĐT), học kỳ mở lớp."""
    return {
        "membership": membership_triples(service, program_node, course_code),
        "prerequisites": service.get_prerequisite_evidence(course_code, expected_ontology_version, program_id),
        "offering": service.get_semester_offering_evidence(course_code, expected_ontology_version),
    }
