"""QA tool: "Nếu rớt môn A thì ảnh hưởng những môn nào?" — duyệt ngược đồ thị tiên quyết CỦA CTĐT SINH VIÊN.

Mọi quy tắc theo CTĐT dùng đúng hàm của RecommendationEngine (không tự suy lại, để không lệch với
Eligibility/Validator): khung CTĐT theo lớp/hồ sơ sinh viên, mục theo chuyên ngành đã chọn, tiên quyết
ghi đè của CTĐT, bỏ tiên quyết ngoài CTĐT (trừ chuỗi tiếng Anh).

- Tiên quyết lan truyền: rớt A -> môn cần A chưa thể học -> môn cần môn đó cũng bị chặn (gián tiếp).
- Môn sinh viên ĐÃ đạt không bị ảnh hưởng và không truyền tiếp (đường qua nó đã được mở).
- Song hành chỉ ảnh hưởng trực tiếp (depth 1), không lan truyền.
- Mỗi cạnh có triple ontology làm bằng chứng; thiếu bằng chứng ontology thì ghi rõ nguồn là hằng số quy tắc.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256

from rdflib import URIRef

from backend.app.schemas import OntologyFactEvidence, RDFTriple
from backend.app.services.ontology_evidence_service import BASE, EvidenceSourceError, OntologyEvidenceService, QUERY_PATH
from backend.app.services.recommendation import constants
from backend.app.services.recommendation.constants import EQUIVALENT_COURSES

QUERY_ID = "Q_QA_DEPENDENTS_02+03"
EDGE_QUERY = QUERY_PATH.parent / "qa" / "edge_evidence.rq"
MEMBERSHIP_QUERY = QUERY_PATH.parent / "qa" / "program_membership.rq"
COURSE_NAME = URIRef(BASE + "courseName")
COREQ = URIRef(BASE + "corequisiteWith")


def _constant_source(course: str) -> str:
    """Tên hằng số quy tắc chứa cạnh không có trong ontology (chuỗi tiếng Anh viết cứng)."""
    for name in ("ENGLISH_COURSE_PREREQUISITES", "ENL_COURSE_PREREQUISITES"):
        if course in getattr(constants, name):
            return "constants." + name
    return "engine.effective_prerequisites"


@dataclass(frozen=True)
class ImpactedCourse:
    code: str
    name: str | None
    depth: int                       # 1 = trực tiếp
    relation: str                    # quan hệ của cạnh đầu tiên từ môn rớt: "prerequisite" | "corequisite"
    path: tuple[str, ...]            # môn rớt -> ... -> môn này (đường ngắn nhất)
    triples: tuple[RDFTriple, ...]   # bằng chứng ontology cho các cạnh trên path + việc môn thuộc CTĐT
    rule_sources: tuple[str, ...] = ()  # cạnh không có triple trong ontology (vd. chuỗi tiếng Anh viết cứng)


@dataclass(frozen=True)
class ImpactResult:
    failed_course: str
    program_id: str
    specialization: str | None
    failed_in_program: bool
    direct: tuple[ImpactedCourse, ...]
    indirect: tuple[ImpactedCourse, ...]
    already_passed: tuple[str, ...]  # môn phụ thuộc trực tiếp nhưng sinh viên đã đạt: không bị ảnh hưởng
    evidence: OntologyFactEvidence

    @property
    def all_codes(self) -> tuple[str, ...]:
        return tuple(c.code for c in self.direct + self.indirect)


def find_impacted_courses(engine, service: OntologyEvidenceService, student, course_code: str,
                          expected_ontology_version: str) -> ImpactResult:
    """Các môn của CTĐT sinh viên bị ảnh hưởng khi sinh viên rớt `course_code`."""
    if expected_ontology_version != service.ontology_version:
        raise EvidenceSourceError("Ontology snapshot version mismatch")
    code = engine._normalize_course_code(course_code)
    graph = service.graph
    if engine.graph is not graph and len(engine.graph) != len(graph):
        raise EvidenceSourceError("Engine and evidence service use different ontology graphs")
    if code not in engine.course_data:
        raise EvidenceSourceError("Course code is unknown: " + code)

    program_node = engine.program_node_for(student.student_id, getattr(student, "academic_class", None))
    program = engine._program_for_profile(student)
    if program_node is None or program is None:
        # Không có khung CTĐT riêng của sinh viên thì không có căn cứ để nói môn nào thuộc CTĐT.
        raise EvidenceSourceError("STUDENT_PROGRAM_FRAMEWORK_MISSING")
    scope = {c for c, entry in program["courses"].items()
             if c in engine.course_data and engine._program_spec_matches(entry, student)}
    prereqs = {c: list(engine._effective_prereqs(c, program)) for c in scope}
    coreqs = {c: list(engine._effective_coreqs(c, program)) for c in scope}
    reverse: dict[str, list[str]] = {}
    for dependent, others in prereqs.items():
        for other in others:
            reverse.setdefault(other, []).append(dependent)
    passed = {c.strip().upper() for c in getattr(student, "passed_courses", [])}

    edge_query = EDGE_QUERY.read_text(encoding="utf-8")
    member_query = MEMBERSHIP_QUERY.read_text(encoding="utf-8")
    cache: dict = {}

    def iri(course):
        subjects = service.course_subjects(course)
        if course in EQUIVALENT_COURSES.values():  # mã tương đương: tiên quyết có thể ghi theo mã cũ
            for old, new in EQUIVALENT_COURSES.items():
                if new == course:
                    subjects |= service.course_subjects(old)
        return subjects

    def triples_of(rows, kinds=None) -> list[RDFTriple]:
        return [RDFTriple(subject=str(r[-3]), predicate=str(r[-2]), object=str(r[-1]))
                for r in rows if kinds is None or str(r[0]) in kinds]

    def edge_evidence(dep: str, other: str, kind: str):
        """(triples, rule_sources) cho cạnh `dep` cần/song hành `other` trong CTĐT."""
        key = (dep, other, kind)
        if key in cache:
            return cache[key]
        dep_iris, other_iris = iri(dep), iri(other)
        found: list[RDFTriple] = []
        if kind == "prerequisite":
            for d in dep_iris:
                for o in other_iris:
                    rows = graph.query(edge_query, initBindings={"program": program_node, "course": d, "other": o})
                    found += triples_of(rows)
        else:
            for d in dep_iris:
                for o in other_iris:
                    if (d, COREQ, o) in graph:
                        found.append(RDFTriple(subject=str(d), predicate=str(COREQ), object=str(o)))
        found = sorted(set(found), key=lambda t: t.model_dump_json())
        out = (tuple(found), () if found else (f"{kind}:{dep}->{other}:{_constant_source(dep)}",))
        cache[key] = out
        return out

    def membership(dep: str) -> tuple[RDFTriple, ...]:
        """Triple chứng minh `dep` nằm trong khung CTĐT (program -> section -> course)."""
        key = ("member", dep)
        if key not in cache:
            found: list[RDFTriple] = []
            for d in iri(dep):
                for section, predicate, obj in graph.query(
                        member_query, initBindings={"program": program_node, "course": d}):
                    found.append(RDFTriple(subject=str(program_node), predicate=BASE + "hasCurriculumSection",
                                           object=str(section)))
                    found.append(RDFTriple(subject=str(section), predicate=str(predicate), object=str(obj)))
            cache[key] = tuple(sorted(set(found), key=lambda t: t.model_dump_json()))
        return cache[key]

    def name_of(course: str) -> str | None:
        return engine.course_data.get(course, {}).get("name")

    results: dict[str, ImpactedCourse] = {}
    skipped_passed: set[str] = set()
    queue = deque([(code, 1, (code,), (), (), None)])
    expanded = {code}
    # Song hành: chỉ cạnh trực tiếp từ môn rớt.
    for dependent in sorted(c for c in scope if code in coreqs[c] and c != code):
        if dependent in passed:
            skipped_passed.add(dependent)
            continue
        t, rs = edge_evidence(dependent, code, "corequisite")
        results[dependent] = ImpactedCourse(dependent, name_of(dependent), 1, "corequisite",
                                            (code, dependent), t + membership(dependent), rs)
    while queue:
        node, depth, path, trail, rules, first = queue.popleft()
        for dependent in sorted(reverse.get(node, [])):
            if dependent == code or dependent in results:
                continue
            if dependent in passed:
                if depth == 1:
                    skipped_passed.add(dependent)
                continue
            t, rs = edge_evidence(dependent, node, "prerequisite")
            all_t = trail + t
            all_r = rules + rs
            results[dependent] = ImpactedCourse(
                dependent, name_of(dependent), depth, first or "prerequisite", path + (dependent,),
                tuple(sorted(set(all_t + membership(dependent)), key=lambda x: x.model_dump_json())), all_r)
            if dependent not in expanded:
                expanded.add(dependent)
                queue.append((dependent, depth + 1, path + (dependent,), all_t, all_r, first or "prerequisite"))

    ordered = sorted(results.values(), key=lambda c: (c.depth, c.code))
    all_triples = tuple(sorted({t for c in ordered for t in c.triples}, key=lambda t: t.model_dump_json()))
    query_text = edge_query + "\n" + member_query
    query_version = "sha256:" + sha256(query_text.encode()).hexdigest()
    root = next(iter(service.course_subjects(code)), None)
    program_id = program["program_id"]
    identifier = sha256((service.ontology_version + query_version + code + program_id +
                         str(getattr(student, "specialization", "")) + ",".join(sorted(passed))).encode()).hexdigest()
    evidence = OntologyFactEvidence(
        evidence_id="ONTO_" + identifier, course_code=code, source_ref=service.source_ref,
        ontology_version=service.ontology_version, query_id=QUERY_ID, query_version=query_version,
        query_text=query_text, subject_uri=str(root) if root is not None else "urn:unresolved-course:" + code,
        triples=all_triples, captured_at=datetime.now(timezone.utc))
    return ImpactResult(
        failed_course=code, program_id=program_id,
        specialization=str(getattr(student, "specialization", "") or "") or None,
        failed_in_program=code in scope, direct=tuple(c for c in ordered if c.depth == 1),
        indirect=tuple(c for c in ordered if c.depth > 1), already_passed=tuple(sorted(skipped_passed)),
        evidence=evidence)
