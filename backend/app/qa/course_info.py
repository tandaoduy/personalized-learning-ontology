"""QA tool COURSE_INFO: thông tin một học phần, mỗi mục có evidence riêng từ ontology.

Sáu mục: tên, số tín chỉ, tiên quyết, song hành, mô tả, chuẩn đầu ra (CLO). Mục chưa có dữ liệu trong
ontology được liệt kê ở `missing` và để trống; chatbot phải nói "chưa có dữ liệu", không được tự bịa.
Tiên quyết/song hành theo CTĐT của sinh viên khi truyền `program_id` (ghi đè của CTĐT nếu có).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256

from rdflib import URIRef

from backend.app.schemas import OntologyFactEvidence, RDFTriple
from backend.app.services.ontology_evidence_service import BASE, EvidenceSourceError, OntologyEvidenceService, QUERY_PATH
from backend.app.services.recommendation.constants import ENGLISH_COURSES, NON_GPA_ONE_CREDIT_COURSES, PROGRAM_DISPLAY_CREDITS

TEXT_QUERY = QUERY_PATH.parent / "qa" / "course_text.rq"
TEXT_QUERY_ID = "Q_QA_COURSE_TEXT_01"
ALL_FIELDS = ("name", "credits", "prerequisites", "corequisites", "description", "outcomes")


@dataclass(frozen=True)
class OutcomeInfo:
    label: str
    text: str
    level: str | None


@dataclass(frozen=True)
class CourseInfo:
    code: str
    name: str | None
    name_en: str | None
    credits: float | None
    prerequisites: tuple[str, ...]
    corequisites: tuple[str, ...]
    description: str | None
    outcomes: tuple[OutcomeInfo, ...]
    program_id: str | None
    missing: tuple[str, ...]                    # mục (trong ALL_FIELDS) chưa có dữ liệu trong ontology
    evidence: dict[str, OntologyFactEvidence]   # khóa: mục -> evidence; name/description/outcomes dùng chung evidence văn bản
    ontology_credit: float | None = None        # giá trị `credit` ghi trong ontology
    credit_rule: str | None = None              # tên hằng số quy tắc tín chỉ trong code khi `credits` khác ontology
    in_program: bool | None = None              # False: học phần ngoài CTĐT của sinh viên (vẫn tra cứu được); None: không xét
    homes: tuple = ()                           # CTĐT có học phần này (program_info.CourseHome), khi ngoài CTĐT
    home_triples: tuple = ()                    # triple chứng minh CTĐT -> mục -> học phần cho `homes`

    def evidence_for(self, field: str) -> OntologyFactEvidence:
        return self.evidence[field]


def _literal(graph, subject, predicate) -> str | None:
    value = graph.value(subject, URIRef(BASE + predicate))
    text = str(value).strip() if value is not None else ""
    return text or None


def get_course_info(service: OntologyEvidenceService, course_code: str, expected_ontology_version: str,
                    program_id: str | None = None) -> CourseInfo:
    if expected_ontology_version != service.ontology_version:
        raise EvidenceSourceError("Ontology snapshot version mismatch")
    code = course_code.strip().upper()
    exists = service.get_course_evidence(code, expected_ontology_version)
    if not exists.exists:
        raise EvidenceSourceError("Course code is unknown: " + code)
    subjects = service.course_subjects(code)
    if len(subjects) != 1:
        raise EvidenceSourceError("Course code is unknown or ambiguous: " + code)
    course = next(iter(subjects))
    graph = service.graph

    credit = service.get_course_credit_evidence(code, expected_ontology_version)
    prereq = service.get_prerequisite_evidence(code, expected_ontology_version, program_id)
    coreq = service.get_corequisite_evidence(code, expected_ontology_version, program_id)

    query_text = TEXT_QUERY.read_text(encoding="utf-8")
    query_version = "sha256:" + sha256(query_text.encode()).hexdigest()
    triples = tuple(RDFTriple(subject=str(s), predicate=str(p), object=str(o),
                              object_kind="iri" if isinstance(o, URIRef) else "literal")
                    for s, p, o in graph.query(query_text, initBindings={"course": course}))
    text_evidence = OntologyFactEvidence(
        evidence_id="ONTO_" + sha256((service.ontology_version + query_version + str(course)).encode()).hexdigest(),
        course_code=code, source_ref=service.source_ref, ontology_version=service.ontology_version,
        query_id=TEXT_QUERY_ID, query_version=query_version, query_text=query_text, subject_uri=str(course),
        triples=triples, captured_at=datetime.now(timezone.utc))

    outcomes = []
    for node in graph.objects(course, URIRef(BASE + "hasLearningOutcome")):
        text = _literal(graph, node, "cloText")
        if text:
            order = _literal(graph, node, "cloOrder")
            outcomes.append((int(order) if order and order.isdigit() else 0, OutcomeInfo(
                label=_literal(graph, node, "cloLabel") or "", text=text, level=_literal(graph, node, "cloLevel"))))
    outcomes = tuple(o for _, o in sorted(outcomes, key=lambda item: (item[0], item[1].label)))

    name = _literal(graph, course, "courseName")
    description = _literal(graph, course, "courseDescription")
    # Số tín chỉ trả lời: theo quy tắc tín chỉ của hệ thống (đã chốt với người dùng), không phải 0 của ontology cho các môn
    # không tính GPA/tích lũy. Chỉ áp dụng ở chatbot; validator vẫn dùng `catalog_credit` (tín chỉ đăng ký).
    ontology_credit = next((float(t.object) for t in credit.triples), None)
    credits, credit_rule = credit.catalog_credit, None
    if code in PROGRAM_DISPLAY_CREDITS:
        credits, credit_rule = float(PROGRAM_DISPLAY_CREDITS[code]), "PROGRAM_DISPLAY_CREDITS"
    elif credits is not None and ontology_credit is not None and credits != ontology_credit:
        credit_rule = ("ENGLISH_COURSE_CREDITS" if code in ENGLISH_COURSES else
                       "NON_GPA_ONE_CREDIT_COURSES" if code in NON_GPA_ONE_CREDIT_COURSES else "PHYSICAL_EDUCATION_REGISTRATION_CREDIT")
    values = {"name": name, "credits": credits, "description": description, "outcomes": outcomes or None}
    missing = tuple(f for f in ("name", "credits", "description", "outcomes") if values[f] is None)
    return CourseInfo(
        code=code, name=name, name_en=_literal(graph, course, "courseNameEn"), credits=credits,
        prerequisites=prereq.prerequisite_codes, corequisites=coreq.corequisite_codes,
        description=description, outcomes=outcomes, program_id=program_id, missing=missing,
        evidence={"name": text_evidence, "credits": credit, "prerequisites": prereq, "corequisites": coreq,
                  "description": text_evidence, "outcomes": text_evidence},
        ontology_credit=ontology_credit, credit_rule=credit_rule)
