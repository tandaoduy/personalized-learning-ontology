"""Tool PROGRAM_INFO: hỏi về cấu trúc chương trình đào tạo (CTĐT) trong ontology.

Trả lời được: CTĐT gồm những khối kiến thức/học phần nào, có bao nhiêu môn (bắt buộc, tự chọn), khối đại cương/cơ sở
ngành/ngành/tốt nghiệp/thể chất… gồm môn gì, học kỳ N có môn gì, môn có tên "Toán…" là những môn nào, CTĐT của ngành
khác (vd. Khoa học máy tính) học gì, trường có những CTĐT nào.

Mọi dữ kiện (học phần, khối, bắt buộc/tự chọn, nhóm tự chọn, học kỳ, tín chỉ, thông tin CTĐT) đọc từ khung CTĐT trong
ontology qua RecommendationEngine; câu hỏi chỉ được dùng để chọn bộ lọc. Không có bộ lọc nào khớp thì trả tổng quan CTĐT.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from rdflib import URIRef

from backend.app.schemas import RDFTriple
from backend.app.services.ontology_evidence_service import BASE, OntologyEvidenceService
from backend.app.services.progress_risk_analyzer import block_order
from backend.app.services.recommendation.constants import EQUIVALENT_COURSES, PROGRAM_DISPLAY_CREDITS
from backend.app.services.training_office_service import TrainingOfficeService as TOS

from .program_context import check_snapshot
from .understanding import normalize

QUERY_ID = "Q_QA_PROGRAM_STRUCTURE"
PROGRAM_FIELDS = ("programName", "programCode", "trainingDuration", "totalCredits", "requiredCredits", "electiveCredits",
                  "courseCount", "degreeName")
SECTION_FIELDS = ("knowledgeBlock", "knowledgeBlockName", "electiveRequirement", "electiveRequirementUnit")

# Bộ lọc khối kiến thức (văn bản đã bỏ dấu). Cụm dài đứng trước.
BLOCK_FILTERS: tuple[tuple[str, tuple[str, ...], str], ...] = (
    (r"giao duc dai cuong|dai cuong|giao duc tong quat|kien thuc chung", ("I.",), "khối giáo dục đại cương (phần I)"),
    (r"giao duc chuyen nghiep|chuyen nghiep", ("II.",), "khối giáo dục chuyên nghiệp (phần II)"),
    (r"co so nganh", ("II.1",), "khối cơ sở ngành (II.1)"),
    (r"chuyen nganh|kien thuc nganh|khoi nganh|hoc phan nganh|mon nganh", ("II.2",), "khối ngành/chuyên ngành (II.2)"),
    (r"do an tot nghiep|khoa luan|khoi tot nghiep|thuc tap tot nghiep", ("II.3",), "khối tốt nghiệp (II.3)"),
    (r"the chat|quoc phong|an ninh|gdtc|gdqp", ("I.4",), "khối thể chất và quốc phòng – an ninh (I.4)"),
    (r"ngoai ngu|tieng anh", ("I.3",), "khối ngoại ngữ (I.3)"),
    (r"ly luan chinh tri|chinh tri|xa hoi|nhan van", ("I.1",), "khối xã hội, nhân văn và nghệ thuật (I.1)"),
    (r"khoa hoc tu nhien|tu nhien", ("I.2",), "khối toán, tin học, tự nhiên, công nghệ và môi trường (I.2)"),
)
_BLOCK_CODE = re.compile(r"\b(iv|i{1,3}) (\d{1,2})\b")
_SEMESTER = re.compile(r"\b(?:hoc ky|hoc ki|ky|ki) (\d{1,2})\b")
_LEAD = re.compile(r"\b(?:mon|hoc phan)\s+")
# Từ sau "môn/học phần" không phải tên môn (từ hỏi, từ nối, bộ lọc).
_STOP = frozenset("nay do nao gi tren ay khac hoc phan vua truoc sau tiep con da bi chua co duoc nhu nhung cac moi la thi va "
                  "tu bat rot no nen can cua em toi minh ma dang sap de ve trong thuoc o ben gom ky ki the dai co chuyen "
                  "ngoai quoc ly giao kien khoi tot".split())


@dataclass(frozen=True)
class ProgramCourse:
    code: str
    name: str
    credits: float | None
    kind: str                      # required | elective
    block: str
    section_label: str
    semester: int | None
    group: str | None              # mã nhóm tự chọn
    specialization_name: str | None


@dataclass(frozen=True)
class ElectiveGroup:
    group_id: str
    label: str
    required: float
    unit_label: str                # "tín chỉ" | "học phần"
    specialization_name: str | None = None


@dataclass(frozen=True)
class ProgramSummary:
    program_id: str
    name: str


@dataclass(frozen=True)
class ProgramInfo:
    program_id: str | None
    program_name: str | None
    own: bool                                  # CTĐT của chính sinh viên đang được hỏi
    specialization: str | None                 # chuyên ngành của sinh viên (lọc mục theo chuyên ngành)
    meta: dict
    courses: tuple[ProgramCourse, ...]         # sau khi lọc
    electives: dict                            # group_id -> ElectiveGroup (nhóm có môn trong kết quả)
    specializations: tuple[str, ...]
    filters: dict                              # blocks/kind/semester/keyword đã nhận ra (để diễn đạt)
    keyword_display: str | None
    triples: tuple[RDFTriple, ...]
    programs: tuple[ProgramSummary, ...] = ()  # hỏi "có những CTĐT nào" hoặc chưa xác định được CTĐT
    choose_program: bool = False
    # CTĐT của sinh viên không có môn tên như hỏi: các môn trùng tên trong danh mục chung và CTĐT có chúng
    # (sinh viên vẫn tìm hiểu được học phần ngoài CTĐT)
    outside: tuple[tuple[ProgramCourse, tuple[CourseHome, ...]], ...] = ()

    @property
    def filtered(self) -> bool:
        return any(self.filters.get(k) for k in ("blocks", "kind", "semester", "keyword"))


def _programs(engine, service) -> dict[str, tuple[URIRef, str]]:
    """program_id -> (node, tên CTĐT) của mọi CTĐT có khung (chưa lưu trữ)."""
    graph = service.graph
    out = {}
    for node in set(graph.subjects(URIRef(BASE + "hasCurriculumSection"), None)):
        code = str(graph.value(node, URIRef(BASE + "programCode")) or str(node).split("#")[-1].replace("TrainingProgram_", ""))
        if str(graph.value(node, URIRef(BASE + "isArchived")) or "false").lower() == "true":
            continue
        out[code] = (node, str(graph.value(node, URIRef(BASE + "programName")) or code))
    return out


@dataclass(frozen=True)
class CourseHome:
    """Một CTĐT có học phần này (kèm chuyên ngành nếu học phần chỉ thuộc mục của một chuyên ngành)."""
    program_id: str
    program_name: str
    specialization_name: str | None
    kind: str                      # required | elective


def course_homes(engine, service: OntologyEvidenceService, code: str) -> tuple[tuple[CourseHome, ...], tuple[RDFTriple, ...]]:
    """Các CTĐT có học phần `code` và triple chứng minh (CTĐT -> mục -> học phần)."""
    programs = _programs(engine, service)
    by_id = {p["program_id"]: p for p in engine._all_program_curricula()}
    homes, triples = [], []
    graph = service.graph
    for pid, (node, name) in sorted(programs.items()):
        entry = (by_id.get(pid) or {}).get("courses", {}).get(code)
        if entry is None:
            continue
        homes.append(CourseHome(pid, name, entry.get("specialization_name"), entry["kind"]))
        for section in graph.objects(node, URIRef(BASE + "hasCurriculumSection")):
            for p in ("hasRequiredCourse", "hasElectiveCourse"):
                for o in graph.objects(section, URIRef(BASE + p)):
                    if str(o).split("#")[-1] == code:
                        triples += [RDFTriple(subject=str(node), predicate=BASE + "hasCurriculumSection", object=str(section)),
                                    RDFTriple(subject=str(section), predicate=BASE + p, object=str(o))]
    return tuple(homes), tuple(sorted(set(triples), key=lambda t: t.model_dump_json()))


# "học" đứng sau các từ này là một phần của từ ghép ("khoa học", "tin học", "sinh học"…), không phải "học X":
# "học máy" không được khớp vào "Khoa học máy tính".
_HOC_COMPOUND = frozenset("khoa tin sinh hoa toan van ngu dia su triet tam y duoc te".split())


def _contains(name: str, keyword: str) -> bool:
    """`name` (đã chuẩn hóa, có khoảng trắng hai đầu) chứa cụm `keyword` trọn từ, trừ khi "học …" là đuôi từ ghép."""
    for m in re.finditer(re.escape(f" {keyword} "), name):
        before = name[:m.start()].split()
        if keyword.startswith("hoc ") and before and before[-1] in _HOC_COMPOUND:
            continue
        return True
    return False


def _closeness(keyword: str, name: str) -> tuple:
    """Môn trùng tên đứng đầu, rồi tên bắt đầu bằng cụm từ, rồi tên ngắn hơn."""
    n = normalize(name)
    return (n != keyword, not n.startswith(keyword), len(n), name)


def _program_keys(program_id: str, name: str) -> set[str]:
    base = normalize(re.sub(r"\(.*?\)", " ", name))
    keys = {base, normalize(program_id.replace("_", " ")), normalize(program_id.split("_")[0])}
    if "CLC" in program_id:
        keys |= {"clc", "chat luong cao", base + " dac biet"}
    return {k for k in keys if len(k) >= 4 or k in ("khmt", "cntt", "clc")}


def _pick_program(norm: str, programs: dict, own_id: str | None) -> str | None:
    """CTĐT được nêu trong câu hỏi (khớp tên/mã dài nhất); trùng với CTĐT của sinh viên thì ưu tiên CTĐT đó."""
    best, best_len = None, 0
    for pid, (_, name) in programs.items():
        for key in _program_keys(pid, name):
            if re.search(r"(?<!\w)" + re.escape(key) + r"(?!\w)", norm):
                if len(key) > best_len or (len(key) == best_len and pid == own_id):
                    best, best_len = pid, len(key)
    if best and own_id and best != own_id and own_id in programs:
        own_keys = _program_keys(own_id, programs[own_id][1])
        if any(re.search(r"(?<!\w)" + re.escape(k) + r"(?!\w)", norm) and len(k) >= best_len for k in own_keys):
            return own_id
    return best


def parse_filters(norm: str) -> dict:
    blocks: list[str] = []
    labels: list[str] = []
    rest = norm
    for pattern, prefixes, label in BLOCK_FILTERS:
        if re.search(r"\b(" + pattern + r")\b", rest):
            blocks += prefixes
            labels.append(label)
            rest = re.sub(r"\b(" + pattern + r")\b", " ", rest)
    for m in _BLOCK_CODE.finditer(norm):
        code = f"{m.group(1).upper()}.{m.group(2)}"
        if code in TOS.BLOCK_NAMES:
            blocks.append(code)
            labels.append(f"khối {code} {TOS.BLOCK_NAMES[code]}")
    kind = "required" if re.search(r"\bbat buoc\b", norm) else "elective" if re.search(r"\btu chon\b", norm) else None
    semester = _SEMESTER.search(norm)
    return {"blocks": tuple(dict.fromkeys(blocks)), "block_labels": tuple(labels), "kind": kind,
            "semester": int(semester.group(1)) if semester else None}


# Từ kết thúc cụm tên người hỏi gõ (không có "học": "hóa học", "học máy" là tên môn).
_END = frozenset("la thi co trong chuong ctdt khung khong vay a nhi ha sao bao may nao gi cua o va hay de nay do the "
                 "nhieu gom thuoc".split())


def _keyword(norm: str, names: dict[str, str], catalog: tuple[str, ...] = ()) -> str | None:
    """Cụm tên môn sau "môn/học phần" ("môn toán"): dài nhất mà khớp tên học phần trong CTĐT (một từ: chữ đầu tên).
    Không khớp môn nào thì trả nguyên cụm người hỏi gõ (đến từ hỏi/từ nối đầu tiên) để trả lời "không có môn …"."""
    padded = [f" {normalize(name)} " for name in names.values()]
    for lead in _LEAD.finditer(norm):
        tokens = norm[lead.end():].split()[:6]
        # "môn học" không phải tên môn, nhưng "môn học máy" thì là ("Học máy"): chữ "học" chỉ nhận khi có chữ theo sau
        if not tokens:
            continue
        if tokens[0] in _STOP and not (tokens[0] == "hoc" and len(tokens) > 1
                                       and any(n.startswith(f" hoc {tokens[1]} ") for n in (*padded, *catalog))):
            continue
        best = None
        for k in range(1, len(tokens) + 1):
            phrase = " ".join(tokens[:k])
            if k == 1:
                if phrase != "hoc" and any(n.startswith(f" {phrase} ") for n in padded):
                    best = phrase
                continue
            if not any(f" {phrase} " in n for n in padded):
                break
            best = phrase
        if best:
            return best
        # Không thuộc CTĐT: lấy cụm dài nhất là tên (một phần tên) môn trong danh mục chung ("học máy"), nếu không thì
        # lấy đến từ hỏi/từ nối đầu tiên.
        in_catalog = None
        for k in range(1, len(tokens) + 1):
            phrase = " ".join(tokens[:k])
            if any((n.startswith(f" {phrase} ") if k == 1 else f" {phrase} " in n) for n in catalog):
                in_catalog = phrase
            elif k > 1:
                break
        if in_catalog and in_catalog != "hoc":
            return in_catalog
        typed = []
        for tok in tokens:
            if tok in _END:
                break
            typed.append(tok)
        if typed:
            return " ".join(typed)
    return None


def _display(texts: list[str], keyword: str) -> str | None:
    """Cụm từ có dấu tương ứng với `keyword` (lấy từ tên học phần, hoặc từ chính câu hỏi khi không có môn nào khớp)."""
    k = len(keyword.split())
    for text in texts:
        words = text.split()
        for i in range(len(words) - k + 1):
            if normalize(" ".join(words[i:i + k])) == keyword:
                return re.sub(r"^[^\w]+|[^\w)]+$", "", " ".join(words[i:i + k]))
    return None


def _credit(service: OntologyEvidenceService, code: str, version: str, triples: list) -> float | None:
    if code in PROGRAM_DISPLAY_CREDITS:            # quy tắc tín chỉ hiển thị trong code (giống COURSE_INFO)
        return float(PROGRAM_DISPLAY_CREDITS[code])
    try:
        ev = service.get_course_credit_evidence(code, version)
    except Exception:
        return None
    triples.extend(ev.triples)
    return float(ev.catalog_credit) if ev.catalog_credit is not None else None


def get_program_info(engine, service: OntologyEvidenceService, student, question: str,
                     expected_ontology_version: str, original: str | None = None) -> ProgramInfo:
    """`question`: mệnh đề cần trả lời (dùng để chọn bộ lọc); `original`: câu hỏi gốc có dấu (chỉ để hiển thị cụm từ)."""
    check_snapshot(engine, service, expected_ontology_version)
    norm = normalize(question)
    programs = _programs(engine, service)
    summaries = tuple(ProgramSummary(pid, name) for pid, (_, name) in sorted(programs.items()))
    own_node = engine.program_node_for(student.student_id, getattr(student, "academic_class", None)) if student else None
    own_id = next((pid for pid, (node, _) in programs.items() if node == own_node), None)
    asked_list = re.search(r"\b(nhung|cac|bao nhieu|may) (nganh|chuong trinh|ctdt)( dao tao)?\b", norm) and \
        not re.search(r"\b(mon|hoc phan|tin chi)\b", norm)
    pid = _pick_program(norm, programs, own_id) or own_id
    empty = dict(program_id=None, program_name=None, own=False, specialization=None, meta={}, courses=(), electives={},
                 specializations=(), filters={}, keyword_display=None, triples=())
    if asked_list:
        rows = [RDFTriple(subject=str(node), predicate=BASE + "programName", object=name, object_kind="literal")
                for node, name in programs.values()]
        return ProgramInfo(**{**empty, "triples": tuple(rows)}, programs=summaries)
    if pid is None:
        return ProgramInfo(**empty, programs=summaries, choose_program=True)

    node, program_name = programs[pid]
    graph = service.graph
    own = pid == own_id
    program = next(p for p in engine._all_program_curricula() if p["program_id"] == pid)
    if own and student is not None:
        program = engine._program_for_profile(student) or program
    spec = getattr(student, "specialization", None) if own else None
    triples: list[RDFTriple] = []
    meta = {}
    for f in PROGRAM_FIELDS:
        value = graph.value(node, URIRef(BASE + f))
        if value is not None:
            meta[f] = str(value)
            triples.append(RDFTriple(subject=str(node), predicate=BASE + f, object=str(value), object_kind="literal"))

    # Mã phụ của học phần tương đương (EQUIVALENT_COURSES, vd. SOT348 = INT6900) không có trong course_data nhưng vẫn là
    # một học phần của khung CTĐT: giữ mã ghi trong khung, lấy tên theo mã chính (trừ khi khung có cả mã chính).
    data_of = lambda c: engine.course_data.get(c) or engine.course_data.get(EQUIVALENT_COURSES.get(c, ""))
    entries = {c: e for c, e in program["courses"].items()
               if data_of(c) is not None and not (c not in engine.course_data and EQUIVALENT_COURSES[c] in program["courses"])
               and (not own or student is None or engine._program_spec_matches(e, student))}
    filters = parse_filters(norm)
    names = {c: str(data_of(c).get("name") or c) for c in entries}
    catalog = tuple(f" {normalize(str(d.get('name') or ''))} " for d in engine.course_data.values())
    keyword = _keyword(norm, names, catalog)
    filters["keyword"] = keyword

    def keep(code: str, e: dict) -> bool:
        if filters["blocks"] and not any(e["block"] == b or (b.endswith(".") and e["block"].startswith(b)) for b in filters["blocks"]):
            return False
        if filters["kind"] and e["kind"] != filters["kind"]:
            return False
        if filters["semester"] and int(engine._program_entry_semester(program, e) or 0) != filters["semester"]:
            return False
        if keyword:
            name = f" {normalize(names[code])} "
            return name.startswith(f" {keyword} ") if len(keyword.split()) == 1 else _contains(name, keyword)
        return True

    chosen = sorted((c for c, e in entries.items() if keep(c, e)),
                    key=lambda c: (block_order(entries[c]["block"]), entries[c].get("specialization_name") or "",
                                   entries[c]["kind"] != "required", engine._program_entry_semester(program, entries[c]) or 99, c))
    courses = []
    for code in chosen:
        e = entries[code]
        label = f"{e['block']} {TOS.BLOCK_NAMES.get(e['block'], '')}".strip() + (
            f" – CN {e['specialization_name']}" if e.get("specialization_name") else "")
        semester = engine._program_entry_semester(program, e)
        courses.append(ProgramCourse(code, names[code], _credit(service, code, expected_ontology_version, triples), e["kind"],
                                     e["block"], label, int(semester) if semester and e.get("placed", True) else None,
                                     e.get("group"), e.get("specialization_name")))
    groups = {}
    for gid in {c.group for c in courses if c.group and c.kind == "elective"}:
        g = program["groups"].get(gid)
        if g:
            groups[gid] = ElectiveGroup(gid, g["name"], float(g["required"]), "học phần" if g["unit"] == "courses" else "tín chỉ",
                                        g.get("specialization_name"))
    # bằng chứng: mục CTĐT -> học phần (và yêu cầu tự chọn) của đúng các môn được nêu
    wanted = {URIRef(BASE + c) for c in chosen}
    for section in graph.objects(node, URIRef(BASE + "hasCurriculumSection")):
        triples.append(RDFTriple(subject=str(node), predicate=BASE + "hasCurriculumSection", object=str(section)))
        for p, o in graph.predicate_objects(section):
            local = str(p).split("#")[-1]
            if local in ("hasRequiredCourse", "hasElectiveCourse") and (o in wanted or str(o).split("#")[-1] in chosen):
                triples.append(RDFTriple(subject=str(section), predicate=str(p), object=str(o)))
            elif local in SECTION_FIELDS:
                triples.append(RDFTriple(subject=str(section), predicate=str(p), object=str(o), object_kind="literal"))
    outside = []
    if keyword and not courses:
        one = len(keyword.split()) == 1
        for code, data in sorted(engine.course_data.items()):
            name = f" {normalize(str(data.get('name') or ''))} "
            if code in entries or not (name.startswith(f" {keyword} ") if one else _contains(name, keyword)):
                continue
            homes, home_triples = course_homes(engine, service, code)
            triples.extend(home_triples)
            outside.append((ProgramCourse(code, str(data.get("name") or code), _credit(service, code, expected_ontology_version, triples),
                                          "", "", "", None, None, None), homes))
    specs = tuple(sorted({e["specialization_name"] for e in program["courses"].values() if e.get("specialization_name")}))
    return ProgramInfo(
        program_id=pid, program_name=program_name, own=own, specialization=spec, meta=meta, courses=tuple(courses),
        electives=groups, specializations=specs, filters=filters,
        keyword_display=_display([c.name for c in courses] + [c.name for c, _ in outside] + [original or question], keyword)
        if keyword else None,
        triples=tuple(sorted(set(triples), key=lambda t: t.model_dump_json())), programs=summaries,
        outside=tuple(sorted(outside, key=lambda o: _closeness(keyword or "", o[0].name))[:12]))
